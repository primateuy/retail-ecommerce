"""I37 C1b (decisión 96): la devolución de una venta con programa de Ventas
y promoción de tarjeta Getnet. Ruta de datos, sin emitir ni tocar la
terminal: la promoción de tarjeta se aplica a mano, como el respaldo manual.
"""
from odoo.tests import tagged

from odoo.addons.pos_backend_loyalty.tests.common import LoyaltyBase


@tagged("post_install", "-at_install")
class TestDevolucionConTarjeta(LoyaltyBase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Promo = cls.env["getnet.promocion"]
        Promo.search([("company_id", "=", cls.company.id)]).write({"active": False})
        cuenta = cls.env["account.account"].create({
            "name": "Descuentos C1b", "code": "C1BDESC", "account_type": "expense",
            "company_ids": [(6, 0, cls.company.ids)]})
        cls.tarjeta = Promo.create({
            "name": "Banco C1b 20", "porcentaje": 20, "company_id": cls.company.id,
            "financia": "campera", "cuenta_id": cuenta.id})

    def setUp(self):
        super().setUp()
        self.sesion = self._abrir(self.caja_a, self.user_a)
        self.app = self.env["pos_backend.app"].with_user(self.user_a)

    # -- Ayudas -----------------------------------------------------------
    def _cobrar_con_tarjeta(self, pedido, tarjeta=None):
        pedido.with_user(self.user_a).action_send_to_collect()
        pedido.with_user(self.user_a).action_take()
        pedido.with_user(self.user_a)._getnet_aplicar_promocion(tarjeta or self.tarjeta, "manual")
        self.app.get_payment_screen_data(pedido.id)
        self.app.add_payment_line(pedido.id, self.efectivo_a.id, pedido.amount_total)
        self.app.finalize_order(pedido.id)
        self.assertEqual(pedido.state, "finalizado")
        return pedido

    def _linea(self, pedido, producto, regalo=False):
        return pedido.line_ids.filtered(
            lambda l: l.product_id == producto and bool(l.loyalty_reward_id) == regalo
            and not l.getnet_promocion_id)

    def _specs(self, *pares):
        return [{"line_id": linea.id, "quantity": cantidad} for linea, cantidad in pares]

    def _devolver(self, pedido, specs):
        """La devolución real y su vista previa: lo que devuelve, en positivo."""
        previa = self.app.preview_refund_split(pedido.id, specs, session_id=self.sesion.id)
        devolucion = pedido.with_user(self.user_a).action_create_return(
            specs, session_id=self.sesion.id)
        reembolso = -devolucion.amount_total
        self.assertAlmostEqual(previa["total"], reembolso, places=2,
                               msg="la vista previa da lo mismo que la devolución")
        return devolucion, reembolso, previa

    # -- 1. Programa + tarjeta ---------------------------------------------
    def test_camisa_con_programa_y_tarjeta_devuelve_lo_pagado(self):
        """100, programa 10 % (90), tarjeta 20 % sobre 90 (18): pagó 72."""
        self._porcentaje("Auto 10 C1b", 10)
        pedido = self._cobrar_con_tarjeta(self._pedido((self.camisa, 1)))
        self.assertAlmostEqual(pedido.amount_total, 72.0)
        devolucion, reembolso, _previa = self._devolver(
            pedido, self._specs((self._linea(pedido, self.camisa), 1)))
        self.assertAlmostEqual(reembolso, 72.0, msg="no 70: la tarjeta de la parte del programa")
        partes = devolucion.line_ids.filtered("getnet_promocion_id")
        self.assertEqual(sorted(round(p.price_total, 2) for p in partes), [-2.0, 20.0],
                         "la tarjeta del producto (+20 que no vuelven) y la de la parte "
                         "del programa (−2 que sí)")

    def test_dos_grupos_de_impuestos(self):
        self._porcentaje("Auto 10 C1b", 10)
        pedido = self._cobrar_con_tarjeta(self._pedido((self.p22, 1), (self.p10, 1)))
        pagado = pedido.amount_total
        self.assertAlmostEqual(pagado, round(232.0 * 0.9 * 0.8, 2), places=2)
        _d, uno, _p = self._devolver(pedido, self._specs((self._linea(pedido, self.p22), 1)))
        self.assertAlmostEqual(uno, round(122.0 * 0.9 * 0.8, 2), places=2)
        _d, otro, _p = self._devolver(pedido, self._specs((self._linea(pedido, self.p10), 1)))
        self.assertAlmostEqual(uno + otro, pagado, places=2)

    # -- 2. El regalo que deja de corresponder ------------------------------
    def test_dos_por_uno_con_tarjeta_no_deja_saldo_a_cobrar(self):
        """2x1 de medias a 50 (dos pagas y una de regalo) + tarjeta 20 %:
        pagó 80. Devuelve una paga y se queda la otra y el regalo: la paga
        vuelve 40 (50 − 10 de la tarjeta) y el regalo de 50 se descuenta con
        tope 40: 0, no −10."""
        self._dos_por_uno(self.media)
        pedido = self._cobrar_con_tarjeta(self._pedido((self.media, 2)))
        self.assertAlmostEqual(pedido.amount_total, 80.0)
        devolucion, reembolso, previa = self._devolver(
            pedido, self._specs((self._linea(pedido, self.media), 1)))
        self.assertAlmostEqual(reembolso, 0.0)
        self.assertGreaterEqual(devolucion.amount_total, -0.001, "no queda saldo a cobrar")
        descontado = devolucion.line_ids.filtered("loyalty_gift_deduction")
        self.assertAlmostEqual(-descontado.price_unit, 40.0, msg="tope con la tarjeta")
        self.assertRegex(" ".join(previa.get("notices") or []), r"\b40[,.]00")
        # «El regalo descontado no lleva parte Getnet» (068-respuesta): la
        # única parte de la tarjeta es la del producto devuelto.
        tarjeta = devolucion.line_ids.filtered("getnet_promocion_id")
        self.assertEqual(len(tarjeta), 1)
        self.assertAlmostEqual(tarjeta.price_total, 10.0)

    def test_dos_por_uno_devuelve_la_paga_y_el_regalo(self):
        self._dos_por_uno(self.media)
        pedido = self._cobrar_con_tarjeta(self._pedido((self.media, 2)))
        _d, reembolso, previa = self._devolver(pedido, self._specs(
            (self._linea(pedido, self.media), 1),
            (self._linea(pedido, self.media, regalo=True), 1)))
        self.assertAlmostEqual(reembolso, 40.0)
        self.assertFalse(previa.get("notices"))

    # -- 3. La propiedad -----------------------------------------------------
    def test_ninguna_secuencia_pasa_lo_pagado_y_todo_cierra(self):
        """Programa de monto fijo (no se reparte exacto) + tarjeta 20 %,
        devuelto en varias secuencias: lo acumulado nunca pasa lo pagado, y
        devuelto todo suma lo pagado al centavo."""
        producto = self._producto("Tercio C1b", 10.0)
        self._programa("10 fijos C1b", {
            "reward_type": "discount", "discount": 10, "discount_mode": "per_order",
            "discount_applicability": "order"})
        for secuencia in ((1, 1, 1), (2, 1), (1, 2), (3,)):
            with self.subTest(secuencia=secuencia):
                pedido = self._cobrar_con_tarjeta(self._pedido((producto, 3)))
                pagado = pedido.amount_total
                self.assertAlmostEqual(pagado, 16.0, msg="(30 − 10) × 0,8")
                linea = self._linea(pedido, producto)
                acumulado = 0.0
                for cantidad in secuencia:
                    _d, reembolso, _p = self._devolver(pedido, self._specs((linea, cantidad)))
                    acumulado = round(acumulado + reembolso, 2)
                    self.assertLessEqual(acumulado, pagado + 0.001)
                self.assertAlmostEqual(acumulado, pagado, places=2)

    def test_cada_grupo_cierra_al_centavo_aunque_no_lleve_partes(self):
        """Revisión de C1b: la tarjeta cierra por grupo de impuestos, también
        en la devolución que no lleva partes del programa, y contra lo que ya
        salió redondeado en las anteriores.

        Tarjeta 15 %. A × 2 a 90,02 sin programa (la tarjeta de cada una es
        13,503: devuelta de a una, 13,50 + 13,50 contra 27,01 de la venta) y
        C a 100 con un programa 10 % solo sobre C. En grupos distintos y en
        el mismo; en los tres órdenes: nunca un centavo de más, y devuelto
        todo, lo pagado."""
        quince = self.tarjeta.copy({"name": "Banco C1b 15", "porcentaje": 15})
        a = self._producto("A C1b", 90.02, self.iva22)
        c10 = self._producto("C C1b 10", 100.0, self.iva10)
        c22 = self._producto("C C1b 22", 100.0, self.iva22)
        programa = self._programa("10 solo C C1b", {
            "reward_type": "discount", "discount": 10, "discount_mode": "percent",
            "discount_applicability": "specific",
            "discount_product_ids": [(6, 0, (c10 | c22).ids)]})
        for c, grupos in ((c10, "distintos"), (c22, "mismo")):
            for orden in (("C", "A", "A"), ("A", "A", "C"), ("A", "C", "A")):
                with self.subTest(grupos=grupos, orden=orden):
                    pedido = self._cobrar_con_tarjeta(self._pedido((a, 2), (c, 1)), quince)
                    self.assertTrue(pedido.line_ids.filtered("loyalty_reward_id"),
                                    "el programa entró")
                    pagado = pedido.amount_total
                    lineas = {"A": self._linea(pedido, a), "C": self._linea(pedido, c)}
                    acumulado = 0.0
                    for cual in orden:
                        _d, reembolso, _p = self._devolver(
                            pedido, self._specs((lineas[cual], 1)))
                        acumulado = round(acumulado + reembolso, 2)
                        self.assertLessEqual(acumulado, pagado + 0.001,
                                             "nunca un centavo de más")
                    self.assertAlmostEqual(acumulado, pagado, places=2)
        programa.active = False

    # -- 4. El orden de los dos módulos -------------------------------------
    def test_la_tarjeta_no_cuenta_dos_veces_las_lineas_del_programa(self):
        """Si la tarjeta corre DESPUÉS del programa en la vista previa, recibe
        las líneas que agregó el programa (sus partes, el regalo descontado y
        el ajuste de la tarjeta). No les calcula nada: la tarjeta de esas
        líneas va en el ajuste, una sola vez. Así da lo mismo el orden de
        carga de los dos módulos."""
        self._porcentaje("Auto 10 C1b", 10)
        pedido = self._cobrar_con_tarjeta(self._pedido((self.camisa, 1)))
        specs = self._specs((self._linea(pedido, self.camisa), 1))
        origen = pedido.sudo()
        extra = origen._loyalty_return_extra_vals(specs)
        ajustes = [v for v in extra if v.get("getnet_promocion_id")]
        self.assertEqual(len(ajustes), 1, "un ajuste por grupo de impuestos")
        self.assertAlmostEqual(ajustes[0]["quantity"] * ajustes[0]["price_unit"], -2.0,
                               msg="la línea devuelve 2: la tarjeta se calculó sobre 90")
        for vals in extra:
            self.assertIsNone(origen._getnet_vals_promocion_devuelta(self.tarjeta, vals),
                              f"Getnet no le calcula nada a {vals.get('description')}")
        # Un producto sí.
        linea = self._linea(pedido, self.camisa)
        self.assertTrue(origen._getnet_vals_promocion_devuelta(self.tarjeta, {
            "price_unit": linea.price_unit, "discount": 0.0, "description": "x",
            "product_id": linea.product_id.id, "quantity": -1.0,
            "tax_ids": [(6, 0, linea.tax_ids.ids)]}))

    def test_sin_tarjeta_el_puente_no_cambia_nada(self):
        self._porcentaje("Auto 10 C1b", 10)
        pedido = self._pedido((self.camisa, 1))
        pedido.with_user(self.user_a).action_send_to_collect()
        pedido.with_user(self.user_a).action_take()
        self.app.get_payment_screen_data(pedido.id)
        self.app.add_payment_line(pedido.id, self.efectivo_a.id, pedido.amount_total)
        self.app.finalize_order(pedido.id)
        devolucion, reembolso, _p = self._devolver(
            pedido, self._specs((self._linea(pedido, self.camisa), 1)))
        self.assertAlmostEqual(reembolso, 90.0)
        self.assertFalse(devolucion.line_ids.filtered("getnet_promocion_id"))
        linea = self._linea(pedido, self.camisa)
        self.assertEqual(pedido.sudo()._loyalty_return_other_parts({linea: 1.0}, []), 0.0)
