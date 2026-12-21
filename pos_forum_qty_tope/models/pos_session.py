# -*- coding: utf-8 -*-
from odoo import models


class PosSession(models.Model):
    _inherit = "pos.session"

    # En los loaders del PDV, una lista de `fields` VACIA no significa "ningun
    # campo" sino "todos": el core devuelve {'fields': []} para pos.config y
    # search_read los trae todos. Si se le appendea un campo, la lista pasa a
    # tener uno solo y _get_pos_ui_pos_config revienta con KeyError: 'is_posbox'
    # —el PDV no abre—. Por eso se toca la lista solo si ya trae campos; si esta
    # vacia el campo propio viaja igual.

    def _loader_params_pos_config(self):
        """Suma el tope general a la configuracion que viaja al PDV."""
        resultado = super()._loader_params_pos_config()
        campos = resultado.get("search_params", {}).get("fields")
        if campos and isinstance(campos, list) and "forum_qty_tope_global" not in campos:
            campos.append("forum_qty_tope_global")
        return resultado

    def _loader_params_product_product(self):
        """Suma el tope propio de cada producto."""
        resultado = super()._loader_params_product_product()
        campos = resultado.get("search_params", {}).get("fields")
        if campos and isinstance(campos, list) and "forum_qty_tope" not in campos:
            campos.append("forum_qty_tope")
        return resultado
