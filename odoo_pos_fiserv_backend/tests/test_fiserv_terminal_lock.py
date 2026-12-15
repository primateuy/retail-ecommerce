# -*- coding: utf-8 -*-
"""
Un cobro por vez en cada terminal Fiserv (tarea 3732).

Caso real (staging 09/12/2026): el pago 23338 esperaba tarjeta en el PosID 15600943
cuando se lanzó el 23339 en el mismo terminal; ITD cerró la primera operación con
RC 111 «Transacción finalizada» (espec. ITD v3.5, tabla de ResponseCode pág. 14) y el
pago quedó en error. Una terminal física no encola operaciones: se pisan.
"""

from unittest.mock import patch

import psycopg2.errors

from odoo import SUPERUSER_ID, api, fields
from odoo.exceptions import UserError
from odoo.sql_db import db_connect
from odoo.tests import tagged
from odoo.tests.common import BaseCase, TransactionCase, get_db_name

from odoo.addons.odoo_pos_fiserv_core.tests.itd_fake import FakeITD


@tagged('post_install', '-at_install', 'fiserv_3732')
class TestFiservTerminalLock(TransactionCase):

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
        cls.provider.write({
            'fiserv_is_multiple': True,
            'fiserv_url_webservice': 'simulado',
            'fiserv_system_id': 'SYS',
        })
        Terminal = cls.env['fiserv.pos.terminal']
        cls.t1 = Terminal.create({'name': 'Caja 1', 'pos_id': '91000001', 'payment_provider_id': cls.provider.id})
        cls.t2 = Terminal.create({'name': 'Caja 2', 'pos_id': '91000002', 'payment_provider_id': cls.provider.id})
        cls.partner = cls.env['res.partner'].create({'name': 'Cliente lock 3732'})

    def _payment(self, terminal, amount=100.0):
        return self.env['account.payment'].create({
            'payment_type': 'inbound',
            'partner_type': 'customer',
            'partner_id': self.partner.id,
            'amount': amount,
            'journal_id': self.line.journal_id.id,
            'payment_method_line_id': self.line.id,
            'fiserv_terminal_id': terminal.id,
            'fiserv_charge_on_pos': True,
        })

    def test_terminal_ocupada_rechaza_segundo_cobro(self):
        """Otro pago en curso en el mismo PosID: UserError, no se manda nada a ITD."""
        first = self._payment(self.t1)
        first.write({'fiserv_async_terminal_pending': True})
        second = self._payment(self.t1)
        fake = FakeITD('aprobado')
        with patch('requests.post', fake), patch('threading.Thread.start', lambda *_a: None):
            with self.assertRaisesRegex(UserError, '91000001'):
                second.action_fiserv_create_transaction()
        self.assertEqual(fake.payloads('/processFinancialPurchase'), [])
        self.assertFalse(second.fiserv_async_terminal_pending)

    def test_otra_terminal_no_bloquea(self):
        """Un cobro en curso en el PosID 1 no bloquea el PosID 2."""
        first = self._payment(self.t1)
        first.write({'fiserv_async_terminal_pending': True})
        self._payment(self.t2)._fiserv_check_terminal_free()

    def test_terminal_libre_manda_el_cobro(self):
        """Sin otro cobro en curso, «Crear transacción» manda la compra al PosID del pago."""
        pay = self._payment(self.t1)
        fake = FakeITD('aprobado')
        with patch('requests.post', fake), patch('threading.Thread.start', lambda *_a: None):
            pay.action_fiserv_create_transaction()
        purchases = fake.payloads('/processFinancialPurchase')
        self.assertEqual(len(purchases), 1)
        self.assertEqual(purchases[0]['PosID'], '91000001')

    def test_cobro_en_curso_viejo_no_bloquea(self):
        """Un «en curso» de hace más de 15 min (worker caído) no deja la terminal trabada."""
        first = self._payment(self.t1)
        first.write({'fiserv_async_terminal_pending': True})
        first.flush_recordset()
        old = fields.Datetime.now().replace(microsecond=0) - __import__('datetime').timedelta(minutes=20)
        self.env.cr.execute('UPDATE account_payment SET write_date = %s WHERE id = %s', (old, first.id))
        first.invalidate_recordset(['write_date'])
        self._payment(self.t1)._fiserv_check_terminal_free()


@tagged('post_install', '-at_install', 'fiserv_3732')
class TestFiservTerminalLockConcurrency(BaseCase):
    """
    Dos requests de verdad (dos conexiones que commitean), como dos cajeros que tocan
    «Crear transacción» a la vez sobre la misma terminal.

    Odoo corre cada request en REPEATABLE READ: el segundo request ve la base como
    estaba cuando hizo su primera consulta. Un lock que sólo espera no alcanza; lo que
    se prueba es que el segundo request no manda nada a ITD (error de serialización, que
    Odoo reintenta) y que en el reintento recibe el aviso de terminal ocupada.

    Crea y borra sus propios registros en la base (commit real); usa la terminal
    Fiserv que ya existe.
    """

    def _env(self, cr):
        return api.Environment(cr, SUPERUSER_ID, {})

    def test_dos_cajeros_a_la_vez_un_solo_cobro(self):
        db = get_db_name()
        setup_cr = db_connect(db).cursor()
        env = self._env(setup_cr)
        line = env['account.payment.method.line'].search([
            ('payment_provider_id.code', '=', 'fiserv'),
            ('payment_type', '=', 'inbound'),
            ('payment_provider_id.fiserv_terminal_ids', '!=', False),
        ], limit=1)
        if not line:
            setup_cr.close()
            self.skipTest('No hay proveedor Fiserv con terminal en la base')
        terminal = line.payment_provider_id.fiserv_terminal_ids[:1]
        partner = env['res.partner'].create({'name': 'Cliente concurrencia 3732'})
        vals = {
            'payment_type': 'inbound', 'partner_type': 'customer', 'partner_id': partner.id,
            'amount': 10.0, 'journal_id': line.journal_id.id, 'payment_method_line_id': line.id,
            'fiserv_terminal_id': terminal.id, 'fiserv_charge_on_pos': True,
        }
        pay_a = env['account.payment'].create(vals)
        pay_b = env['account.payment'].create(vals)
        ids = (pay_a | pay_b).ids
        setup_cr.commit()
        cr_a, cr_b = db_connect(db).cursor(), db_connect(db).cursor()
        fake = FakeITD('aprobado')
        try:
            with patch('requests.post', fake), patch('threading.Thread.start', lambda *_a: None):
                # El cajero B abre su request (primera consulta = foto de la base).
                env_b = self._env(cr_b)
                self.assertFalse(env_b['account.payment'].browse(ids[1]).fiserv_async_terminal_pending)
                # El cajero A cobra y su request termina (commit).
                self._env(cr_a)['account.payment'].browse(ids[0]).action_fiserv_create_transaction()
                cr_a.commit()
                # El request de B sigue con la foto vieja: no puede llegar a ITD.
                with self.assertRaises((psycopg2.errors.SerializationFailure, UserError)):
                    env_b['account.payment'].browse(ids[1]).action_fiserv_create_transaction()
                cr_b.rollback()
                # Reintento de Odoo: ya ve el cobro en curso y avisa.
                env_b.invalidate_all()
                with self.assertRaisesRegex(UserError, terminal.pos_id):
                    env_b['account.payment'].browse(ids[1]).action_fiserv_create_transaction()
                cr_b.rollback()
            self.assertEqual(len(fake.payloads('/processFinancialPurchase')), 1)
        finally:
            cr_a.rollback()
            cr_b.rollback()
            cr_a.close()
            cr_b.close()
            env = self._env(setup_cr)
            pays = env['account.payment'].browse(ids).exists()
            env['payment.transaction'].sudo().search([('account_payment_id', 'in', ids)]).unlink()
            pays.write({'fiserv_async_terminal_pending': False})
            pays.unlink()
            partner.unlink()
            setup_cr.commit()
            setup_cr.close()
