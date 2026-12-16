# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .pos_backend_order import CAMPOS_DE_LINEA, CTX_DIFERIDO, CTX_INTERNO


class PosBackendOrderLine(models.Model):
    _inherit = "pos_backend.order.line"

    loyalty_reward_id = fields.Many2one(
        "loyalty.reward",
        string="Premio del programa",
        readonly=True,
        copy=False,
        ondelete="restrict",
        index="btree_not_null",
        help="La línea es el premio de este programa de promociones.",
    )
    loyalty_program_id = fields.Many2one(
        related="loyalty_reward_id.program_id", string="Programa")
    loyalty_coupon_code = fields.Char(
        string="Código del cupón",
        readonly=True,
        copy=False,
        help="El cupón o código con el que se obtuvo el premio.",
    )

    def _loyalty_orders_to_recompute(self):
        """Pedidos cuyas líneas de PRODUCTO cambiaron fuera del write del
        pedido (que recalcula una sola vez al final)."""
        contexto = self.env.context
        if contexto.get(CTX_INTERNO) or contexto.get(CTX_DIFERIDO):
            return self.env["pos_backend.order"]
        return self.filtered(lambda l: not l.is_reward_line).order_id

    def _loyalty_check_manual_edit(self):
        if self.env.context.get(CTX_INTERNO):
            return
        if self.filtered("loyalty_reward_id"):
            raise UserError(_(
                "La línea del premio no se edita a mano: la rehace la "
                "promoción cuando cambian los productos. Para sacarla, quitá "
                "el código o el producto que la habilita."))

    @api.model_create_multi
    def create(self, vals_list):
        lineas = super().create(vals_list)
        lineas._loyalty_orders_to_recompute()._loyalty_recompute()
        return lineas

    def write(self, vals):
        toca = CAMPOS_DE_LINEA & set(vals)
        if toca:
            self._loyalty_check_manual_edit()
        res = super().write(vals)
        if toca:
            self._loyalty_orders_to_recompute()._loyalty_recompute()
        return res

    def unlink(self):
        self._loyalty_check_manual_edit()
        pedidos = self._loyalty_orders_to_recompute()
        res = super().unlink()
        pedidos.exists()._loyalty_recompute()
        return res
