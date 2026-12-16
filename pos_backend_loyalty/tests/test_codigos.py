"""Bloque 3: códigos, errores del motor y elección de premio."""
import json
from datetime import timedelta

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import LoyaltyBase


@tagged("post_install", "-at_install")
class TestCodigos(LoyaltyBase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.cajero = cls._usuario("cajero_b2", cls.env.ref("pos_backend.group_pos_cashier"))
        empleado = cls.env["hr.employee"].create({
            "name": "Cajero B2", "user_id": cls.cajero.id, "pos_backend_role": "cashier"})
        cls.caja_a.responsible_employee_ids = [(4, empleado.id)]
        cls.local.cashier_ids = [(4, empleado.id)]

    def _lo_que_dice_ventas(self, code, *lineas):
        """El error de Ventas para el mismo código en una venta común, con el
        mismo canal: es el texto que tiene que ver el cajero."""
        venta = self.env["sale.order"].with_context(
            pos_backend_loyalty=True, lang=self.user_a.lang).create({
            "partner_id": self.partner.id, "pricelist_id": self.lista_pesos.id,
            "order_line": [(0, 0, {"product_id": p.id, "product_uom_qty": q})
                           for p, q in lineas]})
        venta._update_programs_and_rewards()
        return venta._try_apply_code(code).get("error")

    def _aplicar(self, pedido, code):
        return pedido.with_user(self.user_a).loyalty_add_code(code)

    def assertRechazado(self, pedido, code, *lineas):
        esperado = self._lo_que_dice_ventas(code, *lineas)
        self.assertTrue(esperado, "Ventas también lo rechaza")
        total = pedido.amount_total
        self.assertEqual(self._aplicar(pedido, code), {"error": esperado})
        self.assertNotIn(code, pedido._loyalty_get_codes(), "no queda guardado")
        self.assertEqual(pedido.amount_total, total)

    # -- Aplicar y sacar ---------------------------------------------------
    def test_codigo_valido_queda_y_se_saca(self):
        self._con_codigo("Código 15", "B2-QUINCE", 15)
        pedido = self._pedido((self.camisa, 2))
        self.assertEqual(self._aplicar(pedido, "B2-QUINCE"), {})
        self.assertEqual(pedido._loyalty_get_codes(), ["B2-QUINCE"])
        self.assertAlmostEqual(pedido.amount_total, 170.0)
        # El código sigue valiendo cuando cambia el ticket.
        self._productos(pedido).with_user(self.user_a).write(
            {"quantity": 1.0, "qty_to_deliver": 1.0})
        self.assertAlmostEqual(pedido.amount_total, 85.0)
        pedido.with_user(self.user_a).loyalty_remove_code("B2-QUINCE")
        self.assertEqual(pedido._loyalty_get_codes(), [])
        self.assertAlmostEqual(pedido.amount_total, 100.0)

    def test_el_mismo_codigo_dos_veces(self):
        self._con_codigo("Código 15", "B2-QUINCE", 15)
        pedido = self._pedido((self.camisa, 1))
        self._aplicar(pedido, "B2-QUINCE")
        self.assertIn("ya está aplicado", self._aplicar(pedido, "B2-QUINCE")["error"])
        self.assertEqual(pedido._loyalty_get_codes(), ["B2-QUINCE"])

    def test_cupon_de_un_uso(self):
        programa = self._porcentaje("Cupones B2", 20, program_type="coupons",
                                    trigger="with_code")
        self.env["loyalty.card"].create(
            {"program_id": programa.id, "code": "CUPON-B2", "points": 1})
        pedido = self._pedido((self.camisa, 1))
        self.assertEqual(self._aplicar(pedido, "CUPON-B2"), {})
        self.assertAlmostEqual(pedido.amount_total, 80.0)
        self.assertEqual(self._premios(pedido).loyalty_coupon_code, "CUPON-B2")

    # -- Los errores del motor, tal cual -------------------------------------
    def test_codigo_inexistente(self):
        pedido = self._pedido((self.camisa, 1))
        self.assertRechazado(pedido, "NO-EXISTE", (self.camisa, 1))

    def test_codigo_de_un_programa_solo_de_ventas(self):
        self._con_codigo("Solo Ventas", "B2-VENTAS", 15, pos_backend_ok=False, sale_ok=True)
        pedido = self._pedido((self.camisa, 1))
        self.assertRechazado(pedido, "B2-VENTAS", (self.camisa, 1))

    def test_codigo_con_el_limite_de_usos_agotado(self):
        programa = self._con_codigo("Limitado", "B2-LIM", 15, limit_usage=True, max_usage=1)
        Venta = self.env["sale.order"].with_context(pos_backend_loyalty=True)
        usada = Venta.create({"partner_id": self.partner.id, "order_line": [
            (0, 0, {"product_id": self.camisa.id, "product_uom_qty": 1})]})
        usada._update_programs_and_rewards()
        usada._try_apply_code("B2-LIM")
        usada._apply_program_reward(programa.reward_ids, usada.coupon_point_ids.coupon_id)
        usada.action_confirm()
        programa.invalidate_recordset()
        self.assertEqual(programa.total_order_count, 1)
        pedido = self._pedido((self.camisa, 1))
        self.assertRechazado(pedido, "B2-LIM", (self.camisa, 1))

    def test_cupon_ya_usado(self):
        programa = self._porcentaje("Cupones B2", 20, program_type="coupons",
                                    trigger="with_code")
        self.env["loyalty.card"].create(
            {"program_id": programa.id, "code": "CUPON-USADO", "points": 0})
        pedido = self._pedido((self.camisa, 1))
        self.assertRechazado(pedido, "CUPON-USADO", (self.camisa, 1))

    def test_cupon_vencido(self):
        programa = self._porcentaje("Cupones B2", 20, program_type="coupons",
                                    trigger="with_code")
        ayer = fields.Date.context_today(self.env.user) - timedelta(days=1)
        self.env["loyalty.card"].create({"program_id": programa.id, "code": "CUPON-VIEJO",
                                         "points": 1, "expiration_date": ayer})
        pedido = self._pedido((self.camisa, 1))
        self.assertRechazado(pedido, "CUPON-VIEJO", (self.camisa, 1))

    def test_codigo_sin_llegar_al_minimo(self):
        self._porcentaje("Desde 500", 15, {"mode": "with_code", "code": "B2-500",
                                           "minimum_amount": 500.0},
                         program_type="promo_code", trigger="with_code")
        pedido = self._pedido((self.camisa, 1))
        self.assertRechazado(pedido, "B2-500", (self.camisa, 1))

    # -- Elegir el premio (decisión 78) --------------------------------------
    def _dos_premios(self):
        return self._programa("Elegí B2", {
            "reward_type": "discount", "discount": 10, "discount_mode": "percent",
            "discount_applicability": "order", "description": "10 % en la compra"},
            reward_ids=[
                (0, 0, {"reward_type": "discount", "discount": 10, "discount_mode": "percent",
                        "discount_applicability": "order", "description": "10 % en la compra"}),
                (0, 0, {"reward_type": "product", "reward_product_id": self.media.id,
                        "reward_product_qty": 1, "description": "Media de regalo"}),
            ])

    def test_con_dos_premios_elige_el_cajero(self):
        programa = self._dos_premios()
        pedido = self._pedido((self.camisa, 1))
        self.assertFalse(self._premios(pedido), "no elige por el cajero")
        pendientes = pedido._loyalty_get_pending()
        self.assertEqual(len(pendientes), 1)
        self.assertEqual({r["description"] for r in pendientes[0]["rewards"]},
                         {"10 % en la compra", "Media de regalo"})
        regalo = programa.reward_ids.filtered(lambda r: r.reward_type == "product")
        pedido.with_user(self.user_a).loyalty_choose_reward(regalo.id)
        self.assertEqual(self._premios(pedido).product_id, self.media)
        self.assertFalse(pedido._loyalty_get_pending())
        self.assertAlmostEqual(pedido.amount_total, 100.0)
        # Cambia de opinión: el otro premio del mismo programa reemplaza al primero.
        descuento = programa.reward_ids - regalo
        pedido.loyalty_pending = json.dumps(pendientes)
        pedido.with_user(self.user_a).loyalty_choose_reward(descuento.id)
        self.assertEqual(json.loads(pedido.loyalty_choices), [descuento.id])
        self.assertAlmostEqual(pedido.amount_total, 90.0)

    def test_no_se_elige_un_premio_que_no_se_ofrece(self):
        otro = self._porcentaje("Otro", 10, active=False)
        pedido = self._pedido((self.camisa, 1))
        with self.assertRaisesRegex(UserError, "no está entre"):
            pedido.with_user(self.user_a).loyalty_choose_reward(otro.reward_ids.id)

    def test_con_las_lineas_trabadas_no_se_aplica_un_codigo(self):
        self._con_codigo("Código 15", "B2-QUINCE", 15)
        pedido = self._pedido((self.camisa, 1))
        pedido.sudo().with_context(pos_backend_workflow=True).state = "finalizado"
        with self.assertRaisesRegex(UserError, "ya no admite"):
            self._aplicar(pedido, "B2-QUINCE")

    # -- Por la pantalla, como cajero ---------------------------------------
    def test_la_pantalla_aplica_el_codigo_como_cajero(self):
        self._con_codigo("Código 15", "B2-QUINCE", 15)
        self._abrir(self.caja_a, self.cajero)
        pedido = self._pedido((self.camisa, 2))
        pedido.with_user(self.user_a).action_send_to_collect()
        pedido.with_user(self.cajero).action_take()
        app = self.env["pos_backend.app"].with_user(self.cajero)
        hecho = app.loyalty_apply_code(pedido.id, "B2-QUINCE")
        self.assertEqual(hecho["error"], "")
        self.assertEqual(hecho["order"]["loyalty"]["codes"], ["B2-QUINCE"])
        self.assertAlmostEqual(hecho["order"]["loyalty"]["total"], -30.0)
        premio = [l for l in hecho["order"]["lines"] if l["loyalty_reward_id"]]
        self.assertEqual([l["loyalty_program"] for l in premio], ["Código 15"])
        self.assertTrue(premio[0]["is_reward_line"])
        mal = app.loyalty_apply_code(pedido.id, "NO-EXISTE")
        self.assertTrue(mal["error"])
        self.assertAlmostEqual(mal["order"]["amount_total"], 170.0)

    def test_sin_programas_la_pantalla_no_ofrece_codigos(self):
        pedido = self._pedido((self.camisa, 1))
        datos = self.env["pos_backend.app"].with_user(self.user_a).get_order_data(pedido.id)
        self.assertFalse(datos["loyalty"]["enabled"])
        self._con_codigo("Código 15", "B2-QUINCE", 15)
        datos = self.env["pos_backend.app"].with_user(self.user_a).get_order_data(pedido.id)
        self.assertTrue(datos["loyalty"]["enabled"])

    # -- Antes del primer cobro (§3.5) ---------------------------------------
    def test_el_cobro_no_arranca_contra_un_total_viejo(self):
        self._abrir(self.caja_a, self.user_a)
        programa = self._porcentaje("Auto 10", 10)
        pedido = self._pedido((self.camisa, 1))
        pedido.with_user(self.user_a).action_send_to_collect()
        pedido.with_user(self.user_a).action_take()
        app = self.env["pos_backend.app"].with_user(self.user_a)
        self.assertAlmostEqual(app.get_payment_screen_data(pedido.id)["order"]["amount_total"],
                               90.0)
        programa.date_to = fields.Date.context_today(self.env.user) - timedelta(days=1)
        pedido.loyalty_signature = "otra"  # lo que hace el cambio de día
        with self.assertRaisesRegex(UserError, "ahora es"):
            app.add_payment_line(pedido.id, self.efectivo_a.id, 90.0)
        self.assertAlmostEqual(app.get_payment_screen_data(pedido.id)["order"]["amount_total"],
                               100.0)
        app.add_payment_line(pedido.id, self.efectivo_a.id, 100.0)

    def test_el_cajero_cierra_una_venta_con_promociones_limitadas(self):
        """El cierre corre como quien cobra, no en sudo: un cajero no lee
        loyalty.program ni loyalty.reward, y el cierre igual tiene que pasar."""
        automatico = self._porcentaje("Auto limitado", 10, limit_usage=True, max_usage=5)
        self._con_codigo("Código limitado", "B2-LIM", 5, limit_usage=True, max_usage=5)
        self._abrir(self.caja_a, self.cajero)
        pedido = self._pedido((self.camisa, 2))
        pedido.with_user(self.user_a).action_send_to_collect()
        pedido.with_user(self.cajero).action_take()
        app = self.env["pos_backend.app"].with_user(self.cajero)
        self.assertEqual(app.loyalty_apply_code(pedido.id, "B2-LIM")["error"], "")
        total = app.get_payment_screen_data(pedido.id)["order"]["amount_total"]
        self.assertAlmostEqual(total, 180.0, msg="gana el mejor descuento global (el 10 %), no suman")
        app.add_payment_line(pedido.id, self.efectivo_a.id, total)
        app.finalize_order(pedido.id)
        self.assertEqual(pedido.state, "finalizado")
        factura = pedido.sudo().invoice_ids.filtered(lambda m: m.move_type == "out_invoice")
        self.assertAlmostEqual(factura.amount_total, total)
        automatico.invalidate_recordset()
        self.assertEqual(automatico.total_order_count, 1)
