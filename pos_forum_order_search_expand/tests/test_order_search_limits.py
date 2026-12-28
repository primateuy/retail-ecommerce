# -*- coding: utf-8 -*-
"""Límites de la búsqueda de órdenes del PDV (ticket 3836)."""
from unittest.mock import patch

import psycopg2

from odoo.addons.point_of_sale.models.pos_order import PosOrder as CorePosOrder
from odoo.addons.pos_forum_order_search_expand.models import pos_order as search_module
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged
from odoo.tools import mute_logger

EMPTY = {'ordersInfo': [], 'totalCount': 0}


def all_fields_domain(term):
    """Dominio que arma la caja para el campo "Todo"."""
    return ['|', '|',
            ['tracking_number', 'ilike', '%%%s%%' % term],
            ['pos_reference', 'ilike', term],
            ['partner_id.complete_name', 'ilike', term]]


def old_all_fields_domain(term):
    """El mismo dominio en una caja sin recargar: comodines en los tres campos."""
    value = '%%%s%%' % term
    return ['|', '|',
            ['tracking_number', 'ilike', value],
            ['pos_reference', 'ilike', value],
            ['partner_id.complete_name', 'ilike', value]]


@tagged('post_install', '-at_install')
class TestOrderSearchLimits(TransactionCase):

    def _search(self, domain, core):
        """Llama a la búsqueda; `core` reemplaza al método original de point_of_sale."""
        with patch.object(CorePosOrder, 'search_paid_order_ids', core):
            return self.env['pos.order'].search_paid_order_ids(1, domain, 80, 0)

    def _search_error(self, domain, core):
        """Devuelve la excepción de la búsqueda.

        No se usa assertRaises: en Odoo abre su propio savepoint, que repondría el
        límite y taparía justo lo que se quiere comprobar.
        """
        try:
            self._search(domain, core)
        except Exception as error:  # noqa: BLE001 - se devuelve para revisarla
            return error
        self.fail("La búsqueda debía fallar.")

    def _timeout(self):
        self.env.cr.execute("SHOW statement_timeout")
        return self.env.cr.fetchone()[0]

    def test_01_termino_corto_devuelve_lista_vacia(self):
        calls = []

        def core(orders, *args):
            calls.append(args)
            return {'ordersInfo': [(7, 'fecha')], 'totalCount': 1}

        domains = [build(term) for build in (all_fields_domain, old_all_fields_domain)
                   for term in ('.', '   ', '%%%', '12', 'Li', 'Ñu', 'S.A.', '')]
        domains += [
            [['pos_reference', 'ilike', '%.%']],
            [['partner_id.complete_name', 'ilike', '%Li%']],
            [('partner_id.complete_name', 'ilike', '%Li%')],
            [['tracking_number', 'ilike', '%.%']],
            [['date_order', 'ilike', '%abc%']],
        ]
        for domain in domains:
            with self.subTest(domain=domain):
                self.assertEqual(self._search(domain, core), EMPTY)
                self.assertFalse(calls)

    def test_02_termino_valido_llega_igual_al_core(self):
        calls = []
        expected = {'ordersInfo': [(7, 'fecha')], 'totalCount': 1}

        def core(orders, *args):
            calls.append((orders.env.su, args))
            return expected

        domains = [build(term) for build in (all_fields_domain, old_all_fields_domain)
                   for term in ('012', 'Ana', 'Ñuñ', '001-0004', '4.184.123-4', '%012%')]
        domains += [
            [],
            [['tracking_number', 'ilike', '%7%']],
            [['date_order', 'ilike', '%2026-10-02%']],
            [['pos_reference', 'ilike', '00697-001-0001']],
            [['pos_reference', 'ilike', '%00697-001-0001%']],
        ]
        for domain in domains:
            with self.subTest(domain=domain):
                calls.clear()
                self.assertIs(self._search(domain, core), expected)
                self.assertEqual(calls, [(True, (1, domain, 80, 0))])
                self.assertIs(calls[0][1][1], domain)

    def test_03_mismo_resultado_que_el_core(self):
        config = self.env['pos.config'].search([], limit=1)
        orders = self.env['pos.order']
        for domain in ([], all_fields_domain('012'), [['tracking_number', 'ilike', '%1%']]):
            with self.subTest(domain=domain):
                args = (config.id, domain, 80, 0)
                self.assertEqual(
                    orders.search_paid_order_ids(*args),
                    CorePosOrder.search_paid_order_ids(orders.sudo(), *args))

    def test_04_limite_durante_y_despues_de_la_busqueda(self):
        seen = []

        def core(orders, *args):
            seen.append(self._timeout())
            return EMPTY

        for previous, during, after in (
                ('0', '15s', '0'), ('40s', '15s', '40s'), ('5s', '5s', '5s')):
            with self.subTest(previous=previous):
                seen.clear()
                self.env.cr.execute("SET LOCAL statement_timeout = %s", [previous])
                self._search([], core)
                self.assertEqual(seen, [during])
                self.assertEqual(self._timeout(), after)

    def test_05_corte_por_tiempo(self):
        """El corte lo hace PostgreSQL y la transacción queda usable."""
        partner = self.env['res.partner'].create({'name': 'Previo al corte'})

        def core(orders, *args):
            orders.env.cr.execute("SELECT pg_sleep(3)")
            return EMPTY

        for previous in ('0', '40s'):
            with self.subTest(previous=previous), \
                    patch.object(search_module, 'SEARCH_TIMEOUT_MS', 100), \
                    mute_logger('odoo.sql_db'):
                self.env.cr.execute("SET LOCAL statement_timeout = %s", [previous])
                error = self._search_error([], core)
                self.assertIsInstance(error, UserError)
                self.assertIn('La búsqueda tardó demasiado', str(error))
                self.assertEqual(self._timeout(), previous)
                self.assertEqual(
                    self.env['res.partner'].search([('id', '=', partner.id)]), partner)

    def test_06_corte_con_un_limite_menor_de_la_base(self):
        def core(orders, *args):
            orders.env.cr.execute("SELECT pg_sleep(3)")
            return EMPTY

        self.env.cr.execute("SET LOCAL statement_timeout = '100ms'")
        with mute_logger('odoo.sql_db'):
            error = self._search_error([], core)
        self.assertIsInstance(error, UserError)
        self.assertEqual(self._timeout(), '100ms')

    def test_07_otro_error_pasa_y_repone_el_limite(self):
        def core_python(orders, *args):
            raise ValueError("otro error")

        def core_sql(orders, *args):
            orders.env.cr.execute("SELECT 1/0")

        self.env.cr.execute("SET LOCAL statement_timeout = '40s'")
        for core, expected in (
                (core_python, ValueError), (core_sql, psycopg2.errors.DivisionByZero)):
            with self.subTest(expected=expected), mute_logger('odoo.sql_db'):
                self.assertIsInstance(self._search_error([], core), expected)
                self.assertEqual(self._timeout(), '40s')
