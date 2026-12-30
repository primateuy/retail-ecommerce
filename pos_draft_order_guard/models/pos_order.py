# -*- coding: utf-8 -*-
import logging

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_compare, float_is_zero

_logger = logging.getLogger(__name__)


class PosOrder(models.Model):
    """Una orden ya cobrada no puede perder líneas (ticket 3934).

    Al guardar una orden que ya existe, el core borra las líneas guardadas y pone las que
    llegan. Si la caja la tenía incompleta (descarta los productos que no cargó), se
    pierden. Acá se rechaza, en los dos caminos por los que entra:

    - guardada en Nuevo: ``_process_order`` la recibe en ``existing_order``;
    - guardada y Pagada: ``create_from_ui`` pregunta con ``_is_the_same_order``.

    Los dos usan la orden que el core ya buscó. En una venta nueva no se consulta nada.
    """

    _inherit = "pos.order"

    pdog_cobro_sin_terminar = fields.Boolean(
        string="Cobrada y quedó en Nuevo",
        copy=False,
        readonly=True,
        # Sin valor por defecto ni índice: instalar no recorre la tabla. El grupo impide que
        # un usuario de caja la escriba por RPC; el módulo la usa con sudo.
        groups="point_of_sale.group_pos_manager",
        help="La caja validó la orden, pero un error impidió marcarla Pagada. Sirve mientras "
             "la orden siga en Nuevo.",
    )

    def _process_saved_order(self, draft):
        """Marca la orden que la caja validó y no llegó a Pagada. Si llegó, no escribe nada."""
        res = super()._process_saved_order(draft)
        if not draft and self.state == "draft":
            self.sudo().pdog_cobro_sin_terminar = True
        return res

    @api.model
    def _process_order(self, order, draft, existing_order):
        """No deja pisar una orden cobrada con otra a la que le faltan líneas."""
        if existing_order and existing_order._pdog_verificar(order["data"], draft):
            # Borrador automático: no se corta la caja, y la guardada queda como estaba.
            return existing_order.id
        return super()._process_order(order, draft, existing_order)

    def _is_the_same_order(self, data, existing_order):
        """Sin esto, una orden Pagada que vuelve incompleta se guarda como otra venta."""
        if (existing_order._pdog_misma_venta(data)
                and existing_order._pdog_lineas_que_faltan(data)
                and not existing_order._pdog_completa_en_otra(data)):
            existing_order._pdog_verificar(data)
        return super()._is_the_same_order(data, existing_order)

    def _pdog_completa_en_otra(self, data):
        """
        Indica si lo que manda la caja ya está completo en otra orden con el mismo recibo.

        El core compara contra todas las del recibo. Si la misma venta quedó guardada dos veces
        y una tiene una línea más, reenviar la otra no pierde nada. Una guardada sin líneas no
        cuenta: es la que Odoo creaba antes de este módulo. Es la única búsqueda del módulo, y
        sólo se hace antes de rechazar.
        """
        self.ensure_one()
        otras = self.search([
            ("pos_reference", "=", self.pos_reference), ("id", "!=", self.id),
            ("state", "!=", "cancel"),
        ])
        return any(
            otra.lines and otra._pdog_misma_venta(data) and not otra._pdog_lineas_que_faltan(data)
            for otra in otras)

    def _pdog_verificar(self, data, borrador=False):
        """
        Rechaza lo que manda la caja si esta orden está cobrada y le faltan líneas.

        :param dict data: la orden que manda la caja.
        :param bool borrador: la caja la manda como borrador, sin que nadie la valide.
        :return bool: True si es un borrador que no hay que guardar.
        :raises UserError: si la caja la está validando.
        """
        self.ensure_one()
        faltan = self._pdog_lineas_que_faltan(data)
        if not faltan or not self._pdog_cobrada():
            return False
        misma = self._pdog_misma_venta(data)
        _logger.warning(
            "Orden %s (id %s) ya cobrada: la caja mandó %s líneas y hay %s guardadas; no se "
            "guarda. Misma venta: %s. Borrador: %s. Líneas que faltan: %s",
            self.pos_reference, self.id, len(data["lines"]), len(self.lines), misma, borrador,
            faltan.ids,
        )
        if borrador:
            return True
        if misma and self._pdog_trae_productos_nuevos(data):
            # La caja reusó la orden: para la cajera es otra venta, y pudo volver a cobrar.
            raise UserError(_(
                "Esta orden ya estaba cobrada de antes (%s). Lo que agregaste ahora NO se "
                "guardó.\n\n"
                "Si recién cobraste, con tarjeta o en efectivo, ese cobro ya está hecho: no lo "
                "repitas.\n"
                "No entregues la mercadería ni borres esta orden. Avisá a soporte con ese "
                "número.\n"
                "Podés seguir vendiendo en una orden nueva.",
                self.pos_reference,
            ))
        if misma:
            motivo = _("Esta venta ya está cobrada y llegó incompleta (%s).", self.pos_reference)
        else:
            # Puede ser una venta buena, ya cobrada: no se afirma que esté incompleta.
            motivo = _("Esta venta no se pudo guardar: ya hay otra cobrada con el mismo número "
                       "(%s).", self.pos_reference)
        raise UserError("%s\n\n%s" % (motivo, _(
            "No la cobres de nuevo ni la borres. Avisá a soporte con ese número.\n"
            "Podés seguir vendiendo en una orden nueva.")))

    def _pdog_misma_venta(self, data):
        """
        Indica si lo que manda la caja es esta misma venta.

        No alcanza con el número de recibo: en Forum se repite en la misma caja con ventas
        distintas. Tiene que coincidir algo que sólo comparte la misma venta: el número de la
        orden en el servidor, que la caja guarda, el código de acceso, la transacción o una
        línea.
        """
        self.ensure_one()
        if data.get("server_id") == self.id:
            return True
        if self.access_token and self.access_token == data.get("access_token"):
            return True
        transacciones = {pago[2].get("transaction_id") for pago in data["statement_ids"]}
        if transacciones.intersection(filter(None, self.payment_ids.mapped("transaction_id"))):
            return True
        recibidas = {linea[2].get("uuid") for linea in data["lines"]}
        return bool(recibidas.intersection(filter(None, self.lines.mapped("uuid"))))

    def _pdog_trae_productos_nuevos(self, data):
        """Indica si llegan productos que esta orden no tiene. Un premio recalculado no cuenta."""
        self.ensure_one()
        guardadas = set(self.lines.mapped("uuid"))
        return any(
            linea[2].get("uuid") and linea[2]["uuid"] not in guardadas
            and not linea[2].get("is_reward_line")
            for linea in data["lines"])

    def _pdog_cobrada(self):
        """
        Indica si la orden ya se cobró, aunque haya quedado en Nuevo.

        Los traslados sólo se generan al validar: sirven para las órdenes de antes de la
        marca. Un pago aprobado en la terminal cuenta si cubre el total: con uno parcial
        todavía se puede sacar una línea.
        """
        self.ensure_one()
        if self.state != "draft":
            return self.state != "cancel"
        if self.sudo().pdog_cobro_sin_terminar or self.sudo().picking_ids:
            return True
        aprobado = sum(
            self.payment_ids.filtered(lambda p: p.payment_status == "done").mapped("amount"))
        redondeo = self.currency_id.rounding
        return (not float_is_zero(aprobado, precision_rounding=redondeo)
                and float_compare(abs(aprobado), abs(self.amount_total),
                                  precision_rounding=redondeo) >= 0)

    def _pdog_lineas_que_faltan(self, data):
        """
        Líneas guardadas que la caja no manda.

        Las que no tienen identificador no se pueden comparar: son viejas o las agregó el
        servidor, como el descuento de una promoción OCA. Sólo cuentan si la orden llega
        vacía, y nunca los descuentos.
        """
        self.ensure_one()
        recibidas = {linea[2].get("uuid") for linea in data["lines"]}
        return self.lines.filtered(lambda linea: (
            linea.uuid not in recibidas if linea.uuid
            else not data["lines"] and linea.price_unit >= 0
        ) and not linea._pdog_es_premio())


class PosOrderLine(models.Model):
    _inherit = "pos.order.line"

    def _pdog_es_premio(self):
        """
        Indica si es la línea de un premio, que la caja rehace en cada recálculo con otro
        identificador. Tiene que ser el producto de descuento de ese premio: así un artículo
        común no se cuela. Los campos son de ``pos_loyalty``, que puede no estar.
        """
        self.ensure_one()
        if "is_reward_line" not in self._fields or not (self.is_reward_line and self.reward_id):
            return False
        return self.product_id == self.reward_id.sudo().discount_line_product_id
