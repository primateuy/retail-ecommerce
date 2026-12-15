# -*- coding: utf-8 -*-
"""Columnas de «cobrada con OCA y sin factura» (ticket 3738, Forum, 02/12/2026).

1. Se crean las columnas antes de que el ORM las vea. ``oca_factura_pendiente`` es un compute
   guardado: si la columna no existe, Odoo lo calcula para TODAS las órdenes del PDV al
   actualizar, y son muchas. Creada acá, nace en falso y no se recalcula nada.
2. Se marcan las órdenes que ya cayeron en el caso: las que tienen en el chatter el mensaje
   que deja ``_generate_pos_order_invoice`` y siguen sin factura. Así aparecen en el filtro
   «Cobradas sin factura (OCA)» las anteriores al arreglo, como la del ticket.
"""
import logging

_logger = logging.getLogger(__name__)

MOTIVO_HISTORICO = (
    "Marcada al actualizar el módulo: el chatter registra que la factura automática "
    "falló después del cobro OCA. El motivo está en ese mensaje."
)


def migrate(cr, version):
    if not version:
        return
    cr.execute("""
        ALTER TABLE pos_order
            ADD COLUMN IF NOT EXISTS oca_factura_error text,
            ADD COLUMN IF NOT EXISTS oca_factura_pendiente boolean
    """)
    cr.execute("""
        UPDATE pos_order o
           SET oca_factura_error = %s,
               oca_factura_pendiente = TRUE
         WHERE o.account_move IS NULL
           AND o.oca_factura_error IS NULL
           AND o.id IN (
                SELECT m.res_id
                  FROM mail_message m
                 WHERE m.model = 'pos.order'
                   AND m.body ILIKE %s
           )
    """, (MOTIVO_HISTORICO, '%tras cobrar en terminal OCA%'))
    _logger.info("OCA: %s órdenes cobradas sin factura marcadas para refacturar.", cr.rowcount)
