# -*- coding: utf-8 -*-
import logging

from odoo import _, api, models

_logger = logging.getLogger(__name__)


class PosOrder(models.Model):
    """Devolución que junta dos ventas (ticket 3934).

    La caja ya no deja armarla (ticket_screen.js), pero puede llegar de una sin recargar. El
    módulo de puntos lee ``refunded_order_ids`` como si fuera una sola orden y fallaba.
    Con cero o una venta de origen no cambia nada.
    """

    _inherit = "pos.order"

    @api.depends_context("forum_un_solo_origen")
    def _compute_refund_related_fields(self):
        """Con ``forum_un_solo_origen`` muestra sólo la primera venta de origen.

        El campo no se guarda: el contexto lo cambia nada más que durante esa llamada.
        """
        res = super()._compute_refund_related_fields()
        if self.env.context.get("forum_un_solo_origen"):
            for orden in self:
                orden.refunded_order_ids = orden.refunded_order_ids[:1]
        return res

    def _compute_order_name(self):
        """Número y puntos de una devolución de dos ventas.

        El módulo de puntos hace tres cosas acá. Los puntos de lo devuelto salen de las líneas
        de esta orden, así que ya cuentan las dos ventas. Los canjes los devuelve de una sola:
        se hacen antes, venta por venta. Y el número se arma con las dos.
        """
        origenes = self.sudo().refunded_order_ids
        if len(self) != 1 or len(origenes) < 2:
            return super()._compute_order_name()
        self._forum_devolver_canjes(origenes)
        nombre = super(
            PosOrder, self.with_context(forum_un_solo_origen=True))._compute_order_name()
        primera = origenes[0].name
        sufijo = nombre[len(primera):] if nombre.startswith(primera) else ""
        return ",".join(origenes.mapped("name")) + sufijo

    def _forum_facturas_de_origen(self):
        """Facturas de las ventas que devuelve esta orden. Vacío si devuelve menos de dos."""
        self.ensure_one()
        origenes = self.sudo().refunded_order_ids
        return origenes.account_move if len(origenes) > 1 else origenes.account_move.browse()

    def _process_saved_order(self, draft):
        """No intenta en la caja una factura que no se puede hacer.

        Intentarla daría un error que deshace todo: la venta ya cobrada no quedaría guardada.
        Se apaga el pedido antes, donde el core lo decide, como hace pos_cfc_contingencia.
        Cuándo no se puede lo dice pos_order_invoice.py.
        """
        sin_factura = not draft and self.to_invoice and self._forum_motivo_sin_factura()
        if sin_factura:
            self.to_invoice = False
        res = super()._process_saved_order(draft)
        if sin_factura:
            ventas = self.sudo().refunded_order_ids
            _logger.warning("Orden %s: sin factura, devuelve dos facturas (ventas %s). %s",
                            self.pos_reference, ventas.ids, sin_factura)
            # pos.order no tiene historial de mensajes: va en las notas internas de la orden.
            aviso = _(
                "SIN FACTURA: esta orden devuelve artículos de %(cantidad)s ventas con facturas "
                "distintas (%(ventas)s) y no se pudo facturar desde la caja. %(motivo)s El cobro "
                "no se tocó. La factura la resuelve administración.",
                cantidad=len(ventas), ventas=", ".join(ventas.mapped("name")),
                motivo=sin_factura)
            self.note = "\n".join(filter(None, [self.note, aviso]))
        return res

    @api.model
    def forum_devoluciones_sin_factura(self, recibos):
        """Para el aviso de la caja: cuáles de estos recibos quedaron sin factura.

        La caja sólo pregunta por órdenes que devuelven más de una línea y piden factura.
        Pregunta aparte porque, si es un reintento, create_from_ui no devuelve la orden.

        :param list recibos: números de recibo.
        :return list: los que devuelven dos facturas y no se pueden facturar. Si la factura
            falló por otra causa no es este aviso: con OCA avisa el del 3738.
        """
        ordenes = self.search([
            ("pos_reference", "in", recibos), ("account_move", "=", False),
            ("state", "in", ("paid", "done"))])
        return ordenes.filtered(
            lambda orden: orden._forum_motivo_sin_factura()).mapped("pos_reference")

    def _forum_devolver_canjes(self, origenes):
        """Devuelve los puntos canjeados en cada venta de origen, una sola vez por venta.

        Usa ``check``, la misma marca del módulo de puntos, que después no los repite.
        """
        self.ensure_one()
        for origen in origenes.filtered(lambda orden: not orden.check):
            canjes = origen.lines.filtered(lambda linea: (
                linea.is_reward_line and linea.points_cost and linea.coupon_id
                and linea.coupon_id.partner_id == self.partner_id))
            for canje in canjes:
                canje.coupon_id.points += canje.points_cost
            if canjes:
                origen.check = True
                _logger.info("Orden %s: se devolvieron los canjes de la venta %s.",
                             self.pos_reference, origen.name)
