# -*- coding: utf-8 -*-
"""
Payload ITD que arma el cobro contable (tarea 3732), contra la especificación
Fiserv ITD v3.5. No hay red: sólo se arma el diccionario.

Usa facturas publicadas existentes (e-Ticket 101 de consumidor final y e-Factura
111 con RUT) porque en la base local la localización no deja crear facturas
nuevas; si no hay, el test se saltea.
"""

from odoo.tests import tagged
from odoo.tests.common import TransactionCase


@tagged('post_install', '-at_install', 'fiserv_3732')
class FiservPayloadCase(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.provider = cls.env['payment.provider'].create({
            'name': 'Fiserv test 3732',
            'code': 'fiserv',
            'state': 'test',
            'fiserv_url_webservice': 'simulado',
            'fiserv_system_id': 'SYS-TEST',
            'fiserv_branch': '1',
            'fiserv_client_app_id': '1',
            'fiserv_terminal_ids': [(0, 0, {'name': 'T1', 'pos_id': '15600943'})],
        })

    def _invoice(self, cfe_type, rut):
        invoices = self.env['account.move'].search([
            ('move_type', '=', 'out_invoice'),
            ('state', '=', 'posted'),
            ('amount_tax', '>', 0),
            ('currency_id', '=', self.env.company.currency_id.id),
            ('l10n_latam_document_type_id.dgi_cfe_type', '=', cfe_type),
        ], limit=50, order='id desc')
        for inv in invoices:
            id_type = inv.partner_id.commercial_partner_id.l10n_latam_identification_type_id
            is_rut = bool(id_type.is_vat or getattr(id_type, 'check_type', False) == 'vat')
            if is_rut == rut:
                return inv
        self.skipTest('No hay factura %s (rut=%s) publicada en la base' % (cfe_type, rut))

    def _payment(self, invoice, amount=None, currency=None):
        return self.env['account.payment'].new({
            'payment_type': 'inbound',
            'partner_type': 'customer',
            'partner_id': invoice.partner_id.id,
            'amount': amount if amount is not None else invoice.amount_total,
            'currency_id': (currency or invoice.currency_id).id,
            'fiserv_source_invoice_ids': [(6, 0, invoice.ids)],
        })

    def _purchase(self, payment):
        return self.provider._prepare_fiserv_itd_payload_for_account_payment(payment, False)

    @staticmethod
    def _gravado(invoice):
        return sum(
            line.price_subtotal for line in invoice.invoice_line_ids
            if line.display_type == 'product' and any(t.amount > 0 for t in line.tax_ids)
        )


@tagged('post_install', '-at_install', 'fiserv_3732')
class TestFiservPurchaseTaxRefund(FiservPayloadCase):

    def test_eticket_taxrefund_es_codigo_de_ley(self):
        """processFinancialPurchase (pág. 11-13, tabla pág. 80): TaxRefund = 1, no el IVA en centavos."""
        inv = self._invoice('101', rut=False)
        data = self._purchase(self._payment(inv))
        self.assertEqual(data['TaxRefund'], 1)
        self.assertEqual(data['TaxAmount'], str(int(round(inv.amount_tax * 100))))

    def test_eticket_taxable_es_gravado(self):
        """TaxableAmount = monto gravado (pág. 12), no el total con IVA."""
        inv = self._invoice('101', rut=False)
        data = self._purchase(self._payment(inv))
        self.assertEqual(data['TaxableAmount'], str(int(round(self._gravado(inv) * 100))))
        self.assertNotEqual(data['TaxableAmount'], data['Amount'])

    def test_efactura_rut_taxrefund_cero(self):
        """e-Factura a cliente con RUT: la Ley 19.210 no aplica → TaxRefund 0."""
        inv = self._invoice('111', rut=True)
        data = self._purchase(self._payment(inv))
        self.assertEqual(data['TaxRefund'], 0)

    def test_ley_configurable_en_el_proveedor(self):
        """La ley sale del proveedor (fiserv_tax_refund_law)."""
        inv = self._invoice('101', rut=False)
        self.provider.fiserv_tax_refund_law = '4'
        data = self._purchase(self._payment(inv))
        self.assertEqual(data['TaxRefund'], 4)

    def test_pago_en_otra_moneda_no_prorratea(self):
        """Pago USD contra e-Ticket UYU: TaxRefund 0 y sin mezclar monedas."""
        inv = self._invoice('101', rut=False)
        data = self._purchase(self._payment(inv, amount=100.0, currency=self.env.ref('base.USD')))
        self.assertEqual(data['Currency'], '840')
        self.assertEqual(data['TaxRefund'], 0)
        self.assertEqual(data['TaxAmount'], '0')
        self.assertEqual(data['TaxableAmount'], '10000')


@tagged('post_install', '-at_install', 'fiserv_3732')
class TestFiservPurchasePlanQuotas(FiservPayloadCase):
    """Plan y cuotas (espec. ITD v3.5 pág. 11-12; FAQ 18 pág. 88: «el plan por defecto es 0»)."""

    def _confirm(self, purchase, query=None):
        from odoo.addons.odoo_pos_fiserv_core.models.fiserv_utils import (
            _fiserv_build_confirm_financial_purchase_payload,
        )
        return _fiserv_build_confirm_financial_purchase_payload(
            purchase, query or {'ResponseCode': '12', 'Quota': '00', 'Acquirer': 8, 'Issuer': 34},
            '27931', self.provider)

    def test_por_defecto_plan_0_y_una_cuota(self):
        """Proveedor nuevo: Plan 0 y Quotas 1 en compra y confirm (antes 99/99)."""
        inv = self._invoice('101', rut=False)
        purchase = self._purchase(self._payment(inv))
        self.assertEqual(purchase['Plan'], 0)
        self.assertEqual(purchase['Quotas'], 1)
        self.assertEqual(purchase['Installments'], 1)
        confirm = self._confirm(purchase)
        self.assertEqual(confirm['Plan'], 0)
        self.assertEqual(confirm['Quotas'], 1)

    def test_plan_y_cuotas_configurables(self):
        """Plan/cuotas por contrato con la financiera: salen del proveedor."""
        self.provider.write({'fiserv_plan': 3, 'fiserv_quotas': 6})
        inv = self._invoice('101', rut=False)
        purchase = self._purchase(self._payment(inv))
        self.assertEqual((purchase['Plan'], purchase['Quotas']), (3, 6))
        self.assertEqual(self._confirm(purchase)['Plan'], 3)

    def test_cuotas_elegidas_en_pinpad_se_respetan(self):
        """Si el Query trae cuotas elegidas en el pinpad, el confirm las manda."""
        inv = self._invoice('101', rut=False)
        purchase = self._purchase(self._payment(inv))
        confirm = self._confirm(purchase, {'ResponseCode': '12', 'Quota': '03'})
        self.assertEqual(confirm['Quotas'], 3)

    def test_valores_invalidos_rechazados(self):
        """Plan negativo o cero cuotas no se pueden guardar."""
        from odoo.exceptions import ValidationError
        with self.assertRaises(ValidationError):
            self.provider.write({'fiserv_quotas': 0})
        with self.assertRaises(ValidationError):
            self.provider.write({'fiserv_plan': -1})
