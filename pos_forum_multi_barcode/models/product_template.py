# -*- coding: utf-8 -*-
"""Vista de los codigos adicionales desde la plantilla.

Se expone solo cuando el producto tiene una unica variante: con varias, cada
codigo pertenece a una variante concreta y se carga desde la variante.

No depende de la version del Punto de Venta.
"""
from odoo import fields, models


class ProductTemplate(models.Model):
    _inherit = "product.template"

    alt_barcode_ids = fields.One2many(
        comodel_name="product.barcode.alt",
        inverse_name="product_tmpl_id",
        string="Codigos de barra adicionales",
        copy=False,
    )
