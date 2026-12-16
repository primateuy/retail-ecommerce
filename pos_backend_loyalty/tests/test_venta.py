"""Bloque 4: la venta real, la factura y el control de §3.5.

Por la ruta de datos (pedido → cobro → finalizar → sale.order → factura), en
el diario de ventas aislado de T8Base: NO se emite ningún CFE.
"""
from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import LoyaltyBase


@tagged("post_install", "-at_install")
class TestVenta(LoyaltyBase):

    def setUp(self):
        super().setUp()
        self.sesion = self._abrir(self.caja_a, self.user_a)

    def _cobrar(self, pedido):
        app = self.env["pos_backend.app"].with_user(self.user_a)
        pedido.with_user(self.user_a).action_send_to_collect()
        pedido.with_user(self.user_a).action_take()
        app.get_payment_screen_data(pedido.id)
        app.add_payment_line(pedido.id, self.efectivo_a.id, pedido.amount_total)
        app.finalize_order(pedido.id)
        self.assertEqual(pedido.state, "finalizado")
        return pedido.sudo().sale_order_id, pedido.sudo().invoice_ids.filtered(
            lambda m: m.move_type == "out_invoice")

    def test_la_factura_da_lo_cobrado(self):
        self._porcentaje("Auto 10", 10)
        pedido = self._pedido((self.p22, 1), (self.p10, 2))
        cobrado = pedido.amount_total
        venta, factura = self._cobrar(pedido)
        self.assertAlmostEqual(cobrado, (122.0 + 220.0) * 0.9)
        self.assertAlmostEqual(venta.amount_total, cobrado)
        self.assertAlmostEqual(factura.amount_total, cobrado)
        premios = venta.order_line.filtered("reward_id")
        self.assertEqual(len(premios), 2, "una por grupo de impuestos, como en Ventas")
        self.assertEqual(premios.pos_backend_order_line_id, self._premios(pedido))
        self.assertEqual(factura.invoice_line_ids.filtered(
            lambda l: l.price_subtotal < 0).tax_ids, self.iva22 | self.iva10)

    def test_con_iva_no_incluido_la_venta_cierra_y_la_factura_da_lo_cobrado(self):
        """C3 (070-respuesta): con un impuesto NO incluido en el precio, lo
        cobrado tiene IVA y la venta también; el control compara los dos
        totales con impuestos (antes comparaba la suma sin IVA de las líneas
        contra el total con IVA de la venta y frenaba toda venta con
        promoción)."""
        iva_aparte = self.env["account.tax"].create({
            "name": "IVA 22 aparte C3", "amount": 22.0, "type_tax_use": "sale",
            "company_id": self.company.id, "price_include_override": "tax_excluded"})
        producto = self._producto("Producto IVA aparte C3", 100.0, iva_aparte)
        self._porcentaje("Auto 10 C3", 10)
        pedido = self._pedido((producto, 2))
        cobrado = pedido.amount_total
        self.assertAlmostEqual(cobrado, 200.0 * 0.9 * 1.22, places=2)
        venta, factura = self._cobrar(pedido)
        self.assertAlmostEqual(venta.amount_total, cobrado, places=2)
        self.assertAlmostEqual(factura.amount_total, cobrado, places=2)
        self.assertAlmostEqual(factura.amount_tax, 200.0 * 0.9 * 0.22, places=2)

    def test_con_iva_no_incluido_el_control_sigue_frenando(self):
        """La otra mitad del arreglo de C3: con IVA no incluido, si la
        promoción deja de valer entre el cobro y el cierre, la venta daría
        más y se frena igual (revisión de C3, punto 4)."""
        iva_aparte = self.env["account.tax"].create({
            "name": "IVA 22 aparte C3b", "amount": 22.0, "type_tax_use": "sale",
            "company_id": self.company.id, "price_include_override": "tax_excluded"})
        producto = self._producto("Producto IVA aparte C3b", 100.0, iva_aparte)
        programa = self._porcentaje("Auto 10 C3b", 10)
        pedido = self._pedido((producto, 1))
        self.assertAlmostEqual(pedido.amount_total, 109.80, places=2)
        app = self.env["pos_backend.app"].with_user(self.user_a)
        pedido.with_user(self.user_a).action_send_to_collect()
        pedido.with_user(self.user_a).action_take()
        app.get_payment_screen_data(pedido.id)
        app.add_payment_line(pedido.id, self.efectivo_a.id, pedido.amount_total)
        programa.active = False
        with self.assertRaisesRegex(
                UserError, r"se cobró 109[.,]80\W.* daría 122[.,]00\W.*ya no vale: Auto 10 C3b"):
            app.finalize_order(pedido.id)
        self.assertNotEqual(pedido.state, "finalizado")

    def test_dos_por_uno_en_dolares_el_regalo_sale_en_cero_hasta_la_factura(self):
        """El «0,74» de B (C3): en el spike, el regalo de una lista en dólares
        mostraba 0,74, que es $ 30 de lista / 40,61, el precio UNITARIO del
        regalo convertido, no lo cobrado. Acá, de punta a punta: el regalo
        lleva el precio de lista en dólares, descuento 100 % y total cero, en
        el pedido, en la venta y en la factura; y se cobra solo la paga."""
        from odoo.addons.pos_backend.tests.test_pos_backend_t8_egreso import TC_DOLAR
        self._dos_por_uno(self.media)
        precio = round(50.0 / TC_DOLAR, 2)
        pedido = self._pedido((self.media, 2, precio), lista=self.lista_usd)
        regalo = self._premios(pedido)
        self.assertAlmostEqual(regalo.price_unit, 50.0 / TC_DOLAR, places=2,
                               msg="el precio de lista en dólares, no en pesos")
        self.assertEqual(regalo.discount, 100.0)
        self.assertAlmostEqual(regalo.price_total, 0.0)
        cobrado = pedido.amount_total
        self.assertAlmostEqual(cobrado, 2 * precio, places=2)
        app = self.env["pos_backend.app"].with_user(self.user_a)
        pedido.with_user(self.user_a).action_send_to_collect()
        pedido.with_user(self.user_a).action_take()
        app.get_payment_screen_data(pedido.id)
        app.add_payment_line(pedido.id, self.efectivo_usd.id, cobrado)
        app.finalize_order(pedido.id)
        self.assertEqual(pedido.state, "finalizado")
        venta = pedido.sudo().sale_order_id
        factura = pedido.sudo().invoice_ids.filtered(lambda m: m.move_type == "out_invoice")
        self.assertEqual(factura.currency_id, self.usd)
        self.assertAlmostEqual(factura.amount_total, cobrado, places=2)
        en_venta = venta.order_line.filtered("reward_id")
        self.assertAlmostEqual(en_venta.price_subtotal, 0.0)
        en_factura = factura.invoice_line_ids.filtered(lambda l: l.discount == 100.0)
        self.assertEqual((en_factura.product_id, en_factura.quantity), (self.media, 1.0))
        self.assertAlmostEqual(en_factura.price_subtotal, 0.0)
        self.assertAlmostEqual(en_factura.price_unit, 50.0 / TC_DOLAR, places=2)

    def test_un_programa_solo_de_ventas_no_entra_al_confirmar(self):
        self._porcentaje("Solo Ventas", 50, pos_backend_ok=False, sale_ok=True)
        self._porcentaje("Auto 10", 10)
        pedido = self._pedido((self.camisa, 1))
        venta, factura = self._cobrar(pedido)
        self.assertEqual(venta.order_line.reward_id.program_id.name, "Auto 10")
        self.assertAlmostEqual(factura.amount_total, 90.0)

    def test_el_uso_queda_contado(self):
        programa = self._con_codigo("Limitado", "B2-LIM", 15, limit_usage=True, max_usage=1)
        pedido = self._pedido((self.camisa, 1))
        self.assertEqual(pedido.with_user(self.user_a).loyalty_add_code("B2-LIM"), {})
        venta, factura = self._cobrar(pedido)
        self.assertAlmostEqual(factura.amount_total, 85.0)
        programa.invalidate_recordset()
        self.assertEqual(programa.total_order_count, 1)
        self.assertIn(programa.rule_ids, venta.code_enabled_rule_ids)
        otro = self._pedido((self.camisa, 1))
        self.assertTrue(otro.with_user(self.user_a).loyalty_add_code("B2-LIM").get("error"))

    def test_el_cupon_se_consume(self):
        programa = self._porcentaje("Cupones B2", 20, program_type="coupons",
                                    trigger="with_code")
        cupon = self.env["loyalty.card"].create(
            {"program_id": programa.id, "code": "CUPON-B2", "points": 1})
        pedido = self._pedido((self.camisa, 1))
        pedido.with_user(self.user_a).loyalty_add_code("CUPON-B2")
        venta, factura = self._cobrar(pedido)
        self.assertAlmostEqual(factura.amount_total, 80.0)
        self.assertEqual(venta.order_line.coupon_id, cupon)
        self.assertEqual(cupon.points, 0.0)

    def test_dos_por_uno_el_regalo_se_entrega_y_se_factura_en_cero(self):
        self._dos_por_uno(self.media)
        pedido = self._pedido((self.media, 2))
        venta, factura = self._cobrar(pedido)
        self.assertAlmostEqual(factura.amount_total, 100.0)
        regalo = factura.invoice_line_ids.filtered(lambda l: l.discount == 100.0)
        self.assertEqual((regalo.product_id, regalo.quantity, regalo.price_subtotal),
                         (self.media, 1.0, 0.0))
        self.assertAlmostEqual(regalo.price_unit, 50.0)
        entregado = sum(venta.picking_ids.move_ids.filtered(
            lambda m: m.product_id == self.media).mapped("product_uom_qty"))
        self.assertEqual(entregado, 3.0, "las dos pagas y el regalo salen del depósito")

    def test_el_cupon_que_uso_otra_caja_frena_el_cierre(self):
        """Dos pedidos con el mismo cupón de un uso, calculados antes de que
        el primero cierre (es lo que queda después de que la base serializa
        dos cierres a la vez). El segundo cobra con descuento y la venta ya
        no lo tendría: se frena y no se asienta nada."""
        programa = self._porcentaje("Cupones B2", 20, program_type="coupons",
                                    trigger="with_code")
        self.env["loyalty.card"].create(
            {"program_id": programa.id, "code": "CUPON-B2", "points": 1})
        primero = self._pedido((self.camisa, 1))
        segundo = self._pedido((self.camisa, 1))
        primero.with_user(self.user_a).loyalty_add_code("CUPON-B2")
        segundo.with_user(self.user_a).loyalty_add_code("CUPON-B2")
        self.assertAlmostEqual(segundo.amount_total, 80.0)
        self._cobrar(primero)
        app = self.env["pos_backend.app"].with_user(self.user_a)
        segundo.with_user(self.user_a).action_send_to_collect()
        segundo.with_user(self.user_a).action_take()
        # El cajero ya había abierto el cobro: el congelado lo vio antes.
        app.add_payment_line(segundo.id, self.efectivo_a.id, 80.0)
        # assertRaisesRegex NO abre savepoint (el assertRaises de Odoo sí):
        # lo que se mira después es lo que la transacción tenía al frenar.
        # La llamada real la revierte entera; lo que importa es que antes de
        # frenar no se haya hecho nada de lo que tiene efectos: ni pagos ni
        # factura (que emitiría), ni remito, ni el aviso al cliente.
        def contar():
            self.env.flush_all()
            return {modelo: self.env[modelo].sudo().search_count([])
                    for modelo in ("account.move", "account.payment", "stock.picking",
                                   "mail.mail", "loyalty.history")}
        antes = contar()
        with self.assertRaisesRegex(
                UserError, r"se cobró 80[.,]00\W.* daría 100[.,]00\W.*ya no vale: Cupones B2"):
            app.finalize_order(segundo.id)
        self.assertEqual(contar(), antes)
        self.assertEqual(self.env["sale.order"].search([], order="id desc", limit=1).state,
                         "draft", "frenó antes de confirmar")
        self.assertNotEqual(segundo.state, "finalizado")

    def test_al_cerrar_se_traban_y_tocan_solo_los_programas_limitados(self):
        """La prueba con dos conexiones está en tools/concurrencia_limite_usos.py
        (una transacción de test no ve lo de otra). Acá: qué filas se traban."""
        limitado = self._porcentaje("Auto limitado", 10, limit_usage=True, max_usage=5)
        self._con_codigo("Código limitado", "B2-LIM", 5, limit_usage=True, max_usage=5)
        self._dos_por_uno(self.media)  # sin límite: no se traba
        pedido = self._pedido((self.camisa, 1), (self.media, 2))
        pedido.with_user(self.user_a).loyalty_add_code("B2-LIM")
        codigo = self.env["loyalty.rule"].search([("code", "=", "B2-LIM")]).program_id
        vistas = []
        original = type(self.env.cr).execute

        def espia(cr, query, params=None, log_exceptions=True):
            texto = str(getattr(query, "code", query))
            if "loyalty_program" in texto and ("FOR UPDATE NOWAIT" in texto
                                               or texto.startswith("UPDATE")):
                vistas.append((texto.split()[0], set(params[0])))
            return original(cr, query, params, log_exceptions)

        from unittest.mock import patch
        with patch.object(type(self.env.cr), "execute", espia):
            pedido._loyalty_lock_limited_programs()
        esperados = {limitado.id, codigo.id}
        self.assertEqual(vistas, [("SELECT", esperados), ("UPDATE", esperados)])
