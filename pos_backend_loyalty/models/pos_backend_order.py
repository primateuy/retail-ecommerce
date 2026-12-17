# -*- coding: utf-8 -*-
"""Los programas de promociones de Ventas en el pedido del POS Backend.

EL MOTOR ES EL DE VENTAS. Ninguna regla de promoción se reescribe acá: en cada
cambio del ticket se arma un `sale.order` SOMBRA con lo mismo que llevaría la
venta real, se le corre `sale_loyalty` dentro de un savepoint, se copian sus
líneas de premio al pedido del POS y se revierte todo. El sombra no deja
rastro: ni venta, ni `loyalty.card`, ni número de la secuencia de ventas, ni
mensajes (ver `_loyalty_shadow`).

Las líneas de premio:
- son del server: `is_reward_line` y `loyalty_reward_id`; la pantalla las ve y
  no las edita, y el guardado de la pantalla no las pisa
  (`pos_backend.app._keep_server_owned_lines`);
- se rehacen cuando cambian los productos, el cliente, la lista o los códigos,
  y solo mientras los productos del pedido se pueden cambiar
  (`_get_lines_locked_reason`): con el primer cobro confirmado quedan
  CONGELADAS, que es lo que el cajero cobró.

Al finalizar, el `sale.order` real corre el mismo motor con los mismos códigos
y premios, y tiene que dar lo cobrado (`_before_confirm_sale_order`).
"""
import copy
import hashlib
import json
import logging
import time

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_compare

from .sale_order import CTX_POS_BACKEND

_logger = logging.getLogger(__name__)

# Contexto de las escrituras del propio módulo sobre sus líneas de premio: no
# disparan otro recálculo ni chocan con el candado.
CTX_INTERNO = "pos_backend_loyalty_interno"
# El motor corre para CONTAR unidades de regalo (devolución): un premio de
# varios productos sin elección vigente se cuenta con cualquiera de los que
# ofrece, en vez de quedar pendiente (las unidades no dependen del producto).
CTX_CONTAR = "pos_backend_loyalty_contar"
# Contexto con el que se escriben las líneas DENTRO de un write del pedido: el
# recálculo corre una sola vez, al final del write, y no una por línea.
CTX_DIFERIDO = "pos_backend_loyalty_diferido"
# Campos de la línea que cambian lo que el motor ve.
CAMPOS_DE_LINEA = {"product_id", "quantity", "price_unit", "discount", "tax_ids"}
# Lo que eligió el cajero: solo lo escriben los métodos de la pantalla
# (con sudo y CTX_INTERNO). Por RPC directo se podría sacar un premio que se
# aplica solo o inventar quién eligió «Sin regalo» (revisión de la decisión
# 98). El contexto viaja por RPC; sudo no, por eso se piden los dos.
CAMPOS_ELECCION = {"loyalty_codes", "loyalty_choices", "loyalty_declined"}
# Campos del pedido que cambian lo que el motor ve.
CAMPOS_DE_PEDIDO = {"line_ids", "partner_id", "pricelist_id", "fiscal_position_id"}
# Vueltas del reclamo de premios: aplicar uno puede habilitar otro (un
# producto gratis que sube el total y llega al mínimo de otro programa).
MAX_VUELTAS = 10


def _copiar_estructura(valor):
    """Copia diccionarios, listas y conjuntos en profundidad; lo demás
    (registros, funciones, valores) queda como está."""
    if isinstance(valor, dict):
        copia = copy.copy(valor)  # conserva el tipo (defaultdict, OrderedDict)
        for clave, sub in valor.items():
            copia[clave] = _copiar_estructura(sub)
        return copia
    if isinstance(valor, list):
        return [_copiar_estructura(sub) for sub in valor]
    if isinstance(valor, (set, frozenset)):
        return type(valor)(_copiar_estructura(sub) for sub in valor)
    return valor


class PosBackendOrder(models.Model):
    _inherit = "pos_backend.order"

    loyalty_codes = fields.Text(
        string="Códigos de promoción",
        copy=False,
        readonly=True,
        help="Códigos que el cajero ingresó, en JSON: el motor los vuelve a "
        "aplicar en cada recálculo y en la venta real.",
    )
    loyalty_choices = fields.Text(
        string="Premios elegidos",
        copy=False,
        readonly=True,
        help="Premios que eligió el cajero cuando el programa ofrecía más "
        "de uno, en JSON: ids de loyalty.reward, y pares [premio, producto] "
        "cuando un premio ofrece varios productos (decisión 78).",
    )
    loyalty_pending = fields.Text(
        string="Premios para elegir",
        copy=False,
        readonly=True,
        help="Lo que el motor ofrece y espera que el cajero elija, en JSON.",
    )
    loyalty_changeable = fields.Text(
        string="Premios que se pueden cambiar",
        copy=False,
        readonly=True,
        help="Lo que el cajero eligió y todavía puede cambiar (otro premio "
        "del programa, otro producto del premio), en JSON (decisión 78).",
    )
    loyalty_declined = fields.Text(
        string="Premios que no se llevan",
        copy=False,
        readonly=True,
        help="Programas en los que se eligió «Sin regalo» (decisión 98), en "
        "JSON: el programa, quién lo eligió (empleado identificado y usuario) "
        "y cuándo. El motor no aplica esos premios ni los deja pendientes.",
    )
    loyalty_declined_summary = fields.Char(
        string="Sin regalo",
        compute="_compute_loyalty_declined_summary",
        help="Quién eligió no llevar el premio de cada programa.",
    )
    loyalty_signature = fields.Char(
        string="Firma del último recálculo",
        copy=False,
        readonly=True,
        help="Lo que vio el motor la última vez: si no cambió, no se recalcula.",
    )

    # ------------------------------------------------------------------
    # Lectura de los campos JSON
    # ------------------------------------------------------------------
    def _loyalty_get_codes(self):
        self.ensure_one()
        return json.loads(self.loyalty_codes or "[]")

    def _loyalty_get_choices(self):
        self.ensure_one()
        return json.loads(self.loyalty_choices or "[]")

    @staticmethod
    def _loyalty_parse_choices(choices):
        """Separa lo elegido: premios ({ids}) y productos ({premio: producto}).

        Un elemento suelto es un premio; un par [premio, producto] es el
        producto elegido de un premio que ofrece varios (decisión 78).
        """
        premios, productos = set(), {}
        for eleccion in choices or []:
            if isinstance(eleccion, (list, tuple)) and len(eleccion) == 2:
                productos[eleccion[0]] = eleccion[1]
            elif isinstance(eleccion, int):
                premios.add(eleccion)
        return premios, productos

    def _loyalty_get_declined(self):
        self.ensure_one()
        return json.loads(self.loyalty_declined or "[]")

    def _loyalty_declined_program_ids(self):
        self.ensure_one()
        return {d["program_id"] for d in self._loyalty_get_declined()}

    @api.depends("loyalty_declined")
    def _compute_loyalty_declined_summary(self):
        """Lo que se muestra en el formulario: la fecha en la zona del
        usuario, y los «Sin regalo» de un programa que al final no aplicó,
        dichos así (revisión de la decisión 98)."""
        for order in self:
            partes = []
            for d in json.loads(order.loyalty_declined or "[]"):
                cuando = d.get("date") and fields.Datetime.context_timestamp(
                    order, fields.Datetime.from_string(d["date"])).strftime("%d/%m/%Y %H:%M")
                texto = _("%(programa)s: sin regalo, lo eligió %(quien)s el %(cuando)s",
                          programa=d["program"],
                          quien=d.get("employee") or d.get("user") or "?",
                          cuando=cuando or "?")
                if not d.get("active", True):
                    texto += " " + _("(al final la promoción no aplicó)")
                partes.append(texto)
            order.loyalty_declined_summary = "; ".join(partes) or False

    def _loyalty_get_pending(self):
        self.ensure_one()
        return json.loads(self.loyalty_pending or "[]")

    def _loyalty_get_changeable(self):
        self.ensure_one()
        return json.loads(self.loyalty_changeable or "[]")

    def _loyalty_lines(self):
        self.ensure_one()
        return self.line_ids.filtered("loyalty_reward_id")

    # ------------------------------------------------------------------
    # Cuándo corre el motor
    # ------------------------------------------------------------------
    def _loyalty_applies(self):
        """Si el motor tiene algo que hacer en este pedido.

        Sale barato en el caso normal de Campera hoy, sin programas del POS:
        una búsqueda por compañía y nada más. Las devoluciones no corren el
        motor: su premio sale del pedido de origen (ver devoluciones).
        """
        self.ensure_one()
        if self.is_return or self.return_origin_order_id:
            return False
        if self._loyalty_lines() or self._loyalty_get_codes():
            return True
        compania = self.session_id.company_id or self.company_id or self.env.company
        return bool(self.env["loyalty.program"].sudo().search_count([
            ("pos_backend_ok", "=", True),
            ("company_id", "in", [False, compania.id]),
        ], limit=1))

    def _loyalty_signature(self):
        """Todo lo que el motor mira, en una firma corta.

        La fecha va por día: una promoción que vence a medianoche cambia el
        resultado aunque el ticket no cambie.
        """
        self.ensure_one()
        lineas = [
            (l.id, l.product_id.id, l.quantity, l.price_unit, l.discount,
             tuple(sorted(l.tax_ids.ids)))
            for l in self.line_ids.filtered(lambda l: not l.is_reward_line)
        ]
        datos = [
            lineas, self.partner_id.id, self.pricelist_id.id,
            self.fiscal_position_id.id, self.currency_id.id,
            self._loyalty_get_codes(), self._loyalty_get_choices(),
            sorted(self._loyalty_declined_program_ids()),
            str(fields.Date.context_today(self)),
        ]
        return hashlib.sha1(json.dumps(datos, default=str).encode()).hexdigest()

    def _loyalty_recompute(self, force=False):
        """Rehace las líneas de premio con lo que dice el motor.

        Solo mientras los productos se pueden cambiar: con un cobro
        confirmado (o de terminal en curso, o factura) lo cobrado queda
        congelado y ningún recálculo lo toca.

        Returns:
            bool: Si cambiaron las líneas de premio.
        """
        cambio = False
        # sudo(): el recálculo es derivado de lo que el usuario YA pudo
        # escribir. Lee todas las líneas del pedido, y quien edita una (un
        # supervisor en un pedido de otra caja) puede no verlas todas por las
        # reglas de registro: con un programa activo, la escritura que
        # pos_backend permite reventaba con AccessError (C1, suite completa).
        for order in self.sudo():
            if order.state not in ("borrador", "tomado") or order._get_lines_locked_reason():
                continue
            if not order._loyalty_applies():
                if order.loyalty_pending or order.loyalty_signature or order.loyalty_changeable:
                    order.sudo().write({"loyalty_pending": False, "loyalty_signature": False,
                                        "loyalty_changeable": False})
                # Ningún programa: ningún «Sin regalo» está en juego.
                order._loyalty_store_declined_active(set())
                continue
            firma = order._loyalty_signature()
            if not force and firma == order.loyalty_signature:
                continue
            inicio = time.monotonic()
            resultado = order._loyalty_shadow()
            cambio |= order._loyalty_store(resultado, firma)
            _logger.debug("pos_backend_loyalty: recálculo de %s en %.0f ms",
                          order.name, (time.monotonic() - inicio) * 1000)
        return cambio

    def _loyalty_store_declined_active(self, activos):
        """Marca qué «Sin regalo» siguen en juego (`activos`: ids de programa)."""
        self.ensure_one()
        declinados = self._loyalty_get_declined()
        nuevos = [dict(d, active=d["program_id"] in activos) for d in declinados]
        if nuevos != declinados:
            self.sudo().with_context(**{CTX_INTERNO: True}).write(
                {"loyalty_declined": json.dumps(nuevos)})

    def _loyalty_store(self, resultado, firma=None):
        """Guarda el resultado del motor: líneas, premios para elegir y firma."""
        self.ensure_one()
        cambio = self._loyalty_write_result(resultado)
        # Cada «Sin regalo» dice si el programa todavía le correspondía al
        # ticket: el que dejó de corresponder no se muestra, pero se guarda
        # (si vuelve a corresponder, la elección sigue en pie).
        self._loyalty_store_declined_active(set(resultado.get("declined") or []))
        self.sudo().with_context(**{CTX_INTERNO: True}).write({
            "loyalty_pending": json.dumps(resultado["pending"]) if resultado["pending"] else False,
            "loyalty_changeable": (json.dumps(resultado.get("changeable"))
                                   if resultado.get("changeable") else False),
            "loyalty_signature": firma or self._loyalty_signature(),
        })
        return cambio

    # ------------------------------------------------------------------
    # Códigos y elección de premio (lo que pide la pantalla)
    # ------------------------------------------------------------------
    def _loyalty_check_editable(self):
        self.ensure_one()
        if self.state not in ("borrador", "tomado"):
            raise UserError(_("El pedido ya no admite cambios en sus promociones."))
        if not self.env.su:
            # 086: los `loyalty_*` son públicos por RPC y escriben en sudo.
            # Leer el pedido no alcanza: hay que poder escribirlo, y el que
            # está tomado lo cambia solo la caja que lo tomó.
            self.check_access("write")
            if self.state == "tomado":
                self.env["pos_backend.app"]._check_taken_here(self)
        self._check_lines_editable()

    def loyalty_add_code(self, code):
        """Aplica un código (de programa o de cupón) al pedido.

        El motor decide: si `_try_apply_code` da error, el código NO queda
        guardado y el motivo vuelve tal cual lo dice Ventas.

        Returns:
            dict: {} si se aplicó, {"error": motivo} si no.
        """
        self._loyalty_check_editable()
        code = (code or "").strip()
        if not code:
            return {"error": _("Ingresá un código.")}
        codes = self._loyalty_get_codes()
        if code in codes:
            return {"error": _("Ese código ya está aplicado en este pedido.")}
        self.sudo().with_context(**{CTX_INTERNO: True}).write(
            {"loyalty_codes": json.dumps(codes + [code])})
        resultado = self._loyalty_shadow()
        if code in resultado["errors"]:
            self.sudo().with_context(**{CTX_INTERNO: True}).write(
                {"loyalty_codes": json.dumps(codes) if codes else False})
            return {"error": resultado["errors"][code]}
        self._loyalty_store(resultado)
        return {}

    def loyalty_remove_code(self, code):
        """Saca un código y rehace las promociones sin él."""
        self._loyalty_check_editable()
        codes = [c for c in self._loyalty_get_codes() if c != code]
        self.sudo().with_context(**{CTX_INTERNO: True}).write(
            {"loyalty_codes": json.dumps(codes) if codes else False})
        self._loyalty_recompute(force=True)
        return {}

    def loyalty_choose_reward(self, reward_id, product_id=False):
        """El cajero elige el premio de un programa que ofrece varios (D5),
        o el producto de un premio que ofrece varios (decisión 78)."""
        self._loyalty_check_editable()
        # Lo que se ofrece para elegir y lo ya elegido que se puede cambiar.
        pendientes = self._loyalty_get_pending() + self._loyalty_get_changeable()
        Reward = self.env["loyalty.reward"].sudo()
        elecciones = self._loyalty_get_choices()
        if product_id:
            ofrecidos = {
                (p["reward_id"], producto["id"])
                for p in pendientes if p.get("reward_id")
                for producto in p.get("products", [])
            }
            if (reward_id, product_id) not in ofrecidos:
                raise UserError(_("Ese producto no está entre los que ofrece el premio."))
            # Un solo producto por premio: el que se elige reemplaza al anterior.
            choices = [
                c for c in elecciones
                if not (isinstance(c, list) and c[0] == reward_id)
            ] + [[reward_id, product_id]]
        else:
            ofrecidos = {
                r["id"]: p["program_id"]
                for p in pendientes for r in p["rewards"]
            }
            if reward_id not in ofrecidos:
                raise UserError(_("Ese premio no está entre los que ofrece la promoción."))
            programa = ofrecidos[reward_id]
            # Un premio por programa: el que se elige reemplaza al anterior.
            # Los productos elegidos se quedan: son de su premio, y si ese
            # premio deja de estar elegido no se usan.
            choices = [
                c for c in elecciones
                if isinstance(c, list)
                or Reward.browse(c).exists().program_id.id != programa
            ] + [reward_id]
        # Elegir un premio deshace un «Sin regalo» anterior del programa.
        programa_elegido = (Reward.browse(reward_id).exists().program_id.id)
        declinados = [d for d in self._loyalty_get_declined()
                      if d["program_id"] != programa_elegido]
        self.sudo().with_context(**{CTX_INTERNO: True}).write(
            {"loyalty_choices": json.dumps(choices),
             "loyalty_declined": json.dumps(declinados) if declinados else False})
        self._loyalty_recompute(force=True)
        return {}

    def loyalty_decline_reward(self, program_id):
        """«Sin regalo» (decisión 98): la venta sigue sin el premio del
        programa y sin pendiente. Es una elección explícita, con quién la
        hizo: el empleado identificado y el usuario, y cuándo.

        Solo para un programa que el ticket está ofreciendo para elegir (o
        cuyo premio elegido se puede cambiar): no sirve para sacar en
        silencio un premio que el motor aplica solo.
        """
        self._loyalty_check_editable()
        ofrecidos = {p["program_id"]: p["program"]
                     for p in self._loyalty_get_pending() + self._loyalty_get_changeable()}
        if program_id not in ofrecidos:
            raise UserError(_("Esa promoción no está ofreciendo un premio para elegir."))
        usuario = self.env.user
        empleado = usuario.sudo().pos_backend_active_employee_id
        declinados = [d for d in self._loyalty_get_declined() if d["program_id"] != program_id]
        declinados.append({
            "program_id": program_id,
            "program": ofrecidos[program_id],
            "employee_id": empleado.id or False,
            "employee": empleado.name or "",
            "user_id": usuario.id,
            "user": usuario.name,
            "date": fields.Datetime.to_string(fields.Datetime.now()),
        })
        # Lo elegido antes en ese programa deja de contar.
        Reward = self.env["loyalty.reward"].sudo()
        choices = [c for c in self._loyalty_get_choices()
                   if Reward.browse(c[0] if isinstance(c, list) else c).exists()
                   .program_id.id != program_id]
        self.sudo().with_context(**{CTX_INTERNO: True}).write({
            "loyalty_declined": json.dumps(declinados),
            "loyalty_choices": json.dumps(choices),
        })
        self._loyalty_recompute(force=True)
        return {}

    def loyalty_undo_decline(self, program_id):
        """«Cambiar» sobre un «Sin regalo»: el programa vuelve a ofrecer
        sus premios para elegir."""
        self._loyalty_check_editable()
        declinados = [d for d in self._loyalty_get_declined() if d["program_id"] != program_id]
        self.sudo().with_context(**{CTX_INTERNO: True}).write(
            {"loyalty_declined": json.dumps(declinados) if declinados else False})
        self._loyalty_recompute(force=True)
        return {}

    # ------------------------------------------------------------------
    # El sombra
    # ------------------------------------------------------------------
    def _loyalty_shadow_vals(self):
        """La venta que se simula: la misma que armaría `_create_sale_order`,
        sin las líneas de premio (las pone el motor) y sin número."""
        self.ensure_one()
        vals = self._prepare_sale_order_vals()
        premios = set(self.line_ids.filtered("is_reward_line").ids)
        vals["order_line"] = [
            comando for comando in vals["order_line"]
            if comando[2].get("pos_backend_order_line_id") not in premios
        ]
        # SIN NÚMERO: el nombre por defecto consume la secuencia de ventas, y
        # una secuencia «standard» no vuelve atrás con el rollback.
        vals["name"] = "POS-SOMBRA"
        # Un borrador sin sesión todavía no tiene la compañía de la caja.
        vals["company_id"] = vals.get("company_id") or self.company_id.id or self.env.company.id
        vals.pop("origin", None)
        return vals

    def _loyalty_engine_context(self):
        return {
            CTX_POS_BACKEND: True,
            "tracking_disable": True,
            "mail_create_nolog": True,
            "mail_notrack": True,
            "mail_auto_subscribe_no_notify": True,
        }

    def _loyalty_shadow(self, vals=None, codes=None, choices=None):
        """Corre el motor de Ventas sobre un sale.order que no queda.

        Sin argumentos simula el pedido tal como está. La devolución lo corre
        sobre lo que el cliente SE QUEDA (`vals` con las cantidades que le
        quedan, y los códigos y premios del pedido de origen).

        Todo pasa dentro de un savepoint que SIEMPRE se revierte. Lo que sale
        son valores sueltos (ids, números), nunca registros del sombra.

        Los callbacks de precommit y postcommit del pedido (el seguimiento de
        campos del chatter, por ejemplo) se guardan y se reponen: revertir el
        savepoint los vacía, y no son del sombra sino de lo que el cajero hizo
        antes en la misma llamada.

        Returns:
            dict: `lines` (valores de líneas de premio), `pending` (premios
            para elegir) y `errors` ({código: motivo}).
        """
        self.ensure_one()
        cr = self.env.cr
        vals = vals if vals is not None else self._loyalty_shadow_vals()
        codes = codes if codes is not None else self._loyalty_get_codes()
        choices = list(choices if choices is not None else self._loyalty_get_choices())
        # La foto de los callbacks se toma DESPUÉS de abrir el savepoint:
        # abrirlo hace flush y corre los precommit pendientes (el seguimiento
        # de campos escribe sus notas ahí). Con la foto de antes, se reponían
        # y volvían a correr al commit: cada recálculo duplicaba las notas de
        # seguimiento pendientes (C1: las de la factura del pedido de origen,
        # una copia por vista previa de la devolución). Copia de la
        # estructura, no solo del primer nivel: el seguimiento guarda
        # diccionarios anidados que se modifican en el lugar.
        sp = cr.savepoint()
        guardados = {
            nombre: (list(cb._funcs), _copiar_estructura(dict(cb.data)))
            for nombre, cb in (("precommit", cr.precommit), ("postcommit", cr.postcommit),
                               ("postrollback", cr.postrollback))
        }
        try:
            venta = (
                self.env["sale.order"].sudo()
                .with_company(vals["company_id"])
                .with_context(**self._loyalty_engine_context())
                .create(vals)
            )
            resultado = self._loyalty_run_engine(venta, codes, choices)
        finally:
            sp.close(rollback=True)
            for nombre, (funcs, data) in guardados.items():
                cb = getattr(cr, nombre)
                cb._funcs.clear()
                cb._funcs.extend(funcs)
                cb.data.clear()
                cb.data.update(data)
        return resultado

    def _loyalty_run_engine(self, venta, codes, choices):
        """El motor sobre `venta` (sombra o real), con los códigos y premios.

        Mismo orden que la pantalla de Ventas: programas automáticos, después
        los códigos, después reclamar. Un cupón con un solo premio lo aplica;
        con varios, aplica el que eligió el cajero o lo deja para elegir
        (decisión 78). Un premio con varios productos también: se aplica con
        el producto que eligió el cajero o queda para elegir, sin aplicar
        ninguno (Ventas, sin asistente, daría el primero). Devuelve valores
        sueltos.
        """
        choices, productos_elegidos = self._loyalty_parse_choices(choices)
        # «Sin regalo» (decisión 98): ni se aplica ni queda para elegir.
        declinados = self._loyalty_declined_program_ids()
        sin_regalo = set()
        venta._update_programs_and_rewards()
        errores = {}
        for code in codes:
            res = venta._try_apply_code(code)
            if "error" in res:
                errores[code] = res["error"]
        pendientes = {}
        cambiables = {}
        contar = self.env.context.get(CTX_CONTAR)
        for _vuelta in range(MAX_VUELTAS):
            aplicado = False
            for coupon, rewards in venta._get_claimable_rewards().items():
                # Solo mientras el programa ofrece elegir: si quedó un
                # premio de un solo producto, se aplica solo, como siempre
                # (revisión de la decisión 98: «Sin regalo» no es una forma
                # de sacar un premio que no se elige).
                se_elige = len(rewards) > 1 or (
                    rewards.reward_type == "product" and len(rewards.reward_product_ids) > 1)
                if coupon.program_id.id in declinados and se_elige:
                    sin_regalo.add(coupon.program_id.id)
                    continue
                if len(rewards) == 1:
                    elegido = rewards
                else:
                    elegido = rewards.filtered(lambda r: r.id in choices)[:1]
                if not elegido:
                    pendientes[coupon.program_id.id] = {
                        "program_id": coupon.program_id.id,
                        "program": coupon.program_id.name,
                        "rewards": [
                            {"id": r.id, "description": r.description}
                            for r in rewards
                        ],
                    }
                    continue
                extra = {}
                productos = (elegido.reward_product_ids
                             if elegido.reward_type == "product" else None)
                if productos and len(productos) > 1:
                    producto = productos.filtered(
                        lambda p: p.id == productos_elegidos.get(elegido.id))[:1]
                    if not producto and contar:
                        producto = productos[:1]
                    if not producto:
                        pendientes[coupon.program_id.id] = {
                            "program_id": coupon.program_id.id,
                            "program": coupon.program_id.name,
                            "rewards": [],
                            "reward_id": elegido.id,
                            "reward": elegido.description,
                            "products": [
                                {"id": p.id, "name": p.display_name}
                                for p in productos
                            ],
                        }
                        continue
                    extra["product"] = producto
                try:
                    res = venta._apply_program_reward(elegido, coupon, **extra)
                except UserError:
                    # «No hay nada para descontar»: un descuento sobre
                    # productos que el ticket todavía no tiene (programa
                    # «solo sobre C» con solo A). Como el estándar en
                    # _update_programs_and_rewards: no corresponde y nada
                    # más; antes rompía el alta de la línea (C1b).
                    continue
                if "error" not in res:
                    aplicado = True
                    pendientes.pop(coupon.program_id.id, None)
                    # Lo que el cajero eligió se puede cambiar mientras el
                    # pedido se edita (revisión de C2, punto 2): otro premio
                    # del programa u otro producto del premio.
                    if len(rewards) > 1 or extra:
                        cambiables[coupon.program_id.id] = {
                            "program_id": coupon.program_id.id,
                            "program": coupon.program_id.name,
                            "rewards": ([{"id": r.id, "description": r.description}
                                         for r in rewards] if len(rewards) > 1 else []),
                            "reward_id": elegido.id,
                            "reward": elegido.description,
                            "products": ([{"id": p.id, "name": p.display_name}
                                          for p in productos] if extra else []),
                            "product_id": extra["product"].id if extra else False,
                        }
            if not aplicado:
                break
            venta._update_programs_and_rewards()
        lineas = []
        for linea in venta.order_line.filtered("reward_id"):
            lineas.append({
                "product_id": linea.product_id.id,
                "description": linea.name,
                "quantity": linea.product_uom_qty,
                "price_unit": linea.price_unit,
                "discount": linea.discount,
                "tax_ids": sorted(linea.tax_ids.ids),
                "loyalty_reward_id": linea.reward_id.id,
                "loyalty_coupon_code": linea.coupon_id.code or False,
            })
        return {
            "lines": lineas,
            "pending": list(pendientes.values()),
            "changeable": [c for k, c in cambiables.items() if k not in pendientes],
            "declined": sorted(sin_regalo),
            "errors": errores,
            "amount_total": venta.amount_total,
        }

    def _loyalty_line_key(self, vals):
        moneda = self.currency_id or self.company_id.currency_id
        return (
            vals["product_id"], vals["loyalty_reward_id"],
            round(vals["quantity"], 6), moneda.round(vals["price_unit"]),
            round(vals["discount"] or 0.0, 6), tuple(sorted(vals["tax_ids"])),
        )

    def _loyalty_write_result(self, resultado):
        """Deja en el pedido las líneas de premio del resultado.

        Las que ya están igual se quedan como están (mismo id, sin disparar
        el recálculo de Getnet) y conservan lo que el cajero les cargó, como
        el lote de un regalo (revisión de la decisión 98: antes, si cambiaba
        UNA línea de premio se rehacían todas y el regalo perdía su lote).
        Las que sobran se borran y las que faltan se crean.

        Returns:
            bool: Si cambiaron.
        """
        self.ensure_one()
        actuales = self._loyalty_lines()
        quedan = {}
        for linea in actuales:
            clave = self._loyalty_line_key({
                "product_id": linea.product_id.id,
                "loyalty_reward_id": linea.loyalty_reward_id.id,
                "quantity": linea.quantity, "price_unit": linea.price_unit,
                "discount": linea.discount, "tax_ids": linea.tax_ids.ids,
            })
            quedan.setdefault(clave, []).append(linea.id)
        nuevas = []
        for v in resultado["lines"]:
            ids = quedan.get(self._loyalty_line_key(v))
            if ids:
                ids.pop(0)
            else:
                nuevas.append(v)
        sobran = [i for ids in quedan.values() for i in ids]
        if not sobran and not nuevas:
            return False
        Line = self.env["pos_backend.order.line"].sudo().with_context(
            pos_backend_authorized=True, **{CTX_INTERNO: True})
        Line.browse(sobran).unlink()
        Line.create([
            {
                "order_id": self.id,
                "product_id": v["product_id"],
                "description": v["description"],
                "quantity": v["quantity"],
                "qty_to_deliver": v["quantity"] if v["price_unit"] >= 0 else 0.0,
                "price_unit": v["price_unit"],
                "discount": v["discount"],
                "tax_ids": [(6, 0, v["tax_ids"])],
                "is_reward_line": True,
                "loyalty_reward_id": v["loyalty_reward_id"],
                "loyalty_coupon_code": v["loyalty_coupon_code"],
            }
            for v in nuevas
        ])
        self.invalidate_recordset(["amount_total", "amount_pending"])
        return True

    # ------------------------------------------------------------------
    # Disparadores
    # ------------------------------------------------------------------
    def _loyalty_check_choice_fields(self, campos):
        if CAMPOS_ELECCION & set(campos) and not (
                self.env.su and self.env.context.get(CTX_INTERNO)):
            raise UserError(_(
                "Los códigos y los premios elegidos del pedido se cambian desde "
                "la pantalla de venta, no directo."))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            self._loyalty_check_choice_fields(vals)
        pedidos = super(PosBackendOrder, self.with_context(**{CTX_DIFERIDO: True})).create(
            vals_list)
        pedidos = pedidos.with_env(self.env)
        if not self.env.context.get(CTX_INTERNO):
            pedidos._loyalty_recompute()
        return pedidos

    def write(self, vals):
        self._loyalty_check_choice_fields(vals)
        if self.env.context.get(CTX_INTERNO) or not CAMPOS_DE_PEDIDO & set(vals):
            return super().write(vals)
        res = super(PosBackendOrder, self.with_context(**{CTX_DIFERIDO: True})).write(vals)
        if not self.env.context.get(CTX_DIFERIDO):
            self._loyalty_recompute()
        return res

    # ------------------------------------------------------------------
    # La venta real (§3.4 y §3.5)
    # ------------------------------------------------------------------
    def _prepare_sale_order_vals(self):
        """Los premios del programa NO viajan como líneas: el motor los vuelve
        a poner en la venta real, con su `reward_id` y su cupón, para que los
        usos, las `loyalty.card` y el historial queden como en Ventas."""
        vals = super()._prepare_sale_order_vals()
        premios = set(self.line_ids.filtered("loyalty_reward_id").ids)
        if premios:
            vals["order_line"] = [
                comando for comando in vals["order_line"]
                if comando[2].get("pos_backend_order_line_id") not in premios
            ]
        return vals

    def _prepare_sale_order_line_vals(self, line):
        """Otra promoción del POS (la de tarjeta Getnet) llega a la venta
        como una línea común: el motor no la cuenta (ver sale.order)."""
        vals = super()._prepare_sale_order_line_vals(line)
        if line.is_reward_line and not line.loyalty_reward_id:
            vals["pos_backend_ignore_loyalty"] = True
        return vals

    def _loyalty_has_engine_data(self):
        self.ensure_one()
        return bool(self._loyalty_lines() or self._loyalty_get_codes())

    def _before_confirm_sale_order(self, sale_order):
        """El motor sobre la venta real, con los códigos y premios del pedido.

        Cada línea de premio de la venta queda atada a la del pedido
        (`pos_backend_order_line_id`): de ahí sale lo que se entrega del
        regalo y lo que el comprobante dice de la línea.
        """
        super()._before_confirm_sale_order(sale_order)
        if not self._loyalty_has_engine_data():
            return
        self._loyalty_lock_limited_programs()
        venta = sale_order.with_context(**self._loyalty_engine_context())
        self._loyalty_run_engine(venta, self._loyalty_get_codes(),
                                 self._loyalty_get_choices())
        libres = self._loyalty_lines()
        for linea in venta.order_line.filtered("reward_id"):
            par = libres.filtered(
                lambda l: l.loyalty_reward_id == linea.reward_id
                and l.product_id == linea.product_id
                and set(l.tax_ids.ids) == set(linea.tax_ids.ids)
                and not float_compare(l.quantity, linea.product_uom_qty, precision_digits=6)
            )[:1]
            if par:
                linea.pos_backend_order_line_id = par.id
                libres -= par
        # ANTES de confirmar: confirmar ya genera el remito, mueve los puntos
        # del cupón y encola el aviso al cliente.
        self._loyalty_check_sale_total(venta)

    def _loyalty_lock_limited_programs(self):
        """Dos cajas no pasan juntas el límite de usos de un programa.

        `sale_loyalty` mira `total_order_count < max_usage` sin trabar nada
        en los programas automáticos (los de código sí traban, con NOWAIT,
        pero solo traban). En REPEATABLE READ eso no alcanza: la segunda caja
        consigue la traba cuando la primera termina, pero con una foto de la
        base de antes, en la que el uso de la primera no existe.

        Por eso la fila del programa se TOCA, además de trabarse: la segunda
        caja choca con una actualización concurrente, la base corta con un
        error de serialización, Odoo reintenta la llamada entera con una foto
        nueva y ahí el límite ya está alcanzado (el control de §3.5 frena el
        cierre con el motivo).

        SQL directo, justificado: es control de concurrencia sobre la fila,
        no un cambio de datos. Un write del ORM cambiaría write_uid y
        write_date del programa y dispararía sus dependencias.
        """
        self.ensure_one()
        # sudo: quien cierra puede ser un cajero, que no lee loyalty.reward.
        programas = self.sudo()._loyalty_lines().loyalty_reward_id.program_id
        if self._loyalty_get_codes():
            Rule = self.env["loyalty.rule"].sudo()
            programas |= Rule.search([("mode", "=", "with_code"),
                                      ("code", "in", self._loyalty_get_codes())]).program_id
        limitados = programas.filtered("limit_usage")
        if not limitados:
            return
        self.env.cr.execute(
            "SELECT id FROM loyalty_program WHERE id IN %s FOR UPDATE NOWAIT",
            (tuple(limitados.ids),))
        self.env.cr.execute(
            "UPDATE loyalty_program SET write_date = write_date WHERE id IN %s",
            (tuple(limitados.ids),))

    def _create_sale_order(self):
        """Y otra vez después de confirmar: sale_loyalty corre el motor de
        nuevo en `action_confirm`, y lo que factura es lo que quedó ahí."""
        sale_order = super()._create_sale_order()
        self._loyalty_check_sale_total(sale_order.sudo())
        return sale_order

    def _loyalty_lines_total(self, lineas):
        """Total CON impuestos de `lineas`, con el mismo motor que el total
        del pedido (`_compute_amounts`). La suma de `price_total` es sin IVA
        cuando el impuesto no está incluido en el precio: comparada con el
        total de la venta frenaba toda venta con promoción (C3)."""
        self.ensure_one()
        AccountTax = self.env["account.tax"]
        compania = self.local_id.company_id or self.session_id.company_id or self.env.company
        moneda = self.currency_id or compania.currency_id
        if not lineas:
            return 0.0
        base = [AccountTax._prepare_base_line_for_taxes_computation(
            linea, price_unit=linea.price_unit, quantity=linea.quantity,
            discount=linea.discount, tax_ids=linea.tax_ids, currency_id=moneda,
            partner_id=self.partner_id) for linea in lineas]
        AccountTax._add_tax_details_in_base_lines(base, compania)
        AccountTax._round_base_lines_tax_details(base, compania)
        return AccountTax._get_tax_totals_summary(
            base_lines=base, currency=moneda, company=compania)["total_amount_currency"]

    def _loyalty_check_sale_total(self, sale_order):
        """LA VENTA TIENE QUE DAR LO QUE SE COBRÓ (§3.5).

        Lo cobrado se calculó con el sombra. Si la venta real da otra cosa
        (una promoción venció entre el cobro y el cierre, otra caja agotó el
        cupón), facturarla cambiaría el comprobante sin que nadie lo vea: se
        frena antes de facturar y no se asienta nada.

        Raises:
            UserError: Con lo cobrado, lo que daría la venta y qué premio
                cambió.
        """
        self.ensure_one()
        if not self._loyalty_has_engine_data() and not sale_order.order_line.reward_id:
            return
        cobrado = self._loyalty_lines_total(self._get_sale_lines())
        moneda = sale_order.currency_id
        # Premio Y producto: un regalo al 100 % vale cero con cualquier
        # producto, y si el elegido dejó de ofrecerse entre el cobro y el
        # cierre la venta entregaría otro (revisión de C2, punto 5).
        en_pedido = sorted({(l.loyalty_reward_id.id, l.product_id.id)
                            for l in self._loyalty_lines()})
        en_venta = sorted({(l.reward_id.id, l.product_id.id)
                           for l in sale_order.order_line.filtered("reward_id")})
        if not moneda.compare_amounts(cobrado, sale_order.amount_total) and en_pedido == en_venta:
            return
        Reward = self.env["loyalty.reward"].sudo()
        faltan = {r for r, _p in set(en_pedido) - set(en_venta)}
        sobran = {r for r, _p in set(en_venta) - set(en_pedido)}
        otro = faltan & sobran
        cambios = [_("ya no vale: %s", r.program_id.name)
                   for r in Reward.browse(sorted(faltan - otro))] + [
            _("apareció: %s", r.program_id.name)
            for r in Reward.browse(sorted(sobran - otro))] + [
            _("otro producto de regalo: %s", r.program_id.name)
            for r in Reward.browse(sorted(otro))]
        raise UserError(_(
            "No se cierra el pedido %(pedido)s: se cobró %(cobrado)s y la venta "
            "daría %(venta)s. Las promociones cambiaron entre el cobro y el cierre "
            "(%(cambios)s). No se asentó nada: revisá el pedido con el cliente.",
            pedido=self.name, cobrado=moneda.format(cobrado),
            venta=moneda.format(sale_order.amount_total),
            cambios="; ".join(cambios) or _("mismo premio, otro importe")))
