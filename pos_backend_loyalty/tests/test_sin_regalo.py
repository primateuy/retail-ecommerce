"""Decisión 98: «Sin regalo».

El cliente no quiere el premio que la promoción le ofrece para elegir. El
cajero lo dice con un botón más del recuadro: la venta sigue sin ese premio
y sin pendiente, queda en el pedido quién lo eligió, y se puede volver atrás
con «Cambiar».
"""
import json

from odoo.exceptions import UserError
from odoo.tests import tagged

from ..models.pos_backend_order import CTX_INTERNO
from . import test_venta
from .test_eleccion_producto import _RegaloAElegir


@tagged("post_install", "-at_install")
class TestSinRegalo(_RegaloAElegir):

    def setUp(self):
        super().setUp()
        self.app = self.env["pos_backend.app"].with_user(self.user_a)

    def test_sin_regalo_no_aplica_ni_deja_pendiente_y_dice_quien(self):
        premio = self._regalo_a_elegir()
        pedido = self._pedido((self.camisa, 1))
        self.assertTrue(pedido._loyalty_get_pending(), "arranca ofreciendo elegir")
        empleado = self.user_a.sudo().pos_backend_active_employee_id

        datos = self.app.loyalty_decline_reward(pedido.id, premio.program_id.id)["order"]

        self.assertFalse(self._premios(pedido))
        self.assertFalse(pedido._loyalty_get_pending())
        self.assertFalse(pedido._loyalty_get_changeable())
        self.assertAlmostEqual(pedido.amount_total, 100.0)
        declinado, = pedido._loyalty_get_declined()
        self.assertEqual(declinado["program_id"], premio.program_id.id)
        self.assertEqual(declinado["user_id"], self.user_a.id)
        self.assertEqual(declinado["employee_id"], empleado.id or False)
        self.assertTrue(declinado["date"])
        self.assertTrue(declinado["active"])
        # La pantalla lo recibe, y el formulario del pedido lo muestra.
        self.assertEqual([d["program_id"] for d in datos["loyalty"]["declined"]],
                         [premio.program_id.id])
        self.assertIn("sin regalo", pedido.loyalty_declined_summary)
        self.assertIn(empleado.name or self.user_a.name, pedido.loyalty_declined_summary)

    def test_cambiar_vuelve_a_ofrecer_y_elegir_deshace_el_sin_regalo(self):
        premio = self._regalo_a_elegir()
        pedido = self._pedido((self.camisa, 1))
        self.app.loyalty_decline_reward(pedido.id, premio.program_id.id)
        # «Cambiar»: el recuadro vuelve, con sus opciones.
        self.app.loyalty_undo_decline(pedido.id, premio.program_id.id)
        self.assertFalse(pedido._loyalty_get_declined())
        self.assertEqual(pedido._loyalty_get_pending()[0]["reward_id"], premio.id)
        # Elige un regalo, y después decide que no: el regalo se va.
        self._elegir(pedido, premio, self.gorro)
        self.assertEqual(self._premios(pedido).product_id, self.gorro)
        self.app.loyalty_decline_reward(pedido.id, premio.program_id.id)
        self.assertFalse(self._premios(pedido))
        self.assertEqual(json.loads(pedido.loyalty_choices), [],
                         "lo elegido antes en ese programa deja de contar")
        # Y otra vez al regalo, desde «Cambiar» de la línea: elegir saca el
        # «Sin regalo».
        self.app.loyalty_undo_decline(pedido.id, premio.program_id.id)
        self._elegir(pedido, premio, self.media)
        self.assertEqual(self._premios(pedido).product_id, self.media)
        self.assertFalse(pedido._loyalty_get_declined())

    def test_con_sin_regalo_el_producto_no_se_elige_sin_pasar_por_cambiar(self):
        """Con «Sin regalo» el programa no ofrece nada: elegir un producto
        directo (una pantalla vieja, un doble clic) no lo saltea."""
        premio = self._regalo_a_elegir()
        pedido = self._pedido((self.camisa, 1))
        self.app.loyalty_decline_reward(pedido.id, premio.program_id.id)
        with self.assertRaisesRegex(UserError, "no está entre los que ofrece"):
            self._elegir(pedido, premio, self.gorro)

    def test_no_sirve_para_sacar_un_premio_que_no_se_elige(self):
        """Un 2x1 de un solo regalo se aplica solo: «Sin regalo» no es una
        forma de sacarlo en silencio."""
        programa = self._dos_por_uno(self.camisa)
        pedido = self._pedido((self.camisa, 2))
        self.assertTrue(self._premios(pedido))
        with self.assertRaisesRegex(UserError, "no está ofreciendo un premio para elegir"):
            self.app.loyalty_decline_reward(pedido.id, programa.id)

    def test_por_rpc_directo_no_se_escribe_la_eleccion(self):
        """Revisión de la decisión 98: el campo es el registro de quién eligió
        y lo que el motor respeta. Ni con el contexto interno (que viaja por
        RPC) un cajero lo escribe directo."""
        programa = self._dos_por_uno(self.camisa)
        pedido = self._pedido((self.camisa, 2))
        falso = json.dumps([{"program_id": programa.id, "program": programa.name,
                             "employee": "Otro", "user_id": 1, "date": "2026-01-01 00:00:00"}])
        for contexto in ({}, {CTX_INTERNO: True}):
            with self.subTest(contexto=contexto):
                with self.assertRaisesRegex(UserError, "se cambian desde la pantalla de venta"):
                    pedido.with_user(self.user_a).with_context(**contexto).write(
                        {"loyalty_declined": falso})
                with self.assertRaisesRegex(UserError, "se cambian desde la pantalla de venta"):
                    pedido.with_user(self.user_a).with_context(**contexto).write(
                        {"loyalty_choices": "[]"})

    def test_si_deja_de_ofrecer_elegir_el_premio_se_aplica_solo(self):
        """Revisión de la decisión 98, punto 5: el programa ofrecía dos
        premios y se eligió «Sin regalo»; con menos unidades queda uno solo
        y se aplica solo, como siempre: el «Sin regalo» no lo saca."""
        programa = self._programa("Uno o dos 98", {
            "reward_type": "discount", "discount": 10, "discount_mode": "percent",
            "discount_applicability": "order", "required_points": 1,
            "description": "10 % en la compra"}, {
            "reward_point_mode": "unit", "reward_point_amount": 1,
            "product_ids": [(6, 0, self.camisa.ids)]})
        self.env["loyalty.reward"].create({
            "program_id": programa.id, "reward_type": "product",
            "reward_product_id": self.media.id, "reward_product_qty": 1,
            "required_points": 2, "description": "Una media"})
        pedido = self._pedido((self.camisa, 2))
        self.assertEqual(pedido._loyalty_get_pending()[0]["program_id"], programa.id)
        self.app.loyalty_decline_reward(pedido.id, programa.id)
        self.assertFalse(self._premios(pedido))
        pedido.line_ids.filtered(lambda l: l.product_id == self.camisa).with_user(
            self.user_a).write({"quantity": 1, "qty_to_deliver": 1})
        self.assertEqual(self._premios(pedido).sudo().loyalty_reward_id.description, "10 % en la compra")
        self.assertFalse(self.app.get_order_data(pedido.id)["loyalty"]["declined"])
        self.assertIn("no aplicó", pedido.loyalty_declined_summary)

    def test_si_el_programa_deja_de_corresponder_no_se_muestra(self):
        premio = self._regalo_a_elegir()
        pedido = self._pedido((self.camisa, 1))
        self.app.loyalty_decline_reward(pedido.id, premio.program_id.id)
        # Ahora pide un mínimo que el ticket no alcanza.
        premio.program_id.rule_ids.minimum_amount = 1000.0
        pedido._loyalty_recompute(force=True)
        self.assertEqual(self.app.get_order_data(pedido.id)["loyalty"]["declined"], [])
        self.assertFalse(pedido._loyalty_get_declined()[0]["active"], "se guarda igual")
        # Y si vuelve a corresponder, la elección sigue en pie.
        premio.program_id.rule_ids.minimum_amount = 0.0
        pedido._loyalty_recompute(force=True)
        self.assertTrue(pedido._loyalty_get_declined()[0]["active"])
        self.assertFalse(pedido._loyalty_get_pending())
        self.assertFalse(self._premios(pedido))

    def test_la_elegida_se_respeta_aunque_cambie_el_ticket(self):
        premio = self._regalo_a_elegir()
        pedido = self._pedido((self.camisa, 1))
        self.app.loyalty_decline_reward(pedido.id, premio.program_id.id)
        self.env["pos_backend.order.line"].create({
            "order_id": pedido.id, "product_id": self.camisa.id, "quantity": 1.0})
        pedido._loyalty_recompute(force=True)
        self.assertFalse(self._premios(pedido))
        self.assertFalse(pedido._loyalty_get_pending())


@tagged("post_install", "-at_install")
class TestSinRegaloVenta(_RegaloAElegir):
    """La venta real corre el motor con el «Sin regalo»: no lleva el premio,
    el cobro no lo frena como pendiente y el control del cierre cierra."""

    _cobrar = test_venta.TestVenta._cobrar

    def setUp(self):
        super().setUp()
        self.sesion = self._abrir(self.caja_a, self.user_a)

    def test_la_factura_no_lleva_el_regalo_y_el_cierre_cierra(self):
        premio = self._regalo_a_elegir()
        pedido = self._pedido((self.camisa, 1))
        self.env["pos_backend.app"].with_user(self.user_a).loyalty_decline_reward(
            pedido.id, premio.program_id.id)
        venta, factura = self._cobrar(pedido)
        self.assertFalse(venta.order_line.filtered("reward_id"))
        self.assertFalse(factura.invoice_line_ids.filtered(
            lambda l: l.product_id in (self.media | self.gorro)))
        self.assertAlmostEqual(factura.amount_total, 100.0)
        self.assertEqual(pedido.state, "finalizado")
        self.assertTrue(pedido.loyalty_declined, "queda en el pedido")

    def test_con_otra_promocion_el_motor_corre_y_el_cierre_cierra(self):
        """Revisión de la decisión 98, punto 1: con otro programa aplicado el
        motor SÍ corre sobre la venta real con la elección guardada, y el
        control del cierre compara: la venta da lo cobrado, sin el regalo."""
        premio = self._regalo_a_elegir()
        self._porcentaje("Auto 10 98", 10)
        pedido = self._pedido((self.camisa, 1))
        self.env["pos_backend.app"].with_user(self.user_a).loyalty_decline_reward(
            pedido.id, premio.program_id.id)
        self.assertAlmostEqual(pedido.amount_total, 90.0)
        venta, factura = self._cobrar(pedido)
        self.assertEqual(venta.order_line.filtered("reward_id").reward_id.reward_type, "discount")
        self.assertFalse(venta.order_line.filtered(
            lambda l: l.product_id in (self.media | self.gorro)))
        self.assertAlmostEqual(factura.amount_total, 90.0)

    def test_contraprueba_sin_elegir_no_se_cobra(self):
        """Lo mismo sin «Sin regalo»: el cobro frena por el premio pendiente.
        Es lo que el «Sin regalo» destraba."""
        self._regalo_a_elegir()
        pedido = self._pedido((self.camisa, 1))
        with self.assertRaisesRegex(UserError, "Falta elegir el premio"):
            self._cobrar(pedido)

    def test_devolver_una_venta_con_sin_regalo(self):
        """075: la devolución de una venta con «Sin regalo» devuelve lo cobrado,
        sin líneas de premio que no existieron."""
        premio = self._regalo_a_elegir()
        pedido = self._pedido((self.camisa, 1))
        app = self.env["pos_backend.app"].with_user(self.user_a)
        app.loyalty_decline_reward(pedido.id, premio.program_id.id)
        self._cobrar(pedido)
        linea = pedido.line_ids.filtered(lambda l: l.product_id == self.camisa)
        hecho = app.process_return(
            pedido.id, [{"line_id": linea.id, "quantity": 1}], session_id=self.sesion.id)
        devolucion = self.env["pos_backend.order"].sudo().browse(hecho["order"]["id"])
        self.assertAlmostEqual(devolucion.amount_total, -100.0)
        self.assertFalse(devolucion.line_ids.filtered("loyalty_reward_id"))
        nota = devolucion.invoice_ids.filtered(lambda m: m.move_type == "out_refund")
        self.assertAlmostEqual(nota.amount_total, 100.0)

    def test_un_codigo_con_varios_premios_declinado(self):
        """075: un código que ofrece elegir entre dos premios se puede declinar:
        no aplica ninguno, el cobro no frena y la venta es por el total."""
        programa = self._programa("Código varios 98", {
            "reward_type": "discount", "discount": 10, "discount_mode": "percent",
            "discount_applicability": "order"},
            {"mode": "with_code", "code": "B2-VARIOS"},
            program_type="promo_code", trigger="with_code")
        programa.reward_ids = [(0, 0, {
            "reward_type": "product", "reward_product_id": self.media.id,
            "reward_product_qty": 1})]
        self.assertEqual(len(programa.reward_ids), 2)
        pedido = self._pedido((self.camisa, 1))
        self.assertEqual(pedido.with_user(self.user_a).loyalty_add_code("B2-VARIOS"), {})
        pendientes = pedido._loyalty_get_pending()
        self.assertEqual([p["program_id"] for p in pendientes], [programa.id])
        self.env["pos_backend.app"].with_user(self.user_a).loyalty_decline_reward(
            pedido.id, programa.id)
        self.assertFalse(pedido._loyalty_get_pending())
        self.assertFalse(pedido.line_ids.filtered("loyalty_reward_id"))
        self.assertAlmostEqual(pedido.amount_total, 100.0)
        venta, factura = self._cobrar(pedido)
        self.assertAlmostEqual(factura.amount_total, 100.0)
        self.assertFalse(venta.order_line.filtered("reward_id"))
