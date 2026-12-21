# -*- coding: utf-8 -*-
"""Ticket 3808: el número de orden de Fenicio queda en la venta y se ve en el traslado."""
from lxml import etree

from odoo.tests.common import TransactionCase, tagged
from odoo.tools.safe_eval import safe_eval


@tagged('post_install', '-at_install')
class TestNumeroOrden(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.website = cls.env['website'].search([], limit=1)
        cls.website.fenicio_token = 'token-prueba-3808'
        cls.product = cls.env['product.product'].create({
            'name': 'Prueba 3808', 'type': 'product', 'default_code': 'TEST-3808',
        })
        cls._crear_retiro_en_dos_pasos()
        cls.Sale = cls.env['sale.order'].with_context(skip_vat_check=True)

    @classmethod
    def _crear_retiro_en_dos_pasos(cls):
        """Local de retiro propio, con dos traslados encadenados: no depende de las rutas del cliente."""
        compania = cls.website.company_id
        almacen = cls.env['stock.warehouse'].search([('company_id', '=', compania.id)], limit=1)
        paso = cls.env['stock.location'].create({
            'name': 'Salida 3808', 'usage': 'internal', 'company_id': compania.id,
            'location_id': almacen.view_location_id.id,
        })
        cliente = cls.env.ref('stock.stock_location_customers')
        regla = {'action': 'pull', 'group_propagation_option': 'propagate',
                 'warehouse_id': almacen.id, 'company_id': compania.id}
        ruta = cls.env['stock.route'].create({
            'name': 'Retiro 3808', 'sale_selectable': True, 'company_id': compania.id,
            'rule_ids': [
                (0, 0, dict(regla, name='Entrega', procure_method='make_to_order',
                            picking_type_id=almacen.out_type_id.id,
                            location_src_id=paso.id, location_dest_id=cliente.id)),
                (0, 0, dict(regla, name='Preparación', procure_method='make_to_stock',
                            picking_type_id=almacen.int_type_id.id,
                            location_src_id=almacen.lot_stock_id.id, location_dest_id=paso.id)),
            ],
        })
        tipo = cls.env['sale.order.type'].create({
            'name': 'Retiro 3808', 'company_id': compania.id,
            'warehouse_id': almacen.id, 'route_id': ruta.id,
        })
        local = cls.env['product.product'].create({
            'name': 'Local 3808', 'type': 'service', 'default_code': 'LOCAL-3808',
        })
        cls.env['delivery.carrier'].create({
            'name': 'Retiro 3808', 'product_id': local.id, 'sale_order_type_id': tipo.id,
            'company_id': compania.id,
        })

    def _json(self, tipo='ENVIO', **extra):
        """Orden con la misma forma que manda Fenicio: idOrden texto, numeroOrden entero."""
        entrega = {'tipo': 'RETIRO', 'estado': 'RECIBIDO', 'local': 'LOCAL-3808',
                   'direccionEnvio': None}
        if tipo == 'ENVIO':
            entrega = {
                'tipo': 'ENVIO', 'estado': 'RECIBIDO', 'destinatario': 'Destinatario 3808',
                'direccionEnvio': {'calle': 'Av. Prueba', 'numeroPuerta': '1',
                                   'localidad': 'Montevideo', 'codigoPostal': '11200'},
            }
        orden = {
            'idOrden': 'ID-3808', 'numeroOrden': 990003808, 'estado': 'APROBADA',
            'origen': 'WEB', 'motivoCancelacion': None,
            'fechaInicio': '2026-12-21T12:00:00-03:00', 'fechaFin': '2026-12-21T12:05:00-03:00',
            'fechaAbandono': None, 'fechaRecuperada': None,
            'comprador': {'id': 'T-3808', 'email': 't3808@example.com', 'nombre': 'Cliente',
                          'apellido': 'Prueba', 'telefono': '099000000'},
            'lineas': [{'sku': 'TEST-3808', 'cantidad': 1, 'precio': 100, 'descuentos': []}],
            'entrega': entrega,
        }
        orden.update(extra)
        return orden

    def _orden(self, **kwargs):
        orden, error = self.Sale.create_or_update_order(self._json(**kwargs), 'token-prueba-3808')
        self.assertTrue(orden, error)
        return orden

    def _verificar_traslados(self, tipo, traslados=1):
        orden = self._orden(tipo=tipo)
        self.assertEqual(orden.id_order_fenicio, 'ID-3808')
        self.assertEqual(orden.numero_orden_fenicio, '990003808')
        orden.action_confirm()
        self.assertGreaterEqual(len(orden.picking_ids), traslados)
        for picking in orden.picking_ids:
            self.assertEqual(picking.numero_orden_fenicio, '990003808')
            self.assertEqual(picking.id_order_fenicio, 'ID-3808')
        Picking = self.env['stock.picking']
        self.assertEqual(Picking.search([('numero_orden_fenicio', 'ilike', '990003808')]),
                         orden.picking_ids)
        self.assertEqual(Picking.search([('id_order_fenicio', 'ilike', 'ID-3808')]),
                         orden.picking_ids)

    def test_envio(self):
        self._verificar_traslados('ENVIO')

    def test_retiro(self):
        self._verificar_traslados('RETIRO', traslados=2)

    def test_sin_numero_no_falla(self):
        self.assertFalse(self._orden(numeroOrden=None).numero_orden_fenicio)

    def test_reenvio_completa_y_no_borra(self):
        orden = self._orden(numeroOrden=None)
        orden.update_fenicio(self._json())
        self.assertEqual(orden.numero_orden_fenicio, '990003808')
        sin_numero = self._json()
        del sin_numero['numeroOrden']
        orden.update_fenicio(sin_numero)
        self.assertEqual(orden.numero_orden_fenicio, '990003808')

    def test_reenvio_en_curso_por_la_api_no_borra(self):
        """Por la entrada real de Fenicio: la orden en borrador se reescribe entera."""
        Api = self.env['api.internal'].with_context(skip_vat_check=True)
        en_curso = self._json(estado='EN_CURSO', picking=0)
        self.assertNotIn('error', Api.crear_orden_venta(en_curso, 'token-prueba-3808'))
        orden = self.Sale.search([('id_order_fenicio', '=', 'ID-3808')])
        self.assertEqual(orden.numero_orden_fenicio, '990003808')
        en_curso['numeroOrden'] = None
        self.assertNotIn('error', Api.crear_orden_venta(en_curso, 'token-prueba-3808'))
        self.assertEqual(orden.numero_orden_fenicio, '990003808')

    def test_duplicar_la_venta_no_copia_el_numero(self):
        self.assertFalse(self._orden().copy().numero_orden_fenicio)

    def test_traslado_sin_venta_de_fenicio(self):
        tipo = self.env['stock.picking.type'].search([('code', '=', 'internal')], limit=1)
        picking = self.env['stock.picking'].create({
            'picking_type_id': tipo.id,
            'location_id': tipo.default_location_src_id.id,
            'location_dest_id': tipo.default_location_dest_id.id,
        })
        self.assertFalse(picking.numero_orden_fenicio)
        self.assertFalse(picking.id_order_fenicio)

    def _arch(self, xmlid, tipo):
        Picking = self.env['stock.picking']
        return etree.fromstring(Picking.get_view(self.env.ref(xmlid).id, tipo)['arch'])

    def test_vistas(self):
        for xmlid, tipo in (('stock.view_picking_form', 'form'), ('stock.vpicktree', 'tree'),
                            ('stock.view_picking_internal_search', 'search')):
            arch = self._arch(xmlid, tipo)
            self.assertTrue(arch.xpath("//field[@name='numero_orden_fenicio']"), xmlid)
            if tipo != 'search':
                self.assertTrue(arch.xpath("//field[@name='id_order_fenicio']"), xmlid)
        # En la lista, las columnas dependen de la marca que pone el tipo de operación.
        lista = self._arch('stock.vpicktree', 'tree')
        for campo in ('numero_orden_fenicio', 'id_order_fenicio'):
            columna = lista.xpath(f"//field[@name='{campo}']")[0]
            self.assertEqual(columna.get('column_invisible'),
                             "not context.get('fenicio_numero_visible')", campo)
        self.assertEqual(lista.xpath("//field[@name='numero_orden_fenicio']")[0].get('optional'), 'show')

    def test_columna_solo_en_tipos_con_pedidos_web(self):
        orden = self._orden(tipo='ENVIO')
        orden.action_confirm()
        tipo_web = orden.picking_ids[:1].picking_type_id
        otro = self.env['stock.picking.type'].search(
            [('id', 'not in', orden.picking_ids.picking_type_id.ids),
             ('code', '=', 'incoming')], limit=1)
        otro = otro.copy({'name': 'Sin pedidos web 3808'})
        for metodo in ('get_action_picking_tree_ready', 'get_stock_picking_action_picking_type'):
            self.assertTrue(getattr(tipo_web, metodo)()['context'].get('fenicio_numero_visible'), metodo)
            self.assertFalse(getattr(otro, metodo)()['context'].get('fenicio_numero_visible'), metodo)

    def test_busqueda_por_id(self):
        """«Orden Fenicio» en la búsqueda encuentra por número y por ID (ventas viejas sin número)."""
        orden = self._orden(tipo='ENVIO', numeroOrden=None)
        orden.action_confirm()
        campo = self._arch('stock.view_picking_internal_search', 'search').xpath(
            "//field[@name='numero_orden_fenicio']")[0]
        Picking = self.env['stock.picking']
        for texto in ('ID-3808', 'id-3808'):
            dominio = safe_eval(campo.get('filter_domain'), {'self': texto})
            self.assertEqual(Picking.search(dominio), orden.picking_ids, texto)
        self.assertFalse(Picking.search(safe_eval(campo.get('filter_domain'), {'self': 'NO-EXISTE-3808'})))
