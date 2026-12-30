# -*- coding: utf-8 -*-
"""
Una orden ya cobrada que vuelve de la caja con menos líneas (ticket 3934).

La primera parte es lo que NO se puede rechazar: por acá pasan todas las ventas y un
rechazo equivocado corta la caja. La segunda, lo que sí. Todo entra por
``create_from_ui``, que es lo que llama la caja.
"""
import itertools
import json
import uuid
from unittest.mock import patch

from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, tagged

from odoo.addons.point_of_sale.models.pos_order import PosOrder as PosOrderBase

LOGGER = "odoo.addons.pos_draft_order_guard.models.pos_order"
LOGGER_BASE = "odoo.addons.point_of_sale.models.pos_order"


@tagged("post_install", "-at_install")
class TestOrdenCobradaIncompleta(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        empresa = cls.env.company
        diario_efectivo = cls.env["account.journal"].create({
            "name": "Efectivo (test 3934)", "type": "cash", "code": "T3934",
            "company_id": empresa.id,
        })
        diario_banco = cls.env["account.journal"].create({
            "name": "Tarjeta (test 3934)", "type": "bank", "code": "B3934",
            "company_id": empresa.id,
        })
        cls.efectivo = cls.env["pos.payment.method"].create({
            "name": "Efectivo (test 3934)", "journal_id": diario_efectivo.id,
            "company_id": empresa.id,
        })
        # Sin terminal: el estado aprobado lo pone la prueba. No habla con nadie.
        cls.tarjeta = cls.env["pos.payment.method"].create({
            "name": "Tarjeta (test 3934)", "journal_id": diario_banco.id,
            "company_id": empresa.id,
        })
        cls.config = cls.env["pos.config"].create({
            "name": "Caja (test 3934)",
            "payment_method_ids": [(6, 0, (cls.efectivo | cls.tarjeta).ids)],
        })
        cls.config.open_ui()
        cls.sesion = cls.config.current_session_id
        cls.sesion.write({"state": "opened"})
        cls.clienta = cls.env["res.partner"].create({"name": "Clienta (test 3934)"})
        cls.prendas = cls.env["product.product"].create([{
            "name": "Prenda %s (test 3934)" % numero, "type": "product",
            "available_in_pos": True, "list_price": 100.0, "taxes_id": [(6, 0, [])],
        } for numero in range(4)])
        cls.numero = 0

    # ------------------------------------------------------------------ datos
    def _linea(self, prenda, precio=100.0, cantidad=1, **otros):
        total = precio * cantidad
        return [0, 0, dict({
            "product_id": prenda.id, "full_product_name": prenda.name, "qty": cantidad,
            "price_unit": precio, "discount": 0, "price_subtotal": total,
            "price_subtotal_incl": total, "tax_ids": [[6, 0, []]], "uuid": str(uuid.uuid4()),
        }, **otros)]

    def _pago(self, monto, metodo=None, transaccion=None):
        return [0, 0, {
            "name": fields.Datetime.to_string(fields.Datetime.now()), "amount": monto,
            "payment_method_id": (metodo or self.tarjeta).id,
            "payment_status": "done" if transaccion else "", "transaction_id": transaccion,
        }]

    def _datos(self, lineas, pagos, **otros):
        """Lo que manda la caja para una orden nueva."""
        type(self).numero += 1
        uid = "%05d-934-%04d" % (self.sesion.id % 100000, self.numero)
        total = sum(linea[2]["price_subtotal_incl"] for linea in lineas)
        ahora = fields.Datetime.to_string(fields.Datetime.now())
        return dict({
            "name": "Orden " + uid, "uid": uid, "sequence_number": self.numero,
            "date_order": ahora, "creation_date": ahora, "pos_session_id": self.sesion.id,
            "user_id": self.env.uid, "partner_id": self.clienta.id,
            "pricelist_id": self.config.pricelist_id.id, "fiscal_position_id": False,
            "to_invoice": False, "amount_paid": total, "amount_total": total, "amount_tax": 0,
            "amount_return": 0, "lines": lineas, "statement_ids": pagos, "server_id": False,
            "access_token": str(uuid.uuid4()),
        }, **otros)

    def _mandar(self, datos, borrador=False):
        """La caja manda la orden. Copia los datos: el servidor los modifica."""
        copia = json.loads(json.dumps(datos))
        return self.env["pos.order"].create_from_ui(
            [{"id": copia["uid"], "data": copia, "to_invoice": copia["to_invoice"]}], borrador)

    def _guardadas(self, datos):
        return self.env["pos.order"].search([("pos_reference", "=", datos["name"])])

    def _dos_prendas(self, transaccion="T-1", **otros):
        lineas = [self._linea(self.prendas[0]), self._linea(self.prendas[1])]
        pagos = [self._pago(200.0, transaccion=transaccion,
                            metodo=self.tarjeta if transaccion else self.efectivo)]
        return self._datos(lineas, pagos, **otros)

    def _trabada(self, datos):
        """Cobrada y con traslados, pero en Nuevo: falló al marcarla Pagada."""
        def falla(orden):
            raise UserError("falla de prueba")

        with patch.object(PosOrderBase, "action_pos_order_paid", falla), \
                self.assertLogs(LOGGER_BASE, level="ERROR"):
            self._mandar(datos)
        orden = self._guardadas(datos)
        self.assertEqual(orden.state, "draft")
        self.assertEqual(len(orden.lines), len(datos["lines"]))
        return orden

    def _de_vuelta(self, orden, **otros):
        """La orden como la caja la recibe del servidor y la vuelve a mandar."""
        exportada = orden.export_for_ui()[0]
        ahora = fields.Datetime.to_string(fields.Datetime.now())
        for pago in exportada["statement_ids"]:
            pago[2]["name"] = ahora
        exportada.update({"server_id": orden.id, "to_invoice": False,
                          "date_order": ahora, "user_id": self.env.uid}, **otros)
        return json.loads(json.dumps(exportada, default=str))

    def _assert_rechazada(self, datos, orden, borrador=False):
        """Se rechaza y la guardada queda exactamente igual, sin otra al lado."""
        def foto():
            return (orden.state, orden.lines.ids, orden.payment_ids.ids, orden.amount_total,
                    orden.picking_ids.ids, self._guardadas(datos).ids)

        antes = foto()
        with self.assertLogs(LOGGER_BASE, level="ERROR"), \
                self.assertRaises(UserError) as error, self.env.cr.savepoint():
            self._mandar(datos, borrador)
        self.env.invalidate_all()
        self.assertEqual(foto(), antes)
        return str(error.exception)

    # ------------------------------------------------ lo que NO se rechaza
    def test_venta_comun(self):
        datos = self._dos_prendas()
        self._mandar(datos)
        orden = self._guardadas(datos)
        self.assertEqual(orden.state, "paid")
        self.assertEqual(len(orden.lines), 2)

    def test_venta_comun_sin_consultas_de_mas(self):
        """En una venta nueva el control no hace ninguna consulta."""
        Orden = self.env["pos.order"]
        if not hasattr(Orden, "_pdog_verificar"):
            self.skipTest("Sin el control no hay nada que medir.")
        with patch.object(type(Orden), "_pdog_verificar", autospec=True) as control:
            self._mandar(self._dos_prendas())
        control.assert_not_called()

    def test_reenvio_de_la_misma_orden(self):
        """Se cortó la red después de guardar: la caja la manda igual otra vez."""
        for transaccion in ("T-1", None):
            datos = self._dos_prendas(transaccion)
            self._mandar(datos)
            self._mandar(datos)
            self.assertEqual(len(self._guardadas(datos)), 1)

    def test_reenvio_despues_de_un_corte_antes_de_guardar(self):
        datos = self._dos_prendas()
        with self.assertRaises(ZeroDivisionError), self.env.cr.savepoint():
            self._mandar(datos)
            raise ZeroDivisionError
        self._mandar(datos)
        self.assertEqual(self._guardadas(datos).state, "paid")

    def test_reintento_completo_de_una_trabada(self):
        """Quedó en Nuevo y la caja la manda con todas sus líneas: se termina de cobrar."""
        orden = self._trabada(self._dos_prendas())
        self._mandar(self._de_vuelta(orden))
        self.assertEqual(orden.state, "paid")
        self.assertEqual(len(orden.lines), 2)

    def test_linea_agregada_por_el_servidor(self):
        """Como la promoción de OCA: el descuento está en el servidor y no en la caja."""
        for pagada in (True, False):
            datos = self._dos_prendas("T-%s" % pagada)
            if pagada:
                self._mandar(datos)
                orden = self._guardadas(datos)
            else:
                orden = self._trabada(datos)
            self.env["pos.order.line"].create({
                "order_id": orden.id, "product_id": self.prendas[3].id, "qty": 1,
                "price_unit": -20.0, "price_subtotal": -20.0, "price_subtotal_incl": -20.0,
            })
            self._mandar(datos)
            self.assertIn("paid", self._guardadas(datos).mapped("state"))

    def _promocion_oca(self, transaccion):
        """Cobro OCA de 200 que la promoción baja a 160, con los modelos de OCA."""
        if "payment.method.promotion" not in self.env:
            self.skipTest("Sin odoo_pos_oca_promociones no hay promociones OCA.")
        proveedor = self.env["payment.provider"].create({
            "name": "OCA (test 3934)", "code": "oca", "state": "test",
            "payment_method_ids": [(6, 0, self.env["payment.method"].with_context(
                active_test=False).search([("code", "=", "oca")], limit=1).ids)],
        })
        descuento = self.env["product.product"].create({
            "name": "Descuento OCA (test 3934)", "type": "service", "taxes_id": [(6, 0, [])],
        })
        promocion = self.env["payment.method.promotion"].create({
            "name": "20% OCA (test 3934)", "payment_provider_id": proveedor.id,
            "discount_product_id": descuento.id, "discount_percent": 20.0,
        })
        medio = self.env["pos.payment.method"].create({
            "name": "OCA (test 3934)", "use_payment_terminal": "oca",
            "payment_provider": proveedor.id,
        })
        # Caja propia: con la sesión abierta no se pueden sumar medios de pago.
        self.config = self.env["pos.config"].create({
            "name": "Caja OCA (test 3934)", "payment_method_ids": [(6, 0, medio.ids)],
        })
        self.config.open_ui()
        self.sesion = self.config.current_session_id
        self.sesion.write({"state": "opened"})
        self.env["payment.transaction"].sudo().create({
            "amount": 160.0, "currency_id": self.env.company.currency_id.id,
            "partner_id": self.clienta.id, "provider_id": proveedor.id,
            "payment_method_id": proveedor.payment_method_ids[:1].id,
            "reference": "TEST-3934-%s" % transaccion, "oca_transaction_id": transaccion,
            "state": "done", "is_promotion": True, "oca_promotion_id": promocion.id,
            "oca_complete_response": json.dumps({"promotion_info": {
                "is_promotion": True, "discount_amount": 40.0, "product_id": descuento.id,
                "description": promocion.name, "promotion_id": promocion.id,
            }}),
        })
        return medio, descuento

    def test_promocion_oca_y_reintento(self):
        """El descuento lo agrega el servidor y la caja reintenta sin esa línea."""
        medio, descuento = self._promocion_oca("OCA-3934-1")
        datos = self._dos_prendas()
        datos["statement_ids"] = [self._pago(200.0, medio, "OCA-3934-1")]
        self._mandar(datos)
        orden = self._guardadas(datos)
        self.assertEqual((orden.state, orden.amount_paid), ("paid", 160.0))
        self.assertTrue(orden.add_promotion_discount_line(40.0, descuento.id, "20%")["success"])
        self.assertEqual((len(orden.lines), orden.amount_total), (3, 160.0))
        self._mandar(datos)
        self.assertEqual((len(orden.lines), orden.amount_total, orden.state), (3, 160.0, "paid"))

    def test_promocion_oca_trabada_y_reintento(self):
        medio, descuento = self._promocion_oca("OCA-3934-2")
        datos = self._dos_prendas()
        datos["statement_ids"] = [self._pago(200.0, medio, "OCA-3934-2")]
        orden = self._trabada(datos)
        self.assertTrue(orden.add_promotion_discount_line(40.0, descuento.id, "20%")["success"])
        self._mandar(datos)
        self.assertEqual(orden.state, "paid")

    def test_deposito_sin_productos(self):
        """El depósito de un cliente a cuenta es una orden sin líneas."""
        datos = self._datos([], [self._pago(500.0, transaccion="T-1")], amount_return=500.0)
        self._mandar(datos)
        self._mandar(datos)
        self.assertEqual(self._guardadas(datos).mapped("state"), ["paid"])

    def test_deposito_sin_productos_trabado(self):
        datos = self._datos([], [self._pago(500.0, transaccion="T-1")], amount_return=500.0)
        orden = self._trabada(datos)
        self._mandar(datos)
        self.assertEqual(orden.state, "paid")

    def test_borrador_comun_sin_una_linea(self):
        datos = self._dos_prendas()
        self._mandar(dict(datos, statement_ids=[], amount_paid=0), borrador=True)
        orden = self._guardadas(datos)
        self.assertEqual(orden.state, "draft")
        self._mandar(dict(datos, lines=datos["lines"][:1], amount_total=100.0, amount_paid=100.0,
                          statement_ids=[self._pago(100.0, self.efectivo)]))
        self.assertEqual(orden.state, "paid")
        self.assertEqual(len(orden.lines), 1)

    def test_borrador_cobrado_en_parte_sin_una_linea(self):
        """Con parte aprobada en la terminal todavía se puede sacar una prenda."""
        datos = self._dos_prendas()
        self._mandar(dict(datos, statement_ids=[self._pago(50.0, transaccion="T-1")],
                          amount_paid=50.0), borrador=True)
        orden = self._guardadas(datos)
        self._mandar(dict(datos, lines=datos["lines"][:1], amount_total=100.0, amount_paid=100.0,
                          statement_ids=[self._pago(50.0, transaccion="T-1"),
                                         self._pago(50.0, self.efectivo)]))
        self.assertEqual(orden.state, "paid")
        self.assertEqual(len(orden.lines), 1)

    def test_borrador_con_efectivo_cargado_sin_una_linea(self):
        """Escribió el efectivo y volvió atrás: no se validó, no hay traslados."""
        datos = self._dos_prendas(None)
        self._mandar(datos, borrador=True)
        orden = self._guardadas(datos)
        self._mandar(dict(datos, lines=datos["lines"][:1], amount_total=100.0, amount_paid=100.0,
                          statement_ids=[self._pago(100.0, self.efectivo)]))
        self.assertEqual(orden.state, "paid")
        self.assertEqual(len(orden.lines), 1)

    def test_linea_vieja_sin_identificador(self):
        orden = self._trabada(self._dos_prendas())
        orden.lines[0].uuid = False
        datos = self._de_vuelta(orden)
        self.assertFalse(datos["lines"][0][2]["uuid"])
        self._mandar(datos)
        self.assertEqual(orden.state, "paid")
        self.assertEqual(len(orden.lines), 2)

    def test_se_agrega_una_prenda(self):
        orden = self._trabada(self._dos_prendas())
        datos = self._de_vuelta(orden)
        datos["lines"].append(self._linea(self.prendas[2]))
        datos["statement_ids"].append(self._pago(100.0, self.efectivo))
        self._mandar(dict(datos, amount_total=300.0, amount_paid=300.0))
        self.assertEqual(orden.state, "paid")
        self.assertEqual(len(orden.lines), 3)

    def test_devolucion_de_una_venta(self):
        venta = self._dos_prendas()
        self._mandar(venta)
        origen = self._guardadas(venta).lines[0]
        datos = self._datos(
            [self._linea(self.prendas[0], cantidad=-1, refunded_orderline_id=origen.id)],
            [self._pago(-100.0, self.efectivo)])
        self._mandar(datos)
        self._mandar(datos)
        self.assertEqual(self._guardadas(datos).mapped("state"), ["paid"])

    def test_otra_venta_con_el_mismo_recibo_que_una_pagada(self):
        """Pasa en Forum: el número se repite en la misma caja y es otra venta."""
        primera = self._dos_prendas("T-1")
        self._mandar(primera)
        segunda = dict(self._datos([self._linea(self.prendas[2])],
                                   [self._pago(100.0, transaccion="T-2")]), name=primera["name"])
        self._mandar(segunda)
        self.assertEqual(len(self._guardadas(primera)), 2)

    def test_otra_venta_con_el_mismo_recibo_y_sin_datos_para_comparar(self):
        """Sin código de acceso ni transacción no se afirma que sea la misma."""
        primera = self._dos_prendas(None, access_token="")
        self._mandar(primera)
        segunda = dict(self._datos([self._linea(self.prendas[2])],
                                   [self._pago(100.0, self.efectivo)], access_token=""),
                       name=primera["name"])
        self._mandar(segunda)
        self.assertEqual(len(self._guardadas(primera)), 2)

    def test_reenvio_de_una_venta_guardada_dos_veces(self):
        """La misma venta está dos veces, una con una línea más. Pasa en Forum.

        Reenviar cualquiera de las dos se descarta sin error, como siempre: cada una ya está
        completa. Una que no está completa en ninguna se rechaza.
        """
        corta = self._dos_prendas()
        self._mandar(corta)
        larga = dict(corta, lines=corta["lines"] + [self._linea(self.prendas[2])],
                     amount_total=300.0, amount_paid=300.0,
                     statement_ids=[self._pago(300.0, transaccion="T-1")])
        self._mandar(larga)
        guardadas = self._guardadas(corta)
        self.assertEqual(sorted(len(orden.lines) for orden in guardadas), [2, 3])
        # En los dos órdenes de comparación: Odoo empieza por la de fecha más nueva.
        for primero in guardadas:
            (guardadas - primero).date_order = "2026-01-01 10:00:00"
            primero.date_order = "2026-01-02 10:00:00"
            for datos in (corta, larga):
                self._mandar(datos)
                self.assertEqual(self._guardadas(corta), primero | (guardadas - primero))
            self._assert_rechazada(dict(corta, lines=corta["lines"][:1]), primero)

    def test_misma_venta_con_un_premio_recalculado(self):
        """La caja rehace los premios con otro identificador en cada recálculo."""
        if "is_reward_line" not in self.env["pos.order.line"]._fields:
            self.skipTest("Sin pos_loyalty no hay premios.")
        premio = self._premio()
        descuento = premio.discount_line_product_id
        datos = self._dos_prendas()
        datos["lines"].append(self._linea(descuento, precio=-10.0, is_reward_line=True,
                                          reward_id=premio.id))
        datos.update(amount_total=190.0, amount_paid=190.0,
                     statement_ids=[self._pago(190.0, transaccion="T-1")])
        orden = self._trabada(datos)
        vuelta = self._de_vuelta(orden)
        vuelta["lines"][2][2]["uuid"] = str(uuid.uuid4())
        self._mandar(vuelta)
        self.assertEqual(orden.state, "paid")

    def _premio(self):
        return self.env["loyalty.program"].create({
            "name": "Promo (test 3934)", "program_type": "promotion", "trigger": "auto",
            "rule_ids": [(0, 0, {"minimum_amount": 999999})],
            "reward_ids": [(0, 0, {"reward_type": "discount", "discount": 10})],
        }).reward_ids

    # --------------------------------------------------- lo que SÍ se rechaza
    def test_trabada_que_vuelve_vacia(self):
        """El caso del ticket: la caja no tenía cargado ningún producto."""
        orden = self._trabada(self._dos_prendas())
        datos = self._de_vuelta(orden, lines=[], amount_total=0.0, amount_return=200.0)
        aviso = self._assert_rechazada(datos, orden)
        self.assertIn(orden.pos_reference, aviso)
        self.assertIn("soporte", aviso)
        self.assertIn("seguir vendiendo", aviso)

    def test_trabada_que_vuelve_incompleta(self):
        orden = self._trabada(self._dos_prendas())
        datos = self._de_vuelta(orden)
        self._assert_rechazada(dict(datos, lines=datos["lines"][:1]), orden)

    def test_trabada_en_efectivo_que_vuelve_incompleta(self):
        orden = self._trabada(self._dos_prendas(None))
        datos = self._de_vuelta(orden)
        self._assert_rechazada(dict(datos, lines=datos["lines"][:1]), orden)

    def test_trabada_en_efectivo_con_el_stock_al_cerrar(self):
        """Sin traslados ni tarjeta: se sabe que se validó por la marca."""
        self.sesion.update_stock_at_closing = True
        orden = self._trabada(self._dos_prendas(None))
        if orden.picking_ids:
            self.skipTest("La empresa mueve el stock en el momento igual.")
        datos = self._de_vuelta(orden)
        self._assert_rechazada(dict(datos, lines=datos["lines"][:1]), orden)

    def test_borrador_cobrado_entero_en_la_terminal(self):
        datos = self._dos_prendas()
        self._mandar(datos, borrador=True)
        orden = self._guardadas(datos)
        self.assertFalse(orden.picking_ids)
        self._assert_rechazada(dict(datos, lines=datos["lines"][:1]), orden)

    def test_pagada_que_vuelve_vacia_o_incompleta(self):
        """d3 por el camino de la caja: hoy crea otra orden con el mismo recibo.

        Con tarjeta y con efectivo; con la copia de la caja que la hizo (``server_id`` vacío)
        y con una que le había mandado el servidor, como la del ticket.
        """
        for medio, transaccion in (("tarjeta", "T-1"), ("efectivo", None)):
            for copia in ("de la caja", "del servidor"):
                datos = self._dos_prendas(transaccion)
                if copia == "del servidor":
                    orden = self._trabada(datos)
                    vuelta = self._de_vuelta(orden)
                    orden.action_pos_order_paid()
                else:
                    vuelta = datos
                    self._mandar(datos)
                    orden = self._guardadas(datos)
                self.assertEqual(orden.state, "paid")
                for forma, lineas in (("vacía", []), ("incompleta", vuelta["lines"][:1])):
                    with self.subTest(medio=medio, copia=copia, forma=forma):
                        total = 100.0 * len(lineas)
                        self._assert_rechazada(dict(
                            vuelta, lines=lineas, amount_total=total, amount_paid=total,
                            amount_return=200.0 - total), orden)

    def _foto_general(self, orden, tarjeta):
        """Todo lo que una orden mal guardada podría mover."""
        self.env.flush_all()
        self.env.invalidate_all()
        cuenta = {modelo: self.env[modelo].search_count([]) for modelo in (
            "pos.order", "pos.order.line", "pos.payment", "stock.picking", "stock.move",
            "account.move", "account.move.line")}
        return dict(
            cuenta, estado=orden.state, total=orden.amount_total, pagado=orden.amount_paid,
            lineas=orden.lines.ids, pagos=orden.payment_ids.mapped("amount"),
            factura=orden.account_move.id, traslados=orden.picking_ids.ids,
            puntos=tarjeta.points if tarjeta else 0)

    def test_se_reusa_para_otra_venta(self):
        """La vacía queda en la caja y se usa para otra persona.

        Trae productos nuevos y el pago viejo: si se guardara, saldría mercadería cobrada con
        la plata de otra venta. Se rechaza en todas las combinaciones y no se mueve nada.
        """
        tarjeta, puntos = False, {}
        if "loyalty.card" in self.env:
            programa = self.env["loyalty.program"].create({
                "name": "Puntos (test 3934)", "program_type": "loyalty", "trigger": "auto",
                "applies_on": "both", "rule_ids": [(0, 0, {"reward_point_mode": "money",
                                                          "reward_point_amount": 0.01})]})
            tarjeta = self.env["loyalty.card"].create({
                "program_id": programa.id, "partner_id": self.clienta.id, "points": 100})
            puntos = {str(tarjeta.id): {"points": 10, "program_id": programa.id,
                                        "coupon_id": tarjeta.id}}
        vieja = self.sesion
        otra_caja = self.config.copy({"name": "Caja 2 (test 3934)", "payment_method_ids": [
            (6, 0, self.tarjeta.ids)]})
        otra_caja.open_ui()
        nueva = otra_caja.current_session_id
        nueva.write({"state": "opened"})
        combinaciones = 0
        for medio, transaccion in (("tarjeta", "T-1"), ("efectivo", None)):
            for guardada in ("en Nuevo", "Pagada", "Facturada"):
                datos = self._dos_prendas(transaccion, coupon_point_changes=puntos)
                orden = self._trabada(datos)
                vuelta = self._de_vuelta(orden)
                if guardada != "en Nuevo":
                    orden.action_pos_order_paid()
                if guardada == "Facturada":
                    # En borrador: no se confirma ni se emite.
                    orden.write({"state": "invoiced", "account_move": self.env[
                        "account.move"].create({"move_type": "out_invoice",
                                                "partner_id": self.clienta.id}).id})
                for sesion, facturar, pago_nuevo, cantidad in itertools.product(
                        (vieja, nueva), (False, True), (None, "tarjeta", "efectivo"), (2, 5)):
                    total = 980.0 if pago_nuevo else 200.0
                    pagos = list(vuelta["statement_ids"])
                    if pago_nuevo:
                        # Ya aprobado en la terminal: se simula, no se llama a nadie.
                        pagos.append(self._pago(
                            780.0, self.tarjeta if pago_nuevo == "tarjeta" else self.efectivo,
                            "T-NUEVA" if pago_nuevo == "tarjeta" else None))
                    reusada = dict(
                        vuelta, pos_session_id=sesion.id, to_invoice=facturar,
                        statement_ids=pagos, amount_total=total, amount_paid=total,
                        coupon_point_changes=puntos,
                        lines=[self._linea(self.prendas[2 + n % 2], precio=total / cantidad)
                               for n in range(cantidad)])
                    with self.subTest(medio=medio, guardada=guardada, facturar=facturar,
                                      sesion="vieja" if sesion == vieja else "nueva",
                                      pago_nuevo=pago_nuevo, lineas=cantidad):
                        antes = self._foto_general(orden, tarjeta)
                        with self.assertLogs(LOGGER_BASE, level="ERROR"), \
                                self.assertRaises(UserError), self.env.cr.savepoint():
                            self._mandar(reusada)
                        self.assertEqual(self._foto_general(orden, tarjeta), antes)
                    combinaciones += 1
        self.assertEqual(combinaciones, 144)
        # Con la vacía abierta, le suman la devolución de otra compra de la misma clienta.
        otra_venta = self._dos_prendas()
        self._mandar(otra_venta)
        devuelta = self._guardadas(otra_venta).lines[0]
        for guardada in ("en Nuevo", "Pagada"):
            orden = self._trabada(self._dos_prendas())
            vuelta = self._de_vuelta(orden)
            if guardada == "Pagada":
                orden.action_pos_order_paid()
            with self.subTest(devolucion=True, guardada=guardada):
                antes = self._foto_general(orden, tarjeta)
                with self.assertLogs(LOGGER_BASE, level="ERROR"), \
                        self.assertRaises(UserError), self.env.cr.savepoint():
                    self._mandar(dict(
                        vuelta, amount_total=-100.0, amount_paid=-100.0, amount_return=300.0,
                        lines=[self._linea(self.prendas[0], cantidad=-1,
                                           refunded_orderline_id=devuelta.id)]))
                self.assertEqual(self._foto_general(orden, tarjeta), antes)

    def _pagada_sin_codigo(self):
        """En efectivo y sin código de acceso: sólo la identifica el número del servidor."""
        orden = self._trabada(self._dos_prendas(None, access_token=""))
        vuelta = self._de_vuelta(orden)
        orden.action_pos_order_paid()
        return orden, vuelta

    def test_se_reconoce_por_el_numero_del_servidor(self):
        for nuevas in (0, 2, 5):
            with self.subTest(productos_nuevos=nuevas):
                orden, vuelta = self._pagada_sin_codigo()
                self.assertEqual(vuelta["server_id"], orden.id)
                total = 200.0 if nuevas else 0.0
                self._assert_rechazada(dict(
                    vuelta, amount_total=total, amount_paid=total, amount_return=200.0 - total,
                    lines=[self._linea(self.prendas[2], precio=200.0 / nuevas)
                           for _numero in range(nuevas)]), orden)

    def test_otra_venta_sin_numero_del_servidor_o_con_el_de_otra(self):
        """Mismo recibo, pero nada que diga que es la misma: se guarda aparte."""
        ajena = self._dos_prendas()
        self._mandar(ajena)
        for numero in (False, self._guardadas(ajena).id):
            with self.subTest(server_id=bool(numero)):
                orden, _vuelta = self._pagada_sin_codigo()
                otra = dict(self._datos([self._linea(self.prendas[2])],
                                        [self._pago(100.0, self.efectivo)]),
                            name=orden.pos_reference, server_id=numero)
                self._mandar(otra)
                self.assertEqual(len(self._guardadas(otra)), 2)
                self.assertEqual(len(orden.lines), 2)

    def test_reenvio_completo_con_numero_del_servidor(self):
        orden, vuelta = self._pagada_sin_codigo()
        self._mandar(vuelta)
        self.assertEqual(self._guardadas(vuelta), orden)

    def test_aviso_si_trae_productos_nuevos(self):
        """La cajera cree que es otra venta: hay que decirle qué pasó con lo que agregó."""
        for guardada in ("en Nuevo", "Pagada"):
            with self.subTest(guardada=guardada):
                orden = self._trabada(self._dos_prendas())
                vuelta = self._de_vuelta(orden)
                if guardada == "Pagada":
                    orden.action_pos_order_paid()
                aviso = self._assert_rechazada(dict(vuelta, lines=[
                    self._linea(self.prendas[2]), self._linea(self.prendas[3])]), orden)
                for texto in (orden.pos_reference, "Lo que agregaste ahora NO se guardó",
                              "ese cobro ya está hecho: no lo repitas", "Avisá a soporte",
                              "Podés seguir vendiendo"):
                    self.assertIn(texto, aviso)
                self.assertNotIn("incompleta", aviso)

    def test_un_premio_recalculado_no_es_un_producto_nuevo(self):
        if "is_reward_line" not in self.env["pos.order.line"]._fields:
            self.skipTest("Sin pos_loyalty no hay premios.")
        premio = self._premio()
        orden = self._trabada(self._dos_prendas())
        vuelta = self._de_vuelta(orden)
        aviso = self._assert_rechazada(dict(vuelta, lines=[
            vuelta["lines"][0], self._linea(premio.discount_line_product_id, precio=-10.0,
                                            is_reward_line=True, reward_id=premio.id)]), orden)
        self.assertIn("llegó incompleta", aviso)
        self.assertNotIn("Lo que agregaste", aviso)

    def test_pagada_que_vuelve_vacia_y_ya_hay_otra_vacia(self):
        """Antes de este módulo Odoo guardaba la vacía como otra orden: no es la completa."""
        datos = self._dos_prendas()
        self._mandar(datos)
        orden = self._guardadas(datos)
        vacia = dict(datos, lines=[], amount_total=0, amount_paid=0, amount_return=200.0)
        otra = orden.copy({
            "lines": False, "pos_reference": orden.pos_reference, "state": "paid",
            "name": "Vacía (test 3934)", "access_token": orden.access_token,
            "amount_total": 0, "amount_paid": 0,
        })
        self.assertFalse(otra.lines)
        self.assertEqual(len(self._guardadas(datos)), 2)
        self._assert_rechazada(vacia, orden)

    def test_pagada_sin_codigo_de_acceso_se_reconoce_por_la_transaccion(self):
        datos = self._dos_prendas(access_token="")
        self._mandar(datos)
        self._assert_rechazada(dict(datos, lines=[]), self._guardadas(datos))

    def test_un_articulo_no_pasa_por_premio(self):
        """Marcado como premio, pero no es el producto de descuento de ese premio."""
        if "is_reward_line" not in self.env["pos.order.line"]._fields:
            self.skipTest("Sin pos_loyalty no hay premios.")
        orden = self._trabada(self._dos_prendas())
        datos = self._de_vuelta(orden)
        orden.lines[1].write({"is_reward_line": True, "reward_id": self._premio().id})
        self._assert_rechazada(dict(datos, lines=datos["lines"][:1]), orden)

    def test_vacia_con_lineas_viejas_sin_identificador(self):
        orden = self._trabada(self._dos_prendas())
        orden.lines.uuid = False
        datos = self._de_vuelta(orden, lines=[], amount_total=0.0, amount_return=200.0)
        self._assert_rechazada(datos, orden)

    def test_mismo_recibo_que_una_cobrada_en_nuevo_y_no_se_sabe_si_es_otra(self):
        """No se pisa la guardada ni se guarda dos veces: se rechaza."""
        orden = self._trabada(self._dos_prendas(None))
        otra = dict(self._datos([self._linea(self.prendas[2])],
                                [self._pago(100.0, self.efectivo)]), name=orden.pos_reference)
        aviso = self._assert_rechazada(otra, orden)
        self.assertIn(orden.pos_reference, aviso)
        self.assertIn("soporte", aviso)
        self.assertIn("No la cobres de nuevo", aviso)
        self.assertNotIn("incompleta", aviso)
        # Cómo la guarda soporte: termina la primera y la caja valida otra vez la segunda.
        orden.action_pos_order_paid()
        self._mandar(otra)
        guardadas = self._guardadas(otra)
        self.assertEqual(len(guardadas), 2)
        self.assertEqual(set(guardadas.mapped("state")), {"paid"})
        self.assertEqual(len(orden.lines), 2)

    def test_un_usuario_de_caja_no_escribe_la_marca(self):
        cajera = self.env["res.users"].create({
            "name": "Cajera (test 3934)", "login": "cajera_test_3934",
            "groups_id": [(6, 0, [self.env.ref("base.group_user").id,
                                  self.env.ref("point_of_sale.group_pos_user").id])],
        })
        if "allowed_pos" in cajera._fields:  # pos_restrict: cada cajera ve sólo sus cajas
            cajera.allowed_pos = self.config
        self.env = self.env(user=cajera)
        orden = self._trabada(self._dos_prendas(None))
        self.assertTrue(orden.sudo().pdog_cobro_sin_terminar)
        with self.assertRaises(AccessError):
            orden.write({"pdog_cobro_sin_terminar": False})
        # Igual queda protegida cuando la que valida es ella.
        datos = self._de_vuelta(orden)
        self._assert_rechazada(dict(datos, lines=datos["lines"][:1]), orden)

    def test_trabada_de_antes_de_instalar(self):
        """No tiene la marca: se reconoce por los traslados o por la tarjeta aprobada."""
        orden = self._trabada(self._dos_prendas(None))
        orden.pdog_cobro_sin_terminar = False
        datos = self._de_vuelta(orden)
        self._assert_rechazada(dict(datos, lines=datos["lines"][:1]), orden)

    def test_borrador_incompleto_no_pisa_una_cobrada(self):
        """Mandar borradores es automático: no se corta la caja, pero queda registrado."""
        orden = self._trabada(self._dos_prendas())
        datos = self._de_vuelta(orden)
        lineas, pagos = orden.lines.ids, orden.payment_ids.ids
        with self.assertLogs(LOGGER, level="WARNING") as registro:
            self._mandar(dict(datos, lines=datos["lines"][:1]), borrador=True)
        self.assertIn(orden.pos_reference, registro.output[0])
        self.assertEqual((orden.lines.ids, orden.payment_ids.ids), (lineas, pagos))
