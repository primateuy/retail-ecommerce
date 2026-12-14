# -*- coding: utf-8 -*-
from odoo import models


class PosSession(models.Model):
    _inherit = "pos.session"

    def _loader_params_pos_config(self):
        """Suma el tope general a la configuracion que viaja al PDV."""
        resultado = super()._loader_params_pos_config()
        campos = resultado.get("search_params", {}).get("fields")
        if isinstance(campos, list) and "forum_qty_tope_global" not in campos:
            campos.append("forum_qty_tope_global")
        return resultado

    def _loader_params_product_product(self):
        """Suma el tope propio de cada producto."""
        resultado = super()._loader_params_product_product()
        campos = resultado.get("search_params", {}).get("fields")
        if isinstance(campos, list) and "forum_qty_tope" not in campos:
            campos.append("forum_qty_tope")
        return resultado
