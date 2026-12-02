# -*- coding: utf-8 -*-
"""
Post-migration 17.0.2.0.12 odoo_pos_fiserv_backend.

Desmarca «Cobrar en terminal Fiserv» en los pagos en borrador cuyo método de
pago no es Fiserv. Quedaron así antes de este arreglo: el form abría en el
diario Fiserv, el onchange tildaba el check y no lo destildaba al pasar a
efectivo / «Manual», dejando el pago con «Crear transacción» en lugar de
«Confirmar».
"""

import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    pagos = env['account.payment'].search([
        ('state', '=', 'draft'),
        ('fiserv_charge_on_pos', '=', True),
    ])
    limpiados = pagos._fiserv_clear_stale_charge_flag()
    _logger.info(
        "odoo_pos_fiserv_backend 17.0.2.0.12: check Fiserv desmarcado en %s "
        "pagos en borrador sin método Fiserv: %s",
        len(limpiados), limpiados.mapped('name'),
    )
