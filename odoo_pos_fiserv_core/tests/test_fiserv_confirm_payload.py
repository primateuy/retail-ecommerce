# -*- coding: utf-8 -*-
"""
Payload de processConfirmFinancialPurchase (tarea 3732).

Especificación Fiserv ITD v3.5, pág. 23-25: el confirm lleva los datos de la venta
(montos, cuotas, plan, moneda, TaxRefund, TaxableAmount, TaxAmount, …). No tiene
campos ``Acquirer``/``Issuer``/``CardNumber``. ``CardAccountType`` usa la tabla de
pág. 84 (10/20/80/90, sólo Maestro); vacío si no aplica (ejemplo pág. 25).

Antes de 3732: ``TaxAmount "0"`` (pisando el de la compra), ``CardAccountType "0"`` y
eco de ``Acquirer``/``Issuer``/``CardNumber`` del Query.
"""

from odoo.tests import tagged
from odoo.tests.common import BaseCase

from odoo.addons.odoo_pos_fiserv_core.models.fiserv_utils import (
    _fiserv_build_confirm_financial_purchase_payload,
)


class _Driver:
    @staticmethod
    def get_formatted_timestamp():
        return '20261215140000000'


PURCHASE = {
    'PosID': '15600943', 'SystemId': 'SYS', 'Branch': '1', 'ClientAppId': '1', 'UserId': '2',
    'TransactionDateTimeyyyyMMddHHmmssSSS': '20261215135959000',
    'Amount': '959994', 'Quotas': 1, 'Plan': 0, 'Currency': '858',
    'TaxRefund': 1, 'TaxAmount': '173114', 'TaxableAmount': '786880',
    'InvoiceAmount': '959994', 'InvoiceNumber': '0183200', 'Installments': 1,
    'TicketNumber': '', 'NeedToReadCard': True,
}
QUERY_RC12 = {
    'ResponseCode': '12', 'Acquirer': 8, 'Issuer': 34, 'CardNumber': '430307',
    'Quota': '00', 'Plan': '0', 'InputMode': 'L',
}


@tagged('post_install', '-at_install', 'fiserv_3732')
class TestFiservConfirmPayload(BaseCase):

    def _confirm(self, purchase=None, query=None):
        return _fiserv_build_confirm_financial_purchase_payload(
            purchase or PURCHASE, query or QUERY_RC12, '27931', _Driver())

    def test_confirm_mantiene_tax_amount_de_la_compra(self):
        """TaxAmount del confirm = el de la compra (pág. 24), no "0"."""
        self.assertEqual(self._confirm()['TaxAmount'], '173114')

    def test_confirm_card_account_type_vacio(self):
        """CardAccountType vacío: "0" no está en la tabla de pág. 84."""
        self.assertEqual(self._confirm()['CardAccountType'], '')

    def test_confirm_sin_datos_de_tarjeta(self):
        """Acquirer/Issuer/CardNumber no son parámetros del confirm (pág. 23-25)."""
        data = self._confirm()
        for key in ('Acquirer', 'Issuer', 'CardNumber'):
            self.assertNotIn(key, data)

    def test_confirm_repite_la_venta_original(self):
        """Montos, moneda, ley e impuestos idénticos a la compra (sin modificar la venta)."""
        data = self._confirm()
        for key in ('PosID', 'Amount', 'Currency', 'TaxableAmount', 'InvoiceAmount', 'InvoiceNumber'):
            self.assertEqual(data[key], PURCHASE[key], key)
        self.assertEqual(data['TaxRefund'], 1)
        self.assertEqual(data['TransactionId'], '27931')

    def test_confirm_sin_tax_amount_en_compra(self):
        """Compra sin TaxAmount (p. ej. sin factura): el confirm manda "0"."""
        purchase = dict(PURCHASE)
        purchase.pop('TaxAmount')
        self.assertEqual(self._confirm(purchase=purchase)['TaxAmount'], '0')
