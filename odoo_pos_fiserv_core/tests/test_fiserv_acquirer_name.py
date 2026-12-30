# -*- coding: utf-8 -*-
"""
Nombre del adquirente en las transacciones de pago (tarea 5477).

``acquirer`` guarda el número que informa ITD y ese número se devuelve en las
anulaciones; ``acquirer_name`` sólo lo traduce para mostrarlo y buscarlo.
Sin red: ``requests.post`` y los hilos están simulados.
"""

from unittest.mock import patch

from odoo.tests import tagged
from odoo.tests.common import TransactionCase, new_test_user

from .itd_fake import FakeResponse

PROVIDER_PATH = 'odoo.addons.odoo_pos_fiserv_core.models.payment_provider'


class FakeVoidITD:
    """Responde a la anulación, a la consulta de lote (vacío: ya cerró) y a la devolución."""

    def __init__(self):
        self.calls = {}

    def __call__(self, url, json=None, **kw):
        endpoint = url.rstrip('/').rsplit('/', 1)[-1]
        self.calls[endpoint] = dict(json or {})
        if endpoint == 'processCurrentTransactionsBatchQuery':
            return FakeResponse({'ResponseCode': 0, 'Transactions': []})
        return FakeResponse({'ResponseCode': 0, 'TransactionId': 5477, 'STransactionId': '5477'})


@tagged('post_install', '-at_install', 'fiserv_5477')
class TestFiservAcquirerName(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Tx = cls.env['payment.transaction']
        cls.method = cls.env.ref('odoo_pos_fiserv_core.payment_method_fiserv')
        cls.partner = cls.env['res.partner'].create({'name': 'Cliente prueba 5477'})
        cls.fiserv = cls.env['payment.provider'].create({
            'name': 'Fiserv prueba 5477',
            'code': 'fiserv',
            'state': 'test',
            'fiserv_url_webservice': 'simulado',
            'fiserv_system_id': 'SYS-TEST',
        })
        cls.other = cls.env['payment.provider'].create({'name': 'Otro prueba 5477', 'code': 'none'})
        cls.tx = {
            code: cls._create_tx(cls.fiserv, code)
            for code in ('8', '5', '6', '0', '00', '', False, '77')
        }
        cls.other_tx = {code: cls._create_tx(cls.other, code) for code in ('8', '5', 'Fiserv', False)}
        cls.all_tx = cls.Tx.browse(
            [tx.id for tx in [*cls.tx.values(), *cls.other_tx.values()]])

    @classmethod
    def _create_tx(cls, provider, acquirer, **vals):
        cls.sequence = getattr(cls, 'sequence', 0) + 1
        return cls.Tx.create({
            'provider_id': provider.id,
            'payment_method_id': cls.method.id,
            'reference': 'PRUEBA-5477-%s' % cls.sequence,
            'amount': 100.0,
            'currency_id': cls.env.company.currency_id.id,
            'partner_id': cls.partner.id,
            'acquirer': acquirer,
            **vals,
        })

    def _search(self, operator, value):
        return self.Tx.search([
            ('id', 'in', self.all_tx.ids), ('acquirer_name', operator, value),
        ])

    def _fiserv(self, *codes):
        return self.Tx.browse([self.tx[code].id for code in codes])

    def _others(self, *codes):
        return self.Tx.browse([self.other_tx[code].id for code in codes])

    # --- Lo que se ve ---

    def test_nombre_segun_codigo(self):
        """Código de la tabla: nombre. 0 o vacío: en blanco. Desconocido: el número."""
        expected = {
            '8': 'Fiserv', '5': 'OCA', '6': 'Créditos Directos', '77': '77',
            '0': False, '00': False, '': False, False: False,
        }
        for code, name in expected.items():
            self.assertEqual(self.tx[code].acquirer_name, name, repr(code))

    def test_otro_proveedor_muestra_lo_guardado(self):
        for code, tx in self.other_tx.items():
            self.assertEqual(tx.acquirer_name, code)

    def test_el_numero_guardado_no_cambia(self):
        self.assertEqual(self.tx['8'].acquirer_name, 'Fiserv')
        self.env.flush_all()
        self.env.cr.execute(
            'SELECT acquirer FROM payment_transaction WHERE id = %s', [self.tx['8'].id])
        self.assertEqual(self.env.cr.fetchone()[0], '8')

    # --- Búsqueda ---

    def test_buscar_por_nombre(self):
        """El otro proveedor con el mismo número no aparece; el que guarda ese texto, sí."""
        self.assertEqual(self._search('=', 'Fiserv'), self._fiserv('8') | self._others('Fiserv'))
        self.assertEqual(self._search('ilike', 'fise'), self._fiserv('8') | self._others('Fiserv'))
        self.assertEqual(self._search('in', ['OCA', 'Fiserv']),
                         self._fiserv('8', '5') | self._others('Fiserv'))
        self.assertEqual(self._search('ilike', 'creditos'), self._fiserv('6'))

    def test_buscar_distinto_de(self):
        for operator, value in (('!=', 'Fiserv'), ('not ilike', 'fiserv'), ('not in', ['Fiserv'])):
            self.assertEqual(
                self._search(operator, value),
                self.all_tx - self._fiserv('8') - self._others('Fiserv'),
                operator,
            )

    def test_buscar_vacio(self):
        blank = self._fiserv('0', '00', '', False) | self._others(False)
        self.assertEqual(self._search('=', False), blank)
        self.assertEqual(self._search('!=', False), self.all_tx - blank)

    def test_buscar_codigo_desconocido(self):
        self.assertEqual(self._search('=', '77'), self._fiserv('77'))
        self.assertFalse(self._search('=', 'No existe'))
        # En Fiserv se busca lo que se ve; en otro proveedor, lo guardado.
        self.assertEqual(self._search('=', '8'), self._others('8'))

    # --- Lista ---

    def test_columnas_de_la_lista(self):
        view = self.Tx.get_view(self.env.ref('payment.payment_transaction_list').id, 'tree')
        for name in ('acquirer_name', 'authorization_code', 'issuer_name', 'installments'):
            self.assertRegex(view['arch'], r'<field name="%s"[^>]*optional="show"' % name)

    def test_usuario_de_facturacion(self):
        """Quien no es administrador no lee payment.provider: igual abre la lista y busca."""
        user = new_test_user(
            self.env, 'facturacion_5477', groups='base.group_user,account.group_account_invoice')
        self.assertFalse(user.has_group('base.group_system'))
        Tx = self.Tx.with_user(user)
        view = Tx.get_view(self.env.ref('payment.payment_transaction_list').id, 'tree')
        self.assertIn('acquirer_name', view['arch'])
        self.env.flush_all()
        self.env.invalidate_all()
        ids = ('id', 'in', self.all_tx.ids)
        result = Tx.web_search_read([ids], {'acquirer_name': {}, 'issuer_name': {}})
        names = {row['id']: row['acquirer_name'] for row in result['records']}
        self.assertEqual(len(names), len(self.all_tx))
        self.assertEqual(names[self.tx['8'].id], 'Fiserv')
        self.assertEqual(
            Tx.search([ids, ('acquirer_name', 'ilike', 'fiserv')]).ids,
            (self._fiserv('8') | self._others('Fiserv')).sorted().ids,
        )

    def test_lista_sin_consulta_por_fila(self):
        """Leer 40 filas cuesta las mismas consultas que leer 4."""
        rows = self.Tx.browse([self._create_tx(self.fiserv, '8').id for _i in range(40)])
        spec = {name: {} for name in ('acquirer_name', 'issuer_name', 'installments')}

        def count(records):
            self.env.flush_all()
            self.env.invalidate_all()
            start = self.env.cr.sql_log_count
            self.Tx.web_search_read([('id', 'in', records.ids)], spec)
            return self.env.cr.sql_log_count - start

        count(rows)
        self.assertEqual(count(rows[:4]), count(rows))

    # --- Lo que se manda a ITD ---

    def test_anulacion_envia_el_numero(self):
        tx = self._create_tx(self.fiserv, '8', ticket_number='0158', state='done')
        self.assertEqual(tx.acquirer_name, 'Fiserv')
        payment = self.env['account.payment'].new({
            'payment_type': 'outbound', 'company_id': tx.company_id.id,
        })
        itd = FakeVoidITD()
        with patch('requests.post', itd), patch(PROVIDER_PATH + '.threading.Thread'), \
                patch.object(type(self.fiserv), '_fiserv_resolve_pos_id_account_payment',
                             lambda *a: '93000001'):
            data = self.fiserv._prepare_fiserv_itd_void_payload_for_account_payment(payment, False, tx)
            self.fiserv.fiserv_process_financial_purchase_void_contable(data, False)
        sent = itd.calls['processFinancialPurchaseVoidByTicket']
        self.assertEqual(sent['Acquirer'], '8')
        self.assertNotIn('Fiserv', sent.values())

    def test_devolucion_no_envia_el_nombre(self):
        """La devolución identifica el cobro por ticket y fecha: no lleva ``Acquirer``."""
        if 'fiserv_original_transaction_id' not in self.env['account.payment']._fields:
            self.skipTest('Necesita odoo_pos_fiserv_backend')
        tx = self._create_tx(self.fiserv, '8', ticket_number='0158', batch_number='010', state='done')
        self.assertEqual(tx.acquirer_name, 'Fiserv')
        payment = self.env['account.payment'].create({
            'payment_type': 'outbound',
            'partner_type': 'customer',
            'partner_id': self.partner.id,
            'amount': 100.0,
        })
        payment.fiserv_original_transaction_id = tx
        itd = FakeVoidITD()
        with patch('requests.post', itd), patch(PROVIDER_PATH + '.threading.Thread'):
            self.fiserv.fiserv_process_financial_purchase_void_contable(
                {'PosID': '93000001', 'TicketNumber': '0158', 'Acquirer': '8'},
                False, account_payment_id=payment.id)
        sent = itd.calls['processFinancialPurchaseRefund']
        self.assertEqual(sent['TicketNumber'], '0158')
        self.assertNotIn('Acquirer', sent)
        self.assertNotIn('Fiserv', sent.values())
