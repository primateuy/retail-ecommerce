# -*- coding: utf-8 -*-
"""La devolución de una venta con programa de Ventas Y promoción de tarjeta.

Ejemplo (decisión 76): camisa 100, programa 10 % (paga 90), tarjeta 20 %
sobre 90 (18): pagó 72. Al devolverla:

- pos_backend_loyalty pone la parte del programa: −10;
- Getnet pone la parte de la tarjeta sobre el producto a precio lleno: −20;
- este módulo pone el ajuste de la tarjeta: +2, porque la tarjeta en la venta
  se calculó sobre 90 y no sobre 100.

100 − 10 − 20 + 2 = 72, lo que pagó.

El ajuste es UNA línea por grupo de impuestos: lo que la tarjeta retiene de
esta devolución es lo devuelto neto del programa por el porcentaje,
redondeado al centavo; y la devolución que se lleva lo último DEL GRUPO
cierra contra lo que la tarjeta descontó en la venta para ese grupo. Así,
devuelto en partes, nunca se devuelve un centavo de más (I37 C1b, la
propiedad).
"""
from odoo import _, models


class PosBackendOrder(models.Model):
    _inherit = "pos_backend.order"

    def _loyalty_getnet_promocion(self):
        """La promoción de tarjeta de este pedido (el de origen), o vacío."""
        self.ensure_one()
        return self.line_ids.getnet_promocion_id[:1]

    def _getnet_vals_promocion_devuelta(self, promocion, linea):
        """Getnet calcula su parte sobre los productos devueltos. Una línea
        del programa (su parte, o el regalo que deja de corresponder) o una
        de la propia tarjeta (el ajuste de este módulo) no es un producto: la
        tarjeta de las del programa va en el ajuste, una sola vez, y el regalo
        descontado no lleva (valía cero en la base de la tarjeta). Así da lo
        mismo si la tarjeta corre antes o después del programa."""
        if (linea.get("getnet_promocion_id") or linea.get("loyalty_reward_id")
                or linea.get("loyalty_gift_deduction")):
            return None
        return super()._getnet_vals_promocion_devuelta(promocion, linea)

    @staticmethod
    def _loyalty_getnet_clave(tax_ids):
        """El grupo de impuestos, como lo arma Getnet en la venta."""
        return tuple(sorted(tax_ids))

    def _loyalty_getnet_retenido(self, devueltas, partes):
        """Por grupo de impuestos: (lo que la tarjeta retiene de esta
        devolución, lo que ya retienen las partes que pone Getnet sobre los
        productos).

        Cada grupo cierra por su cuenta (como cada descuento del programa en
        pos_backend_loyalty): la devolución que se lleva lo último del grupo
        retiene lo que la tarjeta descontó en la venta para ese grupo, menos
        lo que ya retuvieron las anteriores, cada una redondeada como salió.

        Args:
            devueltas: {línea del pedido: cantidad que vuelve}.
            partes: las partes del programa de esta devolución (valores).
        """
        self.ensure_one()
        promocion = self._loyalty_getnet_promocion()
        moneda = self.currency_id or self.company_id.currency_id
        porcentaje = promocion.porcentaje / 100.0
        clave_de = self._loyalty_getnet_clave
        grupos = {}

        def grupo(clave):
            return grupos.setdefault(clave, {"neto": 0.0, "getnet": 0.0})

        for linea, cantidad in devueltas.items():
            if linea.is_reward_line or linea.getnet_promocion_id:
                continue
            neto = linea.price_unit * (1 - (linea.discount or 0.0) / 100) * cantidad
            datos = grupo(clave_de(linea.tax_ids.ids))
            datos["neto"] += neto
            datos["getnet"] += neto * porcentaje
        for vals in partes:
            if vals.get("loyalty_gift_deduction") or not vals.get("loyalty_reward_id"):
                continue
            # Una parte del programa va con cantidad −1 y precio negativo:
            # baja el neto devuelto.
            grupo(clave_de(vals["tax_ids"][0][2]))["neto"] += vals["price_unit"]

        productos = self.line_ids.filtered(
            lambda l: not l.is_reward_line and not l.getnet_promocion_id
            and not l.original_order_line_id and l.quantity > 0)
        devoluciones = self.env["pos_backend.order"].sudo().search([
            ("return_origin_order_id", "=", self.id), ("state", "!=", "cancelado")])
        resultado = {}
        for clave, datos in grupos.items():
            retiene = moneda.round(datos["neto"] * porcentaje)
            del_grupo = productos.filtered(lambda l: clave_de(l.tax_ids.ids) == clave)
            todo = del_grupo and all(
                l.qty_returned + devueltas.get(l, 0.0) >= l.quantity - 1e-6 for l in del_grupo)
            if todo:
                vendida = moneda.round(sum(
                    -l.price_unit * l.quantity for l in self.line_ids
                    if l.getnet_promocion_id and clave_de(l.tax_ids.ids) == clave))
                # Lo que ya retuvo cada devolución anterior, redondeado como
                # salió en su documento (no el crudo de sus líneas).
                ya = sum(moneda.round(sum(
                    l.price_unit * l.quantity for l in devolucion.line_ids
                    if l.getnet_promocion_id and clave_de(l.tax_ids.ids) == clave))
                    for devolucion in devoluciones)
                cierre = moneda.round(vendida - ya)
                # Solo el ajuste de centavos (uno por devolución redondeada):
                # una diferencia mayor no es redondeo y no se absorbe.
                if abs(cierre - retiene) <= moneda.rounding * (len(devoluciones) + 1) + 1e-9:
                    retiene = cierre
            resultado[clave] = (retiene, datos["getnet"])
        return resultado

    def _loyalty_getnet_aplica(self):
        """El puente actúa en una venta con tarjeta Y programa. Con la tarjeta
        sola, la devolución es la de Getnet, sin cambios."""
        self.ensure_one()
        return bool(self._loyalty_getnet_promocion()
                    and self.line_ids.filtered("loyalty_reward_id"))

    def _loyalty_return_extra_vals(self, line_specs):
        """Además de las partes del programa, el ajuste de la tarjeta por
        grupo de impuestos. Es la misma lista para la devolución real y para
        la vista previa (las dos salen de acá)."""
        lineas = super()._loyalty_return_extra_vals(line_specs)
        # También sin partes del programa en esta devolución: la que se lleva
        # lo último de un grupo cierra la tarjeta de ese grupo (revisión C1b).
        if not self._loyalty_getnet_aplica():
            return lineas
        promocion = self._loyalty_getnet_promocion()
        devueltas = self._loyalty_getnet_devueltas(line_specs)
        moneda = self.currency_id or self.company_id.currency_id
        ajustes = []
        for clave, (retiene, de_getnet) in self._loyalty_getnet_retenido(devueltas, lineas).items():
            ajuste = retiene - de_getnet
            if moneda.is_zero(ajuste):
                continue
            ajustes.append({
                "product_id": promocion.producto_descuento_id.id,
                "description": _("Promoción %(promo)s (ajuste por la promoción del programa)",
                                 promo=promocion.name),
                # −1 × precio = lo que la tarjeta retiene de más (o de menos).
                "quantity": -1.0,
                "qty_to_deliver": 0.0,
                "price_unit": -ajuste,
                "discount": 0.0,
                "tax_ids": [(6, 0, list(clave))],
                "is_reward_line": True,
                "getnet_promocion_id": promocion.id,
            })
        return lineas + ajustes

    def _loyalty_getnet_devueltas(self, line_specs):
        devueltas = {}
        for spec in line_specs or []:
            linea = self.line_ids.filtered(lambda l, i=spec.get("line_id"): l.id == i)
            if linea:
                devueltas[linea] = devueltas.get(linea, 0.0) + spec["quantity"]
        return devueltas

    def _loyalty_return_other_parts(self, devueltas, partes):
        """Lo que la tarjeta le resta a la devolución, con impuestos. El tope
        del regalo que deja de corresponder lo descuenta, así la devolución no
        deja saldo a cobrar (2x1 de medias a 50 con 20 % de tarjeta: la paga
        devuelve 40, el regalo se descuenta hasta 40 → 0, no −10)."""
        total = super()._loyalty_return_other_parts(devueltas, partes)
        if not self._loyalty_getnet_aplica():
            return total
        Tax = self.env["account.tax"]
        for clave, (retiene, _de_getnet) in self._loyalty_getnet_retenido(devueltas, partes).items():
            total += self._loyalty_amount_with_taxes(retiene, 1.0, Tax.browse(list(clave)), None)
        return total
