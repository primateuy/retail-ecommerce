# -*- coding: utf-8 -*-
"""Recibo de una orden sin factura: cada línea con el nombre del producto (ticket 3738).

Atlántico Shopping, 02/12/2026: la factura no se generó y el recibo se armó desde la orden.
Imprimió «PDV - SUCURSAL ALTANTICO SHOPPING/5942» en cada línea: tomaba ``pos.order.line.name``,
que es el correlativo de la línea, en vez del producto.
"""
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestReciboSinFactura(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.config = cls.env['pos.config'].create({'name': 'Caja (test 3738)'})
        cls.config.open_ui()
        cls.campera = cls.env['product.product'].create({'name': 'Campera Neopreno (test)'})
        cls.bolsa = cls.env['product.product'].create({'name': 'Bolsa (test)'})

    def _linea(self, producto, nombre_visible, precio):
        return (0, 0, {
            'product_id': producto.id, 'full_product_name': nombre_visible, 'qty': 1,
            'price_unit': precio, 'price_subtotal': precio, 'price_subtotal_incl': precio,
        })

    def _datos_del_recibo(self, orden):
        return self.env['pos.order'].get_receipt_data_from_invoice_or_order(
            [], False, orden.pos_reference, orden.id,
        )

    def test_las_lineas_muestran_el_producto(self):
        orden = self.env['pos.order'].create({
            'session_id': self.config.current_session_id.id,
            'lines': [
                self._linea(self.campera, 'Campera Neopreno (test) (NEGRO, M)', 5900.0),
                self._linea(self.bolsa, 'Bolsa (test)', 308.0),
            ],
            'amount_total': 6208.0, 'amount_tax': 0.0, 'amount_paid': 6208.0, 'amount_return': 0.0,
        })
        # pos.order.line.name es el correlativo de la línea, no el producto: es lo que salía.
        self.assertNotIn('Campera', orden.lines[0].name or '')

        datos = self._datos_del_recibo(orden)

        self.assertEqual(datos['source'], 'order')
        self.assertEqual(
            [linea['productName'] for linea in datos['orderlines']],
            ['Campera Neopreno (test) (NEGRO, M)', 'Bolsa (test)'],
        )

    def test_sin_nombre_visible_usa_el_producto(self):
        orden = self.env['pos.order'].create({
            'session_id': self.config.current_session_id.id,
            'lines': [self._linea(self.bolsa, False, 308.0)],
            'amount_total': 308.0, 'amount_tax': 0.0, 'amount_paid': 308.0, 'amount_return': 0.0,
        })

        datos = self._datos_del_recibo(orden)

        self.assertEqual(datos['orderlines'][0]['productName'], self.bolsa.display_name)
