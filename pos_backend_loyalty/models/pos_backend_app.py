# -*- coding: utf-8 -*-
"""Lo que la pantalla pide y recibe de las promociones de Ventas."""
from odoo import _, api, models
from odoo.exceptions import UserError


class PosBackendApp(models.AbstractModel):
    _inherit = "pos_backend.app"

    # ------------------------------------------------------------------
    # Lo que se le manda a la pantalla
    # ------------------------------------------------------------------
    @api.model
    def _get_order_data_extension_keys(self):
        """Lo que este módulo agrega al payload (lista blanca de pos_backend)."""
        claves = super()._get_order_data_extension_keys()
        claves["order"] |= {"loyalty"}
        claves["line"] |= {"loyalty_reward_id", "loyalty_program"}
        return claves

    @api.model
    def get_order_data(self, order_id):
        datos = super().get_order_data(order_id)
        order = self.env["pos_backend.order"].browse(order_id)
        datos["loyalty"] = self._get_loyalty_block(order)
        return datos

    @api.model
    def _get_loyalty_block(self, order):
        """Códigos aplicados, premios para elegir y si hay algo para ofrecer.

        sudo para leer: un cajero no tiene permisos sobre loyalty.program, y
        acá solo salen nombres y descripciones.
        """
        pedido = order.sudo()
        premios = pedido._loyalty_lines()
        return {
            "enabled": bool(pedido.state in ("borrador", "tomado") and (
                pedido._loyalty_get_codes() or premios
                or self.env["loyalty.program"].sudo().search_count([
                    ("pos_backend_ok", "=", True),
                    ("company_id", "in", [False, (pedido.company_id or self.env.company).id]),
                ], limit=1))),
            "codes": pedido._loyalty_get_codes(),
            "pending": pedido._loyalty_get_pending(),
            "total": sum(premios.mapped(
                lambda l: l.price_unit * l.quantity * (1 - (l.discount or 0.0) / 100))),
        }

    @api.model
    def _get_order_line_data(self, line, image_urls=None):
        datos = super()._get_order_line_data(line, image_urls=image_urls)
        linea = line.sudo()
        datos["loyalty_reward_id"] = linea.loyalty_reward_id.id or False
        datos["loyalty_program"] = linea.loyalty_reward_id.program_id.name or ""
        return datos

    # ------------------------------------------------------------------
    # Códigos y elección de premio
    # ------------------------------------------------------------------
    @api.model
    def _loyalty_order(self, order_id):
        """El pedido, si quien llama lo puede cambiar. El motor corre en sudo
        (Ventas no es de los cajeros); el permiso se mira acá."""
        order = self.env["pos_backend.order"].browse(order_id)
        order.ensure_one()
        order.check_access("write")
        return order.sudo()

    @api.model
    def loyalty_apply_code(self, order_id, code):
        """Aplica un código. El error de Ventas vuelve tal cual.

        Returns:
            dict: {"error": motivo o "", "order": get_order_data}.
        """
        resultado = self._loyalty_order(order_id).loyalty_add_code(code)
        return {"error": resultado.get("error", ""), "order": self.get_order_data(order_id)}

    @api.model
    def loyalty_remove_code(self, order_id, code):
        self._loyalty_order(order_id).loyalty_remove_code(code)
        return {"error": "", "order": self.get_order_data(order_id)}

    @api.model
    def loyalty_choose_reward(self, order_id, reward_id):
        self._loyalty_order(order_id).loyalty_choose_reward(reward_id)
        return {"error": "", "order": self.get_order_data(order_id)}

    # ------------------------------------------------------------------
    # Antes del primer cobro (§3.5): se recalcula y se congela
    # ------------------------------------------------------------------
    @api.model
    def get_payment_screen_data(self, order_id):
        """Al entrar al cobro, el motor corre otra vez (la fecha, otra caja
        que agotó un código): el cajero ve el total con el que va a cobrar."""
        self.env["pos_backend.order"].browse(order_id).sudo()._loyalty_recompute()
        return super().get_payment_screen_data(order_id)

    @api.model
    def add_payment_line(self, order_id, payment_method_id, amount_currency, *args, **kwargs):
        """Con el primer cobro, las promociones quedan congeladas: si entre
        que se abrió el cobro y ahora cambiaron, no se cobra contra el total
        viejo."""
        order = self.env["pos_backend.order"].browse(order_id).sudo()
        if not order.payment_line_ids.filtered(lambda l: l.state != "cancelado"):
            antes = order.amount_total
            if order._loyalty_recompute() and order.currency_id.compare_amounts(
                    antes, order.amount_total):
                raise UserError(_(
                    "Las promociones del pedido cambiaron (%(motivo)s): el total "
                    "ahora es %(total)s. Volvé a abrir el cobro para verlo.",
                    motivo=_("vigencia, límite de usos o condiciones"),
                    total=order.currency_id.format(order.amount_total)))
        return super().add_payment_line(
            order_id, payment_method_id, amount_currency, *args, **kwargs)
