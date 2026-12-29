# -*- coding: utf-8 -*-
"""La devolución lleva el número de la factura original, o 0 si no hay.

Con una terminal real, dos de dos fallaron: el campo no iba. El simulador
aprobaba igual y ninguna prueba lo vio.
"""

import uuid
from unittest.mock import patch

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

from odoo.addons.odoo_pos_getnet_core.models import getnet_utils
from odoo.addons.odoo_pos_getnet_core.models import payment_transaction as pt_mod
from odoo.addons.odoo_pos_getnet_core.tests.common import (
    FALTA_FACTURA,
    _RelojDeLaboratorio,
    rechazo_de_getnet,
)

from .test_getnet_pos_backend import APROBADA, POSTEO_OK

CFE = ('<RespBody><ErrorCode>0</ErrorCode><Resp><a:NumeroCfe>%s</a:NumeroCfe>'
       '<a:Serie>A</a:Serie></Resp></RespBody>')


@tagged('post_install', '-at_install')
class TestDevolucionFactura(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        env.company.pos_backend_refund_creates_payment = True
        env['pos_backend.authorization.rule'].search(
            [('company_id', '=', env.company.id)]).write({'active': False})
        cls.provider = env['payment.provider'].create({
            'name': 'Getnet DEV', 'code': 'getnet', 'state': 'test',
            'getnet_url_webservice': 'https://testing.example.invalid',
            'getnet_emp_cod': 'NEWAGE', 'getnet_emp_hash': 'FAKEHASH00000000FAKEHASH00000000'})
        cls.terminal = env['getnet.pos.terminal'].create({
            'name': 'Pinpad DEV', 'term_cod': 'T00077', 'payment_provider_id': cls.provider.id})
        cls.local = env['pos_backend.local'].create({'name': 'Local DEV'})
        tipo = env['sale.order.type'].sudo().create({
            'name': 'Tipo DEV', 'company_id': (cls.local.company_id or env.company).id})
        cls.local.order_type_ids = [(6, 0, tipo.ids)]
        cls.box = env['pos_backend.box'].create({'name': 'Caja DEV', 'local_id': cls.local.id})
        # Diario de ventas aislado: ningún comprobante se emite de verdad.
        env['account.journal'].create({
            'name': 'Ventas DEV', 'type': 'sale', 'code': 'VDEVX', 'sequence': 1,
            'company_id': cls.box.company_id.id, 'l10n_latam_use_documents': False})
        diario = env['account.journal'].create({
            'name': 'Tarjetas DEV', 'type': 'bank', 'code': 'TDEVX',
            'company_id': cls.box.company_id.id})
        (diario.inbound_payment_method_line_ids | diario.outbound_payment_method_line_ids
         ).payment_account_id = diario.default_account_id
        cls.metodo = env['pos_backend.box.payment.method'].create({
            'box_id': cls.box.id, 'name': 'Getnet DEV', 'payment_type': 'integrado',
            'journal_id': diario.id, 'available_for_collect': True,
            'terminal_provider': 'getnet', 'getnet_terminal_id': cls.terminal.id})
        cls.usuario = env['res.users'].create({
            'name': 'Manager DEV', 'login': 'manager_dev_4858', 'email': 'dev4858@example.com',
            'group_ids': [(6, 0, [env.ref('pos_backend.group_pos_manager').id])]})
        cls.producto = env['product.product'].create({
            'name': 'Producto DEV', 'list_price': 100.0, 'taxes_id': [(5, 0, 0)]})
        cls.partner = env['res.partner'].create({'name': 'Cliente DEV'})
        cls.lista = env['product.pricelist'].create({
            'name': 'Lista DEV', 'currency_id': env.company.currency_id.id,
            'company_id': env.company.id})
        cls.sesion = env['pos_backend.session'].with_user(cls.usuario)._open(cls.box.id, [])
        cls.app = env['pos_backend.app'].with_user(cls.usuario)

    def setUp(self):
        super().setUp()
        self.patch(type(self.env['pos_backend.terminal.getnet']), '_getnet_en_cursor_propio',
                   lambda modelo, trabajo: trabajo(self.env))
        self.enviado = []
        self.rechaza_dev = False
        tickets = iter(range(7001, 7100))

        def getnet(prov, metodo, params):
            if metodo == 'PostearTransaccion':
                self.enviado.append(params)
                rechazo = rechazo_de_getnet(metodo, params)
                if self.rechaza_dev and params['Transaccion']['Operacion'] == 'DEV':
                    rechazo = dict(FALTA_FACTURA)
                return rechazo or dict(POSTEO_OK, TokenNro=uuid.uuid4().hex), '', ''
            return dict(APROBADA, Ticket=str(next(tickets))), '', ''
        self.patch(type(self.provider), '_getnet_soap_transaccion', getnet)
        self.patch(pt_mod, 'time', _RelojDeLaboratorio(iter(range(1000))))

    # ------------------------------------------------------------------
    def _cobrado(self):
        """Una venta de 10 x 100, cobrada con Getnet y sin finalizar."""
        order = self.env['pos_backend.order'].with_user(self.usuario).create({
            'partner_id': self.partner.id, 'local_id': self.local.id,
            'pricelist_id': self.lista.id})
        self.env['pos_backend.order.line'].with_user(self.usuario).create({
            'order_id': order.id, 'product_id': self.producto.id,
            'quantity': 10.0, 'price_unit': 100.0})
        order.action_send_to_collect()
        order.action_take()
        self.app.add_payment_line(order.id, self.metodo.id, 1000.0)
        return order

    def _finalizado(self, numero=None):
        """La misma, finalizada; con ``numero``, con su CFE firmado."""
        order = self._cobrado()
        self.app.finalize_order(order.id)
        factura = order.sudo().invoice_ids.filtered(lambda m: m.move_type == 'out_invoice')
        self.assertEqual(len(factura), 1)
        if numero:
            factura.write({'cfe': CFE % numero, 'cfe_type': '101'})
        return order

    def _devolver(self, order, cantidad):
        return self.app.process_return(
            order.id, [{'line_id': order.line_ids.id, 'quantity': cantidad}],
            session_id=self.sesion.id, request_uid=uuid.uuid4().hex)

    def _comprobar(self, monto, numero):
        """Una sola devolución, con el campo en el mensaje que sale de verdad."""
        params, = [p for p in self.enviado if p['Transaccion']['Operacion'] == 'DEV']
        self.assertEqual(params['Transaccion']['Monto'], monto)
        sobre = getnet_utils.getnet_build_soap_envelope('PostearTransaccion', params).decode()
        self.assertIn('<dc:FacturaNro>%s</dc:FacturaNro>' % numero, sobre)
        self.assertIn('<dc:TicketOriginal>7001</dc:TicketOriginal>', sobre)
        self.assertNotIn('FacturaMonto', sobre)

    # ------------------------------------------------------------------
    def test_reversar_antes_de_finalizar_va_en_cero(self):
        order = self._cobrado()
        self.app.reverse_payment_line(order.payment_line_ids.id)
        self.assertEqual(order.payment_line_ids.integration_state, 'reversado')
        self._comprobar(100000, 0)

    def test_devolver_entera_lleva_el_numero_de_la_factura_original(self):
        order = self._finalizado(numero=4321)
        self._devolver(order, 10.0)
        self.assertEqual(order.return_order_ids.payment_line_ids.integration_state, 'devuelto')
        self._comprobar(100000, 4321)

    def test_devolver_una_parte_lleva_el_numero_de_la_factura_original(self):
        order = self._finalizado(numero=4321)
        self._devolver(order, 3.0)
        self.assertEqual(order.return_order_ids.payment_line_ids.amount_currency, -300.0)
        self._comprobar(30000, 4321)

    def test_no_es_el_numero_de_la_nota_de_credito(self):
        order = self._finalizado(numero=4321)
        nota = order.sudo().invoice_ids.copy({'move_type': 'out_refund'})
        nota.write({'cfe': CFE % 9999, 'cfe_type': '102'})
        order.sudo().invoice_ids = [(4, nota.id)]
        self._devolver(order, 3.0)
        self._comprobar(30000, 4321)

    def test_factura_sin_firmar_va_en_cero(self):
        self._devolver(self._finalizado(), 3.0)
        self._comprobar(30000, 0)

    def test_con_dos_facturas_no_se_elige_una(self):
        order = self._finalizado(numero=4321)
        otra = order.sudo().invoice_ids.copy()
        otra.action_post()
        otra.write({'cfe': CFE % 5555, 'cfe_type': '101'})
        order.sudo().invoice_ids = [(4, otra.id)]
        self._devolver(order, 3.0)
        self._comprobar(30000, 0)

    def test_se_pasa_a_cero_cambiando_una_linea(self):
        order = self._finalizado(numero=4321)
        with patch.object(pt_mod, 'GETNET_DEVOLUCION_CON_FACTURA_ORIGINAL', False):
            self._devolver(order, 3.0)
        self._comprobar(30000, 0)

    def test_el_cobro_lleva_lo_mismo_de_siempre(self):
        self._cobrado()
        cobro = dict(self.enviado[0]['Transaccion'])
        self.assertEqual(cobro.pop('EmpHASH'), 'FAKEHASH00000000FAKEHASH00000000')
        self.assertEqual(cobro, {
            'EmpCod': 'NEWAGE', 'TermCod': 'T00077', 'Operacion': 'VTA', 'Monto': 100000,
            'FacturaNro': 0,
            'MonedaISO': getnet_utils.getnet_moneda_iso(self.env.company.currency_id.name)})

    # ------------------------------------------------------------------
    def test_el_error_de_getnet_se_ve_completo_en_la_pantalla(self):
        """
        Al devolver, pos_backend prueba dos veces y mostraba el segundo
        mensaje, «ya hubo un intento»: el de Getnet no se veía nunca.
        """
        self.rechaza_dev = True
        order = self._finalizado()
        with self.assertRaises(UserError) as error:
            self._devolver(order, 3.0)
        self.assertIn('CAMPO REQUERIDO VERIFIQUE FACTURA', str(error.exception))

    def test_el_error_de_getnet_se_ve_completo_al_reversar(self):
        self.rechaza_dev = True
        order = self._cobrado()
        with self.assertRaises(UserError) as error:
            self.app.reverse_payment_line(order.payment_line_ids.id)
        self.assertIn('CAMPO REQUERIDO VERIFIQUE FACTURA', str(error.exception))
