# -*- coding: utf-8 -*-
"""
No cobrar en el terminal una factura ya cobrada (tarea 3732).

Caso real (staging 09/12/2026): el pago 23338 mandó al pinpad la factura 101-A-115,
que el pago 23337 había cobrado y posteado un minuto antes por el mismo importe.
"""

from datetime import timedelta
from unittest.mock import patch

import psycopg2.errors

from odoo import SUPERUSER_ID, api, fields
from odoo.exceptions import UserError
from odoo.sql_db import db_connect
from odoo.tests import tagged
from odoo.tests.common import BaseCase, TransactionCase, get_db_name

from odoo.addons.odoo_pos_fiserv_core.tests.itd_fake import FakeITD


@tagged('post_install', '-at_install', 'fiserv_3732')
class TestFiservInvoiceBalance(TransactionCase):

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
        cls.provider.write({'fiserv_url_webservice': 'simulado', 'fiserv_system_id': 'SYS'})
        cls.terminal = cls.env['fiserv.pos.terminal'].create({
            'name': 'Caja saldo', 'pos_id': '92000001', 'payment_provider_id': cls.provider.id,
        })
        company_currency = cls.env.company.currency_id
        Move = cls.env['account.move']
        base = [('move_type', '=', 'out_invoice'), ('state', '=', 'posted'),
                ('currency_id', '=', company_currency.id)]
        cls.paid = Move.search(base + [('payment_state', '=', 'paid')], limit=1)
        cls.open = Move.search(base + [('payment_state', '=', 'not_paid'), ('amount_residual', '>', 10)], limit=1)
        if not (cls.paid and cls.open):
            cls.skipTest(cls, 'Faltan facturas pagada / pendiente en la base')

    def _payment(self, invoice, amount):
        return self.env['account.payment'].create({
            'payment_type': 'inbound',
            'partner_type': 'customer',
            'partner_id': invoice.partner_id.commercial_partner_id.id,
            'amount': amount,
            'currency_id': invoice.currency_id.id,
            'journal_id': self.line.journal_id.id,
            'payment_method_line_id': self.line.id,
            'fiserv_terminal_id': self.terminal.id,
            'fiserv_charge_on_pos': True,
            'fiserv_source_invoice_ids': [(6, 0, invoice.ids)],
        })

    def test_factura_pagada_no_se_cobra(self):
        """Factura ya pagada: UserError y nada sale a ITD."""
        pay = self._payment(self.paid, self.paid.amount_total)
        fake = FakeITD('aprobado')
        with patch('requests.post', fake), patch('threading.Thread.start', lambda *_a: None):
            with self.assertRaisesRegex(UserError, 'ya está pagada'):
                pay.action_fiserv_create_transaction()
        self.assertEqual(fake.payloads('/processFinancialPurchase'), [])

    def test_saldo_completo_se_cobra(self):
        """Importe igual al saldo: pasa la validación."""
        self._payment(self.open, self.open.amount_residual)._fiserv_check_invoice_balance()

    def test_cobro_parcial_se_cobra(self):
        """Importe menor al saldo (pago parcial): pasa."""
        self._payment(self.open, round(self.open.amount_residual / 2, 2))._fiserv_check_invoice_balance()

    def test_importe_mayor_al_saldo_rechazado(self):
        """Importe mayor al saldo: UserError."""
        pay = self._payment(self.open, self.open.amount_residual + 1)
        with self.assertRaisesRegex(UserError, 'supera el saldo'):
            pay._fiserv_check_invoice_balance()

    def test_descuenta_cobro_en_curso_de_otro_pago(self):
        """Otro borrador ya cobrando la misma factura: su importe se descuenta del saldo."""
        first = self._payment(self.open, self.open.amount_residual)
        first.write({'fiserv_async_terminal_pending': True})
        second = self._payment(self.open, self.open.amount_residual)
        with self.assertRaisesRegex(UserError, 'descontando'):
            second._fiserv_check_invoice_balance()

    def test_en_curso_viejo_no_traba_la_factura(self):
        """Un «en curso» de hace más de 15 min (worker caído) no se descuenta del saldo."""
        first = self._payment(self.open, self.open.amount_residual)
        first.write({'fiserv_async_terminal_pending': True})
        first.flush_recordset()
        old = fields.Datetime.now() - timedelta(minutes=20)
        self.env.cr.execute('UPDATE account_payment SET write_date = %s WHERE id = %s', (old, first.id))
        first.invalidate_recordset(['write_date'])
        self._payment(self.open, self.open.amount_residual)._fiserv_check_invoice_balance()


@tagged('post_install', '-at_install', 'fiserv_3732')
class TestFiservInvoiceBalanceConcurrency(BaseCase):
    """
    Dos cajeros, **dos terminales distintas**, la misma factura, a la vez (dos conexiones
    reales que commitean). El segundo no puede llegar a ITD: error de serialización
    (Odoo reintenta) y en el reintento el aviso de saldo. No se toca la fila de la
    factura (la emisión de CFE la escribe con cursor propio).

    Crea y borra sus propios registros (una terminal y dos pagos); la factura es una
    existente con saldo y no se modifica.
    """

    def test_dos_terminales_misma_factura_un_solo_cobro(self):
        db = get_db_name()
        setup_cr = db_connect(db).cursor()
        env = api.Environment(setup_cr, SUPERUSER_ID, {})
        line = env['account.payment.method.line'].search([
            ('payment_provider_id.code', '=', 'fiserv'),
            ('payment_type', '=', 'inbound'),
            ('payment_provider_id.fiserv_terminal_ids', '!=', False),
        ], limit=1)
        invoice = env['account.move'].search([
            ('move_type', '=', 'out_invoice'), ('state', '=', 'posted'),
            ('payment_state', '=', 'not_paid'), ('amount_residual', '>', 10),
            ('currency_id', '=', env.company.currency_id.id),
        ], limit=1)
        if not (line and invoice):
            setup_cr.close()
            self.skipTest('Falta proveedor Fiserv con terminal o factura con saldo')
        prov = line.payment_provider_id
        t1 = prov.fiserv_terminal_ids[:1]
        t2 = env['fiserv.pos.terminal'].create({
            'name': 'Caja 2 (test 3732)', 'pos_id': '94000002', 'payment_provider_id': prov.id,
        })
        write_date_before = invoice.write_date
        vals = {
            'payment_type': 'inbound', 'partner_type': 'customer',
            'partner_id': invoice.partner_id.commercial_partner_id.id,
            'amount': invoice.amount_residual, 'currency_id': invoice.currency_id.id,
            'journal_id': line.journal_id.id, 'payment_method_line_id': line.id,
            'fiserv_charge_on_pos': True, 'fiserv_source_invoice_ids': [(6, 0, invoice.ids)],
        }
        pay_a = env['account.payment'].create(dict(vals, fiserv_terminal_id=t1.id))
        pay_b = env['account.payment'].create(dict(vals, fiserv_terminal_id=t2.id))
        ids = (pay_a | pay_b).ids
        setup_cr.commit()
        cr_a, cr_b = db_connect(db).cursor(), db_connect(db).cursor()
        fake = FakeITD('aprobado')
        try:
            with patch('requests.post', fake), patch('threading.Thread.start', lambda *_a: None):
                env_b = api.Environment(cr_b, SUPERUSER_ID, {})
                self.assertFalse(env_b['account.payment'].browse(ids[1]).fiserv_async_terminal_pending)
                api.Environment(cr_a, SUPERUSER_ID, {})['account.payment'].browse(
                    ids[0]).action_fiserv_create_transaction()
                cr_a.commit()
                with self.assertRaises((psycopg2.errors.SerializationFailure, UserError)):
                    env_b['account.payment'].browse(ids[1]).action_fiserv_create_transaction()
                cr_b.rollback()
                env_b.invalidate_all()
                with self.assertRaisesRegex(UserError, 'descontando'):
                    env_b['account.payment'].browse(ids[1]).action_fiserv_create_transaction()
                cr_b.rollback()
            self.assertEqual(len(fake.payloads('/processFinancialPurchase')), 1)
            env.invalidate_all()
            self.assertEqual(invoice.write_date, write_date_before, 'la factura no se toca')
        finally:
            cr_a.rollback()
            cr_b.rollback()
            cr_a.close()
            cr_b.close()
            env = api.Environment(setup_cr, SUPERUSER_ID, {})
            pays = env['account.payment'].browse(ids).exists()
            env['payment.transaction'].sudo().search([('account_payment_id', 'in', ids)]).unlink()
            pays.write({'fiserv_async_terminal_pending': False})
            pays.unlink()
            t2.unlink()
            setup_cr.commit()
            setup_cr.close()
