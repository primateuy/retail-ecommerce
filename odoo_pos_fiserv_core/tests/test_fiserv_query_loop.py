# -*- coding: utf-8 -*-
"""
Ciclo de consultas ITD: reverso, cancelación y confirm fallido (tarea 3732).

Especificación Fiserv ITD v3.5:
- pág. 22, punto B: tras leer la tarjeta, una nueva consulta en lugar del confirm
  confirma la venta con los datos originales.
- pág. 26: el reverso queda encolado en el pinpad y se manda al sello antes de la
  operación siguiente.
- pág. 28-30: ``cancelFinancialPurchase`` vale (con NeedToReadCard) hasta la confirmación;
  después ITD responde 999.
- FAQ 3-4, pág. 86-87: se reversa sólo cuando no se conoce el resultado de una operación
  en la que ya se leyó la tarjeta.

Caso real (staging 09/12/2026): la tx 27934 venció y se mandó un reverso.
"""

from unittest.mock import patch

from odoo.tests import tagged
from odoo.tests.common import TransactionCase

from .itd_fake import FakeITD

PURCHASE = {
    'PosID': '15600943', 'SystemId': 'SYS', 'Branch': '1', 'ClientAppId': '1', 'UserId': '2',
    'TransactionDateTimeyyyyMMddHHmmssSSS': '20261215135959000',
    'Amount': '377665', 'Quotas': 1, 'Plan': 0, 'Currency': '858',
    'TaxRefund': 1, 'TaxAmount': '68104', 'TaxableAmount': '309561',
    'InvoiceAmount': '377665', 'InvoiceNumber': '0101116', 'Installments': 1,
    'TicketNumber': '', 'NeedToReadCard': True,
}


@tagged('post_install', '-at_install', 'fiserv_3732')
class TestFiservQueryLoop(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.provider = cls.env['payment.provider'].create({
            'name': 'Fiserv test 3732 loop',
            'code': 'fiserv',
            'state': 'test',
            'fiserv_url_webservice': 'simulado',
            'fiserv_system_id': 'SYS',
            'fiserv_terminal_ids': [(0, 0, {'name': 'T1', 'pos_id': '15600943'})],
        })

    def _run(self, fake):
        """Compra + ciclo de consultas contra el simulador (sin red ni esperas)."""
        with patch('requests.post', fake), patch('time.sleep', lambda *_a: None):
            start = fake('simulado/processFinancialPurchase', json=PURCHASE).json()
            tid = str(start['TransactionId'])
            query = {k: PURCHASE[k] for k in ('PosID', 'SystemId', 'Branch', 'ClientAppId', 'UserId')}
            query.update(TransactionId=tid, TransactionDateTimeyyyyMMddHHmmssSSS='x')
            return self.env['payment.transaction'].fiserv_run_purchase_query_loop(
                self.provider, query, 'simulado', tid, False,
                original_purchase_data=dict(PURCHASE),
            )

    def test_vence_sin_lectura_cancela_y_no_reversa(self):
        """Sin RC 12 no hubo tarjeta: cancelFinancialPurchase (pág. 28), nunca reverso."""
        fake = FakeITD('sin_lectura')
        result = self._run(fake)
        self.assertIn('/cancelFinancialPurchase', fake.endpoints())
        self.assertNotIn('/processFinancialReverse', fake.endpoints())
        self.assertEqual(result['ResponseCode'], '11')
        self.assertTrue(result.get('cancel_success'))

    def test_cancel_payload_es_el_de_la_espec(self):
        """El cancel lleva los campos de pág. 29 (PosID, SystemId, …, TransactionId)."""
        fake = FakeITD('sin_lectura')
        self._run(fake)
        cancel = fake.payloads('/cancelFinancialPurchase')[0]
        self.assertEqual(
            set(cancel),
            {'PosID', 'SystemId', 'Branch', 'ClientAppId', 'UserId',
             'TransactionDateTimeyyyyMMddHHmmssSSS', 'TransactionId'},
        )

    def test_cancel_rechazado_cae_al_reverso(self):
        """Si ITD no acepta el cancel (999: la tarjeta se leyó en el medio), se reversa como antes."""
        fake = FakeITD('sin_lectura', cancel_rc=999)
        result = self._run(fake)
        self.assertEqual(
            fake.endpoints()[-2:], ['/cancelFinancialPurchase', '/processFinancialReverse'])
        self.assertTrue(result.get('reverse_processed'))

    def test_vence_con_tarjeta_leida_reversa(self):
        """Tarjeta leída y confirmada y el resultado no llega (~3 min de consultas): reverso (FAQ 4), sin cancel."""
        fake = FakeITD('leida_y_vence')
        result = self._run(fake)
        self.assertIn('/processFinancialReverse', fake.endpoints())
        self.assertNotIn('/cancelFinancialPurchase', fake.endpoints())
        self.assertTrue(result.get('reverse_processed'))

    def test_confirm_999_sigue_consultando_hasta_el_resultado(self):
        """Confirm 999: no se corta; la consulta siguiente confirma (pág. 22 B) y llega la aprobación."""
        fake = FakeITD('confirm_999')
        result = self._run(fake)
        self.assertEqual(str(result['ResponseCode']), '0')
        self.assertEqual(result.get('PosResponseCode'), '00')
        self.assertEqual(fake.endpoints().count('/processConfirmFinancialPurchase'), 1)
        self.assertNotIn('/processFinancialReverse', fake.endpoints())

    def test_aprobado_confirma_una_vez(self):
        """Flujo normal: un solo confirm tras RC 12 y resultado aprobado."""
        fake = FakeITD('aprobado')
        result = self._run(fake)
        self.assertEqual(fake.endpoints().count('/processConfirmFinancialPurchase'), 1)
        self.assertEqual(result.get('PosResponseCode'), '00')
        self.assertNotIn('/cancelFinancialPurchase', fake.endpoints())

    def test_rt_cero_con_tarjeta_leida_no_reversa_un_aprobado(self):
        """RC 12 con RemainingExpirationTime 0: el vencimiento es para cuando NO se lee la
        tarjeta (pág. 50); se confirma y se espera la aprobación, sin reverso."""
        fake = FakeITD('leida_rt0_aprueba')
        result = self._run(fake)
        self.assertEqual(result.get('PosResponseCode'), '00')
        self.assertNotIn('/processFinancialReverse', fake.endpoints())

    def test_red_caida_tras_lectura_reversa(self):
        """Tarjeta leída y ITD deja de responder: tras 3 errores seguidos, reverso (FAQ 4, pág. 87)."""
        fake = FakeITD('red_tras_lectura')
        result = self._run(fake)
        self.assertEqual(fake.endpoints()[-1], '/processFinancialReverse')
        self.assertNotIn('/cancelFinancialPurchase', fake.endpoints())
        self.assertTrue(result.get('reverse_processed'))

    def test_un_corte_de_red_no_corta_el_cobro(self):
        """Un error de red aislado se reintenta: el cobro termina aprobado y sin reverso."""
        fake = FakeITD('red_un_corte')
        result = self._run(fake)
        self.assertEqual(result.get('PosResponseCode'), '00')
        self.assertNotIn('/processFinancialReverse', fake.endpoints())

    def test_limite_de_consultas_sin_tarjeta_cancela(self):
        """Sin RemainingExpirationTime y sin tarjeta, el límite de consultas cancela (pág. 28)."""
        fake = FakeITD('sin_rt')
        result = self._run(fake)
        self.assertEqual(fake.endpoints()[-1], '/cancelFinancialPurchase')
        self.assertTrue(result.get('cancel_success'))

    def test_999_de_itd_tras_lectura_es_resultado_desconocido(self):
        """Con la tarjeta leída, un 999 de ITD no es un rechazo: se insiste y, si sigue, reverso (FAQ 4)."""
        fake = FakeITD('itd_999_tras_lectura')
        result = self._run(fake)
        self.assertEqual(fake.endpoints()[-1], '/processFinancialReverse')
        self.assertEqual(fake.endpoints().count('/processFinancialPurchaseQuery'), 2 + 3)
        self.assertTrue(result.get('reverse_success'))

    def test_rc10_rt0_tras_lectura_no_reversa(self):
        """Con la tarjeta leída se ignora el vencimiento aunque ITD informe 10 con RT 0 (pág. 50)."""
        fake = FakeITD('rc10_rt0_tras_lectura')
        result = self._run(fake)
        self.assertEqual(result.get('PosResponseCode'), '00')
        self.assertNotIn('/processFinancialReverse', fake.endpoints())

    def test_reverso_fallido_se_reintenta_y_avisa_no_reintentar(self):
        """Si el reverso no sale, se reintenta y el mensaje pide NO reintentar el cobro."""
        fake = FakeITD('red_tras_lectura', reverse_rc=999)
        result = self._run(fake)
        self.assertEqual(fake.endpoints().count('/processFinancialReverse'), 3)
        self.assertFalse(result.get('reverse_success'))
        self.assertIn('NO reintente', result.get('msg'))

    def test_error_interno_con_tarjeta_leida_cierra_con_reverso(self):
        """Una excepción del propio ciclo tras la lectura no abandona la operación: reverso."""
        fake = FakeITD('aprobado')
        with patch(
            'odoo.addons.odoo_pos_fiserv_core.models.fiserv_utils._fiserv_build_confirm_financial_purchase_payload',
            side_effect=KeyError('x'),
        ):
            result = self._run(fake)
        self.assertIn('/processFinancialReverse', fake.endpoints())
        self.assertTrue(result.get('reverse_processed'))
