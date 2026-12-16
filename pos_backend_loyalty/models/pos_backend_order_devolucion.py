# -*- coding: utf-8 -*-
"""La devolución de una venta con premio de programa (I37 C1, B37 §4).

UNA SOLA CUENTA para la devolución real y su vista previa
(`_loyalty_return_extra_vals`, sobre el pedido de ORIGEN, antes de crear
nada): las dos agregan exactamente las mismas líneas.

1. Descuentos: cada producto devuelto lleva su parte de cada línea de
   descuento del programa que lo alcanzó, en proporción a lo que se pagó y
   con los impuestos de esa línea de descuento (que es la de su grupo). Cuando
   entre esta y las anteriores vuelven todas las unidades alcanzadas, la
   última parte es LO QUE FALTA: lo devuelto suma lo pagado al centavo.
2. El regalo devuelto se copia con su 100 % de descuento: vuelve a $ 0.
3. Decisión 75: el regalo que deja de corresponder y el cliente se queda se
   descuenta del reembolso, con tope en lo que se devuelve. El motor corre
   sobre lo que se queda antes y después de esta devolución, y se descuenta
   solo lo que ESTA devolución hizo perder (una promoción que venció después
   de la venta no descuenta nada; una devolución anterior que ya descontó no
   se cobra dos veces). Punto único: `_loyalty_return_gift_policy`.
4. El uso del código no vuelve: nada acá toca el programa ni las tarjetas.
"""
from odoo import _, fields, models
from odoo.exceptions import UserError

from .pos_backend_order import CTX_CONTAR

# Las líneas de la promoción para la vista previa, calculadas antes de armar
# la devolución en memoria (ver `_get_refund_preview_line_vals`).
CTX_EXTRA_DEVOLUCION = "pos_backend_loyalty_extra_devolucion"
# La devolución que arma un cambio (`pos_backend.app.prepare_exchange`).
CTX_CAMBIO = "pos_backend_loyalty_cambio"


class PosBackendOrderLine(models.Model):
    _inherit = "pos_backend.order.line"

    loyalty_gift_deduction = fields.Boolean(
        string="Descuento de regalo que dejó de corresponder",
        readonly=True,
        copy=False,
        help="Línea de una devolución: el regalo de la promoción que el "
        "cliente se queda y ya no le corresponde (decisión 75).",
    )

    def _loyalty_is_program_discount(self):
        """Línea de descuento del programa (no el regalo, que es producto)."""
        self.ensure_one()
        return bool(self.loyalty_reward_id) and self.loyalty_reward_id.reward_type != "product"

    def _loyalty_is_gift(self):
        self.ensure_one()
        return bool(self.loyalty_reward_id) and self.loyalty_reward_id.reward_type == "product"


class PosBackendOrder(models.Model):
    _inherit = "pos_backend.order"

    # ------------------------------------------------------------------
    # Punto único de la decisión 75
    # ------------------------------------------------------------------
    def _loyalty_return_gift_policy(self):
        """Qué pasa con el regalo que deja de corresponder (decisión 75).

        Returns:
            str: "deduct" (se descuenta del reembolso, con aviso) o "keep"
                (el cliente se lo queda sin descontar nada, B37 §4.3).
        """
        return "deduct"

    # ------------------------------------------------------------------
    # La devolución real y la vista previa: la misma cuenta
    # ------------------------------------------------------------------
    def action_create_return(self, line_specs, employee=None, pin=None, reason=None,
                             session_id=None):
        self._loyalty_check_return_specs(line_specs)
        # ANTES de crear: lo ya devuelto todavía no incluye esta devolución.
        extra = self.sudo()._loyalty_return_extra_vals(line_specs)
        devolucion = super().action_create_return(
            line_specs, employee=employee, pin=pin, reason=reason, session_id=session_id)
        if extra:
            self.env["pos_backend.order.line"].sudo().with_context(
                pos_backend_authorized=True).create(
                [dict(vals, order_id=devolucion.id) for vals in extra])
        return devolucion

    def _get_refund_preview_line_vals(self, line_specs):
        """Las mismas líneas que la devolución real.

        Las calcula `pos_backend.app.preview_refund_split` ANTES de armar la
        devolución en memoria y llegan por contexto: el motor corre en un
        savepoint que se revierte, y revertirlo vacía la caché, que es donde
        vive un registro `new` (la devolución en memoria quedaba vacía).
        """
        lineas = super()._get_refund_preview_line_vals(line_specs)
        extra = self.env.context.get(CTX_EXTRA_DEVOLUCION)
        if extra is None:
            origen = self.return_origin_order_id.sudo()
            extra = origen._loyalty_return_extra_vals(line_specs) if origen else []
        return lineas + [dict(vals) for vals in extra]

    def _loyalty_check_return_specs(self, line_specs):
        Line = self.env["pos_backend.order.line"].sudo()
        for spec in line_specs or []:
            linea = Line.browse(spec.get("line_id"))
            if linea.exists() and linea._loyalty_is_program_discount():
                raise UserError(_(
                    "La línea del descuento de la promoción no se devuelve sola: al "
                    "devolver un producto, su parte del descuento se descuenta sola."))

    def _loyalty_return_extra_vals(self, line_specs):
        """Las líneas que la promoción agrega a una devolución de este pedido.

        Args:
            line_specs: [{"line_id", "quantity"}] de la devolución, sobre este
                pedido (el de origen).

        Returns:
            list: Valores de líneas, sin `order_id`.
        """
        self.ensure_one()
        if not self.line_ids.loyalty_reward_id:
            return []
        devueltas = {}
        for spec in line_specs or []:
            linea = self.line_ids.filtered(lambda l, i=spec.get("line_id"): l.id == i)
            if linea:
                devueltas[linea] = devueltas.get(linea, 0.0) + spec["quantity"]
        if not devueltas:
            return []
        partes = self._loyalty_return_discount_shares(devueltas)
        # Lo que devuelve, en positivo y CON IMPUESTOS: lo pagado por lo que
        # vuelve menos su parte del descuento (cada parte es negativa y va con
        # cantidad -1). Es el tope del descuento del regalo: la devolución no
        # deja saldo a cobrar. Con impuestos porque el total de la devolución
        # sale del motor de impuestos (con IVA no incluido, la base no alcanza).
        Tax = self.env["account.tax"]
        reembolso = sum(
            self._loyalty_amount_with_taxes(self._loyalty_unit_net(l), q, l.tax_ids, l.product_id)
            for l, q in devueltas.items()
        ) + sum(
            self._loyalty_amount_with_taxes(
                v["price_unit"], 1.0, Tax.browse(v["tax_ids"][0][2]),
                self.env["product.product"].browse(v["product_id"]))
            for v in partes)
        # Lo que otras promociones del pedido le restan a la devolución (la
        # de tarjeta, con el puente de Getnet): el tope es lo que de verdad
        # se devuelve.
        reembolso -= self._loyalty_return_other_parts(devueltas, partes)
        regalos = []
        # En un CAMBIO la pantalla no muestra el aviso: el regalo no se
        # descuenta en silencio (el cambio con premio queda fuera de C1).
        if (self._loyalty_return_gift_policy() == "deduct"
                and not self.env.context.get(CTX_CAMBIO)):
            regalos = self._loyalty_return_gift_deductions(devueltas, max(reembolso, 0.0))
        return partes + regalos

    def _loyalty_return_other_parts(self, devueltas, partes):
        """Lo que OTRAS promociones del pedido le restan a esta devolución,
        en positivo y con impuestos (I37 C1b). Es el punto de extensión del
        tope del regalo: sin otras promociones, 0, y nada cambia. El puente
        con las promociones de tarjeta (`pos_backend_loyalty_getnet`) le suma
        la parte de la tarjeta.

        Args:
            devueltas: {línea del pedido: cantidad que vuelve}.
            partes: las partes del programa de esta devolución (valores).
        """
        return 0.0

    def _loyalty_amount_with_taxes(self, price_unit, quantity, impuestos, producto):
        """Importe con impuestos de una línea, como lo calcula el motor."""
        moneda = self.currency_id or self.company_id.currency_id
        if not impuestos:
            return moneda.round(price_unit * quantity)
        return impuestos.compute_all(
            price_unit, currency=moneda, quantity=quantity, product=producto,
            partner=self.partner_id)["total_included"]

    # ------------------------------------------------------------------
    # 1. La parte del descuento
    # ------------------------------------------------------------------
    def _loyalty_discount_eligible_lines(self, descuento):
        """Las líneas de producto que recibieron `descuento` (su grupo)."""
        premio = descuento.loyalty_reward_id
        impuestos = self._loyalty_tax_key(descuento.tax_ids)
        productos = self.line_ids.filtered(
            lambda l: not l.is_reward_line and not l.original_order_line_id and l.quantity > 0)
        if premio.discount_applicability in ("specific", "cheapest"):
            permitidos = productos.product_id.filtered_domain(premio._get_discount_product_domain())
            productos = productos.filtered(lambda l: l.product_id in permitidos)
        if premio.discount_applicability == "cheapest":
            # Como `sale.order._cheapest_line`: entre los productos que permite
            # el premio, con precio, el de menor precio unitario BRUTO; ante
            # un empate, el primero del pedido.
            barata = self.env["pos_backend.order.line"]
            for linea in productos.filtered("price_unit"):
                if not barata or linea.price_unit < barata.price_unit:
                    barata = linea
            productos = barata
        return productos.filtered(lambda l: self._loyalty_tax_key(l.tax_ids) == impuestos)

    @staticmethod
    def _loyalty_tax_key(impuestos):
        """Los impuestos que definen el grupo de un descuento. Sin los fijos:
        el motor los saca de la línea de descuento (sale_order.py)."""
        return frozenset(impuestos.filtered(lambda t: t.amount_type != "fixed").ids)

    @staticmethod
    def _loyalty_unit_net(linea):
        return linea.price_unit * (1 - (linea.discount or 0.0) / 100)

    def _loyalty_discount_ratio(self, descuento):
        """Cuánto del precio de cada unidad alcanzada se llevó el descuento
        (negativo): importe del descuento / base alcanzada. 0 sin base."""
        base = sum(self._loyalty_unit_net(l) * l.quantity
                   for l in self._loyalty_discount_eligible_lines(descuento))
        if not base:
            return 0.0
        importe = self._loyalty_unit_net(descuento) * descuento.quantity
        return importe / base

    def _loyalty_previous_shares(self, descuento):
        """Lo que ya devolvieron las devoluciones vivas de este descuento
        (en el signo del descuento: negativo)."""
        anteriores = self.env["pos_backend.order.line"].sudo().search([
            ("order_id.return_origin_order_id", "=", self.id),
            ("order_id.state", "!=", "cancelado"),
            ("loyalty_reward_id", "=", descuento.loyalty_reward_id.id),
            ("loyalty_gift_deduction", "=", False),
        ])
        clave = self._loyalty_tax_key(descuento.tax_ids)
        anteriores = anteriores.filtered(lambda l: self._loyalty_tax_key(l.tax_ids) == clave)
        return sum(l.price_unit * -l.quantity for l in anteriores), len(anteriores)

    def _loyalty_return_discount_shares(self, devueltas):
        moneda = self.currency_id or self.company_id.currency_id
        lineas = []
        for descuento in self.line_ids.filtered(lambda l: l._loyalty_is_program_discount()):
            alcanzadas = self._loyalty_discount_eligible_lines(descuento)
            vuelven = [(l, q) for l, q in devueltas.items() if l in alcanzadas]
            if not vuelven:
                continue
            ratio = self._loyalty_discount_ratio(descuento)
            partes = [moneda.round(ratio * self._loyalty_unit_net(l) * q) for l, q in vuelven]
            # Cierre al centavo: con esta devolución vuelve todo lo alcanzado.
            todo = all(l.qty_returned + devueltas.get(l, 0.0) >= l.quantity - 1e-6
                       for l in alcanzadas)
            if todo:
                total = self._loyalty_unit_net(descuento) * descuento.quantity
                previas, cuantas = self._loyalty_previous_shares(descuento)
                falta = moneda.round(total - previas)
                cierre = moneda.round(falta - sum(partes[:-1]))
                # Solo el ajuste de centavos: a lo sumo uno por cada parte
                # redondeada. Una diferencia mayor no es redondeo (una
                # devolución anterior sin su parte, por ejemplo) y la última
                # no la absorbe: queda la proporción.
                tolerancia = moneda.rounding * (cuantas + len(partes)) + 1e-9
                if abs(cierre - partes[-1]) <= tolerancia:
                    partes[-1] = cierre
            for (linea, cantidad), parte in zip(vuelven, partes):
                if moneda.is_zero(parte):
                    continue
                lineas.append({
                    "product_id": descuento.product_id.id,
                    "description": _("%(promo)s (devolución de %(producto)s)",
                                     promo=descuento.description or descuento.product_id.name,
                                     producto=linea.description or linea.product_id.name),
                    # Una línea por producto devuelto: -1 × (parte negativa)
                    # = lo que NO se devuelve de ese producto.
                    "quantity": -1.0,
                    "qty_to_deliver": 0.0,
                    "price_unit": parte,
                    "discount": 0.0,
                    "tax_ids": [(6, 0, descuento.tax_ids.ids)],
                    "is_reward_line": True,
                    "loyalty_reward_id": descuento.loyalty_reward_id.id,
                })
        return lineas

    # ------------------------------------------------------------------
    # 3. El regalo que deja de corresponder (decisión 75)
    # ------------------------------------------------------------------
    def _loyalty_kept_gift_units(self, menos):
        """Unidades de regalo por premio que el motor da sobre lo que el
        cliente se queda: lo vendido, menos lo ya devuelto, menos `menos`
        ({línea: cantidad})."""
        vals = self._loyalty_shadow_vals()
        comandos = []
        for comando in vals["order_line"]:
            linea = self.line_ids.filtered(
                lambda l, i=comando[2].get("pos_backend_order_line_id"): l.id == i)
            if not linea:
                comandos.append(comando)
                continue
            queda = linea.quantity - linea.qty_returned - menos.get(linea, 0.0)
            if queda > 0:
                comandos.append((comando[0], comando[1], dict(comando[2], product_uom_qty=queda)))
        vals["order_line"] = comandos
        if not comandos:
            return {}
        # Para contar: un premio de varios productos cuyo producto elegido ya
        # no se ofrece (o una venta anterior a la elección, sin par) no queda
        # pendiente; si no, el regalo no se descontaría (revisión de C2).
        resultado = self.with_context(**{CTX_CONTAR: True})._loyalty_shadow(
            vals=vals, codes=self._loyalty_get_codes(), choices=self._loyalty_get_choices())
        unidades = {}
        Reward = self.env["loyalty.reward"].sudo()
        for linea in resultado["lines"]:
            if Reward.browse(linea["loyalty_reward_id"]).reward_type == "product":
                unidades[linea["loyalty_reward_id"]] = (
                    unidades.get(linea["loyalty_reward_id"], 0.0) + linea["quantity"])
        return unidades

    def _loyalty_return_gift_deductions(self, devueltas, tope):
        """Líneas que descuentan el regalo que el cliente se queda y esta
        devolución hizo dejar de corresponder. `tope`: lo que se devuelve."""
        moneda = self.currency_id or self.company_id.currency_id
        regalos = self.line_ids.filtered(lambda l: l._loyalty_is_gift())
        if not regalos or moneda.is_zero(tope):
            return []
        devueltas_producto = {l: q for l, q in devueltas.items() if not l.is_reward_line}
        if not devueltas_producto:
            return []
        antes = self._loyalty_kept_gift_units({})
        despues = self._loyalty_kept_gift_units(devueltas_producto)
        lineas = []
        for premio in regalos.loyalty_reward_id:
            del_premio = regalos.filtered(lambda l: l.loyalty_reward_id == premio)
            vendidas = sum(del_premio.mapped("quantity"))
            ya_devueltas = sum(del_premio.mapped("qty_returned"))
            ahora = sum(q for l, q in devueltas.items() if l in del_premio)
            sobra_antes = max(vendidas - ya_devueltas - antes.get(premio.id, 0.0), 0.0)
            sobra_despues = max(vendidas - ya_devueltas - ahora - despues.get(premio.id, 0.0), 0.0)
            unidades = max(sobra_despues - sobra_antes, 0.0)
            if not unidades:
                continue
            regalo = del_premio[:1]
            producto = premio.discount_line_product_id or regalo.product_id
            importe = moneda.round(regalo.price_unit * unidades)
            con_impuestos = self._loyalty_amount_with_taxes(
                importe, 1.0, regalo.tax_ids, producto)
            if moneda.compare_amounts(con_impuestos, tope) > 0:
                # Con tope: el importe cuyo total con impuestos no pasa lo
                # que se devuelve (proporcional y después centavo a centavo,
                # por el redondeo del impuesto).
                importe = moneda.round(importe * tope / con_impuestos)
                while importe > 0 and moneda.compare_amounts(self._loyalty_amount_with_taxes(
                        importe, 1.0, regalo.tax_ids, producto), tope) > 0:
                    importe = moneda.round(importe - moneda.rounding)
                con_impuestos = self._loyalty_amount_with_taxes(
                    importe, 1.0, regalo.tax_ids, producto)
            if moneda.is_zero(importe):
                continue
            tope = moneda.round(tope - con_impuestos)
            lineas.append({
                "product_id": producto.id,
                "description": _("Regalo que deja de corresponder: %(regalo)s",
                                 regalo=regalo.description or regalo.product_id.name),
                "quantity": -1.0,
                "qty_to_deliver": 0.0,
                "price_unit": -importe,
                "discount": 0.0,
                "tax_ids": [(6, 0, regalo.tax_ids.ids)],
                "is_reward_line": True,
                "loyalty_reward_id": premio.id,
                "loyalty_gift_deduction": True,
            })
        return lineas
