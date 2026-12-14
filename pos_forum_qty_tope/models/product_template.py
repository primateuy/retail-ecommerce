# -*- coding: utf-8 -*-
import logging

from odoo import api, fields, models

_logger = logging.getLogger(__name__)

# Mismo parámetro que lee forum_reorder_origin para controlar las reglas de reabastecimiento.
# Es uno solo a propósito: el número por encima del cual una cantidad deja de ser creíble no
# cambia según la pantalla donde se escriba.
PARAM_TOPE_GLOBAL = "forum_qty_tope.tope_global"

# Por qué 10.000 y no 1.000: medido sobre 210.754 líneas de PDV de 90 días en Forum, hay 23
# líneas legítimas por encima de 1.000 —las «Seña de producto» y las prendas que se cobran con
# precio unitario 1 y la cantidad haciendo de importe, hasta 4.000— y ninguna entre 4.000 y
# 1.000.000 que no sea un código de barras escaneado sobre la celda de cantidad. Un tope de
# 1.000 rechazaría ventas reales; uno de 10.000 no rechaza ninguna y ataja toda la familia de
# códigos de barras. Para los productos que nunca se venden de a muchos —las bolsas— está el
# tope propio, que es el que ataja los escaneos parciales de 1.365 o 4.865 unidades.
TOPE_GLOBAL_POR_DEFECTO = 10000.0


class ProductTemplate(models.Model):
    _inherit = "product.template"

    forum_qty_tope = fields.Float(
        string="Tope de cantidad por línea",
        digits="Product Unit of Measure",
        default=0.0,
        help="Cantidad máxima de este producto en una sola línea de venta del PDV.\n"
             "En cero se usa el tope general de Ajustes / Punto de venta.\n"
             "Sirve para los productos que nunca se venden de a muchos y que se escanean "
             "seguido (las bolsas): con un tope de 50, un código de barras tecleado sobre la "
             "celda de cantidad no pasa.",
    )

    @api.model
    def _forum_tope_global(self):
        """Tope general, en unidades. Cero lo desactiva."""
        valor = self.env["ir.config_parameter"].sudo().get_param(
            PARAM_TOPE_GLOBAL, TOPE_GLOBAL_POR_DEFECTO)
        try:
            return float(valor or 0.0)
        except (TypeError, ValueError):
            _logger.warning("%s no es un numero: %r. Se usa el tope por defecto.",
                            PARAM_TOPE_GLOBAL, valor)
            return TOPE_GLOBAL_POR_DEFECTO
