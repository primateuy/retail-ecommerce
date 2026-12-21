# -*- coding: utf-8 -*-
from odoo import api, fields, models

from .product_template import PARAM_TOPE_GLOBAL


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    forum_qty_tope_global = fields.Float(
        string="Tope de cantidad por linea (PDV)",
        digits="Product Unit of Measure",
        help="Cantidad maxima permitida en una sola linea de venta, para los productos sin "
             "tope propio. En cero no se controla nada.\n"
             "El mismo tope controla el minimo y el maximo de las reglas de "
             "reabastecimiento y marca la demanda sospechosa.",
    )

    @api.model
    def get_values(self):
        valores = super().get_values()
        valores["forum_qty_tope_global"] = self.env["product.template"]._forum_tope_global()
        return valores

    def set_values(self):
        super().set_values()
        # Se guarda tal cual, cero incluido: cero es "sin control", no "valor por
        # defecto". El valor por defecto solo aplica cuando el parametro nunca se escribio.
        self.env["ir.config_parameter"].sudo().set_param(
            PARAM_TOPE_GLOBAL, self.forum_qty_tope_global)
