# -*- coding: utf-8 -*-
"""
Reglas de devolución de impuestos del payload ITD (tarea 3732).

Especificación Fiserv ITD v3.5:
- pág. 11-13: ``TaxRefund`` es Int («indica si debe realizar una devolución de
  impuestos acorde a la tabla»), ``TaxableAmount`` es el monto **gravado**,
  ``TaxAmount`` el IVA, todos en centavos sin separadores.
- pág. 80: tabla TaxRefund (0 = sin devolución, 1 = IVA Ley 19.210, …).
- FAQ 5, pág. 87: sin ley + InvoiceNumber la financiera no aplica la devolución.

Antes de 3732 se mandaba el IVA en centavos como ``TaxRefund`` (p. ej. 173114) y
``TaxableAmount`` = ``Amount`` (total con IVA).
"""

from odoo.tests import tagged
from odoo.tests.common import BaseCase

from odoo.addons.odoo_pos_fiserv_core.models.fiserv_utils import (
    FISERV_TAX_REFUND_LAWS,
    fiserv_tax_refund_values,
)


def _inv(**kw):
    base = {
        'same_currency': True,
        'amount_total': 9599.94,
        'amount_tax': 1731.14,
        'amount_taxable': 7868.80,
        'is_eticket': True,
        'is_rut': False,
    }
    base.update(kw)
    return base


@tagged('post_install', '-at_install', 'fiserv_3732')
class TestFiservTaxRefund(BaseCase):

    def test_eticket_consumidor_final_manda_codigo_de_ley(self):
        """e-Ticket a consumidor final: TaxRefund = código 1 (pág. 80), no el IVA en centavos."""
        vals = fiserv_tax_refund_values(9599.94, '1', [_inv()])
        self.assertEqual(vals['TaxRefund'], 1)
        self.assertEqual(vals['TaxAmount'], '173114')
        self.assertEqual(vals['TaxableAmount'], '786880')

    def test_codigo_siempre_en_la_tabla(self):
        """Ningún TaxRefund fuera de la tabla 0-5 (pág. 80)."""
        codigos = {int(c) for c, _n in FISERV_TAX_REFUND_LAWS}
        for law in ('0', '1', '4', '99', 'x', None):
            vals = fiserv_tax_refund_values(9599.94, law, [_inv()])
            self.assertIn(vals['TaxRefund'], codigos)
        self.assertEqual(fiserv_tax_refund_values(9599.94, '99', [_inv()])['TaxRefund'], 0)

    def test_pago_parcial_prorratea_iva_y_gravado(self):
        """Cobro parcial: TaxAmount y TaxableAmount proporcionales al importe (pág. 11-13)."""
        vals = fiserv_tax_refund_values(4799.97, '1', [_inv()])
        self.assertEqual(vals['TaxAmount'], '86557')
        self.assertEqual(vals['TaxableAmount'], '393440')

    def test_gravado_excluye_lineas_exentas(self):
        """Factura con líneas exentas: TaxableAmount es sólo lo gravado, no el total."""
        inv = _inv(amount_total=189.99, amount_tax=18.03, amount_taxable=81.96)
        vals = fiserv_tax_refund_values(189.99, '1', [inv])
        self.assertEqual(vals['TaxableAmount'], '8196')
        self.assertEqual(vals['TaxAmount'], '1803')

    def test_efactura_con_rut_no_aplica_ley(self):
        """Cliente con RUT (e-Factura 111): TaxRefund 0; el IVA y el gravado se informan igual."""
        vals = fiserv_tax_refund_values(
            1458.0, '1', [_inv(amount_total=1458.0, amount_tax=262.9, amount_taxable=1195.0,
                               is_eticket=False, is_rut=True)])
        self.assertEqual(vals['TaxRefund'], 0)
        self.assertEqual(vals['TaxAmount'], '26290')
        self.assertEqual(vals['TaxableAmount'], '119500')

    def test_sin_factura_o_varias_no_aplica(self):
        """Sin una única factura: TaxRefund 0, TaxAmount 0, TaxableAmount = Amount."""
        for invoices in ([], [_inv(), _inv()]):
            vals = fiserv_tax_refund_values(100.0, '1', invoices)
            self.assertEqual(vals, {'TaxRefund': 0, 'TaxAmount': '0', 'TaxableAmount': '10000'})

    def test_moneda_distinta_no_prorratea(self):
        """Pago en USD contra factura en UYU: no se mezclan monedas en el prorrateo."""
        vals = fiserv_tax_refund_values(100.0, '1', [_inv(same_currency=False)])
        self.assertEqual(vals, {'TaxRefund': 0, 'TaxAmount': '0', 'TaxableAmount': '10000'})

    def test_factura_sin_iva_no_aplica_ley(self):
        """e-Ticket exento: no hay IVA que devolver, TaxRefund 0."""
        vals = fiserv_tax_refund_values(
            500.0, '1', [_inv(amount_total=500.0, amount_tax=0.0, amount_taxable=0.0)])
        self.assertEqual(vals['TaxRefund'], 0)
