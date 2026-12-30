# -*- coding: utf-8 -*-
from odoo import _, api, models
from odoo.exceptions import UserError
from odoo.tools import float_compare

# Comienzo de la nota que deja la caja (pos_order.py). Por acá se la reconoce y se la filtra.
NOTA_SIN_FACTURA = "SIN FACTURA:"


class PosOrder(models.Model):
    """Factura de una devolución de dos ventas facturadas (ticket 3934).

    Un solo comprobante por la diferencia, con las devoluciones en negativo, igual que con una
    sola venta. Si no corresponde, queda como antes: Pagada, sin factura y con la nota.
    Sin este archivo, ninguna devolución de dos facturas se factura.
    """

    _inherit = "pos.order"

    @api.depends_context("forum_sin_origen")
    def _compute_refund_related_fields(self):
        """Con ``forum_sin_origen`` no muestra ninguna venta de origen, sólo en esa llamada."""
        res = super()._compute_refund_related_fields()
        if self.env.context.get("forum_sin_origen"):
            for orden in self:
                orden.refunded_order_ids = orden.refunded_order_ids[:0]
        return res

    def _forum_motivo_sin_factura(self):
        """Por qué no se puede facturar una devolución de dos facturas. Vacío si se puede.

        El tipo se compara por ``dgi_cfe_type`` (101, 111…) y no por el registro: hay uno por
        empresa, punto de emisión y documento. En la duda, no se factura.
        """
        self.ensure_one()
        facturas = self._forum_facturas_de_origen()
        if len(facturas) < 2:
            return ""
        orden = self.sudo()
        redondeo = orden.currency_id.rounding
        if float_compare(orden.amount_total, 0, precision_rounding=redondeo) < 0:
            return _("El total es a favor del cliente y una nota de crédito lleva una sola "
                     "factura de origen: hay que hacer una por cada una.")
        if facturas.company_id != orden.company_id:
            return _("Una de las facturas es de otra empresa.")
        if facturas.currency_id != orden.currency_id:
            return _("Una de las facturas está en otra moneda.")
        if facturas.commercial_partner_id != orden.partner_id.commercial_partner_id:
            return _("Una de las facturas es de otro cliente.")
        tipos = [self._forum_tipo_de_comprobante(factura) for factura in facturas]
        if not all(tipos):
            return _("Una de las facturas no tiene tipo de comprobante.")
        if len(set(tipos)) > 1:
            return _("Las facturas son de tipos de comprobante distintos (%s): e-Factura y "
                     "e-Ticket no se juntan.", ", ".join(sorted(set(tipos))))
        return ""

    @api.model
    def _forum_tipo_de_comprobante(self, factura):
        """Código de DGI del comprobante. Los campos son de la localización, que puede no estar."""
        if "l10n_latam_document_type_id" not in factura._fields:
            return False
        tipo = factura.l10n_latam_document_type_id
        return tipo.dgi_cfe_type if "dgi_cfe_type" in tipo._fields else False

    def _prepare_invoice_vals(self):
        """Arma la factura con las dos de origen, y sin la nota de la caja.

        Odoo pone el nombre y el id de la factura de origen como si fuera una sola. Se le
        ocultan en esa llamada y se nombran todas en la referencia. También quedan en
        ``pos_refunded_invoice_ids``, que sale de las líneas. ``reversed_entry_id`` queda vacío
        porque admite una.
        """
        facturas = self._forum_facturas_de_origen()
        if len(facturas) > 1:
            motivo = self._forum_motivo_sin_factura()
            if motivo:
                raise UserError(_(
                    "La orden %(orden)s devuelve artículos de facturas distintas (%(facturas)s) "
                    "y no se puede facturar.\n\n%(motivo)s",
                    orden=self.pos_reference or self.name,
                    facturas=", ".join(facturas.mapped("name")), motivo=motivo))
            vals = super(
                PosOrder, self.with_context(forum_sin_origen=True))._prepare_invoice_vals()
            vals["ref"] = _("Devolución de: %s", ", ".join(facturas.mapped("name")))
        else:
            vals = super()._prepare_invoice_vals()
        # Odoo copia las notas de la orden en la factura, y de ahí van a la adenda del CFE.
        if NOTA_SIN_FACTURA in (vals.get("narration") or ""):
            vals["narration"] = self._forum_sacar_nota(vals["narration"])
        return vals

    def write(self, vals):
        """Al recibir la factura, la nota «SIN FACTURA» deja de ser cierta y se saca.

        Va en el write porque por acá pasan todos los caminos: en Forum factura
        pos_invoice_auto_check, que no llama al original.
        """
        res = super().write(vals)
        if vals.get("account_move"):
            for orden in self.filtered(lambda o: NOTA_SIN_FACTURA in (o.note or "")):
                orden.note = self._forum_sacar_nota(orden.note)
        return res

    @api.model
    def _forum_sacar_nota(self, texto):
        """Saca sólo nuestro renglón: lo que escribió la tienda queda."""
        renglones = [r for r in texto.split("\n") if not r.startswith(NOTA_SIN_FACTURA)]
        return "\n".join(renglones) or False
