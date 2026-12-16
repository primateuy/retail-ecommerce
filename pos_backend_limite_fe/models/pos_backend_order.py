# -*- coding: utf-8 -*-
"""El tope FE del contacto en la venta del POS Backend (B39)."""
from odoo import _, fields, models
from odoo.tools.misc import formatLang


class PosBackendOrder(models.Model):
    _inherit = "pos_backend.order"

    def _get_partner_fe_limit(self):
        """El tope «Control FE» del cliente, medido como lo mide el estándar.

        Mismo cálculo que `pos.order.get_fe_amount_limit_requirement` de
        `pos_uy_limite_ui`: el neto sin IVA del pedido en moneda de compañía
        a hoy, contra el tope del contacto convertido a esa moneda a hoy con
        `_get_pos_fe_max_amount_in`. Mismo rótulo: el tope en SU moneda y con
        el código («UYI 5.000,00»), porque el símbolo de la UYI suele ser «$».

        Returns:
            dict|None: None si el contacto no tiene el control prendido; si
                no, `exceeded`, `label`, `amount` y `limit` (en moneda de
                compañía).
        """
        self.ensure_one()
        # sudo para leer: un cajero no tiene por qué ver la ficha del contacto
        # entera; de acá sale un booleano y un rótulo.
        partner = self.partner_id.sudo()
        if not partner.pos_fe_amount_limit_control:
            return None
        # Devoluciones y cambios, fuera, como en el estándar (que saltea
        # `isRefund`): la venta que se devuelve ya pasó el control, y la nota
        # de crédito la mira la localización al emitir. Sin `abs`: un neto
        # negativo nunca supera un tope.
        if self.is_return:
            return None
        company = self.local_id.company_id or self.env.company
        moneda_compania = company.currency_id
        neto = (self.currency_id._convert(
            self.amount_untaxed, moneda_compania, company,
            fields.Date.context_today(self),
        ))
        tope = partner.with_company(company)._get_pos_fe_max_amount_in(moneda_compania, company)
        moneda_tope = partner.pos_fe_max_amount_currency_id or moneda_compania
        etiqueta = "%s %s" % (
            moneda_tope.name,
            formatLang(self.env, partner.pos_fe_max_amount, digits=moneda_tope.decimal_places),
        )
        return {
            "exceeded": moneda_compania.compare_amounts(neto, tope) > 0,
            "label": etiqueta,
            "amount": neto,
            "limit": tope,
        }

    def _get_receptor_requirement(self):
        """El piso de DGI primero; el tope del contacto, después.

        Si el piso de DGI ya pide documento, gana con SU motivo: es el que
        frena la emisión en la localización, y un tope de contacto más alto
        no lo puede aflojar. Si no, el tope del contacto se aplica como en el
        estándar: vale aunque el contacto tenga documento, porque el tope es
        del contacto (el caso de uso es el Consumidor Final de la caja).
        """
        requisito = super()._get_receptor_requirement()
        if requisito.get("needs_document"):
            return requisito
        tope = self._get_partner_fe_limit()
        if not tope or not tope["exceeded"]:
            return requisito
        cliente = self.partner_id.sudo().display_name
        if requisito.get("is_identified"):
            # El tope es del contacto y vale aunque tenga documento: pedirle
            # la cédula no destraba nada, la salida es facturarle a otro.
            motivo = _(
                "Esta venta supera el monto máximo FE de %(cliente)s (%(tope)s, "
                "sin IVA), que rige aunque tenga documento. Para cobrarla, "
                "elegí otro cliente.", cliente=cliente, tope=tope["label"])
            accion = _("Elegí otro cliente.")
        else:
            motivo = _(
                "Esta venta supera el monto máximo FE de %(cliente)s (%(tope)s, "
                "sin IVA). Pedile la cédula o el RUT al cliente y elegilo antes "
                "de cobrar.", cliente=cliente, tope=tope["label"])
            accion = _("Pedile la cédula al cliente.")
        return dict(
            requisito,
            needs_document=True,
            partner_limit=tope["label"],
            action=accion,
            # El aviso de configuración de la UI es del piso de DGI: este
            # freno no depende de la UI y ese texto no lo explicaría.
            config_warning="",
            reason=motivo,
        )
