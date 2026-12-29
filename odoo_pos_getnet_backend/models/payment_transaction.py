# -*- coding: utf-8 -*-
"""Enlace payment.transaction -> account.payment para el flujo contable."""

from odoo import fields, models


class PaymentTransaction(models.Model):
    _inherit = 'payment.transaction'

    getnet_account_payment_id = fields.Many2one(
        comodel_name='account.payment',
        string='Pago contable (Getnet)',
        copy=False,
        index=True,
    )

    def _getnet_facturas_originales(self):
        """Las que se cargaron en el pago: las mismas que miró el cobro."""
        return (super()._getnet_facturas_originales()
                | self.getnet_account_payment_id.getnet_source_invoice_ids)
