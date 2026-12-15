# -*- coding: utf-8 -*-
"""
Auditoría: el request enviado a ITD queda guardado en ``fiserv_complete_request``
(tarea 3732). En staging, las 20 transacciones Fiserv de dic-2026 tenían la columna
vacía y no se podía probar qué se le mandó al pinpad en cada operación.
"""

import json

from odoo.tests import tagged
from odoo.tests.common import TransactionCase

REQUEST = {
    'PosID': '93000001', 'SystemId': 'SYS', 'Amount': '11250', 'Currency': '858',
    'Plan': 0, 'Quotas': 1, 'TaxRefund': 1, 'NeedToReadCard': True,
}
FINAL = {
    'ResponseCode': '0', 'PosResponseCode': '00', 'PosID': '93000001', 'Currency': '858',
    'TotalAmount': '000000011250', 'TransactionType': 'C', 'Ticket': '0158', 'Batch': '010',
    'AuthorizationCode': '123456', 'Acquirer': 8, 'Issuer': 34, 'InputMode': 'L',
}


@tagged('post_install', '-at_install', 'fiserv_3732')
class TestFiservCompleteRequest(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.line = cls.env['account.payment.method.line'].search([
            ('payment_provider_id.code', '=', 'fiserv'),
            ('payment_type', '=', 'inbound'),
        ], limit=1)
        if not cls.line:
            cls.skipTest(cls, 'No hay línea de método de pago Fiserv en la base')
        cls.provider = cls.line.payment_provider_id
        if not cls.provider.payment_method_ids:
            # La base local no lo trae (staging sí: las tx se crean con él).
            method = cls.env['payment.method'].sudo().search([('code', '=', 'fiserv')], limit=1) \
                or cls.env['payment.method'].sudo().create({'name': 'Fiserv', 'code': 'fiserv'})
            cls.provider.sudo().payment_method_ids = [(4, method.id)]
        cls.partner = cls.env['res.partner'].create({'name': 'Cliente auditoría 3732'})
        cls.payment = cls.env['account.payment'].create({
            'payment_type': 'inbound',
            'partner_type': 'customer',
            'partner_id': cls.partner.id,
            'amount': 112.50,
            'journal_id': cls.line.journal_id.id,
            'payment_method_line_id': cls.line.id,
        })

    def _tx(self, tid):
        return self.env['payment.transaction'].sudo().search([('fiserv_transaction_id', '=', tid)])

    def test_transaccion_nueva_guarda_request(self):
        """Sin transacción previa: se crea con el request."""
        self.env['payment.transaction'].fiserv_persist_after_query_generic(
            '9990001', dict(FINAL), False, account_payment_id=self.payment.id, pos_data=REQUEST)
        tx = self._tx('9990001')
        self.assertTrue(tx)
        self.assertEqual(json.loads(tx.fiserv_complete_request), REQUEST)

    def test_transaccion_existente_guarda_request(self):
        """Transacción ya creada (camino de actualización): antes se perdía el request."""
        tx = self.env['payment.transaction'].sudo().create({
            'provider_id': self.provider.id,
            'payment_method_id': self.provider.payment_method_ids[:1].id,
            'reference': 'FISERV-3732-test',
            'amount': 112.50,
            'currency_id': self.env.company.currency_id.id,
            'partner_id': self.partner.id,
            'fiserv_transaction_id': '9990002',
        })
        self.env['payment.transaction'].fiserv_persist_after_query_generic(
            '9990002', dict(FINAL), False, account_payment_id=self.payment.id, pos_data=REQUEST)
        self.assertEqual(json.loads(tx.fiserv_complete_request), REQUEST)
        self.assertEqual(json.loads(tx.fiserv_complete_response)['PosResponseCode'], '00')

    def test_no_pisa_un_request_ya_guardado(self):
        """Si la transacción ya tiene request (p. ej. el original de un void→refund), no se pisa."""
        tx = self.env['payment.transaction'].sudo().create({
            'provider_id': self.provider.id,
            'payment_method_id': self.provider.payment_method_ids[:1].id,
            'reference': 'FISERV-3732-test-2',
            'amount': 112.50,
            'currency_id': self.env.company.currency_id.id,
            'partner_id': self.partner.id,
            'fiserv_transaction_id': '9990003',
            'fiserv_complete_request': json.dumps({'original': True}),
        })
        tx.update_fiserv_transaction(dict(FINAL), pos_data=REQUEST)
        self.assertEqual(json.loads(tx.fiserv_complete_request), {'original': True})
