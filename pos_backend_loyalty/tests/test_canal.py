"""Bloque 1: «Disponible en → POS Backend» decide qué programas ve el POS."""
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestCanal(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["loyalty.program"].search([]).write({"active": False})
        cls.producto = cls.env["product.product"].create(
            {"name": "Producto canal B2", "list_price": 100.0, "taxes_id": False})
        cls.cliente = cls.env["res.partner"].create({"name": "Cliente canal B2"})

    def _programa(self, nombre, **vals):
        return self.env["loyalty.program"].create(dict({
            "name": nombre, "program_type": "promotion", "trigger": "auto",
            "applies_on": "current",
            "rule_ids": [(0, 0, {"reward_point_mode": "order", "reward_point_amount": 1})],
            "reward_ids": [(0, 0, {"reward_type": "discount", "discount": 10,
                                   "discount_mode": "percent",
                                   "discount_applicability": "order"})],
        }, **vals))

    def _venta(self, contexto):
        venta = self.env["sale.order"].with_context(**contexto).create({
            "partner_id": self.cliente.id,
            "order_line": [(0, 0, {"product_id": self.producto.id, "product_uom_qty": 1})]})
        venta._update_programs_and_rewards()
        return venta._get_claimable_rewards()

    def test_por_defecto_apagado(self):
        self.assertFalse(self._programa("Nuevo").pos_backend_ok)

    def test_solo_ventas_no_llega_al_pos(self):
        solo_ventas = self._programa("Solo Ventas", sale_ok=True, pos_backend_ok=False)
        self.assertEqual(next(iter(self._venta({}))).program_id, solo_ventas)
        self.assertFalse(self._venta({"pos_backend_loyalty": True}))

    def test_pos_backend_llega_al_pos_y_no_a_ventas(self):
        solo_pos = self._programa("Solo POS", sale_ok=False, pos_backend_ok=True)
        premios = self._venta({"pos_backend_loyalty": True})
        self.assertEqual(next(iter(premios)).program_id, solo_pos)
        self.assertFalse(self._venta({}))

    def test_tarjeta_de_regalo_no_entra_aunque_este_prendido(self):
        regalo = self.env["loyalty.program"].create({
            "name": "Regalo B2", "program_type": "gift_card", "pos_backend_ok": True})
        Venta = self.env["sale.order"].with_context(pos_backend_loyalty=True)
        venta = Venta.create({"partner_id": self.cliente.id})
        self.assertNotIn(regalo, self.env["loyalty.program"].search(venta._get_program_domain()))
        # Sin el canal, el mismo programa sí entraría (Ventas lo ve).
        self.assertIn(regalo, self.env["loyalty.program"].search(
            self.env["sale.order"].create({"partner_id": self.cliente.id})._get_program_domain()))
        self.assertNotIn(regalo, self.env["loyalty.rule"].search(
            venta._get_trigger_domain()).program_id)
