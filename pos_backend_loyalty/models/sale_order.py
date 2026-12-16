# -*- coding: utf-8 -*-
from odoo import fields, models

from .loyalty_program import TIPOS_FUERA_DEL_POS_BACKEND

# Contexto con el que corre el motor de sale_loyalty para el POS Backend: el
# sombra del ticket y el sale.order real del cobro.
CTX_POS_BACKEND = "pos_backend_loyalty"


class SaleOrder(models.Model):
    _inherit = "sale.order"

    def _pos_backend_is_pos_sale(self):
        """Si la venta es del POS Backend: por el contexto (el sombra y el
        cobro) o por sus líneas, que nacen atadas al pedido del POS.

        Lo segundo es lo que cubre `action_confirm`: sale_loyalty vuelve a
        correr el motor al confirmar, sin nuestro contexto, y sin esto
        buscaría los programas de Ventas.
        """
        if self.env.context.get(CTX_POS_BACKEND):
            return True
        return bool(self and self.order_line.pos_backend_order_line_id)

    def _pos_backend_swap_channel(self, domain, field):
        """Cambia «disponible en Ventas» por «disponible en POS Backend».

        `sale_loyalty` filtra los programas por `sale_ok` en dos lugares
        (`_get_program_domain` y `_get_trigger_domain`). Con el contexto del
        POS Backend se filtra por `pos_backend_ok`, y se sacan los tipos que
        el POS Backend no aplica. Así un programa solo de Ventas no entra
        nunca en una venta del mostrador, ni en el ticket ni al confirmar.
        """
        if not self._pos_backend_is_pos_sale():
            return domain
        nuevo = []
        for hoja in domain:
            if isinstance(hoja, (list, tuple)) and len(hoja) == 3 and hoja[0] == field:
                nuevo.append((field.replace("sale_ok", "pos_backend_ok"), "=", True))
            else:
                nuevo.append(hoja)
        tipo = field.replace("sale_ok", "program_type")
        return nuevo + [(tipo, "not in", list(TIPOS_FUERA_DEL_POS_BACKEND))]

    def _get_program_domain(self):
        return self._pos_backend_swap_channel(super()._get_program_domain(), "sale_ok")

    def _get_trigger_domain(self):
        return self._pos_backend_swap_channel(
            super()._get_trigger_domain(), "program_id.sale_ok")

    def _get_no_effect_on_threshold_lines(self):
        """Las líneas que vienen de OTRA promoción del POS no cuentan.

        La promoción de tarjeta Getnet llega a la venta como una línea
        negativa común. El motor la contaría en la base de sus porcentajes y
        en los mínimos, y el sale.order real ya no daría lo que dio el
        ticket, que se calcula sin ella (decisión 76: la de tarjeta va sobre
        lo que queda después del programa, no al revés).
        """
        lineas = super()._get_no_effect_on_threshold_lines()
        return lineas | self.order_line.filtered("pos_backend_ignore_loyalty")

    def _get_not_rewarded_order_lines(self):
        return super()._get_not_rewarded_order_lines().filtered(
            lambda linea: not linea.pos_backend_ignore_loyalty)


class SaleOrderLine(models.Model):
    _inherit = "sale.order.line"

    pos_backend_ignore_loyalty = fields.Boolean(
        string="Fuera de las promociones (POS Backend)",
        copy=False,
        help="Línea de otra promoción del POS: no cuenta para los programas.",
    )
