"""Bloque 5 (I37 C1, B37 §4): la devolución de una venta con premio.

1. Cada producto devuelto lleva SU PARTE del descuento del programa: la
   devolución nunca da más de lo que se pagó por eso. La línea de descuento
   no se devuelve sola. Cuando vuelven todas las unidades, la última parte
   cierra al centavo.
2. El regalo devuelto vuelve a $ 0.
3. Decisión 75: devolver lo que daba derecho al regalo y quedarse el regalo
   descuenta el regalo del reembolso, con tope en lo que se devuelve, y la
   vista previa lo avisa. Punto único: `_loyalty_return_gift_policy`.
4. La devolución no devuelve el uso del código.

La vista previa (`preview_refund_split`) da lo mismo que la devolución real
en cada caso. Ruta de datos, sin emitir: diario de ventas aislado de T8Base.
"""
from unittest.mock import patch

from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import LoyaltyBase


@tagged("post_install", "-at_install")
class TestDevolucion(LoyaltyBase):

    def setUp(self):
        super().setUp()
        self.sesion = self._abrir(self.caja_a, self.user_a)
        self.app = self.env["pos_backend.app"].with_user(self.user_a)

    # -- Ayudas -----------------------------------------------------------
    def _cobrar(self, pedido):
        pedido.with_user(self.user_a).action_send_to_collect()
        pedido.with_user(self.user_a).action_take()
        self.app.get_payment_screen_data(pedido.id)
        self.app.add_payment_line(pedido.id, self.efectivo_a.id, pedido.amount_total)
        self.app.finalize_order(pedido.id)
        self.assertEqual(pedido.state, "finalizado")
        return pedido

    def _linea(self, pedido, producto, regalo=False):
        return pedido.line_ids.filtered(
            lambda l: l.product_id == producto and bool(l.loyalty_reward_id) == regalo)

    def _specs(self, *pares):
        return [{"line_id": linea.id, "quantity": cantidad} for linea, cantidad in pares]

    def _previa(self, pedido, specs):
        return self.app.preview_refund_split(pedido.id, specs, session_id=self.sesion.id)

    def _devolver(self, pedido, specs):
        """La devolución real (sin la plata): lo que devuelve, en positivo."""
        previa = self._previa(pedido, specs)
        devolucion = pedido.with_user(self.user_a).action_create_return(
            specs, session_id=self.sesion.id)
        reembolso = -devolucion.amount_total
        self.assertAlmostEqual(previa["total"], reembolso, places=2,
                               msg="la vista previa da lo mismo que la devolución")
        return devolucion, reembolso, previa

    # -- 1. Descuentos ------------------------------------------------------
    def test_descuento_de_pedido_devuelve_lo_pagado(self):
        self._porcentaje("Auto 10", 10)
        pedido = self._cobrar(self._pedido((self.camisa, 3)))
        self.assertAlmostEqual(pedido.amount_total, 270.0)
        devolucion, reembolso, _previa = self._devolver(
            pedido, self._specs((self._linea(pedido, self.camisa), 1)))
        self.assertAlmostEqual(reembolso, 90.0, msg="lo pagado por una camisa, no 100")
        parte = devolucion.line_ids.filtered("loyalty_reward_id")
        self.assertEqual(parte.loyalty_reward_id, self._premios(pedido).loyalty_reward_id)
        self.assertTrue(parte.is_reward_line)

    def test_descuento_por_producto_solo_en_su_producto(self):
        self._programa("10 en camisas", {
            "reward_type": "discount", "discount": 10, "discount_mode": "percent",
            "discount_applicability": "specific",
            "discount_product_ids": [(6, 0, self.camisa.ids)]})
        pedido = self._cobrar(self._pedido((self.camisa, 1), (self.media, 2)))
        self.assertAlmostEqual(pedido.amount_total, 190.0)
        _d, reembolso, _p = self._devolver(pedido, self._specs((self._linea(pedido, self.media), 1)))
        self.assertAlmostEqual(reembolso, 50.0, msg="la media no tenía descuento")
        _d, reembolso, _p = self._devolver(pedido, self._specs((self._linea(pedido, self.camisa), 1)))
        self.assertAlmostEqual(reembolso, 90.0)

    def test_monto_fijo_en_proporcion(self):
        self._programa("30 fijos", {
            "reward_type": "discount", "discount": 30, "discount_mode": "per_order",
            "discount_applicability": "order"})
        pedido = self._cobrar(self._pedido((self.camisa, 1), (self.media, 2)))
        self.assertAlmostEqual(pedido.amount_total, 170.0)
        _d, reembolso, _p = self._devolver(pedido, self._specs((self._linea(pedido, self.media), 1)))
        self.assertAlmostEqual(reembolso, 50.0 - 30.0 * 50.0 / 200.0)

    def test_dos_devoluciones_cierran_al_centavo(self):
        """10 fijos sobre 3 unidades de 10: 3,33 por unidad no cierra. Lo
        devuelto en total es exactamente lo pagado, 20,00."""
        producto = self._producto("Tercio B2", 10.0)
        self._programa("10 fijos", {
            "reward_type": "discount", "discount": 10, "discount_mode": "per_order",
            "discount_applicability": "order"})
        pedido = self._cobrar(self._pedido((producto, 3)))
        self.assertAlmostEqual(pedido.amount_total, 20.0)
        linea = self._linea(pedido, producto)
        _d, primero, _p = self._devolver(pedido, self._specs((linea, 1)))
        _d, segundo, _p = self._devolver(pedido, self._specs((linea, 2)))
        self.assertAlmostEqual(primero, 6.67)
        self.assertAlmostEqual(primero + segundo, 20.0, places=2)

    def test_la_linea_de_descuento_no_se_devuelve_sola(self):
        self._porcentaje("Auto 10", 10)
        pedido = self._cobrar(self._pedido((self.camisa, 2)))
        descuento = self._premios(pedido)
        datos = self.app.get_return_data(pedido.id, session_id=self.sesion.id)
        self.assertNotIn(descuento.id, [l["id"] for l in datos["lines"]],
                         "la línea de descuento no se ofrece")
        with self.assertRaisesRegex(UserError, "no se devuelve sola"):
            pedido.with_user(self.user_a).action_create_return(
                self._specs((descuento, 1)), session_id=self.sesion.id)

    # -- 2 y 3. El regalo ---------------------------------------------------
    def _venta_dos_por_uno(self, regalo=None):
        self._dos_por_uno(self.media)
        if regalo:
            self.env["loyalty.reward"].search(
                [("program_id.name", "=", "2x1 " + self.media.name)]
            ).reward_product_id = regalo
        pedido = self._cobrar(self._pedido((self.media, 2)))
        return pedido

    def test_el_regalo_devuelto_vuelve_en_cero(self):
        pedido = self._venta_dos_por_uno()
        self.assertAlmostEqual(pedido.amount_total, 100.0)
        _d, reembolso, previa = self._devolver(
            pedido, self._specs((self._linea(pedido, self.media, regalo=True), 1)))
        self.assertAlmostEqual(reembolso, 0.0)
        self.assertFalse(previa.get("notices"))

    def test_devuelve_la_paga_y_se_queda_el_regalo_se_descuenta(self):
        """Decisión 75: con una sola paga el 2x1 ya no corresponde."""
        pedido = self._venta_dos_por_uno()
        devolucion, reembolso, previa = self._devolver(
            pedido, self._specs((self._linea(pedido, self.media), 1)))
        self.assertAlmostEqual(reembolso, 0.0, msg="50 devueltos menos el regalo de 50")
        aviso = " ".join(previa.get("notices") or [])
        self.assertIn("El regalo deja de corresponder", aviso)
        self.assertRegex(aviso, r"50[,.]00")
        self.assertIn("devolvé también el regalo", aviso)
        self.assertTrue(devolucion.line_ids.filtered("loyalty_gift_deduction"))

    def test_devuelve_la_paga_y_el_regalo_sin_descuento(self):
        pedido = self._venta_dos_por_uno()
        _d, reembolso, previa = self._devolver(pedido, self._specs(
            (self._linea(pedido, self.media), 1),
            (self._linea(pedido, self.media, regalo=True), 1)))
        self.assertAlmostEqual(reembolso, 50.0)
        self.assertFalse(previa.get("notices"))

    def test_devuelve_las_dos_pagas_se_queda_el_regalo(self):
        pedido = self._venta_dos_por_uno()
        _d, reembolso, _p = self._devolver(
            pedido, self._specs((self._linea(pedido, self.media), 2)))
        self.assertAlmostEqual(reembolso, 50.0)

    def test_el_descuento_del_regalo_tiene_tope(self):
        """El regalo vale más que lo devuelto: no se cobra la diferencia."""
        pedido = self._venta_dos_por_uno(regalo=self.p22)
        regalo = self._premios(pedido)
        self.assertEqual(regalo.product_id, self.p22)
        _d, reembolso, previa = self._devolver(
            pedido, self._specs((self._linea(pedido, self.media), 1)))
        self.assertAlmostEqual(reembolso, 0.0, msg="tope: lo que se devuelve")
        self.assertRegex(" ".join(previa["notices"]), r"\b50[,.]00")

    def test_otras_promociones_bajan_el_tope_del_regalo(self):
        """El punto de extensión del tope (C1b): sin otra promoción en el
        pedido da 0 y nada cambia; lo que diga se resta del tope, así el
        regalo descontado nunca deja saldo a cobrar."""
        Order = type(self.env["pos_backend.order"])
        pedido = self._venta_dos_por_uno()
        linea = self._linea(pedido, self.media)
        self.assertEqual(pedido.sudo()._loyalty_return_other_parts({linea: 1.0}, []), 0.0)
        with patch.object(Order, "_loyalty_return_other_parts",
                          lambda self, devueltas, partes: 20.0):
            devolucion, reembolso, previa = self._devolver(pedido, self._specs((linea, 1)))
        descontado = devolucion.line_ids.filtered("loyalty_gift_deduction")
        self.assertAlmostEqual(-descontado.price_unit, 30.0, msg="tope: 50 − 20 de la otra")
        self.assertAlmostEqual(reembolso, 20.0)
        self.assertRegex(" ".join(previa["notices"]), r"\b30[,.]00")

    def test_con_la_otra_politica_no_se_descuenta(self):
        Order = type(self.env["pos_backend.order"])
        pedido = self._venta_dos_por_uno()
        with patch.object(Order, "_loyalty_return_gift_policy", lambda self: "keep"):
            _d, reembolso, previa = self._devolver(
                pedido, self._specs((self._linea(pedido, self.media), 1)))
        self.assertAlmostEqual(reembolso, 50.0)
        self.assertFalse(previa.get("notices"))

    def test_una_devolucion_anterior_no_se_descuenta_dos_veces(self):
        """Devolvió la primera paga (se descontó el regalo); la segunda paga
        devuelve sus 50 enteros: el regalo ya se cobró."""
        pedido = self._venta_dos_por_uno()
        linea = self._linea(pedido, self.media)
        _d, primero, _p = self._devolver(pedido, self._specs((linea, 1)))
        _d, segundo, previa = self._devolver(pedido, self._specs((linea, 1)))
        self.assertAlmostEqual(primero, 0.0)
        self.assertAlmostEqual(segundo, 50.0)
        self.assertFalse(previa.get("notices"))

    # -- 4. El uso del código ----------------------------------------------
    def test_la_devolucion_no_devuelve_el_uso(self):
        programa = self._con_codigo("Limitado", "B2-DEV", 15, limit_usage=True, max_usage=1)
        pedido = self._pedido((self.camisa, 1))
        pedido.with_user(self.user_a).loyalty_add_code("B2-DEV")
        self._cobrar(pedido)
        self.app.process_return(
            pedido.id, self._specs((self._linea(pedido, self.camisa), 1)),
            session_id=self.sesion.id)
        programa.invalidate_recordset()
        self.assertEqual(programa.total_order_count, 1)
        otro = self._pedido((self.camisa, 1))
        self.assertTrue(otro.with_user(self.user_a).loyalty_add_code("B2-DEV").get("error"))

    def test_la_nc_devuelve_lo_pagado(self):
        """Por la ruta completa: la nota de crédito es lo pagado por eso."""
        self._porcentaje("Auto 10", 10)
        pedido = self._cobrar(self._pedido((self.camisa, 3)))
        hecho = self.app.process_return(
            pedido.id, self._specs((self._linea(pedido, self.camisa), 1)),
            session_id=self.sesion.id)
        devolucion = self.env["pos_backend.order"].sudo().browse(hecho["order"]["id"])
        nc = devolucion.invoice_ids.filtered(lambda m: m.move_type == "out_refund")
        self.assertAlmostEqual(nc.amount_total, 90.0)


@tagged("post_install", "-at_install")
class TestDevolucionCondiciones(LoyaltyBase):
    """Las condiciones de la 067-respuesta: la propiedad de las NC, dos tasas
    de IVA, dólares, «a medias» con «Completar el egreso», un pago por medio
    y que el motor sobre «lo que se queda» no deja rastro. Por la ruta
    completa (`process_return`): cada NC es la del diario aislado de T8Base,
    sin CFE."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        grupo = cls.env.ref("pos_backend.group_pos_supervisor")
        sup = cls._usuario("sup_loyalty_dev", grupo)
        cls.supervisor = cls.env["hr.employee"].create(
            {"name": "Sup loyalty dev", "user_id": sup.id, "pin": "4321"})
        # Decisión 99 (3a): el supervisor lo es de un local, por las cajas
        # que tiene a cargo. Este, de la OTRA caja del local.
        cls.caja_b.responsible_employee_ids = [(4, cls.supervisor.id)]

    def setUp(self):
        super().setUp()
        self.sesion = self._abrir(self.caja_a, self.user_a, {self.efectivo_a: 5000.0})
        self.app = self.env["pos_backend.app"].with_user(self.user_a)

    def _cobrar(self, pedido, cobros=None):
        pedido.with_user(self.user_a).action_send_to_collect()
        pedido.with_user(self.user_a).action_take()
        self.app.get_payment_screen_data(pedido.id)
        for medio, importe in cobros or [(self.efectivo_a, pedido.amount_total)]:
            self.app.add_payment_line(pedido.id, medio.id, importe)
        self.app.finalize_order(pedido.id)
        self.assertEqual(pedido.state, "finalizado")
        return pedido

    def _linea(self, pedido, producto):
        return pedido.line_ids.filtered(
            lambda l: l.product_id == producto and not l.loyalty_reward_id)

    def _procesar(self, pedido, pares, **kw):
        hecho = self.app.process_return(
            pedido.id, [{"line_id": l.id, "quantity": q} for l, q in pares],
            session_id=self.sesion.id, **kw)
        devolucion = self.env["pos_backend.order"].sudo().browse(hecho["order"]["id"])
        return devolucion, hecho

    @staticmethod
    def _nc(devolucion):
        return devolucion.invoice_ids.filtered(lambda m: m.move_type == "out_refund")

    def test_propiedad_las_nc_suman_lo_pagado(self):
        """Para varias secuencias de devoluciones parciales: ninguna NC
        acumulada pasa lo pagado, y devuelto todo, suman lo pagado al
        centavo. Con porcentaje y con monto fijo."""
        secuencias = [
            [("camisa", 1), ("media", 1), ("camisa", 2), ("media", 1)],
            [("media", 2), ("camisa", 3)],
            [("camisa", 1), ("camisa", 1), ("camisa", 1), ("media", 1), ("media", 1)],
        ]
        programas = [
            ("10 %", {"reward_type": "discount", "discount": 10, "discount_mode": "percent",
                      "discount_applicability": "order"}),
            ("33 fijos", {"reward_type": "discount", "discount": 33,
                          "discount_mode": "per_order", "discount_applicability": "order"}),
        ]
        for nombre, recompensa in programas:
            programa = self._programa(nombre, recompensa)
            for secuencia in secuencias:
                with self.subTest(programa=nombre, secuencia=secuencia):
                    pedido = self._cobrar(self._pedido((self.camisa, 3), (self.media, 2)))
                    pagado = pedido.amount_total
                    acumulado = 0.0
                    for cual, cantidad in secuencia:
                        producto = self.camisa if cual == "camisa" else self.media
                        devolucion, _h = self._procesar(
                            pedido, [(self._linea(pedido, producto), cantidad)])
                        acumulado += self._nc(devolucion).amount_total
                        self.assertLessEqual(round(acumulado, 2), round(pagado, 2))
                    self.assertAlmostEqual(acumulado, pagado, places=2)
            programa.active = False

    def test_dos_tasas_de_iva(self):
        self._porcentaje("Auto 10", 10)
        pedido = self._cobrar(self._pedido((self.p22, 1), (self.p10, 2)))
        devolucion, _h = self._procesar(pedido, [(self._linea(pedido, self.p22), 1)])
        parte = devolucion.line_ids.filtered("loyalty_reward_id")
        self.assertEqual(parte.tax_ids, self.iva22, "la parte va con el IVA de su línea")
        nc = self._nc(devolucion)
        self.assertAlmostEqual(nc.amount_total, 122.0 * 0.9, places=2)
        self.assertEqual(nc.invoice_line_ids.tax_ids, self.iva22, "sin IVA 10 en esta NC")

    def test_venta_en_dolares(self):
        from odoo.addons.pos_backend.tests.test_pos_backend_t8_egreso import TC_DOLAR
        self._porcentaje("Auto 10", 10)
        precio = round(100.0 / TC_DOLAR, 2)
        pedido = self._pedido((self.camisa, 2, precio), lista=self.lista_usd)
        self._cobrar(pedido, [(self.efectivo_usd, pedido.amount_total)])
        devolucion, hecho = self._procesar(pedido, [(self._linea(pedido, self.camisa), 1)])
        esperado = pedido.currency_id.round(precio * 0.9)
        self.assertAlmostEqual(-devolucion.amount_total, esperado, places=2)
        self.assertEqual(self._nc(devolucion).currency_id, self.usd)
        salida = devolucion.payment_line_ids
        self.assertEqual(salida.payment_method_id, self.efectivo_usd, "sale por el medio del cobro")
        self.assertAlmostEqual(abs(sum(salida.mapped("amount_currency"))), esperado, places=2)

    def test_a_medias_y_completar_el_egreso_por_el_neto(self):
        self._porcentaje("Auto 10", 10)
        pedido = self._cobrar(self._pedido((self.camisa, 3)))
        devolucion = pedido.with_user(self.user_a).action_create_return(
            [{"line_id": self._linea(pedido, self.camisa).id, "quantity": 1}],
            session_id=self.sesion.id)
        devolucion.sudo().return_request_uid = "uid-loyalty-medias"
        pedido.with_user(self.user_a)._return_merchandise(devolucion)
        devolucion._create_return_invoice()
        self.assertTrue(devolucion.refund_half_done)
        self.assertAlmostEqual(self._nc(devolucion).amount_total, 90.0)
        hecho = self.app.complete_refund_outflow(
            devolucion.id, employee_id=self.supervisor.id, pin="4321")
        self.assertEqual([r["amount"] for r in hecho["refunds"]], [90.0])
        self._pagada(self._nc(devolucion))

    def test_un_pago_por_medio_con_premio(self):
        from odoo.addons.pos_backend.tests.test_pos_backend_t8_egreso import TC_DOLAR
        self._porcentaje("Auto 10", 10)
        pedido = self._pedido((self.camisa, 10))
        self._cobrar(pedido, [(self.efectivo_a, 500.0),
                              (self.efectivo_usd, round(400.0 / TC_DOLAR, 2))])
        devolucion, hecho = self._procesar(pedido, [(self._linea(pedido, self.camisa), 10)])
        pago = devolucion.payment_line_ids.payment_id.sudo()
        self.assertEqual(len(pago), 1, "un solo pago contable para un solo medio")
        self.assertAlmostEqual(pago.amount, 900.0, places=1)
        self.assertEqual(len(hecho["refunds"]), 1)

    def test_el_motor_de_lo_que_se_queda_no_deja_rastro(self):
        self._dos_por_uno(self.media)
        pedido = self._cobrar(self._pedido((self.media, 2)))
        specs = [{"line_id": self._linea(pedido, self.media).id, "quantity": 1}]
        cr = self.env.cr

        def rastro():
            # cr.flush() corre también los precommit: lo que la transacción ya
            # tenía pendiente (el seguimiento de la factura) se escribe UNA vez
            # acá, y no cuenta como rastro de la vista previa.
            cr.flush()
            cuentas = {}
            for tabla in ("sale_order", "sale_order_line", "loyalty_card", "loyalty_history",
                          "mail_message", "stock_move", "stock_picking"):
                cr.execute(f"SELECT count(*) FROM {tabla}")
                cuentas[tabla] = cr.fetchone()[0]
            cuentas["secuencia"] = [s.number_next_actual for s in self.env["ir.sequence"].sudo(
            ).search([("code", "=", "sale.order")])]
            return cuentas

        antes = rastro()
        # Un cambio seguido y PENDIENTE durante las vistas previas: su nota
        # se escribe una sola vez (abrir el savepoint del motor corre los
        # precommit; si el motor los repusiera, la nota se duplicaría por
        # cada vista previa).
        pedido.invoice_ids.sudo().write({"ref": "seguimiento pendiente C1"})
        for _vez in range(10):
            previa = self.app.preview_refund_split(pedido.id, specs, session_id=self.sesion.id)
        despues = rastro()
        self.assertEqual(despues.pop("mail_message"), antes.pop("mail_message") + 1,
                         "una sola nota de seguimiento")
        self.assertEqual(despues, antes)
        self.assertTrue(previa["notices"], "y el motor sí corrió")

    def test_la_fila_dice_lo_que_vuelve_por_unidad(self):
        self._porcentaje("Auto 10", 10)
        pedido = self._cobrar(self._pedido((self.camisa, 3)))
        datos = self.app.get_return_data(pedido.id, session_id=self.sesion.id)
        fila = next(f for f in datos["lines"] if f["id"] == self._linea(pedido, self.camisa).id)
        self.assertAlmostEqual(fila["unit_refund"], 90.0)

    # -- Revisión independiente de C1 --------------------------------------
    def test_el_mas_barato_es_el_que_elige_el_motor(self):
        """`cheapest` solo entre los productos que permite el premio: la media
        es más barata, pero el premio es de camisas."""
        self._programa("Más barato camisas", {
            "reward_type": "discount", "discount": 50, "discount_mode": "percent",
            "discount_applicability": "cheapest",
            "discount_product_ids": [(6, 0, self.camisa.ids)]})
        pedido = self._cobrar(self._pedido((self.camisa, 1), (self.media, 1)))
        self.assertAlmostEqual(pedido.amount_total, 100.0, msg="50 % de la camisa")
        datos = self.app.get_return_data(pedido.id, session_id=self.sesion.id)
        filas = {f["id"]: f["unit_refund"] for f in datos["lines"]}
        self.assertAlmostEqual(filas[self._linea(pedido, self.media).id], 50.0)
        self.assertAlmostEqual(filas[self._linea(pedido, self.camisa).id], 50.0)
        media, _h = self._procesar(pedido, [(self._linea(pedido, self.media), 1)])
        self.assertAlmostEqual(-media.amount_total, 50.0, msg="la media vuelve entera")
        camisa, _h = self._procesar(pedido, [(self._linea(pedido, self.camisa), 1)])
        self.assertAlmostEqual(-camisa.amount_total, 50.0, msg="la camisa, lo que se pagó")

    def test_tope_del_regalo_con_iva_no_incluido(self):
        """Paga con IVA 10 no incluido, regalo con IVA 22 no incluido: el
        descuento del regalo no pasa lo que se devuelve CON impuestos.

        Sobre el cálculo (`_loyalty_return_extra_vals`) y sin cobrar: con IVA
        no incluido la venta con promoción no se cierra (el control de B
        compara el total del pedido con el de la venta; ver el reporte 068).
        """
        iva10 = self.env["account.tax"].create({
            "name": "IVA 10 excl C1", "amount": 10.0, "type_tax_use": "sale",
            "company_id": self.company.id, "price_include_override": "tax_excluded"})
        iva22 = self.env["account.tax"].create({
            "name": "IVA 22 excl C1", "amount": 22.0, "type_tax_use": "sale",
            "company_id": self.company.id, "price_include_override": "tax_excluded"})
        paga = self._producto("Paga 10 excl C1", 50.0, iva10)
        regalo = self._producto("Regalo 22 excl C1", 200.0, iva22)
        self._dos_por_uno(paga)
        self.env["loyalty.reward"].search(
            [("program_id.name", "=", "2x1 " + paga.name)]).reward_product_id = regalo
        pedido = self._pedido((paga, 2)).sudo()
        self.assertTrue(pedido.line_ids.filtered("loyalty_reward_id"), "el regalo está")
        extra = pedido._loyalty_return_extra_vals(
            [{"line_id": self._linea(pedido, paga).id, "quantity": 1}])
        (deduccion,) = [v for v in extra if v.get("loyalty_gift_deduction")]
        con_iva = pedido._loyalty_amount_with_taxes(
            -deduccion["price_unit"], 1.0, iva22, regalo)
        self.assertAlmostEqual(con_iva, 55.0, places=2,
                               msg="se descuenta lo que se devuelve con IVA (55), no más")
        self.assertLessEqual(con_iva, 55.0)

    def test_el_cambio_no_descuenta_el_regalo_en_silencio(self):
        self._dos_por_uno(self.media)
        pedido = self._cobrar(self._pedido((self.media, 2)))
        specs = [{"line_id": self._linea(pedido, self.media).id, "quantity": 1}]
        # Contraprueba, antes del cambio: la misma devolución sola sí lo descuenta.
        previa = self.app.preview_refund_split(pedido.id, specs, session_id=self.sesion.id)
        self.assertTrue(previa["notices"])
        res = self.app.prepare_exchange(
            pedido.id, specs, [{"product_id": self.camisa.id, "quantity": 1}],
            session_id=self.sesion.id)
        cambio = self.env["pos_backend.order"].sudo().browse(res["order_id"])
        self.assertFalse(cambio.line_ids.filtered("loyalty_gift_deduction"))

    def test_completar_el_egreso_no_repite_el_aviso(self):
        self._dos_por_uno(self.media)
        pedido = self._cobrar(self._pedido((self.media, 3)))
        devolucion = pedido.with_user(self.user_a).action_create_return(
            [{"line_id": self._linea(pedido, self.media).id, "quantity": 2}],
            session_id=self.sesion.id)
        self.assertTrue(devolucion.line_ids.filtered("loyalty_gift_deduction"))
        devolucion.sudo().return_request_uid = "uid-loyalty-aviso"
        pedido.with_user(self.user_a)._return_merchandise(devolucion)
        devolucion._create_return_invoice()
        datos = self.app.preview_refund_completion(devolucion.id)
        self.assertFalse(datos.get("notices"), "ya no se puede devolver el regalo")

    def test_un_supervisor_edita_una_linea_con_un_programa_activo(self):
        """Lo que pos_backend deja escribir no revienta por la promoción: un
        supervisor de otra caja del local edita el borrador y el recálculo
        corre. Desde la decisión 99 (3a) quien escribe una línea ve todas las
        del pedido (las reglas de línea son por pedido)."""
        self._porcentaje("Auto 10", 10)
        pedido = self._pedido((self.camisa, 1), (self.media, 1))
        linea = self._linea(pedido, self.camisa)
        linea.with_user(self.supervisor.user_id).write({"quantity": 2})
        self.assertEqual(linea.quantity, 2)
        self.assertAlmostEqual(pedido.amount_total, 225.0, msg="y el 10 % se recalculó")
