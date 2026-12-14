# -*- coding: utf-8 -*-
from odoo import fields, models


class ProductProduct(models.Model):
    _inherit = "product.product"

    # El tope vive en la plantilla: una variante no se escanea distinto que otra. El espejo
    # existe para que el PDV lo pueda cargar, que lee product.product.
    forum_qty_tope = fields.Float(
        related="product_tmpl_id.forum_qty_tope",
        string="Tope de cantidad por linea",
        readonly=True,
    )
