# -*- coding: utf-8 -*-
"""
Nombre del emisor con las marcas archivadas (tarea 5477).

Odoo archiva las marcas al deshabilitar el proveedor y no las reactiva al volver a
habilitarlo. Sin buscarlas entre las archivadas se guardaría el nombre del chip, que
puede decir «VISA CREDIT» en una tarjeta de débito.
"""

from odoo.fields import Command
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install', 'fiserv_5477')
class TestFiservIssuerName(TransactionCase):

    def _issuer_name(self, brand_active):
        method = self.env.ref('odoo_pos_fiserv_core.payment_method_fiserv')
        # Odoo sólo deja activar una marca si un proveedor habilitado usa su método.
        provider = self.env['payment.provider'].create({
            'name': 'Fiserv prueba 5477', 'code': 'fiserv', 'state': 'test',
            'fiserv_url_webservice': 'https://itd.example.invalid/v2/ITDService',
            'payment_method_ids': [Command.set(method.ids)],
        })
        brand = self.env.ref('odoo_pos_fiserv_core.brand_fiserv_11')
        brand.active = brand_active
        tx = self.env['payment.transaction'].create({
            'provider_id': provider.id,
            'payment_method_id': method.id,
            'reference': 'PRUEBA-5477-EMISOR',
            'amount': 100.0,
            'currency_id': self.env.company.currency_id.id,
            'partner_id': self.env.company.partner_id.id,
        })
        tx._fiserv_persist_query_result({
            'ResponseCode': '0', 'PosResponseCode': '00', 'Issuer': 11,
            'EmvApplicationName': 'VISA CREDIT', 'Ticket': '0158',
        })
        return tx.issuer_name, brand.name

    def test_marca_archivada(self):
        saved, brand_name = self._issuer_name(False)
        self.assertEqual(saved, brand_name)

    def test_marca_activa(self):
        saved, brand_name = self._issuer_name(True)
        self.assertEqual(saved, brand_name)
