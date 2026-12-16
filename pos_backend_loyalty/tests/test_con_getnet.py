"""Decisión 76: la promoción de tarjeta Getnet va sobre lo que queda
después de la del programa. Sin `odoo_pos_getnet_promociones`, se saltea."""
from unittest import SkipTest

from odoo.tests import tagged

from .common import LoyaltyBase


@tagged("post_install", "-at_install")
class TestConGetnet(LoyaltyBase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if "getnet.promocion" not in cls.env:
            raise SkipTest("odoo_pos_getnet_promociones no está instalado")
        Promo = cls.env["getnet.promocion"]
        Promo.search([("company_id", "=", cls.company.id)]).write({"active": False})
        cuenta = cls.env["account.account"].create({
            "name": "Descuentos B2", "code": "B2DESC", "account_type": "expense",
            "company_ids": [(6, 0, cls.company.ids)]})
        cls.tarjeta = Promo.create({
            "name": "Banco B2 15", "porcentaje": 15, "company_id": cls.company.id,
            "financia": "campera", "cuenta_id": cuenta.id})

    def setUp(self):
        super().setUp()
        self._abrir(self.caja_a, self.user_a)

    def _tarjeta(self, pedido):
        pedido.with_user(self.user_a).action_send_to_collect()
        pedido.with_user(self.user_a).action_take()
        pedido.with_user(self.user_a)._getnet_aplicar_promocion(self.tarjeta, "manual")

    def _cerrar(self, pedido):
        app = self.env["pos_backend.app"].with_user(self.user_a)
        app.get_payment_screen_data(pedido.id)
        app.add_payment_line(pedido.id, self.efectivo_a.id, pedido.amount_total)
        app.finalize_order(pedido.id)
        self.assertEqual(pedido.state, "finalizado")
        return pedido.sudo().invoice_ids.filtered(lambda m: m.move_type == "out_invoice")

    def test_la_tarjeta_va_sobre_lo_que_deja_el_programa(self):
        self._porcentaje("Auto 10", 10)
        pedido = self._pedido((self.p22, 1), (self.p10, 1))
        self._tarjeta(pedido)
        bruto = 122.0 + 110.0
        self.assertAlmostEqual(pedido.amount_total, round(bruto * 0.9 * 0.85, 2), places=2)
        tarjeta = pedido.line_ids.filtered("getnet_promocion_id")
        self.assertEqual(len(tarjeta), 2, "una por grupo de impuestos")
        factura = self._cerrar(pedido)
        self.assertAlmostEqual(factura.amount_total, pedido.amount_total, places=2)
        venta = pedido.sudo().sale_order_id
        self.assertEqual(len(venta.order_line.filtered("reward_id")), 2,
                         "el programa en la venta, sin contar la línea de la tarjeta")

    def test_el_programa_que_aparece_despues_rehace_la_tarjeta(self):
        self._porcentaje("Desde 300", 10, {"minimum_amount": 300.0})
        pedido = self._pedido((self.camisa, 2))
        self._tarjeta(pedido)
        self.assertAlmostEqual(pedido.amount_total, 170.0)
        self.env["pos_backend.order.line"].sudo().with_context(
            pos_backend_authorized=True).browse(self._productos(pedido).ids).write(
            {"quantity": 4.0, "qty_to_deliver": 4.0})
        self.assertTrue(self._premios(pedido))
        self.assertAlmostEqual(pedido.amount_total, 400.0 * 0.9 * 0.85)
        self.assertAlmostEqual(self._cerrar(pedido).amount_total, 306.0)

    def test_el_regalo_no_cambia_la_tarjeta(self):
        self._dos_por_uno(self.media)
        pedido = self._pedido((self.media, 2))
        self._tarjeta(pedido)
        self.assertAlmostEqual(pedido.amount_total, 85.0)
        self.assertAlmostEqual(self._cerrar(pedido).amount_total, 85.0)
