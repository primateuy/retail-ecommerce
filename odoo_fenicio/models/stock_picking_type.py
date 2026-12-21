# -*- coding: utf-8 -*-
from odoo import models

# Marca de contexto: la lista de traslados muestra el número de orden de Fenicio.
CONTEXTO_NUMERO_FENICIO = 'fenicio_numero_visible'


class StockPickingType(models.Model):
    _inherit = 'stock.picking.type'

    def _get_action(self, action_xmlid):
        """Muestra el número de Fenicio en la lista de un tipo de operación con pedidos web.

        Ticket 3808: Preparo de Pedidos WEB se abre desde el tipo de operación y usa la
        lista general de traslados; en los demás tipos la columna saldría vacía. Se decide
        por los datos (el tipo ya tiene traslados de ventas de Fenicio) y no por un ajuste,
        así no hay nada que configurar en cada ambiente.
        """
        action = super()._get_action(action_xmlid)
        if self and self._fenicio_tiene_pedidos():
            action['context'] = dict(action['context'], **{CONTEXTO_NUMERO_FENICIO: True})
        return action

    def _fenicio_tiene_pedidos(self):
        """Si el tipo de operación tiene algún traslado de una venta de Fenicio."""
        self.ensure_one()
        return bool(self.env['stock.picking'].sudo().search_count([
            ('picking_type_id', '=', self.id),
            ('sale_id.id_order_fenicio', '!=', False),
        ], limit=1))
