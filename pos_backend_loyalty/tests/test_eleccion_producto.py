"""Decisión 78, la mitad que faltaba: un premio que ofrece varios productos.

Ventas, sin el asistente, da el primero de la lista. En el POS Backend el
cajero elige: hasta que lo hace, el premio queda pendiente y no se aplica
ninguno (I37 C2, 062 punto 2).
"""
import json

from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import LoyaltyBase
from . import test_venta


class _RegaloAElegir(LoyaltyBase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.etiqueta = cls.env["product.tag"].create({"name": "Regalo a elegir B2"})
        cls.gorro = cls._producto("Gorro B2", 40.0)
        (cls.media | cls.gorro).product_tmpl_id.product_tag_ids = [(4, cls.etiqueta.id)]

    def _regalo_a_elegir(self):
        programa = self._programa("Regalo a elegir B2", {
            "reward_type": "product", "reward_product_id": self.media.id,
            "reward_product_tag_id": self.etiqueta.id, "reward_product_qty": 1,
            "description": "Un regalo"})
        self.assertEqual(programa.reward_ids.reward_product_ids, self.media | self.gorro)
        return programa.reward_ids

    def _elegir(self, pedido, premio, producto):
        self.env["pos_backend.app"].with_user(self.user_a).loyalty_choose_reward(
            pedido.id, premio.id, producto.id)


@tagged("post_install", "-at_install")
class TestEleccionProducto(_RegaloAElegir):

    def test_con_varios_productos_no_se_aplica_ninguno_hasta_elegir(self):
        premio = self._regalo_a_elegir()
        pedido = self._pedido((self.camisa, 1))
        self.assertFalse(self._premios(pedido), "no da el primero por el cajero")
        self.assertAlmostEqual(pedido.amount_total, 100.0)
        pendientes = pedido._loyalty_get_pending()
        self.assertEqual(len(pendientes), 1)
        self.assertEqual(pendientes[0]["reward_id"], premio.id)
        self.assertEqual(pendientes[0]["rewards"], [])
        self.assertEqual({p["id"] for p in pendientes[0]["products"]},
                         set((self.media | self.gorro).ids))
        # La pantalla lo recibe en el bloque del pedido.
        datos = self.env["pos_backend.app"].with_user(self.user_a).get_order_data(pedido.id)
        self.assertEqual(datos["loyalty"]["pending"], pendientes)

    def test_el_cajero_elige_el_producto_y_puede_cambiarlo(self):
        premio = self._regalo_a_elegir()
        pedido = self._pedido((self.camisa, 1))
        self._elegir(pedido, premio, self.gorro)
        regalo = self._premios(pedido)
        self.assertEqual((regalo.product_id, regalo.quantity, regalo.discount),
                         (self.gorro, 1.0, 100.0))
        self.assertFalse(pedido._loyalty_get_pending())
        self.assertEqual(json.loads(pedido.loyalty_choices), [[premio.id, self.gorro.id]])
        self.assertAlmostEqual(pedido.amount_total, 100.0, msg="el regalo va en cero")
        # Lo elegido se puede cambiar (revisión de C2, punto 2): la pantalla
        # lo recibe en «changeable», con el producto actual.
        cambiable = self.env["pos_backend.app"].with_user(self.user_a).get_order_data(
            pedido.id)["loyalty"]["changeable"]
        self.assertEqual(len(cambiable), 1)
        self.assertEqual((cambiable[0]["reward_id"], cambiable[0]["product_id"]),
                         (premio.id, self.gorro.id))
        self.assertEqual({p["id"] for p in cambiable[0]["products"]},
                         set((self.media | self.gorro).ids))
        # Cambia de opinión, por el camino real: el producto nuevo reemplaza
        # al anterior, no se suma.
        self._elegir(pedido, premio, self.media)
        self.assertEqual(self._premios(pedido).product_id, self.media)
        self.assertEqual(json.loads(pedido.loyalty_choices), [[premio.id, self.media.id]])

    def test_con_dos_premios_se_puede_volver_al_otro(self):
        """Eligió el premio de producto y después quiere el descuento: el
        programa sigue ofreciendo los dos (revisión de C2, punto 2)."""
        programa = self._programa("Dos premios C2", {
            "reward_type": "discount", "discount": 10, "discount_mode": "percent",
            "discount_applicability": "order", "description": "10 % en la compra"})
        premio = self.env["loyalty.reward"].create({
            "program_id": programa.id, "reward_type": "product",
            "reward_product_id": self.media.id, "reward_product_tag_id": self.etiqueta.id,
            "reward_product_qty": 1, "description": "Un regalo"})
        descuento = programa.reward_ids - premio
        pedido = self._pedido((self.camisa, 1))
        app = self.env["pos_backend.app"].with_user(self.user_a)
        app.loyalty_choose_reward(pedido.id, premio.id)
        self.assertEqual(pedido._loyalty_get_pending()[0]["reward_id"], premio.id)
        self._elegir(pedido, premio, self.gorro)
        self.assertEqual(self._premios(pedido).product_id, self.gorro)
        app.loyalty_choose_reward(pedido.id, descuento.id)
        self.assertEqual(self._premios(pedido).loyalty_reward_id, descuento)
        self.assertAlmostEqual(pedido.amount_total, 90.0)

    def test_no_se_cobra_con_un_premio_sin_elegir(self):
        """Revisión de C2, punto 3: cobrar lo perdería sin aviso."""
        self._regalo_a_elegir()
        sesion = self._abrir(self.caja_a, self.user_a)
        self.assertTrue(sesion)
        pedido = self._pedido((self.camisa, 1))
        pedido.with_user(self.user_a).action_send_to_collect()
        pedido.with_user(self.user_a).action_take()
        app = self.env["pos_backend.app"].with_user(self.user_a)
        app.get_payment_screen_data(pedido.id)
        with self.assertRaisesRegex(UserError, "Falta elegir el premio de «Regalo a elegir B2»"):
            app.add_payment_line(pedido.id, self.efectivo_a.id, pedido.amount_total)
        self.assertFalse(pedido.payment_line_ids)

    def test_no_se_elige_un_producto_que_el_premio_no_ofrece(self):
        premio = self._regalo_a_elegir()
        pedido = self._pedido((self.camisa, 1))
        with self.assertRaisesRegex(UserError, "no está entre los que ofrece el premio"):
            self._elegir(pedido, premio, self.p22)
        self.assertFalse(pedido.loyalty_choices)
        self.assertFalse(self._premios(pedido))

    def test_con_un_solo_producto_se_aplica_sin_preguntar(self):
        """Contraprueba del pendiente: sin etiqueta, el premio tiene un
        producto y se aplica como antes."""
        premio = self._regalo_a_elegir()
        premio.reward_product_tag_id = False
        pedido = self._pedido((self.camisa, 1))
        self.assertEqual(self._premios(pedido).product_id, self.media)
        self.assertFalse(pedido._loyalty_get_pending())


@tagged("post_install", "-at_install")
class TestEleccionProductoVenta(_RegaloAElegir):
    """La venta real corre el motor con la misma elección: la factura lleva
    el producto que eligió el cajero, no el primero."""

    _cobrar = test_venta.TestVenta._cobrar

    def setUp(self):
        super().setUp()
        self.sesion = self._abrir(self.caja_a, self.user_a)

    def test_la_factura_lleva_el_producto_elegido(self):
        premio = self._regalo_a_elegir()
        pedido = self._pedido((self.camisa, 1))
        self._elegir(pedido, premio, self.gorro)
        venta, factura = self._cobrar(pedido)
        regalo = factura.invoice_line_ids.filtered(lambda l: l.discount == 100.0)
        self.assertEqual((regalo.product_id, regalo.quantity), (self.gorro, 1.0))
        self.assertAlmostEqual(factura.amount_total, 100.0)
        self.assertEqual(venta.order_line.filtered("reward_id").product_id, self.gorro)
        self.assertEqual(
            venta.order_line.filtered("reward_id").pos_backend_order_line_id,
            self._premios(pedido))

    def test_si_el_regalo_elegido_deja_de_ofrecerse_no_se_cierra(self):
        """Revisión de C2, punto 5: entre el cobro y el cierre el Gorro sale
        del premio y queda solo la Media. La venta daría la Media (vale cero
        igual): el control mira premio Y producto y frena."""
        premio = self._regalo_a_elegir()
        pedido = self._pedido((self.camisa, 1))
        self._elegir(pedido, premio, self.gorro)
        app = self.env["pos_backend.app"].with_user(self.user_a)
        pedido.with_user(self.user_a).action_send_to_collect()
        pedido.with_user(self.user_a).action_take()
        app.get_payment_screen_data(pedido.id)
        app.add_payment_line(pedido.id, self.efectivo_a.id, pedido.amount_total)
        self.gorro.product_tmpl_id.product_tag_ids = [(3, self.etiqueta.id)]
        # reward_product_ids no se guarda ni depende de las etiquetas: en la
        # caja es otra transacción; acá se vacía el caché.
        self.env.invalidate_all()
        with self.assertRaisesRegex(UserError, "otro producto de regalo: Regalo a elegir B2"):
            app.finalize_order(pedido.id)

    def test_la_devolucion_descuenta_el_regalo_aunque_ya_no_se_ofrezca(self):
        """Revisión de C2, punto 1: eligió el Gorro, después el Gorro salió
        del premio (quedan dos: Media y Bufanda) y devuelve la camisa. El
        regalo deja de corresponder y se descuenta igual: para contar
        unidades, el motor no deja el premio pendiente."""
        premio = self._regalo_a_elegir()
        bufanda = self._producto("Bufanda B2", 60.0)
        bufanda.product_tmpl_id.product_tag_ids = [(4, self.etiqueta.id)]
        self.env.invalidate_all()
        pedido = self._pedido((self.camisa, 1))
        self._elegir(pedido, premio, self.gorro)
        self._cobrar(pedido)
        self.gorro.product_tmpl_id.product_tag_ids = [(3, self.etiqueta.id)]
        # reward_product_ids no se guarda ni depende de las etiquetas: en la
        # caja es otra transacción; acá se vacía el caché.
        self.env.invalidate_all()
        linea = pedido.line_ids.filtered(lambda l: l.product_id == self.camisa)
        devolucion = pedido.with_user(self.user_a).action_create_return(
            [{"line_id": linea.id, "quantity": 1.0}], session_id=self.sesion.id)
        descontado = devolucion.line_ids.filtered("loyalty_gift_deduction")
        self.assertAlmostEqual(-descontado.price_unit, 40.0, msg="el Gorro que se queda")
        self.assertAlmostEqual(-devolucion.amount_total, 60.0)
