# -*- coding: utf-8 -*-
from odoo import fields, models


class PosConfig(models.Model):
    _inherit = "pos.config"

    forum_qty_tope_global = fields.Float(
        string="Tope de cantidad por linea",
        compute="_compute_forum_qty_tope_global",
        digits="Product Unit of Measure",
        help="Tope general que se aplica a los productos sin tope propio. Se configura en "
             "Ajustes / Punto de venta y vale para todas las cajas.",
    )

    def _compute_forum_qty_tope_global(self):
        """No se almacena: el tope es un parametro de sistema, no una opcion por caja.

        El campo existe para que el PDV lo reciba con el resto de la configuracion, sin
        agregar una llamada mas al abrir la sesion.
        """
        tope = self.env["product.template"]._forum_tope_global()
        for config in self:
            config.forum_qty_tope_global = tope
