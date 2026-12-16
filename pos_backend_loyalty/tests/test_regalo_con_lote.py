"""Decisión 98, segundo punto: un regalo con lote se entrega con su lote.

El producto del premio es trazado por lote. La línea del premio no se edita a
mano (la rehace la promoción), pero el lote es un detalle de la entrega, no
de lo que se vende: el botón «Lote» de la línea tiene que andar, el cobro lo
exige como en cualquier línea trazada y el remito lo baja.
"""
from odoo.exceptions import UserError
from odoo.tests import tagged

from . import test_venta
from .common import LoyaltyBase


@tagged("post_install", "-at_install")
class TestRegaloConLote(LoyaltyBase):

    _cobrar = test_venta.TestVenta._cobrar

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.linterna = cls.env["product.product"].create({
            "name": "Linterna con lote B2", "list_price": 30.0, "sale_ok": True,
            "is_storable": True, "tracking": "lot", "invoice_policy": "order",
            "taxes_id": [(5, 0, 0)]})
        almacen = cls.env["stock.warehouse"].search(
            [("company_id", "=", cls.company.id)], limit=1)
        cls.lote = cls.env["stock.lot"].create(
            {"name": "LIN-98", "product_id": cls.linterna.id})
        cls.env["stock.quant"].with_context(inventory_mode=True).create({
            "product_id": cls.linterna.id, "location_id": almacen.lot_stock_id.id,
            "lot_id": cls.lote.id, "inventory_quantity": 5,
        }).action_apply_inventory()

    def setUp(self):
        super().setUp()
        self.sesion = self._abrir(self.caja_a, self.user_a)
        self.app = self.env["pos_backend.app"].with_user(self.user_a)
        self._programa("Linterna de regalo B2", {
            "reward_type": "product", "reward_product_id": self.linterna.id,
            "reward_product_qty": 1, "description": "Una linterna"})

    def _regalo(self, pedido):
        regalo = self._premios(pedido).filtered(lambda l: l.product_id == self.linterna)
        self.assertEqual(len(regalo), 1)
        return regalo

    def test_el_regalo_pide_lote_y_el_boton_lo_guarda(self):
        pedido = self._pedido((self.camisa, 1))
        regalo = self._regalo(pedido)
        datos = self.app.get_order_data(pedido.id)
        fila = next(l for l in datos["lines"] if l["id"] == regalo.id)
        self.assertTrue(fila["requires_lot"], "la pantalla muestra el botón «Lote»")
        self.assertFalse(fila["lots_ok"])
        # El botón «Lote» de la línea, por el camino real.
        datos = self.app.set_line_lots(pedido.id, regalo.id,
                                       [{"lot_id": self.lote.id, "quantity": 1}])
        fila = next(l for l in datos["lines"] if l["id"] == regalo.id)
        self.assertTrue(fila["lots_ok"])

    def test_el_lote_sobrevive_si_se_agrega_un_producto(self):
        """Elegido el lote, el ticket sigue cambiando: la línea del premio no
        se rehace si el premio es el mismo, y el lote se queda."""
        pedido = self._pedido((self.camisa, 1))
        regalo = self._regalo(pedido)
        self.app.set_line_lots(pedido.id, regalo.id, [{"lot_id": self.lote.id, "quantity": 1}])
        self.env["pos_backend.order.line"].with_user(self.user_a).create({
            "order_id": pedido.id, "product_id": self.media.id, "quantity": 1,
            "price_unit": self.media.lst_price})
        regalo = self._regalo(pedido)
        self.assertTrue(regalo.lots_ok, "agregar otro producto no borró el lote del regalo")

    def test_el_lote_sobrevive_si_cambia_otra_linea_de_premio(self):
        """Revisión de la decisión 98, punto 3: con un 10 % además del regalo,
        subir la camisa cambia el importe del 10 %. Antes se rehacían TODAS
        las líneas de premio y la linterna perdía el lote."""
        self._porcentaje("Auto 10 Lote 98", 10)
        pedido = self._pedido((self.camisa, 1))
        regalo = self._regalo(pedido)
        self.app.set_line_lots(pedido.id, regalo.id, [{"lot_id": self.lote.id, "quantity": 1}])
        descuento_antes = self._premios(pedido) - regalo
        pedido.line_ids.filtered(lambda l: l.product_id == self.camisa).with_user(
            self.user_a).write({"quantity": 2})
        self.assertNotEqual((self._premios(pedido) - regalo).ids, descuento_antes.ids,
                            "el 10 % se rehízo")
        self.assertTrue(regalo.exists(), "la línea del regalo es la misma")
        self.assertTrue(regalo.lots_ok)
        self.assertEqual(regalo.lot_line_ids.lot_id, self.lote)

    def test_sin_lote_el_regalo_no_se_entrega(self):
        """Contraprueba: el regalo sin lote frena ya al mandar a cobrar."""
        pedido = self._pedido((self.camisa, 1))
        self._regalo(pedido)
        with self.assertRaisesRegex(UserError, "no se puede mandar a cobrar: Elegí el lote de: Linterna con lote B2"):
            self._cobrar(pedido)

    def test_el_remito_lleva_el_lote_del_regalo(self):
        pedido = self._pedido((self.camisa, 1))
        regalo = self._regalo(pedido)
        self.app.set_line_lots(pedido.id, regalo.id, [{"lot_id": self.lote.id, "quantity": 1}])
        venta, factura = self._cobrar(pedido)
        self.assertAlmostEqual(factura.amount_total, 100.0, msg="el regalo va en cero")
        movimientos = pedido.sudo().picking_ids.filtered(
            lambda p: p.state == "done").move_ids.move_line_ids.filtered(
            lambda m: m.product_id == self.linterna)
        self.assertEqual(movimientos.lot_id, self.lote)
        self.assertAlmostEqual(sum(movimientos.mapped("quantity")), 1.0)
