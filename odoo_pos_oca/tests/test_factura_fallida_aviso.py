# -*- coding: utf-8 -*-
"""
Cobro OCA hecho y factura fallida: que se vea (ticket 3738, Forum, 02/12/2026).

Atlántico Shopping, orden 04313-001-0004: venta con RUT cobrada con OCA. La factura falló, la
orden quedó pagada sin factura (a propósito: no se pierde el cobro del pinpad) y el error sólo
quedó en el chatter. La cajera no vio nada y el cliente se fue sin comprobante fiscal.

Lo que se fija acá: el cobro y la orden siguen igual que antes; además la orden queda marcada para
refacturar y la marca viaja al PDV en el resultado de create_from_ui.
"""
from unittest.mock import patch

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

from odoo.addons.odoo_pos_oca.models.pos_order import PosOrder as PosOrderOca


@tagged('post_install', '-at_install')
class TestFacturaFallidaAviso(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        metodo_oca = cls.env['payment.method'].with_context(active_test=False).search(
            [('code', '=', 'oca')], limit=1,
        )
        cls.proveedor = cls.env['payment.provider'].create({
            'name': 'OCA (test 3738)', 'code': 'oca', 'state': 'test',
            'payment_method_ids': [(6, 0, metodo_oca.ids)],
        })
        cls.prenda = cls.env['product.product'].create({
            'name': 'Campera (test 3738)', 'list_price': 6208.0,
        })
        cls.config = cls.env['pos.config'].create({'name': 'Caja (test 3738)'})
        cls.config.open_ui()
        cls.sesion = cls.config.current_session_id

    def _orden(self, con_cobro_oca=True):
        precio = self.prenda.list_price
        orden = self.env['pos.order'].create({
            'session_id': self.sesion.id, 'to_invoice': True,
            'lines': [(0, 0, {
                'product_id': self.prenda.id, 'qty': 1, 'price_unit': precio,
                'price_subtotal': precio, 'price_subtotal_incl': precio,
                'full_product_name': self.prenda.name,
            })],
            'amount_total': precio, 'amount_tax': 0.0, 'amount_paid': precio, 'amount_return': 0.0,
        })
        if con_cobro_oca:
            self.env['payment.transaction'].sudo().create({
                'amount': precio, 'currency_id': self.env.company.currency_id.id,
                'partner_id': self.env.company.partner_id.id,
                'payment_method_id': self.proveedor.payment_method_ids[:1].id,
                'provider_id': self.proveedor.id, 'reference': 'TEST-3738-%s' % orden.id,
                'state': 'done', 'pos_order_id': orden.id,
            })
        return orden

    def _siguiente_en_la_cadena(self, orden):
        """Clase que sigue a odoo_pos_oca en el MRO y redefine _generate_pos_order_invoice."""
        mro = type(orden).__mro__
        desde = mro.index(PosOrderOca) + 1
        return next(c for c in mro[desde:] if '_generate_pos_order_invoice' in vars(c))

    def _facturar_con_error(self, orden, mensaje='Una e-Factura necesita un receptor'):
        def factura_que_falla(registro):
            raise UserError(mensaje)

        with patch.object(self._siguiente_en_la_cadena(orden), '_generate_pos_order_invoice',
                          factura_que_falla), \
                self.assertLogs('odoo.addons.odoo_pos_oca.models.pos_order', level='ERROR'):
            return orden._generate_pos_order_invoice()

    def test_factura_fallida_queda_marcada_para_refacturar(self):
        orden = self._orden()
        tx = self.env['payment.transaction'].sudo().search([('pos_order_id', '=', orden.id)])

        resultado = self._facturar_con_error(orden)

        self.assertFalse(resultado)
        self.assertTrue(orden.oca_factura_pendiente)
        self.assertIn('Una e-Factura necesita un receptor', orden.oca_factura_error)
        # Lo de antes no cambia: sin factura, to_invoice apagado, cobro intacto.
        self.assertFalse(orden.account_move)
        self.assertFalse(orden.to_invoice)
        self.assertEqual(tx.state, 'done')
        self.assertEqual(tx.pos_order_id, orden)

    def test_la_marca_viaja_al_pdv(self):
        orden = self._orden()
        self._facturar_con_error(orden)
        otra = self._orden(con_cobro_oca=False)

        filas = self.env['pos.order']._oca_agregar_factura_pendiente([
            {'id': orden.id, 'pos_reference': orden.pos_reference, 'account_move': False},
            {'id': otra.id, 'pos_reference': otra.pos_reference, 'account_move': False},
        ])

        self.assertTrue(filas[0]['oca_factura_pendiente'])
        self.assertIn('Una e-Factura necesita un receptor', filas[0]['oca_factura_error'])
        self.assertFalse(filas[1]['oca_factura_pendiente'])
        self.assertEqual(filas[1]['oca_factura_error'], '')
        # Lo que ya venía en la fila no se toca.
        self.assertEqual(filas[0]['pos_reference'], orden.pos_reference)

    def test_create_from_ui_agrega_la_marca(self):
        orden = self._orden()
        self._facturar_con_error(orden)
        fila = {'id': orden.id, 'pos_reference': orden.pos_reference, 'account_move': False}
        siguiente = next(
            c for c in type(orden).__mro__[type(orden).__mro__.index(PosOrderOca) + 1:]
            if 'create_from_ui' in vars(c)
        )
        with patch.object(siguiente, 'create_from_ui', lambda registro, orders, draft=False: [fila]):
            filas = self.env['pos.order'].create_from_ui([])
        self.assertTrue(filas[0]['oca_factura_pendiente'])

    def test_al_facturar_despues_deja_de_estar_pendiente(self):
        orden = self._orden()
        self._facturar_con_error(orden)
        factura = self.env['account.move'].create({'move_type': 'entry'})

        orden.account_move = factura

        self.assertFalse(orden.oca_factura_pendiente)
        # El motivo queda como historia.
        self.assertTrue(orden.oca_factura_error)

    def test_factura_exitosa_no_marca(self):
        orden = self._orden()
        with patch.object(self._siguiente_en_la_cadena(orden), '_generate_pos_order_invoice',
                          lambda registro: {}):
            orden._generate_pos_order_invoice()
        self.assertFalse(orden.oca_factura_pendiente)
        self.assertFalse(orden.oca_factura_error)
        self.assertTrue(orden.to_invoice)

    def test_sin_cobro_oca_el_error_sigue_subiendo(self):
        """Sin cobro OCA no se atrapa nada (comportamiento de siempre)."""
        orden = self._orden(con_cobro_oca=False)

        def factura_que_falla(registro):
            raise UserError('falla')

        with patch.object(self._siguiente_en_la_cadena(orden), '_generate_pos_order_invoice',
                          factura_que_falla), self.assertRaises(UserError):
            orden._generate_pos_order_invoice()
        self.assertFalse(orden.oca_factura_pendiente)

    # Factura pedida por una persona: acá el error se tiene que ver.

    def _con_factura_que_falla(self, orden):
        def factura_que_falla(registro):
            raise UserError('Una e-Factura necesita un receptor')

        return patch.object(self._siguiente_en_la_cadena(orden), '_generate_pos_order_invoice',
                            factura_que_falla)

    def test_boton_muestra_el_error(self):
        orden = self._orden()
        with self._con_factura_que_falla(orden), self.assertRaises(UserError) as error:
            orden.action_pos_order_invoice()
        self.assertIn('Una e-Factura necesita un receptor', str(error.exception))

    def test_boton_en_orden_marcada_muestra_el_error_y_sigue_marcada(self):
        orden = self._orden()
        self._facturar_con_error(orden)
        with self._con_factura_que_falla(orden), self.assertRaises(UserError) as error:
            orden.action_pos_order_invoice()
        self.assertIn('Una e-Factura necesita un receptor', str(error.exception))
        self.assertTrue(orden.oca_factura_pendiente)
        self.assertFalse(orden.to_invoice)

    def test_boton_factura_y_apaga_la_marca(self):
        orden = self._orden()
        self._facturar_con_error(orden)
        factura = self.env['account.move'].create({'move_type': 'entry'})

        def factura_bien(registro):
            registro.account_move = factura
            return {'res_id': factura.id}

        with patch.object(self._siguiente_en_la_cadena(orden), '_generate_pos_order_invoice',
                          factura_bien):
            resultado = orden.action_pos_order_invoice()
        self.assertEqual(resultado['res_id'], factura.id)
        self.assertFalse(orden.oca_factura_pendiente)

    def test_el_cobro_completo_no_se_corta(self):
        """El guardado del core al cobrar: la venta queda pagada y marcada, sin error."""
        orden = self._orden()
        with self._con_factura_que_falla(orden), \
                self.assertLogs('odoo.addons.odoo_pos_oca.models.pos_order', level='ERROR'):
            orden._process_saved_order(False)
        self.assertEqual(orden.state, 'paid')
        self.assertTrue(orden.oca_factura_pendiente)
        self.assertFalse(orden.to_invoice)
