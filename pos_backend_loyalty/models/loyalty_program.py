# -*- coding: utf-8 -*-
from odoo import fields, models

# Tipos de programa que el POS Backend NO aplica en v1: son medios de pago
# (tarjeta de regalo, billetera) o acumulación de puntos (la «Fidelidad» de
# §9). Ver doc del módulo y B37 §3.7.
TIPOS_FUERA_DEL_POS_BACKEND = ("gift_card", "ewallet", "loyalty")


class LoyaltyProgram(models.Model):
    _inherit = "loyalty.program"

    # APAGADO POR DEFECTO (decisión 77): prendido, todo programa que hoy es
    # solo de Ventas empezaría a aplicarse en el mostrador sin que nadie lo
    # decida.
    pos_backend_ok = fields.Boolean(
        string="POS Backend",
        default=False,
        help="El programa se aplica en las ventas del POS Backend.",
    )
