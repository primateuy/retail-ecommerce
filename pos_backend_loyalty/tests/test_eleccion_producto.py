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
        # Cambia de opinión: el producto nuevo reemplaza al anterior, no se suma.
        pedido.loyalty_pending = json.dumps([{
            "program_id": premio.program_id.id, "program": premio.program_id.name,
            "rewards": [], "reward_id": premio.id, "reward": premio.description,
            "products": [{"id": p.id, "name": p.display_name}
                         for p in self.media | self.gorro]}])
        self._elegir(pedido, premio, self.media)
        self.assertEqual(self._premios(pedido).product_id, self.media)
        self.assertEqual(json.loads(pedido.loyalty_choices), [[premio.id, self.media.id]])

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
