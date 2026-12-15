# -*- coding: utf-8 -*-
"""El aparato de cada medio, para el cierre de lote (B26, decisión 55).

pos_backend pide un cierre de lote por aparato; el aparato de un medio Getnet
es su pinpad (`getnet_terminal_id`), no la caja. Sin la clave, una caja con
dos pinpads cerraba el lote de uno solo.
"""

from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestClaveDeAparato(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        provider = cls.env['payment.provider'].create({
            'name': 'Getnet Clave Aparato',
            'code': 'getnet',
            'getnet_url_webservice': 'https://testing.example.invalid',
            'getnet_emp_cod': 'NEWAGE',
            'getnet_emp_hash': 'FAKEHASH00000000FAKEHASH00000000',
            'state': 'test',
        })
        Terminal = cls.env['getnet.pos.terminal']
        cls.pinpad_1 = Terminal.create(
            {'name': 'Pinpad 1', 'term_cod': 'T00071', 'payment_provider_id': provider.id})
        cls.pinpad_2 = Terminal.create(
            {'name': 'Pinpad 2', 'term_cod': 'T00072', 'payment_provider_id': provider.id})
        local = cls.env['pos_backend.local'].create({'name': 'Local Clave Aparato'})
        cls.box = cls.env['pos_backend.box'].create(
            {'name': 'Caja Clave Aparato', 'local_id': local.id})
        cls.journal = cls.env['account.journal'].create({
            'name': 'Tarjetas Clave Aparato', 'type': 'bank', 'code': 'TCLAV',
            'company_id': cls.box.company_id.id,
        })

    def _medio(self, nombre, pinpad=None, **extra):
        vals = {
            'box_id': self.box.id,
            'name': nombre,
            'payment_type': 'integrado',
            'journal_id': self.journal.id,
        }
        if pinpad:
            vals.update(terminal_provider='getnet', getnet_terminal_id=pinpad.id)
        vals.update(extra)
        return self.env['pos_backend.box.payment.method'].create(vals)

    def _clave(self, medio):
        if not hasattr(type(medio), '_get_terminal_device_key'):
            self.fail('el medio no tiene _get_terminal_device_key')
        return medio._get_terminal_device_key()

    def test_dos_medios_en_el_mismo_pinpad_dan_la_misma_clave(self):
        credito = self._medio('Crédito', self.pinpad_1)
        debito = self._medio('Débito', self.pinpad_1)
        self.assertEqual(self._clave(credito), ('getnet', self.pinpad_1.id))
        self.assertEqual(self._clave(credito), self._clave(debito))

    def test_dos_pinpads_dan_claves_distintas(self):
        uno = self._medio('Getnet caja 1', self.pinpad_1)
        dos = self._medio('Getnet caja 2', self.pinpad_2)
        self.assertNotEqual(self._clave(uno), self._clave(dos))

    def test_el_archivado_y_su_reemplazo_en_el_mismo_pinpad(self):
        viejo = self._medio('Getnet viejo', self.pinpad_1)
        nuevo = self._medio('Getnet nuevo', self.pinpad_1)
        # `active` llega con T6 de pos_backend: con un pos_backend anterior
        # no hay archivado, y la clave tampoco depende de él.
        if 'active' in viejo._fields:
            viejo.active = False
            self.assertFalse(viejo.active)
        self.assertEqual(self._clave(viejo), self._clave(nuevo))

    def test_un_medio_sin_getnet_no_toma_la_clave_de_getnet(self):
        efectivo = self.env['pos_backend.box.payment.method'].create({
            'box_id': self.box.id, 'name': 'Efectivo Clave Aparato',
            'payment_type': 'efectivo', 'journal_id': self.journal.id,
        })
        clave = self._clave(efectivo)
        self.assertNotEqual(clave[0], 'getnet')
        self.assertNotEqual(clave, self._clave(self._medio('Otro', self.pinpad_1)))
