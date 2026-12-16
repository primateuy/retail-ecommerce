"""Armado común de los tests del puente de promociones."""
from odoo.addons.pos_backend.tests.test_pos_backend_t8_egreso import T8Base


class LoyaltyBase(T8Base):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # Los programas de la base no son lo que se prueba.
        cls.env["loyalty.program"].sudo().search([]).write({"active": False})
        cls.iva22 = cls.env["account.tax"].create({
            "name": "IVA 22 B2", "amount": 22.0, "type_tax_use": "sale",
            "company_id": cls.company.id, "price_include_override": "tax_included"})
        cls.iva10 = cls.env["account.tax"].create({
            "name": "IVA 10 B2", "amount": 10.0, "type_tax_use": "sale",
            "company_id": cls.company.id, "price_include_override": "tax_included"})
        cls.camisa = cls._producto("Camisa B2", 100.0)
        cls.media = cls._producto("Media B2", 50.0)
        cls.p22 = cls._producto("Producto 22 B2", 122.0, cls.iva22)
        cls.p10 = cls._producto("Producto 10 B2", 110.0, cls.iva10)

    @classmethod
    def _producto(cls, nombre, precio, impuesto=None):
        return cls.env["product.product"].create({
            "name": nombre, "list_price": precio, "sale_ok": True, "type": "consu",
            "invoice_policy": "order",
            "taxes_id": [(6, 0, impuesto.ids)] if impuesto else [(5, 0, 0)]})

    # -- Programas -------------------------------------------------------
    def _programa(self, nombre, recompensa, regla=None, **vals):
        return self.env["loyalty.program"].create(dict({
            "name": nombre, "program_type": "promotion", "trigger": "auto",
            "applies_on": "current", "pos_backend_ok": True, "sale_ok": False,
            "company_id": self.company.id,
            "rule_ids": [(0, 0, dict({"reward_point_mode": "order",
                                      "reward_point_amount": 1}, **(regla or {})))],
            "reward_ids": [(0, 0, recompensa)],
        }, **vals))

    def _porcentaje(self, nombre, porcentaje, regla=None, **vals):
        return self._programa(nombre, {
            "reward_type": "discount", "discount": porcentaje,
            "discount_mode": "percent", "discount_applicability": "order"}, regla, **vals)

    def _con_codigo(self, nombre, codigo, porcentaje, **vals):
        return self._porcentaje(
            nombre, porcentaje, {"mode": "with_code", "code": codigo},
            program_type="promo_code", trigger="with_code", **vals)

    def _dos_por_uno(self, producto, **vals):
        return self._programa("2x1 " + producto.name, {
            "reward_type": "product", "reward_product_id": producto.id,
            "reward_product_qty": 1, "required_points": 2}, {
            "reward_point_mode": "unit", "reward_point_amount": 1,
            "product_ids": [(6, 0, producto.ids)]}, program_type="buy_x_get_y", **vals)

    # -- Pedidos ---------------------------------------------------------
    def _pedido(self, *lineas, lista=None, partner=None):
        """`lineas`: (producto, cantidad) o (producto, cantidad, precio)."""
        lista = lista or self.lista_pesos
        pedido = self.env["pos_backend.order"].with_user(self.user_a).create({
            "partner_id": (partner or self.partner).id, "local_id": self.local.id,
            "pricelist_id": lista.id})
        for linea in lineas:
            producto, cantidad = linea[0], linea[1]
            precio = linea[2] if len(linea) > 2 else producto.lst_price
            self.env["pos_backend.order.line"].with_user(self.user_a).create({
                "order_id": pedido.id, "product_id": producto.id, "quantity": cantidad,
                "price_unit": precio, "tax_ids": [(6, 0, producto.taxes_id.ids)]})
        return pedido

    def _premios(self, pedido):
        return pedido.line_ids.filtered("loyalty_reward_id")

    def _productos(self, pedido):
        return pedido.line_ids.filtered(lambda l: not l.is_reward_line)
