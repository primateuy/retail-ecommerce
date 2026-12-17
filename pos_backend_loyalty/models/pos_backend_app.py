# -*- coding: utf-8 -*-
"""Lo que la pantalla pide y recibe de las promociones de Ventas."""
from odoo import _, api, models
from odoo.exceptions import UserError
from odoo.tools.misc import formatLang

from .pos_backend_order_devolucion import CTX_CAMBIO, CTX_EXTRA_DEVOLUCION


class PosBackendApp(models.AbstractModel):
    _inherit = "pos_backend.app"

    # ------------------------------------------------------------------
    # Lo que se le manda a la pantalla
    # ------------------------------------------------------------------
    @api.model
    def _get_order_data_extension_keys(self):
        """Lo que este módulo agrega al payload (lista blanca de pos_backend)."""
        claves = super()._get_order_data_extension_keys()
        claves["order"] |= {"loyalty"}
        claves["line"] |= {"loyalty_reward_id", "loyalty_program"}
        return claves

    @api.model
    def get_order_data(self, order_id):
        datos = super().get_order_data(order_id)
        order = self.env["pos_backend.order"].browse(order_id)
        datos["loyalty"] = self._get_loyalty_block(order)
        return datos

    @api.model
    def _get_loyalty_block(self, order):
        """Códigos aplicados, premios para elegir y si hay algo para ofrecer.

        sudo para leer: un cajero no tiene permisos sobre loyalty.program, y
        acá solo salen nombres y descripciones.
        """
        pedido = order.sudo()
        premios = pedido._loyalty_lines()
        return {
            "enabled": bool(pedido.state in ("borrador", "tomado") and (
                pedido._loyalty_get_codes() or premios
                or self.env["loyalty.program"].sudo().search_count([
                    ("pos_backend_ok", "=", True),
                    ("company_id", "in", [False, (pedido.company_id or self.env.company).id]),
                ], limit=1))),
            "codes": pedido._loyalty_get_codes(),
            "pending": pedido._loyalty_get_pending(),
            "changeable": pedido._loyalty_get_changeable(),
            # «Sin regalo» (decisión 98), con quién lo eligió.
            "declined": [d for d in pedido._loyalty_get_declined() if d.get("active", True)],
            "total": sum(premios.mapped(
                lambda l: l.price_unit * l.quantity * (1 - (l.discount or 0.0) / 100))),
        }

    @api.model
    def _get_order_line_data(self, line, image_urls=None):
        datos = super()._get_order_line_data(line, image_urls=image_urls)
        linea = line.sudo()
        datos["loyalty_reward_id"] = linea.loyalty_reward_id.id or False
        datos["loyalty_program"] = linea.loyalty_reward_id.program_id.name or ""
        return datos

    # ------------------------------------------------------------------
    # Códigos y elección de premio
    # ------------------------------------------------------------------
    @api.model
    def _loyalty_order(self, order_id):
        """El pedido, si quien llama lo puede cambiar. El motor corre en sudo
        (Ventas no es de los cajeros); el permiso se mira acá."""
        order = self.env["pos_backend.order"].browse(order_id)
        order.ensure_one()
        order.check_access("write")
        # 086: las promociones del pedido que cobra otra caja no se tocan
        # desde acá (la caja B escribe los tomados del local, regla 3a).
        if order.state == "tomado":
            self._check_taken_here(order)
        return order.sudo()

    @api.model
    def loyalty_apply_code(self, order_id, code):
        """Aplica un código. El error de Ventas vuelve tal cual.

        Returns:
            dict: {"error": motivo o "", "order": get_order_data}.
        """
        resultado = self._loyalty_order(order_id).loyalty_add_code(code)
        return {"error": resultado.get("error", ""), "order": self.get_order_data(order_id)}

    @api.model
    def loyalty_remove_code(self, order_id, code):
        self._loyalty_order(order_id).loyalty_remove_code(code)
        return {"error": "", "order": self.get_order_data(order_id)}

    @api.model
    def loyalty_choose_reward(self, order_id, reward_id, product_id=False):
        """Elige el premio, o el producto de un premio (decisión 78)."""
        self._loyalty_order(order_id).loyalty_choose_reward(reward_id, product_id)
        return {"error": "", "order": self.get_order_data(order_id)}

    @api.model
    def loyalty_decline_reward(self, order_id, program_id):
        """«Sin regalo» en el programa (decisión 98)."""
        self._loyalty_order(order_id).loyalty_decline_reward(program_id)
        return {"error": "", "order": self.get_order_data(order_id)}

    @api.model
    def loyalty_undo_decline(self, order_id, program_id):
        """«Cambiar» un «Sin regalo»: el programa vuelve a ofrecer sus premios."""
        self._loyalty_order(order_id).loyalty_undo_decline(program_id)
        return {"error": "", "order": self.get_order_data(order_id)}

    # ------------------------------------------------------------------
    # Antes del primer cobro (§3.5): se recalcula y se congela
    # ------------------------------------------------------------------
    @api.model
    def get_payment_screen_data(self, order_id):
        """Al entrar al cobro, el motor corre otra vez (la fecha, otra caja
        que agotó un código): el cajero ve el total con el que va a cobrar."""
        # Decisión 99 (3c): el motor corre en sudo y reescribe las líneas de
        # premio; antes, quien quiere el cobro tiene que poder escribir el
        # pedido (`_loyalty_order`), no solo nombrarlo.
        order = self._loyalty_order(order_id)
        # Revisión independiente: el cajero puede escribir los pedidos tomados
        # de todo su local; el motor corre solo para la caja que lo tomó (la
        # que cobra), no para otra que abre el cobro mientras esta cobra.
        if self.env.su or order.session_id.open_user_id == self.env.user:
            order._loyalty_recompute()
        return super().get_payment_screen_data(order_id)

    @api.model
    def add_payment_line(self, order_id, payment_method_id, amount_currency, *args, **kwargs):
        """Con el primer cobro, las promociones quedan congeladas: si entre
        que se abrió el cobro y ahora cambiaron, no se cobra contra el total
        viejo."""
        # Decisión 99 (3c): permiso de escritura y caja que lo tomó ANTES del
        # recálculo en sudo, no después (en `super`).
        # El rol primero, como en pos_backend: el mensaje que la pantalla
        # muestra a un vendedor es ese, no uno del pedido.
        if not self.env.su:
            self.env.user._pos_backend_check_role("cashier")
        order = self._loyalty_order(order_id)
        self._check_taken_here(order)
        if not order.payment_line_ids.filtered(lambda l: l.state != "cancelado"):
            antes = order.amount_total
            if order._loyalty_recompute() and order.currency_id.compare_amounts(
                    antes, order.amount_total):
                raise UserError(_(
                    "Las promociones del pedido cambiaron (%(motivo)s): el total "
                    "ahora es %(total)s. Volvé a abrir el cobro para verlo.",
                    motivo=_("vigencia, límite de usos o condiciones"),
                    total=order.currency_id.format(order.amount_total)))
            # Decisión 78: el premio lo elige el cajero. Cobrar con uno sin
            # elegir lo perdería sin aviso: la venta real lo deja pendiente
            # y el cliente se va sin lo que le correspondía (revisión de C2).
            pendientes = order.exists() and order._loyalty_get_pending()
            if pendientes:
                raise UserError(_(
                    "Falta elegir el premio de %(programas)s: volvé al ticket y "
                    "elegilo antes de cobrar.",
                    programas=", ".join("«%s»" % p["program"] for p in pendientes)))
        return super().add_payment_line(
            order_id, payment_method_id, amount_currency, *args, **kwargs)

    # ------------------------------------------------------------------
    # Devolución de una venta con premio (I37 C1)
    # ------------------------------------------------------------------
    @api.model
    def get_return_data(self, order_id, session_id=False):
        """La línea de descuento del programa no se ofrece: vuelve sola, en
        proporción, con cada producto (B37 §4.1)."""
        datos = super().get_return_data(order_id, session_id=session_id)
        Line = self.env["pos_backend.order.line"].sudo()
        datos["lines"] = [
            fila for fila in datos.get("lines", [])
            if not Line.browse(fila["id"])._loyalty_is_program_discount()
        ]
        return datos

    @api.model
    def _get_return_line_data(self, line):
        """Lo que vuelve por unidad ya descuenta la parte del programa: si
        no, la fila diría el precio lleno y el total, otra cosa."""
        datos = super()._get_return_line_data(line)
        linea = line.sudo()
        if linea.is_reward_line or not linea.order_id.line_ids.loyalty_reward_id:
            return datos
        origen = linea.order_id
        ratio = sum(
            origen._loyalty_discount_ratio(descuento)
            for descuento in origen.line_ids.filtered(
                lambda l: l._loyalty_is_program_discount())
            if linea in origen._loyalty_discount_eligible_lines(descuento)
        )
        if ratio:
            datos["unit_refund"] = datos["unit_refund"] * (1 + ratio)
        return datos

    @api.model
    def prepare_exchange(self, origin_order_id, return_specs, sale_lines, session_id=False,
                         employee=None, pin=None, reason=None):
        """El cambio arma su devolución con la marca: sin aviso en pantalla,
        el regalo no se descuenta (ver `_loyalty_return_extra_vals`)."""
        return super(PosBackendApp, self.with_context(**{CTX_CAMBIO: True})).prepare_exchange(
            origin_order_id, return_specs, sale_lines, session_id=session_id,
            employee=employee, pin=pin, reason=reason)

    @api.model
    def preview_refund_split(self, order_id, line_specs, outputs=None, session_id=False):
        """El motor de «lo que se queda» corre ACÁ, antes de que exista la
        devolución en memoria (ver `_get_refund_preview_line_vals`)."""
        # El rol primero: antes de correr el motor (en sudo) o de contestar
        # algo sobre las líneas.
        if not self.env.su:
            self.env.user._pos_backend_check_role("cashier")
            # Revisión independiente: leer el pedido antes de correr el motor
            # en sudo (sus errores dirían algo de un pedido ajeno).
            self.env["pos_backend.order"].browse(order_id).check_access("read")
        origen = self.env["pos_backend.order"].browse(order_id).sudo()
        origen._loyalty_check_return_specs(line_specs)
        extra = origen._loyalty_return_extra_vals(line_specs) if origen.exists() else []
        return super(PosBackendApp, self.with_context(**{CTX_EXTRA_DEVOLUCION: extra})).preview_refund_split(
            order_id, line_specs, outputs=outputs, session_id=session_id)

    def _get_refund_preview_payload(self, order, borrador, sesion, outputs,
                                    deadline=False, supervisor=False):
        """El aviso de la decisión 75, ANTES de confirmar: el regalo que deja
        de corresponder se descuenta, y cómo no perderlo."""
        datos = super()._get_refund_preview_payload(
            order, borrador, sesion, outputs, deadline=deadline, supervisor=supervisor)
        if borrador.id:
            # Una devolución ya hecha («Completar el egreso»): ya no se puede
            # devolver el regalo, el aviso no aplica.
            return datos
        moneda = order.currency_id
        avisos = list(datos.get("notices") or [])
        for linea in borrador.line_ids.filtered("loyalty_gift_deduction"):
            # Lo que sale del reembolso: con impuestos, como el total.
            importe = abs(order._loyalty_amount_with_taxes(
                linea.price_unit, linea.quantity, linea.tax_ids, linea.product_id))
            avisos.append(_(
                "El regalo deja de corresponder: se descuenta %(importe)s. Para no "
                "perderlo, devolvé también el regalo.",
                # «$ 49,00», como el resto de la pantalla (que pone el
                # símbolo adelante): con currency_obj el idioma lo dejaba
                # atrás («49,00 $»), al lado de un total que dice «$ 49,00».
                importe="%s %s" % (moneda.symbol, formatLang(
                    self.env, importe, digits=moneda.decimal_places))))
        datos["notices"] = avisos
        return datos
