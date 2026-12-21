# -*- coding: utf-8 -*-

import json
import logging

import pytz
from dateutil.parser import parse
from odoo import _, api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools.float_utils import float_round

_logger = logging.getLogger(__name__)


class SaleOrder(models.Model):
    _inherit = "sale.order"

    id_order_fenicio = fields.Char('ID Orden')
    numero_orden_fenicio = fields.Char(
        string='Número de orden Fenicio',
        copy=False,
        help='Número de orden que informa Fenicio (numeroOrden). El «ID Orden» es el '
             'identificador interno de Fenicio (idOrden).',
    )
    motivo_cancelacion = fields.Char('Motivo Cancelación')
    origen = fields.Char('Origen')
    fecha_abandono = fields.Datetime('Fecha Abandono')
    fecha_recuperada = fields.Datetime('Fecha Recuperada')
    fecha_cancelada = fields.Datetime('Fecha Cancelada')
    observaciones = fields.Text('Observaciones')
    estado = fields.Char('Estado')
    fenicio_coupon_codes = fields.Char(
        string='Cupones Fenicio',
        readonly=True,
        help='Códigos de los cupones que Fenicio informó en los descuentos de la orden '
             '(origen CUPON), incluidos los cupones del canje de puntos.',
    )
    fenicio_coupon_discount = fields.Monetary(
        string='Descuento por cupón',
        currency_field='currency_id',
        readonly=True,
    )
    fenicio_coupon_ids = fields.Many2many(
        'fenicio.coupon',
        relation='fenicio_coupon_sale_order_rel',
        column1='sale_order_id',
        column2='coupon_id',
        string='Cupones usados',
        readonly=True,
    )

    def _add_points_for_coupon(self, coupon_points):
        """Acredita puntos de lealtad sin decimales en las órdenes de Fenicio.

        Las ventas de Fenicio suman 1 punto cada 100 pesos y sólo puntos enteros:
        una venta de 1989 suma 19 puntos, no 19,89. El resto de las órdenes
        conserva el cálculo estándar de sale_loyalty.

        Args:
            coupon_points (dict): loyalty.card -> puntos a acreditar.

        Returns:
            None. Delega en el método estándar con los puntos ya truncados.
        """
        if self.id_order_fenicio:
            coupon_points = {
                coupon: float_round(points, precision_digits=0, rounding_method='DOWN')
                for coupon, points in coupon_points.items()
            }
        return super()._add_points_for_coupon(coupon_points)

    @api.model
    def convert_datetime(self, datetime_object, str=True):
        dtime = datetime_object.astimezone(pytz.timezone('America/Montevideo'))
        if str:
            return dtime.strftime('%Y-%m-%d %H:%M:%S')
        return datetime_object.astimezone(pytz.timezone('America/Montevideo'))

    @api.model
    def _get_numero_orden_fenicio(self, json_data):
        """Devuelve el número de orden de Fenicio como texto, o False si no vino.

        Args:
            json_data (dict): orden recibida; `numeroOrden` llega como entero.

        Returns:
            str | bool: número de orden, o False si falta o viene nulo.
        """
        numero = json_data.get('numeroOrden')
        return str(numero) if numero else False

    @api.model
    def update_fenicio(self, json_data):

        json_fecha_abandono = json_data['fechaAbandono']
        fecha_abandono = False
        if json_fecha_abandono is not None:
            fecha_abandono = self.convert_datetime(parse(json_fecha_abandono))

        json_fecha_recuperada = json_data['fechaRecuperada']
        fecha_recuperada = False
        if json_fecha_recuperada is not None:
            fecha_recuperada = self.convert_datetime(parse(json_fecha_recuperada))

        fecha_cancelada = parse(json_data['fechaFin'])

        vals = {
            'motivo_cancelacion': json_data['motivoCancelacion'],
            'origen': json_data['origen'],
            'estado': json_data['estado'],
            'fecha_abandono': fecha_abandono,
            'fecha_recuperada': fecha_recuperada,
            'fecha_cancelada': self.convert_datetime(fecha_cancelada),
        }
        # Completa las órdenes creadas antes de guardar el número; si no vino, no lo borra.
        numero_orden = self._get_numero_orden_fenicio(json_data)
        if numero_orden:
            vals['numero_orden_fenicio'] = numero_orden

        self.write(vals)

    def _get_fenicio_payment_method(self, provider, codigo_pago):
        """Resuelve el método de pago de la transacción a partir del código de Fenicio.

        `payment.transaction.payment_method_id` es obligatorio en Odoo 17, pero
        Fenicio puede no enviar `codigo` o enviar uno que no coincide con ningún
        método configurado. En ese caso se usa el método genérico de Odoo
        ('payment.payment_method_unknown') en lugar de hacer fallar la orden; el
        código original queda igualmente guardado en `issuer_name`.

        Args:
            provider (payment.provider): proveedor de pago Fenicio.
            codigo_pago (str): código del medio de pago enviado por Fenicio.

        Returns:
            payment.method: método de pago a asignar a la transacción.

        Raises:
            ValidationError: si no existe el método genérico de Odoo.
        """
        if codigo_pago:
            codigo = codigo_pago.strip().lower()
            # active_test=False: los métodos no habilitados en el proveedor siguen
            # siendo válidos para registrar una transacción ya procesada en Fenicio.
            metodo = provider.with_context(active_test=False).payment_method_ids.filtered(
                lambda m: codigo in ((m.code or '').lower(), (m.name or '').lower())
            )[:1]
            if not metodo:
                metodo = self.env['payment.method'].with_context(active_test=False).search(
                    ['|', ('code', '=ilike', codigo_pago), ('name', '=ilike', codigo_pago)],
                    limit=1,
                )
            if metodo:
                return metodo
            _logger.warning(
                "Fenicio: no se encontró un payment.method para el código '%s'; "
                "se usa el método genérico.", codigo_pago
            )

        metodo_generico = self.env.ref('payment.payment_method_unknown', raise_if_not_found=False)
        if not metodo_generico:
            raise ValidationError(
                _("No se encontró el método de pago genérico de Odoo "
                  "(payment.payment_method_unknown).")
            )
        return metodo_generico

    def create_payment_transaction(self, json_data, payment_id=False):
        try:
            self.ensure_one()

            fenicio_compania = self.env.company
            
            if not ('pago' in json_data and json_data['pago']):
                raise ValidationError("No se proporcionaron datos de pago")
            
            json_data_pago = json_data['pago']
            # 'reference' es obligatoria y única en payment.transaction, pero Fenicio
            # manda idExterno en null para pagos sin pasarela (ej. ABITAB, CALLCENTER).
            id_externo = json_data_pago.get('idExterno') or (
                f"FENICIO-{json_data.get('idOrden')}-{json_data_pago.get('id')}"
            )

            existing_transaction = self.env['payment.transaction'].search([
                ('reference', '=', id_externo),
                ('company_id', '=', fenicio_compania.id)
            ], limit=1)
            
            if existing_transaction:
                raise ValidationError(f"Ya existe una transacción de pago con el ID externo: {id_externo}")
            
            provider = self.env['payment.provider'].search([('name', '=', 'Fenicio')], limit=1)
            if not provider:
                raise ValidationError("No se encontró proveedor de pago Fenicio")
                
            currency = self.env['res.currency'].search([('name', '=', json_data_pago.get('moneda', 'UYU'))], limit=1)
            if not currency:
                currency = self.env['res.currency'].search([('name', '=', 'UYU')], limit=1)
            
            # El pago ya registrado se recibe por parámetro (create_payment_fenicio).
            # Si no se pasó, se busca entre los pagos conciliados de la factura,
            # que es confiable a diferencia de buscar por 'ref'.
            if not payment_id and self.invoice_ids:
                invoice = self.invoice_ids[0]
                payment_id = invoice._get_reconciled_payments().filtered(
                    lambda p: p.company_id == fenicio_compania
                )[:1]

            codigo_pago = (json_data_pago.get('codigo') or '')
            payment_method = self._get_fenicio_payment_method(provider, codigo_pago)

            transaction = self.env['payment.transaction'].create({
                'reference': id_externo,
                'amount': float(json_data_pago.get('importe', 0)),
                'currency_id': currency.id,
                'partner_id': self.partner_id.id,
                'provider_id': provider.id,
                'payment_method_id': payment_method.id,
                'issuer_name': codigo_pago,
                'payment_id': payment_id.id if payment_id else False,
                'invoice_ids': [(6, 0, self.invoice_ids.ids)] if self.invoice_ids else False,
                'state': 'done' if json_data_pago.get('estado') in ['APROBADO', 'CANCELADO'] else 'pending',
                'sale_order_ids': [(6, 0, [self.id])],
                'fenicio_numero_tarjeta': json_data_pago.get('numeroTarjeta'),
                'fenicio_terminacion_tarjeta': json_data_pago.get('terminacionTarjeta'),
                'fenicio_bin': json_data_pago.get('bin'),
                'fenicio_titular_tarjeta': json_data_pago.get('titularTarjeta'),
                'fenicio_cuotas': json_data_pago.get('cuotas') or 0,
                'fenicio_banco': json_data_pago.get('banco'),
                'fenicio_autorizacion': json_data_pago.get('autorizacion'),
                'fenicio_conector': json_data_pago.get('conector'),
                'fenicio_raw_pago': json.dumps(json_data_pago, ensure_ascii=False, indent=2),
                'company_id': fenicio_compania.id,
            })
            
            # Link inverso: el account.payment apunta a su transacción. No es
            # automático con payment.transaction.payment_id.
            if payment_id:
                payment_id.payment_transaction_id = transaction

            return {'mensaje': 'Transacción de pago creada correctamente', 'transaccion': transaction.id}
            
        except Exception as e:
            raise ValidationError(f'Error al crear transacción de pago: {str(e)}')


    @api.model
    def create_or_update_order(self, json_data, token):
        try:

            fenicio_website = self.env['api.internal'].verificar_token(token)
            fenicio_compania = fenicio_website.company_id

            partner_id = self.env['res.partner'].sudo().with_context(skip_vat_check=True).get_partner_orden_venta(json_data)
            if not partner_id:
                raise ValidationError("Error: No se pudo crear o obtener el cliente")

            partner_invoice_id = partner_id.get_partner_invoice_address_orden_venta(json_data)
            partner_shipping_id = partner_id.get_partner_shipping_address_orden_venta(json_data)

            tarifa_id = fenicio_website.fenicio_pricelist_venta_id
            sale_order_type_id = fenicio_website.fenicio_sale_order_type_id


            
            date_order = parse(json_data['fechaInicio'])

            json_fecha_abandono = json_data['fechaAbandono']
            fecha_abandono = False
            if json_fecha_abandono is not None:
                fecha_abandono = self.convert_datetime(parse(json_fecha_abandono))

            json_fecha_recuperada = json_data['fechaRecuperada']
            fecha_recuperada = False
            if json_fecha_recuperada is not None:
                fecha_recuperada = self.convert_datetime(parse(json_fecha_recuperada))

            fecha_cancelada = parse(json_data['fechaFin'])
            effective_date = parse(json_data['fechaFin'])

            lines = []
            # Precios calculados por índice de línea para aplicar después de crear la orden
            precios_por_linea = []
            coupon_codes = []
            coupon_discount = 0.0

            if self.id and len(self.order_line) != 0:
                self.write({'order_line': [(5,)]})

            validate_qty = self.validate_qty(json_data)
            if validate_qty:
                _logger.error("Error en validación de cantidades: %s", validate_qty)
                return False, validate_qty

            if 'lineas' in json_data:
                for idx, line_data in enumerate(json_data['lineas']):
                    try:
                        product_id = self.env['product.product'].search([('default_code', '=', line_data['sku'])], limit=1)
                        if not product_id:
                            error_msg = f"No se encuentra producto con sku {line_data['sku']}"
                            _logger.error(error_msg)
                            return False, error_msg

                        precio_fenicio = line_data['precio']
                        descuentos = ('descuentos' in line_data and line_data['descuentos']) or []
                        precio_unitario = None

                        if tarifa_id:
                            try:
                                precio_lista = tarifa_id._get_product_price(
                                    product=product_id,
                                    quantity=line_data['cantidad'],
                                    partner=None,
                                    uom_id=product_id.uom_id.id,
                                )
                                if precio_lista and precio_lista > 0 and precio_lista != product_id.lst_price:
                                    precio_unitario = precio_lista
                                    _logger.info(
                                        "SKU %s: usando precio de lista (%.2f) en lugar de Fenicio (%.2f).",
                                        product_id.default_code, precio_lista, precio_fenicio
                                    )
                            except Exception as e:
                                _logger.warning(
                                    "No se pudo obtener precio de lista para SKU %s: %s. "
                                    "Se usará el precio enviado por Fenicio.",
                                    product_id.default_code, str(e)
                                )

                        # Fenicio informa cada descuento como monto por unidad de la línea.
                        descuentos_cupon = [d for d in descuentos if d.get('origen') == 'CUPON']
                        if precio_unitario is None:
                            precio_unitario = precio_fenicio
                            if descuentos:
                                total_descuentos = sum(d.get('monto', 0) for d in descuentos)
                                precio_unitario = max(0, precio_unitario - total_descuentos)
                        elif descuentos_cupon:
                            # FIX [#3899]: con precio de tarifa se descartaban todos los descuentos y el
                            # pedido quedaba sin el cupón que Fenicio ya había cobrado. Sólo se
                            # resta el cupón: la tarifa ya refleja los descuentos de producto.
                            precio_unitario = max(0, precio_unitario - sum(
                                d.get('monto', 0) for d in descuentos_cupon))
                        for descuento in descuentos_cupon:
                            codigo = str(descuento.get('codigo') or '').strip()
                            if codigo and codigo not in coupon_codes:
                                coupon_codes.append(codigo)
                            coupon_discount += descuento.get('monto', 0) * line_data['cantidad']

                        # Crear línea solo con producto y cantidad para que Odoo cargue
                        # impuestos y defaults nativamente via onchange
                        vals = {
                            'product_id': product_id.id,
                            'product_uom_qty': line_data['cantidad'],
                        }
                        lines.append((0, 0, vals))
                        precios_por_linea.append(precio_unitario)
                    except Exception as e:
                        error_msg = f"Error procesando línea {idx}: {str(e)}"
                        raise ValidationError(error_msg)

            

            
            entrega = json_data.get('entrega') or {}
            direccion_envio = entrega.get('direccionEnvio') or {}
            observaciones = direccion_envio.get('observaciones') or ''

            # FIX [#4890]: el producto del local ya no se agrega como línea de la orden.
            # Con precio 0 terminaba en la factura y el CFE no se podía emitir. Sólo se
            # usa para encontrar el método de envío del local.
            carrier_product_ids = [cmd[2]['product_id'] for cmd in lines if cmd[2].get('product_id')]
            if entrega.get('tipo') == 'RETIRO':
                local_sku = entrega.get('local')
                local_product = local_sku and self.env['product.product'].search(
                    [('default_code', '=', local_sku)], limit=1
                )
                if local_product:
                    carrier_product_ids.append(local_product.id)
                else:
                    _logger.warning("RETIRO: no se encontró producto con SKU '%s'", local_sku)

            # El método de envío cuyo producto coincide define el tipo de orden (almacén y ruta)
            carrier = self.env['delivery.carrier']
            if carrier_product_ids:
                carrier = carrier.search([
                    ('product_id', 'in', carrier_product_ids),
                    ('sale_order_type_id', '!=', False),
                    ('company_id', 'in', [fenicio_compania.id, False]),
                ], limit=1)
                if carrier:
                    sale_order_type_id = carrier.sale_order_type_id

            journal_id = self.env['account.journal'].search([
                ('code', '=', 'fenv'),
                ('company_id', '=', fenicio_compania.id)
            ], limit=1)


            if not journal_id:
                _logger.warning("No se encontró diario con código 'fenv' para la compañía %s. Se usará el diario por defecto.", fenicio_compania.name)
                journal_id = self.env['account.journal'].search([('company_id', '=', fenicio_compania.id)], limit=1)
                _logger.debug("Se utilizará el diario '%s' (ID: %s) para registrar la orden.", journal_id.name, journal_id.id)
            vals = {
                'id_order_fenicio': json_data['idOrden'],
                'estado': json_data['estado'],
                'partner_id': partner_id.id,
                'partner_invoice_id': partner_invoice_id and partner_invoice_id.id or partner_id.id,
                'partner_shipping_id': partner_shipping_id and partner_shipping_id.id or partner_id.id,
                'pricelist_id': tarifa_id.id if tarifa_id else False,
                'motivo_cancelacion': json_data['motivoCancelacion'],
                'origen': json_data['origen'],
                'date_order': self.convert_datetime(date_order),
                'fecha_abandono': fecha_abandono,
                'journal_id': journal_id.id,
                'fecha_recuperada': fecha_recuperada,
                'fecha_cancelada': self.convert_datetime(fecha_cancelada),
                'effective_date': self.convert_datetime(effective_date),
                'observaciones': observaciones,
                'order_line': lines,
                'company_id': fenicio_compania.id,
                'type_id': sale_order_type_id.id if sale_order_type_id else False,
                'website_id': fenicio_website.id,
                'carrier_id': carrier.id,
                'fenicio_coupon_codes': ', '.join(coupon_codes) or False,
                'fenicio_coupon_discount': coupon_discount,
                'fenicio_coupon_ids': [(6, 0, self.env['fenicio.coupon'].with_context(
                    active_test=False).search([
                        ('website_id', '=', fenicio_website.id),
                        ('code', 'in', coupon_codes),
                    ]).ids)],
            }
            # Sólo si vino: un reenvío sin número no borra el que ya estaba.
            numero_orden = self._get_numero_orden_fenicio(json_data)
            if numero_orden:
                vals['numero_orden_fenicio'] = numero_orden
            if sale_order_type_id and sale_order_type_id.warehouse_id:
                vals['warehouse_id'] = sale_order_type_id.warehouse_id.id

            # Crear o actualizar orden
            if not self.id:
                try:
                    order = self.env['sale.order'].create([vals])
                    # Actualizar precios una vez que las líneas ya tienen impuestos cargados
                    for line, precio in zip(order.order_line, precios_por_linea):
                        line.write({'price_unit': precio})
                    return order, ''
                except Exception as e:
                    error_msg = f"Error al crear la orden: {str(e)}"
                    _logger.error(error_msg)
                    return False, error_msg
            else:
                try:
                    wrote = self.write(vals)
                    if not wrote:
                        error_msg = "No se pudo actualizar el estado de la orden"
                        _logger.error(error_msg)
                        return False, error_msg
                    order = self.search([('id_order_fenicio', '=', json_data['idOrden'])], limit=1)
                    for line, precio in zip(order.order_line, precios_por_linea):
                        line.write({'price_unit': precio})
                    return order, ''
                except Exception as e:
                    error_msg = f"Error al actualizar la orden: {str(e)}"
                    _logger.error(error_msg)
                    return False, error_msg
                    
        except Exception as e:
            error_msg = f"Error general en create_or_update_order: {str(e)}"
            _logger.error(error_msg)
            return False, error_msg

    @api.model
    def is_cancelable(self, order_id):
        sale_order = self.env['sale.order'].search([
            ("id_order_fenicio", "=", order_id)
        ], limit=1)

        if not sale_order:
            return False, "La orden no se encuentra registrada en Odoo"

        for picking in sale_order.picking_ids:
            if picking.state == "done":
                return False, "La orden ya fue despachada."

        if sale_order.state == "cancel":
            return False, "La orden ya fue cancelada"

        return True, None

    def actualizar_pickings(self, json_data):
        validate_qty = self.validate_qty(json_data)
        if validate_qty:
            return validate_qty
        self.picking_ids.actualizar_pickings(json_data['entrega'])

    def validate_qty(self, json_data):

        if 'entrega' in json_data:
            estado_entrega = json_data['entrega']['estado']
        else:
            estado_entrega = False

        invalid_sku = []
        if 'lineas' in json_data:
            for line_data in json_data['lineas']:
                product_id = self.env['product.product'].search([('default_code', '=', line_data['sku'])], limit=1)
                if not product_id:
                    continue

                if estado_entrega in ['EN_TRANSITO', 'ENTREGADO'] and line_data['cantidad'] > product_id.qty_available:
                    invalid_sku.append(line_data['sku'])
                    continue

        if len(invalid_sku) != 0:
            return 'No se puede validar la entrega, no existe disponibilidad para los siguientes SKUs: {}'.format(
                self.list_to_string(invalid_sku))

        return False

    @staticmethod
    def list_to_string(array):
        chain = ""
        for i in range(len(array)):
            if i != 0:
                chain += ', '
            chain += array[i]
        return chain

    def create_invoice_fenicio(self):

        try:
            self.ensure_one()

            fenicio_website_id = self.website_id.id

            if not fenicio_website_id:
                _logger.error("No está configurado el sitio web en la orden de venta Fenicio.")
                return False

            from datetime import datetime as dt
            uy_date = dt.now(pytz.timezone('America/Montevideo')).date()

            modal_sale_invoice = self.env['sale.advance.payment.inv'].with_context(active_ids=[self.id]).create({
                'deduct_down_payments': True,
                'has_down_payments': False,
            })
            modal_sale_invoice.with_context(active_ids=[self.id]).create_invoices()

            # Forzar fecha Uruguay en las facturas creadas para evitar problemas de tipo de cambio
            self.invoice_ids.filtered(lambda inv: inv.state == 'draft').write({
                'invoice_date': uy_date,
            })

            return True
        except Exception as e:
            _logger.error("Error al crear la factura: %s", str(e))
            return False


class StockPicking(models.Model):
    _inherit = "stock.picking"

    tipo = fields.Char('Tipo de entrega')
    estado = fields.Char('Estado entrega')
    local = fields.Char('Local')
    # Sin store: salen de la venta, así valen también para los traslados ya existentes.
    id_order_fenicio = fields.Char(
        string='ID Orden Fenicio', related='sale_id.id_order_fenicio')
    numero_orden_fenicio = fields.Char(
        string='Número de orden Fenicio', related='sale_id.numero_orden_fenicio')

    @api.model
    def convert_datetime(self, datetime_object, str=True):
        dtime = datetime_object.astimezone(pytz.timezone('America/Montevideo'))
        if str:
            return dtime.strftime('%Y-%m-%d %H:%M:%S')
        return datetime_object.astimezone(pytz.timezone('America/Montevideo'))

    def auto_validate(self):
        self.ensure_one()
        try:
            if self.state in ['confirmed', 'waiting']:
                immediate_transfer_wizard = self.env['stock.immediate.transfer'].with_context(active_ids=[self.id]).create({})
                immediate_transfer_wizard.process()
            else:
                action = self.button_validate()
                if action and isinstance(action, dict) and 'context' in action:
                    immediate_transfer_wizard = self.env['stock.immediate.transfer'].with_context(**action['context']).create({})
                    immediate_transfer_wizard.process()
        except Exception as e:
            _logger.warning("No se pudo validar automáticamente el traslado: %s", str(e))

    def actualizar_pickings(self, json_entrega_data):
        horario = json_entrega_data.get('horario')
        date_order = parse(horario['hasta']) if horario else False
        for rec in self:
            if rec.state == 'done':
                continue

            vals = {
                'tipo': json_entrega_data.get('tipo', ''),
                'estado': json_entrega_data.get('estado', ''),
            }
            if horario:
                vals['local'] = horario.get('local', '')
            
            if date_order:
                vals['scheduled_date'] = self.convert_datetime(date_order)

            rec.write(vals)

            if rec.estado in ['EN_TRANSITO', 'ENTREGADO', 'RECIBIDO'] or not rec.estado:
                rec.auto_validate()
