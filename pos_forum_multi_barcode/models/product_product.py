# -*- coding: utf-8 -*-
"""Enlace de la variante con sus codigos adicionales.

No depende de la version del Punto de Venta.
"""
from odoo import fields, models


class ProductProduct(models.Model):
    _inherit = "product.product"

    alt_barcode_ids = fields.One2many(
        comodel_name="product.barcode.alt",
        inverse_name="product_id",
        string="Codigos de barra adicionales",
        copy=False,
    )
