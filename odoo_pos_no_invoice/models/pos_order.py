from datetime import date as py_date
from datetime import datetime

from odoo import _, models, api, fields
from odoo.tools import is_html_empty
import logging

_logger = logging.getLogger(__name__)


class PosOrder(models.Model):
    """
    Extensión del modelo pos.order para manejar facturación sin descarga de PDF
    y asegurar que account_move esté disponible en el resultado.
    También proporciona métodos para obtener datos del CFE desde account_move
    para mostrarlos en el recibo.
    """
    _inherit = 'pos.order'

    def _generate_pos_order_invoice(self):
        """
        Genera la factura de la orden POS sin generar PDF

        Este método sobrescribe el método estándar para deshabilitar la generación
        de PDF durante la creación de la factura, lo cual es útil cuando se usa
        facturación electrónica que genera su propio PDF.

        Solo se aplica si la configuración 'download_invoice' del POS está en False.
        Si está en True, se mantiene el comportamiento estándar de Odoo.

        Returns:
            dict: Resultado de la generación de factura (puede ser un dict vacío
                  o un dict con información de la factura)
        """
        # Verificar si la configuración del POS permite descargar factura
        # Si download_invoice es True, usar comportamiento estándar
        if self.config_id.download_invoice:
            return super(PosOrder, self)._generate_pos_order_invoice()

        # Si download_invoice es False, deshabilitar generación de PDF
        ctx = dict(self.env.context)
        ctx['generate_pdf'] = False
        self = self.with_context(ctx)
        res = super(PosOrder, self)._generate_pos_order_invoice()
        return res

    @api.model
    def create_from_ui(self, orders, draft=False):
        """
        Crea órdenes desde la interfaz de usuario y asegura que account_move
        esté disponible en el resultado cuando la orden está facturada

        Este método sobrescribe el método estándar para asegurar que después
        de procesar las órdenes, si alguna está facturada, el campo account_move
        esté incluido en el resultado que se retorna al frontend.

        El problema que resuelve es que cuando se genera facturación electrónica,
        el proceso puede tomar tiempo y el campo account_move puede no estar
        disponible inmediatamente en el resultado serializado.

        Args:
            orders (list): Lista de órdenes a procesar
            draft (bool): Indica si las órdenes son borradores

        Returns:
            list: Lista de diccionarios con información de las órdenes procesadas,
                  incluyendo account_move si la orden está facturada
        """
        _logger.info(
            'create_from_ui llamado con %s órdenes, draft=%s',
            len(orders) if orders else 0,
            draft
        )

        # Procesar las órdenes normalmente
        result = super(PosOrder, self).create_from_ui(orders, draft)

        # IMPORTANTE: Siempre asegurar que account_move esté disponible en el resultado
        # cuando la orden está facturada, independientemente del valor de download_invoice.
        # Esto es necesario porque:
        # - Si download_invoice = True: el frontend necesita account_move para descargar la factura
        # - Si download_invoice = False: el frontend puede necesitar account_move para otras operaciones
        #
        # La diferencia está solo en la generación de PDF (manejada en _generate_pos_order_invoice)
        # y en el comportamiento del frontend (manejado en payment_screen.js)

        # Extraer referencias de las órdenes antes de procesarlas
        order_references = []
        if orders:
            for order_data in orders:
                if isinstance(order_data, dict) and 'data' in order_data:
                    order_ref = order_data['data'].get('name') or order_data['data'].get('pos_reference')
                    if order_ref:
                        order_references.append(order_ref)
                elif isinstance(order_data, dict) and 'name' in order_data:
                    order_references.append(order_data.get('name'))

        _logger.info('Referencias de órdenes a procesar: %s', order_references)

        _logger.info(
            'create_from_ui retornó resultado tipo %s con %s elementos',
            type(result).__name__,
            len(result) if isinstance(result, (list, tuple)) else 'N/A'
        )

        # Si no es borrador, buscar las órdenes procesadas y agregar account_move
        # Esto se hace SIEMPRE, independientemente de download_invoice, para asegurar
        # que el frontend tenga acceso a account_move cuando la orden está facturada
        if not draft:
            # Si el resultado está vacío, buscar las órdenes por referencia
            if not result or (isinstance(result, (list, tuple)) and len(result) == 0):
                _logger.info('Resultado vacío, buscando órdenes por referencia')
                for order_ref in order_references:
                    try:
                        # Buscar la orden por referencia
                        order = self.search([('pos_reference', '=', order_ref)], limit=1)
                        if not order:
                            # Intentar buscar por name si pos_reference no funciona
                            order = self.search([('name', '=', order_ref)], limit=1)

                        if order:
                            # Leer account_move directamente desde la BD
                            self.env.cr.execute(
                                "SELECT account_move FROM pos_order WHERE id = %s",
                                (order.id,)
                            )
                            account_move_result = self.env.cr.fetchone()

                            if account_move_result and account_move_result[0]:
                                account_move_id = account_move_result[0]

                                # Construir el resultado con account_move
                                if not result:
                                    result = []
                                result.append({
                                    'id': order.id,
                                    'account_move': account_move_id
                                })
                                _logger.info(
                                    '✓ Agregado account_move al resultado para orden %s (ID: %s): %s',
                                    order_ref,
                                    order.id,
                                    account_move_id
                                )
                            else:
                                _logger.info('Orden %s (ID: %s) no tiene account_move aún', order_ref, order.id)
                    except Exception as e:
                        _logger.warning(
                            'Error al buscar orden por referencia %s: %s',
                            order_ref,
                            str(e),
                            exc_info=True
                        )
            else:
                # Si el resultado tiene elementos, agregar account_move a cada uno
                if isinstance(result, (list, tuple)):
                    for idx, order_result in enumerate(result):
                        if isinstance(order_result, dict) and 'id' in order_result:
                            try:
                                order_id = order_result.get('id')
                                if order_id:
                                    # Leer account_move directamente desde la BD
                                    self.env.cr.execute(
                                        "SELECT account_move FROM pos_order WHERE id = %s",
                                        (order_id,)
                                    )
                                    account_move_result = self.env.cr.fetchone()

                                    if account_move_result and account_move_result[0]:
                                        account_move_id = account_move_result[0]

                                        if 'account_move' not in order_result or not order_result.get('account_move'):
                                            order_result['account_move'] = account_move_id
                                            _logger.info(
                                                '✓ Agregado account_move al resultado[%s] para orden ID %s: %s',
                                                idx,
                                                order_id,
                                                account_move_id
                                            )
                            except Exception as e:
                                _logger.warning(
                                    'Error al agregar account_move al resultado[%s]: %s',
                                    idx,
                                    str(e),
                                    exc_info=True
                                )

        _logger.info(
            'create_from_ui retornando resultado final: %s elementos',
            len(result) if isinstance(result, (list, tuple)) else 'N/A'
        )

        return result

    @api.model
    def get_cfe_data_from_invoice(self, ids, account_move_id):
        """
        Obtiene los datos del CFE directamente desde account_move (factura)

        Este método extrae la información del CFE desde account_move
        y la formatea para ser incluida en el recibo del POS.

        Args:
            ids (list): Lista de IDs de pos.order (no se usa, pero es requerido por @api.model)
            account_move_id (int): ID del account.move (factura)

        Returns:
            dict: Diccionario con los datos del CFE formateados para el recibo.
                  Retorna un diccionario vacío si no hay CFE disponible.
        """
        _logger.info('=== INICIO get_cfe_data_from_invoice ===')
        _logger.info('ids recibido: %s, account_move_id recibido: %s (tipo: %s)', ids, account_move_id,
                     type(account_move_id))

        if not account_move_id:
            _logger.warning('No se recibió account_move_id')
            return {}

        cfe_data = {}

        try:
            # Obtener la factura (account.move)
            invoice = self.env['account.move'].browse(account_move_id)
            if not invoice.exists():
                _logger.warning('Factura %s no existe', account_move_id)
                return {}

            # Invalidar cache y re-leer con sudo para asegurar datos actualizados y acceso completo.
            invoice.invalidate_recordset(
                ['cfe_serie_num', 'name', 'cfe_hash', 'cfe_url_qr', 'cfe_type', 'qr_img', 'cfe_cae_from', 'cfe_cae_to',
                 'cfe_cae_exp_date', 'cfe_cae_auth'])
            invoice = invoice.sudo().browse(account_move_id)

            _logger.info('Factura encontrada: ID=%s, name=%s', invoice.id, invoice.name)

            # Parsear serie y número desde cfe_serie_num o desde el nombre de la factura
            serie = ''
            numero = ''
            tipo = ''
            cfe_serie_num = ''

            # Intentar desde cfe_serie_num primero
            if hasattr(invoice, 'cfe_serie_num') and invoice.cfe_serie_num and str(
                    invoice.cfe_serie_num).strip() not in [False, '/', '']:
                _logger.info('Parseando cfe_serie_num: %s', invoice.cfe_serie_num)
                cfe_serie_num = str(invoice.cfe_serie_num).strip()
                parts = str(invoice.cfe_serie_num).split('-')
                if len(parts) >= 3:
                    tipo = parts[0].strip()
                    serie = parts[1].strip()
                    numero = parts[2].strip()
                    _logger.info('Parseado: tipo=%s, serie=%s, numero=%s', tipo, serie, numero)

            # Si no se pudo parsear desde cfe_serie_num, intentar desde el nombre
            if not serie and hasattr(invoice, 'name') and invoice.name and invoice.name.strip() not in ['/', '']:
                _logger.info('Intentando parsear desde invoice.name: %s', invoice.name)
                if '-' in invoice.name:
                    parts = invoice.name.split('-')
                    if len(parts) >= 3:
                        tipo = parts[0].strip()
                        serie = parts[1].strip()
                        numero = parts[2].strip()
                        cfe_serie_num = invoice.name.strip()
                        _logger.info('Parseado desde name: tipo=%s, serie=%s, numero=%s', tipo, serie, numero)

            # Si no hay tipo, intentar desde cfe_type
            if not tipo and hasattr(invoice, 'cfe_type') and invoice.cfe_type:
                tipo = str(invoice.cfe_type).strip()
                _logger.info('Tipo obtenido desde cfe_type: %s', tipo)

            # Validar que tengamos serie y número
            if not serie or not numero:
                _logger.info('Factura %s no tiene serie y número completos (serie="%s", numero="%s")', account_move_id,
                             serie, numero)
                return {}

            # Obtener el nombre del tipo de CFE
            tipo_nombre = ''
            if tipo:
                tipo_map = {
                    '101': 'eTicket',
                    '102': 'Nota de Crédito de eTicket',
                    '111': 'eFactura',
                    '112': 'Nota de Crédito de eFactura',
                    '113': 'eFactura Exportación',
                    '181': 'eRemito',
                    '182': 'eResguardo',
                }
                tipo_nombre = tipo_map.get(tipo, f'CFE {tipo}')

            # Obtener RUT de la empresa
            ruc_emisor = ''
            if invoice.company_id and invoice.company_id.vat:
                ruc_emisor = invoice.company_id.vat

            # Obtener código de seguridad
            codigo_seguridad = ''
            if hasattr(invoice, 'cfe_hash') and invoice.cfe_hash:
                codigo_seguridad = invoice.cfe_hash

            # Obtener URL de verificación
            url_verificacion = ''
            if hasattr(invoice, 'cfe_url_text') and invoice.cfe_url_text:
                url_verificacion = invoice.cfe_url_text
            elif hasattr(invoice, 'cfe_url_qr') and invoice.cfe_url_qr:
                url_verificacion = invoice.cfe_url_qr

            # Obtener CAE
            cae_numero = ''
            if hasattr(invoice, 'cfe_cae_auth') and invoice.cfe_cae_auth:
                cae_numero = invoice.cfe_cae_auth

            # Obtener rangos CAE
            cae_rango_desde = ''
            cae_rango_hasta = ''
            if hasattr(invoice, 'cfe_cae_from') and invoice.cfe_cae_from:
                cae_rango_desde = str(invoice.cfe_cae_from)
            if hasattr(invoice, 'cfe_cae_to') and invoice.cfe_cae_to:
                cae_rango_hasta = str(invoice.cfe_cae_to)

            # Formatear fecha de vencimiento CAE
            fecha_vencimiento = ''
            if hasattr(invoice, 'cfe_cae_exp_date') and invoice.cfe_cae_exp_date:
                try:
                    if isinstance(invoice.cfe_cae_exp_date, str):
                        from datetime import datetime
                        fecha = datetime.strptime(invoice.cfe_cae_exp_date, '%Y-%m-%d')
                        fecha_vencimiento = fecha.strftime('%d/%m/%Y')
                    else:
                        fecha_vencimiento = invoice.cfe_cae_exp_date.strftime('%d/%m/%Y')
                except Exception:
                    fecha_vencimiento = str(invoice.cfe_cae_exp_date)

            # Obtener QR en base64
            qr_base64 = ''
            if hasattr(invoice, 'qr_img') and invoice.qr_img:
                qr_base64 = invoice.qr_img

            # Obtener moneda de la transacción
            moneda = invoice.currency_id.name if invoice.currency_id else ''

            # Obtener datos de sucursal y punto de emisión desde el diario de la factura
            sucursal_nombre = ''
            sucursal_direccion = ''
            sucursal_ciudad = ''
            punto_emision_nombre = ''
            journal = invoice.journal_id
            if journal:
                if hasattr(journal, 'dgi_sucursal_id') and journal.dgi_sucursal_id:
                    sucursal = journal.dgi_sucursal_id
                    sucursal_nombre = sucursal.name or ''
                    if hasattr(sucursal, 'direccion_partner_id') and sucursal.direccion_partner_id:
                        addr = sucursal.direccion_partner_id
                        sucursal_direccion = addr.street or ''
                        sucursal_ciudad = addr.city or ''
                if hasattr(journal, 'punto_emision_id') and journal.punto_emision_id:
                    punto_emision_nombre = journal.punto_emision_id.name or ''

            # Construir objeto con datos del CFE
            cfe_data = {
                'tipo': tipo_nombre,
                'tipo_codigo': tipo,
                'serie': serie,
                'numero': numero,
                'cfe_serie_num': cfe_serie_num or f'{tipo}-{serie}-{numero}' if (tipo and serie and numero) else '',
                'ruc_emisor': ruc_emisor,
                'codigo_seguridad': codigo_seguridad,
                'url_verificacion': url_verificacion,
                'cae_numero': cae_numero,
                'cae_rango_desde': cae_rango_desde,
                'cae_rango_hasta': cae_rango_hasta,
                'cae_fecha_vencimiento': fecha_vencimiento,
                'qr_base64': qr_base64,
                'moneda': moneda,
                'sucursal_nombre': sucursal_nombre,
                'sucursal_direccion': sucursal_direccion,
                'sucursal_ciudad': sucursal_ciudad,
                'punto_emision': punto_emision_nombre,
                # Va también en cfe_data porque es lo único que llega a todas
                # las vías de impresión, incluida la reimpresión.
                'receptor': self._receipt_receptor_vals(invoice),
            }

            _logger.info(
                '✓ Datos CFE obtenidos desde factura %s: tipo=%s, serie=%s, numero=%s | '
                'journal_id=%s dgi_sucursal_id=%s sucursal_nombre=%r sucursal_direccion=%r sucursal_ciudad=%r',
                account_move_id, tipo_nombre, serie, numero,
                invoice.journal_id.id if invoice.journal_id else None,
                invoice.journal_id.dgi_sucursal_id.id if invoice.journal_id and invoice.journal_id.dgi_sucursal_id else None,
                sucursal_nombre, sucursal_direccion, sucursal_ciudad,
            )

        except Exception as e:
            _logger.error('Error al obtener datos CFE desde factura %s: %s', account_move_id, str(e), exc_info=True)
            return {}

        return cfe_data

    def _normalize_payment_name(self, name):
        """Normaliza el nombre del medio de pago.
        Si contiene 'efectivo' (case insensitive), devuelve 'Efectivo'.
        """
        if name and 'efectivo' in name.lower():
            return 'Efectivo'
        return name or ''

    def _receipt_tax_detail_vals(self, group):
        """Una línea de `tax_details` del recibo, en las DOS formas que conviven.

        El diseño de recibo de FORUM (`pos.receipt`) lee `tax_group_*`. Pero la
        plantilla del core —y su copia dentro de `custom_receipts_for_pos`, que
        es la que se dibuja cuando la caja **no** tiene marcado «Is Custom
        Receipt»— lee la forma del front (`Order.get_tax_details`):
        `tax.tax.id`, `tax.tax.amount`, `tax.amount` y `tax.base`.

        🔴 Mandar solo la primera forma revienta esa caja al reimprimir desde la
        pantalla de órdenes:

            TypeError: Cannot read properties of undefined (reading 'id')

        porque el `t-key="tax.tax.id"` del `t-foreach` se evalúa **antes** que
        cualquier `t-if`, así que no alcanza con que el bloque esté oculto.
        """
        amount = group.get('tax_group_amount') or 0.0
        base = group.get('tax_group_base_amount') or 0.0
        rate = group.get('tax_group_rate')
        name = group.get('tax_group_name') or ''
        return {
            # Forma del diseño de FORUM.
            'tax_group_name': name,
            'tax_group_rate': rate,
            'tax_group_base_amount': base,
            'tax_group_amount': amount,
            # Forma del core / `custom_receipts_for_pos`.
            'name': name,
            'amount': amount,
            'base': base,
            'tax': {
                'id': group.get('tax_group_id') or 0,
                'name': name,
                'letter': '',
                'amount': rate if rate is not None else 0.0,
                'amount_type': 'percent',
            },
        }

    def _receipt_receptor_vals(self, invoice, pos_order=None):
        """Arma los datos del receptor del CFE para la representación impresa.

        Una eFactura (y un eTicket con receptor identificado) tiene que mostrar
        el documento y el nombre del cliente en lugar de «CONSUMO FINAL».
        Se toma el partner de la factura, que es el que se informa a DGI; si
        todavía no hay factura, el de la orden.

        Args:
            invoice (account.move): factura de la orden; puede ser vacía.
            pos_order (pos.order): orden del POS, usada como respaldo.

        Returns:
            dict: name, doc_type, vat, street, city e is_receptor. Vacío si no
                hay partner.
        """
        partner = (invoice and invoice.partner_id) or (pos_order and pos_order.partner_id)
        if not partner:
            return {}

        identification_type = (
            partner.l10n_latam_identification_type_id
            if 'l10n_latam_identification_type_id' in partner._fields
            else False
        )
        is_rut = bool(identification_type) and str(identification_type.code) == '2'
        doc_type = 'RUT' if is_rut else (identification_type.name if identification_type else '')

        # Mismo criterio que l10n_uy_einvoice_base para informar el receptor:
        # la eFactura y sus notas siempre lo llevan; el eTicket solo si el
        # cliente está marcado como receptor.
        cfe_type = str(invoice.cfe_type) if invoice and 'cfe_type' in invoice._fields else ''
        is_efactura = cfe_type in ('111', '112', '113', '121', '122', '123')
        is_receptor = is_efactura or bool(
            'es_receptor' in partner._fields and partner.es_receptor
        )

        city = ''
        if 'city_id' in partner._fields and partner.city_id:
            city = partner.city_id.name or ''
        city = city or partner.city or ''

        return {
            'name': partner.name or '',
            'doc_type': doc_type,
            'vat': partner.vat or '',
            'street': partner.street or '',
            'city': city,
            'is_receptor': is_receptor and bool(partner.vat),
        }

    def _forum_puntos_del_ticket(self):
        """Puntos de lealtad de la venta, para reimprimir el ticket.

        Al imprimir después de cobrar, el ticket toma los puntos de la orden viva de la caja
        (`getLoyaltyPoints()`). Al reimprimir, la orden viva es otra —la nueva, vacía— y los
        puntos no salían (Forum, 2026-11-20). Odoo 17 no guarda los puntos de cada venta, pero
        `loyalty.card.points` tiene seguimiento: el cambio de saldo queda en un mensaje de la
        tarjeta creado en la misma transacción que la orden (misma `create_date`, verificado en
        validación). De ahí salen el saldo antes y después.

        Devuelve {} si no hay cliente, tarjeta de lealtad o registro del cambio (por ejemplo,
        saldos cargados por SQL): el ticket sale sin el bloque de puntos, como hasta ahora.
        """
        self.ensure_one()
        if 'loyalty.card' not in self.env or not self.partner_id or not self.create_date:
            return {}
        tarjetas = self.env['loyalty.card'].sudo().search([
            ('partner_id', '=', self.partner_id.id),
            ('program_id.program_type', '=', 'loyalty'),
        ])
        campo = self.env['ir.model.fields'].sudo()._get('loyalty.card', 'points')
        if not tarjetas or not campo:
            return {}
        Tracking = self.env['mail.tracking.value'].sudo()
        dominio = [
            ('field_id', '=', campo.id),
            ('mail_message_id.model', '=', 'loyalty.card'),
            ('mail_message_id.res_id', 'in', tarjetas.ids),
        ]
        cambios = Tracking.search(dominio + [('mail_message_id.create_date', '=', self.create_date)],
                                  order='id')
        if not cambios:
            return {}
        tarjeta_id = cambios[0].mail_message_id.res_id
        cambios = cambios.filtered(lambda v: v.mail_message_id.res_id == tarjeta_id)
        antes = cambios[0].old_value_float or 0.0
        despues = cambios[-1].new_value_float or 0.0
        canjeados = 0.0
        if 'points_cost' in self.lines._fields and 'coupon_id' in self.lines._fields:
            canjeados = sum(self.lines.filtered(lambda l: l.coupon_id.id == tarjeta_id).mapped('points_cost'))
        es_devolucion = self.amount_total < 0 or bool(
            'refunded_orderline_id' in self.lines._fields and self.lines.filtered('refunded_orderline_id'))
        return {
            'card_id': tarjeta_id,
            'antes': antes,
            'despues': despues,
            'generados': round(despues - antes + canjeados, 2),
            'canjeados': round(canjeados, 2),
            'es_devolucion': es_devolucion,
            'partner_category_ids': self.partner_id.category_id.ids,
        }

    @api.model
    def get_receipt_data_from_invoice_or_order(self, ids, account_move_id, order_reference, order_id=None):
        """
        Retorna los datos del recibo tomando como prioridad la factura generada
        y, si no existe, la orden del POS.

        Este método centraliza la construcción de líneas, totales, impuestos,
        información legal y adenda para asegurar consistencia con la factura.
        """
        # Nota: `ids` es parte de la firma estándar de @api.model y no se usa aquí.
        # Inicializar la estructura base de respuesta para el recibo.
        receipt_data = {
            'source': 'none',
            'account_move_id': False,
            'order_id': False,
            'orderlines': [],
            'paymentlines': [],
            'amount_total': 0.0,
            'amount_tax': 0.0,
            'total_without_tax': 0.0,
            'total_received': 0.0,
            'currency_name': '',
            'receipt_logo': False,
            'barcode': False,
            'tax_details': [],
            'legal_data': {
                'purchase_condition': '',
                'ticket_number': '',
                'date': '',
                'document_type': '',
                'customer_name': '',
                'branch_name': '',
            },
            'adenda_data': {
                'cashier': '',
                'seller': '',
                'points_policy': '',
                'return_policy': '',
            },
        }

        # Normalizar parámetros de entrada para evitar errores en búsquedas.
        #
        # 🔴 No se confía en el tipo que manda el front. Hay pantallas que pasan
        # un id donde va la referencia y la referencia donde va el id, y con el
        # código anterior eso era `'int' object has no attribute 'strip'` o
        # `invalid literal for int()`: la llamada devolvía **500 y el recibo se
        # imprimía sin ningún dato legal ni de adenda**, sin error visible,
        # porque todos los llamadores tragan la excepción en su `catch`.
        normalized_reference = str(order_reference).strip() if order_reference else ''
        try:
            normalized_account_move_id = int(account_move_id) if account_move_id else False
        except (TypeError, ValueError):
            normalized_account_move_id = False
        try:
            normalized_order_id = int(order_id) if order_id else False
        except (TypeError, ValueError):
            # Vino una referencia donde se esperaba el id: sirve para buscar igual.
            normalized_order_id = False
            if not normalized_reference:
                normalized_reference = str(order_id).strip()

        # Buscar la orden del POS por ID si está disponible (más confiable que la referencia).
        pos_order = self.env['pos.order']
        if normalized_order_id:
            pos_order = self.browse(normalized_order_id).sudo()
            if not pos_order.exists():
                pos_order = self.env['pos.order']

        # Si no se encontró por ID, buscar la orden por referencia para usar como respaldo.
        if not pos_order and normalized_reference:
            pos_order = self.search(
                ['|', ('pos_reference', '=', normalized_reference), ('name', '=', normalized_reference)],
                limit=1,
                order='id desc'
            )

        # Asignar la orden encontrada a la respuesta para trazabilidad.
        if pos_order:
            receipt_data['order_id'] = pos_order.id

        # Usar la factura de la orden si no se recibió account_move_id explícito.
        # Una sola lectura: si todavía no hay account_move (orden $0 sin pagos,
        # facturación deshabilitada, etc.) se cae al fallback "source=order" más
        # abajo. Antes había un busy-wait (20 × time.sleep(1)) que bloqueaba el
        # worker hasta 20 s en escenarios donde la factura nunca se iba a crear.
        if not normalized_account_move_id and pos_order:
            pos_order.invalidate_recordset(['account_move'])
            pos_order = self.browse(pos_order.id).sudo()
            if pos_order.account_move:
                normalized_account_move_id = pos_order.account_move.id
        # Preparar la factura en caso de existir para construir el recibo.
        invoice = self.env['account.move']
        if normalized_account_move_id:
            invoice = self.env['account.move'].browse(normalized_account_move_id)
            if not invoice.exists():
                invoice = self.env['account.move']
                normalized_account_move_id = False
        invoice = invoice.sudo() if invoice else invoice

        # Determinar la condición de compra priorizando la factura.
        purchase_condition = ''
        if invoice and invoice.invoice_payment_term_id:
            purchase_condition = invoice.invoice_payment_term_id.name or ''
        elif pos_order and pos_order.payment_ids:
            purchase_condition = pos_order.payment_ids[0].payment_method_id.name or ''
        else:
            purchase_condition = 'Contado'

        # Determinar el número de ticket usando la orden y la factura como fallback.
        ticket_number = ''
        if pos_order and (pos_order.pos_reference or pos_order.name):
            ticket_number = pos_order.pos_reference or pos_order.name
        elif invoice and invoice.name:
            ticket_number = invoice.name

        # Determinar la fecha del ticket en formato dd/mm/yyyy.
        ticket_date = ''
        raw_date = False
        if invoice and (invoice.invoice_date or invoice.date):
            raw_date = invoice.invoice_date or invoice.date
        elif pos_order and pos_order.date_order:
            raw_date = pos_order.date_order
        if raw_date:
            if isinstance(raw_date, datetime):
                ticket_date = raw_date.strftime('%d/%m/%Y')
            elif isinstance(raw_date, py_date):
                ticket_date = raw_date.strftime('%d/%m/%Y')
            else:
                try:
                    parsed = fields.Date.from_string(raw_date)
                    ticket_date = parsed.strftime('%d/%m/%Y')
                except Exception:
                    ticket_date = str(raw_date)

        # Determinar el tipo de documento desde la factura si existe.
        document_type = ''
        if invoice and 'cfe_type' in invoice._fields and invoice.cfe_type:
            document_type = str(invoice.cfe_type)
        elif invoice and invoice.move_type:
            document_type = invoice.move_type

        # Determinar el cliente desde la factura, si no, desde la orden.
        customer_name = ''
        if invoice and invoice.partner_id:
            customer_name = invoice.partner_id.name or ''
        elif pos_order and pos_order.partner_id:
            customer_name = pos_order.partner_id.name or ''
        if not customer_name:
            customer_name = 'Consumidor final'

        # Determinar la sucursal a partir de la configuración del POS.
        branch_name = ''
        if pos_order and pos_order.config_id:
            branch_name = pos_order.config_id.name or ''

        # Logo de rutina de impresión desde la compañía.
        company = (invoice.company_id if invoice else False) or (pos_order.company_id if pos_order else False)
        if company and hasattr(company, 'pos_receipt_logo') and company.pos_receipt_logo:
            receipt_data['receipt_logo'] = company.pos_receipt_logo.decode('utf-8') if isinstance(
                company.pos_receipt_logo, bytes) else company.pos_receipt_logo

        # Moneda de la transacción.
        if invoice and invoice.currency_id:
            receipt_data['currency_name'] = invoice.currency_id.name or ''
        elif pos_order and hasattr(pos_order, 'currency_id') and pos_order.currency_id:
            receipt_data['currency_name'] = pos_order.currency_id.name or ''

        # Líneas de pago normalizadas desde la orden POS (todas, no solo la primera).
        # El vuelto en efectivo se registra como un pos.payment aparte con monto
        # negativo y `is_change=True` (ver _process_payment_lines en el core). Si se
        # listara tal cual, saldrían dos líneas "Efectivo" (una negativa) en vez de
        # una sola con lo realmente entregado; el vuelto ya se muestra por su cuenta
        # como línea CAMBIO en el recibo.
        #
        # El filtro va por `is_change`, no por monto negativo: en una devolución los
        # pagos son legítimamente negativos y tienen que seguir apareciendo. Es el
        # mismo criterio que usa el core en export_for_printing() (models.js).
        if pos_order and pos_order.payment_ids:
            total_received = 0.0
            paymentlines = []
            for payment in pos_order.payment_ids.filtered(lambda p: not p.is_change):
                pamount = payment.amount or 0.0
                pname = self._normalize_payment_name(payment.payment_method_id.name or '')
                total_received += pamount
                paymentlines.append({'name': pname, 'amount': pamount})
            receipt_data['paymentlines'] = paymentlines
            receipt_data['total_received'] = total_received

        # Código de barras del nº de ticket, generado en el servidor.
        #
        # Se manda desde acá (y no se arma en JS con /report/barcode/) para que todas
        # las vías de impresión —pantalla, botón Imprimir Boleta, rutina QZ y
        # reimpresión— usen exactamente el mismo PNG, sin una RPC extra. El helper de
        # odoo_pos_oca lo genera alineado a módulo y dimensionado para 80 mm.
        if ticket_number:
            receipt_data['barcode'] = self.env['ir.actions.report']._forum_code128_thermal(
                ticket_number
            )

        # Asignar información legal al recibo.
        receipt_data['legal_data'].update({
            'purchase_condition': purchase_condition,
            'ticket_number': ticket_number,
            'date': ticket_date,
            'document_type': document_type,
            'customer_name': customer_name,
            'branch_name': branch_name,
            'receptor': self._receipt_receptor_vals(invoice, pos_order),
        })

        # Construir datos de adenda desde la orden del POS.
        # Vendedor: si la config del POS tiene "Allow Salesperson", usar el salesperson de la 1ª línea;
        # si no, mantener el valor actual (employee_id o vacío).
        if pos_order:
            seller = ''
            config = pos_order.config_id
            allow_salesperson = bool(config and getattr(config, 'allow_salesperson', False))
            if allow_salesperson and pos_order.lines:
                first_line = pos_order.lines[0]
                if getattr(first_line, 'user_id', None) and first_line.user_id:
                    seller = first_line.user_id.name or ''
            if not seller:
                seller = (
                    pos_order.employee_id.name
                    if hasattr(pos_order, 'employee_id') and pos_order.employee_id
                    else ''
                )
            receipt_data['adenda_data'].update({
                'cashier': (
                    pos_order.employee_id.name
                    if hasattr(pos_order, 'employee_id') and pos_order.employee_id
                    else pos_order.user_id.name if pos_order.user_id else ''
                ),
                'seller': seller,
                'points_policy': pos_order.config_id.pos_points_policy if pos_order.config_id else '',
            })

        # Aplicar el comportamiento estándar de Odoo para términos y condiciones.
        use_invoice_terms = self.env['ir.config_parameter'].sudo().get_param('account.use_invoice_terms')
        if use_invoice_terms:
            company = invoice.company_id if invoice else (pos_order.company_id if pos_order else False)
            if company:
                if company.terms_type != 'html':
                    if not is_html_empty(company.invoice_terms or ''):
                        receipt_data['adenda_data']['return_policy'] = company.invoice_terms
                else:
                    baseurl = company.get_base_url() + '/terms'
                    receipt_data['adenda_data']['return_policy'] = _('Terms & Conditions: %s', baseurl)

        # Construir líneas y totales desde la factura si está disponible.
        if invoice:
            receipt_data['source'] = 'invoice'
            receipt_data['account_move_id'] = invoice.id
            # Esperar a que la factura tenga líneas disponibles (incluye descuentos).
            expected_line_count = 0
            if pos_order:
                expected_line_count = len(pos_order.lines)

            # Una sola lectura: si todavía no hay líneas (caso típico: factura $0
            # sin reconciliar) más abajo cae al fallback con line_ids. El antiguo
            # busy-wait (20 × time.sleep(1)) bloqueaba el worker hasta 20 s extra.
            invoice.invalidate_recordset(['invoice_line_ids', 'amount_total', 'amount_tax', 'amount_untaxed'])
            invoice = self.env['account.move'].browse(invoice.id).sudo()
            invoice_lines = invoice.invoice_line_ids

            if not invoice_lines:
                fallback_lines = invoice.line_ids.filtered(
                    lambda l: not l.display_type and not l.exclude_from_invoice_tab
                )
                if fallback_lines:
                    invoice_lines = fallback_lines

            receipt_data['amount_total'] = invoice.amount_total
            receipt_data['amount_tax'] = invoice.amount_tax
            receipt_data['total_without_tax'] = invoice.amount_untaxed

            # Construir líneas del recibo a partir de las líneas de factura.
            for line in invoice_lines:
                # Las notas de cliente del POS llegan a la factura como líneas
                # display_type 'line_note' (las crea _prepare_invoice_lines).
                is_note = line.display_type == 'line_note'
                is_combo = False
                if not is_note and line.tax_ids:
                    for tax in line.tax_ids:
                        if 'entrega gratuita' in (tax.name or '').lower():
                            is_combo = True
                            break
                receipt_data['orderlines'].append({
                    'productName': line.name or (line.product_id.display_name if line.product_id else ''),
                    'qty': line.quantity,
                    'unitPrice': line.price_unit,
                    'price': line.price_total,
                    'discount': line.discount or 0.0,
                    'customerNote': '',
                    'is_note': is_note,
                    'is_combo': is_combo,
                })

            # Las líneas de pago ya fueron construidas desde pos_order arriba.
            # Si no había orden POS, usar el total de la factura como fallback.
            if not receipt_data['paymentlines']:
                payment_name = purchase_condition or 'Contado'
                receipt_data['paymentlines'] = [{'name': payment_name, 'amount': invoice.amount_total}]
                receipt_data['total_received'] = invoice.amount_total

            # Construir detalle de impuestos desde tax_totals si está disponible.
            tax_totals = invoice.tax_totals or {}
            groups_by_subtotal = tax_totals.get('groups_by_subtotal', {})
            for group_list in groups_by_subtotal.values():
                for group in group_list:
                    receipt_data['tax_details'].append(self._receipt_tax_detail_vals(group))

        # Si no hay factura, construir líneas y totales desde la orden del POS.
        elif pos_order:
            receipt_data['source'] = 'order'
            receipt_data['amount_total'] = pos_order.amount_total
            receipt_data['amount_tax'] = pos_order.amount_tax
            # `pos.order` NO tiene `amount_untaxed` (sí lo tiene `account.move`):
            # leerlo tiraba AttributeError y la llamada entera devolvía 500, así
            # que toda orden SIN factura perdía los datos legales y de adenda del
            # recibo. El front se lo comía en un try/catch y el recibo salía
            # degradado, sin error visible.
            receipt_data['total_without_tax'] = pos_order.amount_total - pos_order.amount_tax

            # Construir líneas del recibo a partir de las líneas de la orden.
            for line in pos_order.lines:
                is_note = getattr(line, 'display_type', '') == 'line_note'
                is_combo = False
                if not is_note and hasattr(line, 'tax_ids') and line.tax_ids:
                    for tax in line.tax_ids:
                        if 'entrega gratuita' in (tax.name or '').lower():
                            is_combo = True
                            break
                receipt_data['orderlines'].append({
                    # `pos.order.line.name` es el correlativo de la línea («PDV - SUCURSAL
                    # X/5942»), no el producto: salía impreso así (ticket 3738).
                    'productName': line.full_product_name or (
                        line.product_id.display_name if line.product_id else ''),
                    'qty': line.qty,
                    'unitPrice': line.price_unit,
                    'price': line.price_subtotal_incl if hasattr(line, 'price_subtotal_incl') else line.price_subtotal,
                    'discount': line.discount or 0.0,
                    'customerNote': line.customer_note or '',
                    'is_note': is_note,
                    'is_combo': is_combo,
                })

            # Intentar construir detalle de impuestos desde la orden usando tax_totals si existe.
            if hasattr(pos_order, 'tax_totals') and pos_order.tax_totals:
                groups_by_subtotal = pos_order.tax_totals.get('groups_by_subtotal', {})
                for group_list in groups_by_subtotal.values():
                    for group in group_list:
                        receipt_data['tax_details'].append(self._receipt_tax_detail_vals(group))

        # Puntos de lealtad de esta venta, para la reimpresión (ver _forum_puntos_del_ticket).
        # Un error acá no puede dejar el ticket sin datos legales: se imprime sin los puntos.
        if pos_order:
            try:
                receipt_data['reprint_loyalty'] = pos_order._forum_puntos_del_ticket()
            except Exception:
                _logger.exception("Ticket %s: no se pudieron leer los puntos para la reimpresión",
                                  pos_order.name)
                receipt_data['reprint_loyalty'] = {}

        return receipt_data