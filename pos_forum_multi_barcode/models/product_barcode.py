# -*- coding: utf-8 -*-
"""Codigos de barra adicionales de un producto.

Este archivo NO depende de la version del Punto de Venta: el modelo es el
mismo en 17, 18 y 19. Ver el README para la lista de archivos que si cambian.
"""
import logging

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

_logger = logging.getLogger(__name__)


class ProductBarcodeAlt(models.Model):
    """Un codigo de barra alternativo apuntando a una variante de producto."""

    _name = "product.barcode.alt"
    _description = "Codigo de barra adicional del producto"
    _order = "sequence, id"
    _rec_name = "barcode"

    barcode = fields.Char(
        string="Codigo de barra",
        required=True,
        index=True,
        copy=False,
        help="Codigo adicional por el que se puede encontrar este producto en "
             "el Punto de Venta, ademas del codigo nativo.",
    )
    product_id = fields.Many2one(
        comodel_name="product.product",
        string="Variante",
        required=True,
        index=True,
        ondelete="cascade",
        copy=False,
    )
    product_tmpl_id = fields.Many2one(
        comodel_name="product.template",
        string="Producto",
        related="product_id.product_tmpl_id",
        store=True,
        index=True,
        ondelete="cascade",
    )
    company_id = fields.Many2one(
        comodel_name="res.company",
        string="Compania",
        related="product_id.company_id",
        store=True,
        index=True,
        ondelete="cascade",
    )
    sequence = fields.Integer(string="Secuencia", default=10)
    note = fields.Char(
        string="Nota",
        help="Para que sirve este codigo: proveedor, envase viejo, etc.",
    )

    def _normalize(self, value):
        """Limpia el codigo antes de guardarlo o compararlo."""
        return (value or "").strip()

    @api.constrains("barcode", "product_id")
    def _check_barcode_unico(self):
        """El codigo no puede estar usado por otro producto de la compania.

        La unicidad es por compania, no global: con varias companias el mismo
        codigo puede pertenecer a productos distintos. Un producto sin
        compania (compartido) choca contra cualquiera.
        """
        for record in self:
            barcode = record._normalize(record.barcode)
            if not barcode:
                raise ValidationError(_("El codigo de barra no puede estar vacio."))

            companias = [False]
            if record.company_id:
                companias.append(record.company_id.id)

            # Contra otro codigo adicional
            gemelo = self.search(
                [
                    ("id", "!=", record.id),
                    ("barcode", "=", barcode),
                    ("company_id", "in", companias),
                ],
                limit=1,
            )
            if gemelo:
                raise ValidationError(
                    _(
                        "El codigo de barra %(codigo)s ya esta cargado como "
                        "adicional en el producto %(producto)s.",
                        codigo=barcode,
                        producto=gemelo.product_id.display_name,
                    )
                )

            # Contra el codigo nativo de otro producto
            nativo = self.env["product.product"].search(
                [
                    ("barcode", "=", barcode),
                    ("id", "!=", record.product_id.id),
                    ("company_id", "in", companias),
                ],
                limit=1,
            )
            if nativo:
                raise ValidationError(
                    _(
                        "El codigo de barra %(codigo)s es el codigo principal "
                        "del producto %(producto)s.",
                        codigo=barcode,
                        producto=nativo.display_name,
                    )
                )

    def _variante_de_plantilla(self, product_tmpl_id):
        """Resuelve la variante cuando el codigo se carga desde la plantilla.

        Solo se puede deducir con una unica variante: con varias, el codigo
        pertenece a una en concreto y la vista pide elegirla en la columna
        "Variante" de la pestana.
        """
        plantilla = self.env["product.template"].browse(product_tmpl_id)
        if plantilla.product_variant_count != 1:
            raise ValidationError(
                _(
                    "El producto %(producto)s tiene varias variantes: elija "
                    "en la columna Variante a cual pertenece el codigo de "
                    "barra.",
                    producto=plantilla.display_name,
                )
            )
        return plantilla.product_variant_id.id

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("barcode"):
                vals["barcode"] = self._normalize(vals["barcode"])
            # Alta desde la pestana de la plantilla: el One2many manda el
            # product_tmpl_id, que es un related de solo lectura. Se descarta
            # siempre —para que lo recalcule el related y no se escriba la
            # plantilla de la variante— y, si la linea no trae variante, se
            # deduce de la plantilla.
            product_tmpl_id = vals.pop("product_tmpl_id", False)
            if not vals.get("product_id") and product_tmpl_id:
                vals["product_id"] = self._variante_de_plantilla(product_tmpl_id)
        return super().create(vals_list)

    def write(self, vals):
        if vals.get("barcode"):
            vals["barcode"] = self._normalize(vals["barcode"])
        return super().write(vals)
