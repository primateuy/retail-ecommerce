# -*- coding: utf-8 -*-
"""
Una devolución que junta dos ventas (ticket 3934).

La caja ya no deja armarla, pero puede llegar de una caja sin recargar. El módulo de puntos
supone una sola venta de origen y fallaba: la orden quedaba en Nuevo, sin número.

Los puntos: la regla da 1 cada 100. La tarjeta arranca en 100 antes de cada devolución.
"""
import json
import uuid
from unittest.mock import patch

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

LOGGER_BASE = "odoo.addons.point_of_sale.models.pos_order"


class DevolucionComun(TransactionCase):
    """Caja, clienta con tarjeta de puntos y armado de ventas y devoluciones."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        diario = cls.env["account.journal"].create({
            "name": "Efectivo (test 3934)", "type": "cash", "code": "R3934",
        })
        cls.efectivo = cls.env["pos.payment.method"].create({
            "name": "Efectivo (test 3934)", "journal_id": diario.id,
        })
        cls.config = cls.env["pos.config"].create({
            "name": "Caja (test 3934)", "payment_method_ids": [(6, 0, cls.efectivo.ids)],
        })
        cls.config.open_ui()
        cls.sesion = cls.config.current_session_id
        cls.sesion.write({"state": "opened"})
        cls.clienta = cls.env["res.partner"].create({"name": "Clienta (test 3934)"})
        cls.prenda, cls.nueva = cls.env["product.product"].create([{
            "name": nombre, "type": "product", "available_in_pos": True,
            "taxes_id": [(6, 0, [])],
        } for nombre in ("Prenda (test 3934)", "Prenda nueva (test 3934)")])
        cls.tarjeta = cls._tarjeta("Puntos (test 3934)")
        cls.numero = 0

    @classmethod
    def _tarjeta(cls, nombre):
        programa = cls.env["loyalty.program"].create({
            "name": nombre, "program_type": "loyalty", "trigger": "auto", "applies_on": "both",
            "rule_ids": [(0, 0, {"reward_point_mode": "money", "reward_point_amount": 0.01})],
            "reward_ids": [(0, 0, {"reward_type": "redemption", "redemption_amount": 1})],
        })
        return cls.env["loyalty.card"].create({
            "program_id": programa.id, "partner_id": cls.clienta.id, "points": 100})

    # ------------------------------------------------------------------ datos
    def _linea(self, producto, precio, cantidad=1, **otros):
        total = precio * cantidad
        return [0, 0, dict({
            "product_id": producto.id, "full_product_name": producto.name, "qty": cantidad,
            "price_unit": precio, "discount": 0, "price_subtotal": total,
            "price_subtotal_incl": total, "tax_ids": [[6, 0, []]], "uuid": str(uuid.uuid4()),
        }, **otros)]

    def _datos(self, lineas, **otros):
        type(self).numero += 1
        uid = "%05d-935-%04d" % (self.sesion.id % 100000, self.numero)
        total = sum(linea[2]["price_subtotal_incl"] for linea in lineas)
        ahora = fields.Datetime.to_string(fields.Datetime.now())
        return dict({
            "name": "Orden " + uid, "uid": uid, "sequence_number": self.numero,
            "date_order": ahora, "creation_date": ahora, "pos_session_id": self.sesion.id,
            "user_id": self.env.uid, "partner_id": self.clienta.id,
            "pricelist_id": self.config.pricelist_id.id, "fiscal_position_id": False,
            "to_invoice": False, "amount_paid": total, "amount_total": total, "amount_tax": 0,
            "amount_return": 0, "lines": lineas, "server_id": False,
            "access_token": str(uuid.uuid4()),
            "statement_ids": [[0, 0, {
                "name": ahora, "amount": total, "payment_method_id": self.efectivo.id}]],
        }, **otros)

    def _mandar(self, datos):
        copia = json.loads(json.dumps(datos))
        self.env["pos.order"].create_from_ui([{
            "id": copia["uid"], "data": copia, "to_invoice": copia["to_invoice"]}])
        return self.env["pos.order"].search([("pos_reference", "=", datos["name"])])

    def _venta(self, precio, canjes=(), cantidad=1):
        """Venta de origen. ``canjes``: pares (tarjeta, puntos) que se usaron al pagarla."""
        lineas = [self._linea(self.prenda, precio, cantidad)]
        for tarjeta, puntos in canjes:
            premio = tarjeta.program_id.reward_ids
            lineas.append(self._linea(
                premio.discount_line_product_id, -puntos, is_reward_line=True,
                reward_id=premio.id, coupon_id=tarjeta.id, points_cost=puntos,
                reward_identifier_code=str(uuid.uuid4())))
        return self._mandar(self._datos(lineas))

    def _facturar(self, ventas):
        """Factura en BORRADOR para cada venta: no se confirma ni se emite."""
        for venta in ventas:
            venta.write({"state": "invoiced", "account_move": self.env["account.move"].create({
                "move_type": "out_invoice", "partner_id": self.clienta.id,
                "journal_id": self.config.invoice_journal_id.id,
                "invoice_line_ids": [(0, 0, {"name": "test 3934", "price_unit": 1.0,
                                             "tax_ids": [(6, 0, [])]})],
            }).id})

    def _cambio(self, ventas, **otros):
        """Devuelve una prenda de cada venta y se lleva otra por 780 más, como en el ticket."""
        prendas = ventas.lines.filtered(lambda linea: not linea.is_reward_line)
        lineas = [self._linea(self.prenda, prenda.price_unit, -1,
                              refunded_orderline_id=prenda.id) for prenda in prendas]
        lineas.append(self._linea(self.nueva, sum(prendas.mapped("price_unit")) + 780.0))
        self.tarjeta.points = 100
        return self._datos(lineas, **otros)


@tagged("post_install", "-at_install")
class TestDevolucionDosVentas(DevolucionComun):

    # ----------------------------------------------------------------- puntos
    def test_una_venta_queda_como_siempre(self):
        venta = self._venta(1000.0, [(self.tarjeta, 30)])
        orden = self._mandar(self._cambio(venta))
        self.assertEqual(orden.state, "paid")
        self.assertTrue(orden.name.startswith(venta.name))
        self.assertEqual(self.tarjeta.points, 100 + 30 - 10)

    def test_una_venta_no_pasa_por_el_arreglo(self):
        Orden = type(self.env["pos.order"])
        if not hasattr(Orden, "_forum_devolver_canjes"):
            self.skipTest("Sin el arreglo no hay nada que medir.")
        venta = self._venta(1000.0, [(self.tarjeta, 30)])
        with patch.object(Orden, "_forum_devolver_canjes", autospec=True) as arreglo:
            self._mandar(self._cambio(venta))
        arreglo.assert_not_called()

    def test_dos_ventas_termina_pagada(self):
        ventas = self._venta(1000.0) | self._venta(2000.0)
        self._facturar(ventas)
        orden = self._mandar(self._cambio(ventas))
        self.assertEqual(orden.state, "paid")
        for venta in ventas:
            self.assertIn(venta.name, orden.name)
        self.assertNotEqual(orden.name, ",".join(ventas.mapped("name")))
        # Vuelven 3.000: se restan 30 una sola vez.
        self.assertEqual(self.tarjeta.points, 70)
        self.assertEqual(orden.refunded_order_ids, ventas)

    def test_dos_ventas_un_solo_juego_de_traslados(self):
        ventas = self._venta(1000.0) | self._venta(2000.0)
        orden = self._mandar(self._cambio(ventas))
        self.assertEqual(orden.state, "paid")
        movimientos = orden.picking_ids.move_ids
        self.assertEqual(
            sorted((m.product_id.id, m.quantity) for m in movimientos),
            sorted([(self.prenda.id, 2.0), (self.nueva.id, 1.0)]))

    def test_dos_ventas_devuelve_los_canjes_de_cada_una(self):
        ventas = self._venta(1000.0, [(self.tarjeta, 30)]) | self._venta(
            2000.0, [(self.tarjeta, 20)])
        self._mandar(self._cambio(ventas))
        self.assertEqual(self.tarjeta.points, 100 + 30 + 20 - 30)
        self.assertEqual(ventas.mapped("check"), [True, True])

    def test_los_canjes_se_devuelven_una_sola_vez_por_venta(self):
        ventas = self._venta(1000.0, [(self.tarjeta, 30)], cantidad=2) | self._venta(
            2000.0, [(self.tarjeta, 20)], cantidad=2)
        self._mandar(self._cambio(ventas))
        self.assertEqual(self.tarjeta.points, 120)
        # Segunda devolución de las mismas ventas: resta lo devuelto y no repite el canje.
        orden = self._mandar(self._cambio(ventas))
        self.assertEqual(orden.state, "paid")
        self.assertEqual(self.tarjeta.points, 70)

    def test_una_de_las_dos_ya_tenia_el_canje_devuelto(self):
        primera = self._venta(1000.0, [(self.tarjeta, 30)], cantidad=2)
        segunda = self._venta(2000.0, [(self.tarjeta, 20)])
        self._mandar(self._cambio(primera))
        self.assertTrue(primera.check)
        self._mandar(self._cambio(primera | segunda))
        self.assertEqual(self.tarjeta.points, 100 + 20 - 30)

    def test_canje_de_dos_tarjetas_en_una_venta(self):
        otra = self._tarjeta("Otros puntos (test 3934)")
        ventas = self._venta(1000.0, [(self.tarjeta, 30), (otra, 7)]) | self._venta(2000.0)
        datos = self._cambio(ventas)
        otra.points = 50
        self._mandar(datos)
        self.assertEqual(self.tarjeta.points, 100 + 30 - 30)
        self.assertEqual(otra.points, 50 + 7 - 30)

    def test_repetir_la_orden_no_mueve_puntos(self):
        ventas = self._venta(1000.0, [(self.tarjeta, 30)]) | self._venta(2000.0)
        datos = self._cambio(ventas)
        orden = self._mandar(datos)
        self.assertEqual(orden.state, "paid")
        puntos = self.tarjeta.points
        self.assertEqual(self._mandar(datos), orden)
        self.assertEqual(self.tarjeta.points, puntos)

    def test_dos_ventas_sin_tarjeta_de_puntos(self):
        ventas = self._venta(1000.0) | self._venta(2000.0)
        self.tarjeta.partner_id = False
        orden = self._mandar(self._cambio(ventas))
        self.assertEqual(orden.state, "paid")

    # ---------------------------------------------------------------- factura
    def _sin_facturar(self):
        """Reemplaza la facturación: ninguna prueba arma ni emite un comprobante."""
        return patch.object(type(self.env["pos.order"]), "_generate_pos_order_invoice",
                            autospec=True, return_value={})

    def test_dos_facturas_no_se_factura_y_la_venta_se_guarda(self):
        ventas = self._venta(1000.0) | self._venta(2000.0)
        self._facturar(ventas)
        # Sin reemplazar nada: si lo intenta, falla al armar los datos, antes de crear nada.
        orden = self._mandar(self._cambio(ventas, to_invoice=True))
        self.assertEqual(orden.state, "paid")
        self.assertFalse(orden.account_move)
        self.assertFalse(orden.to_invoice)
        self.assertIn("administración", orden.note)
        for venta in ventas:
            self.assertIn(venta.name, orden.note)

    def test_la_caja_se_entera_tambien_en_un_reintento(self):
        ventas = self._venta(1000.0) | self._venta(2000.0)
        self._facturar(ventas)
        datos = self._cambio(ventas, to_invoice=True)
        una = self._venta(1000.0)
        self._facturar(una)
        with self._sin_facturar():
            normal = self._mandar(self._cambio(una, to_invoice=True))
        for _envio in range(2):  # el segundo es el reintento: el core no devuelve la orden
            orden = self._mandar(datos)
            self.assertEqual(
                self.env["pos.order"].forum_devoluciones_sin_factura(
                    [orden.pos_reference, normal.pos_reference]),
                [orden.pos_reference])
        self.assertEqual(orden.note.count("SIN FACTURA"), 1)

    def test_dos_facturas_no_marca_el_aviso_de_oca(self):
        """El 3738 avisa si la factura falló: acá ni se intenta, y no salen dos avisos."""
        if "oca_factura_pendiente" not in self.env["pos.order"]._fields:
            self.skipTest("Sin odoo_pos_oca no hay aviso del 3738.")
        ventas = self._venta(1000.0) | self._venta(2000.0)
        self._facturar(ventas)
        orden = self._mandar(self._cambio(ventas, to_invoice=True))
        self.assertFalse(orden.oca_factura_pendiente)
        self.assertFalse(orden.oca_factura_error)

    def test_dos_facturas_se_puede_listar_despues(self):
        ventas = self._venta(1000.0) | self._venta(2000.0)
        self._facturar(ventas)
        orden = self._mandar(self._cambio(ventas, to_invoice=True))
        listadas = self.env["pos.order"].search([
            ("account_move", "=", False), ("state", "in", ("paid", "done")),
            ("lines.refunded_orderline_id.order_id.account_move", "!=", False)])
        self.assertIn(orden, listadas)
        self.assertIn(orden, self.env["pos.order"].search([("note", "ilike", "SIN FACTURA")]))

    def test_una_factura_se_factura_como_siempre(self):
        venta = self._venta(1000.0)
        self._facturar(venta)
        datos = self._cambio(venta, to_invoice=True)
        with self._sin_facturar() as facturar:
            orden = self._mandar(datos)
        facturar.assert_called_once()
        self.assertTrue(orden.to_invoice)

    def test_dos_ventas_con_la_misma_factura_se_factura_como_siempre(self):
        ventas = self._venta(1000.0) | self._venta(2000.0)
        self._facturar(ventas[0])
        ventas[1].write({"state": "invoiced", "account_move": ventas[0].account_move.id})
        datos = self._cambio(ventas, to_invoice=True)
        with self._sin_facturar() as facturar:
            self._mandar(datos)
        facturar.assert_called_once()

    def test_pedida_a_mano_el_error_se_ve(self):
        """Estas facturas de prueba no tienen tipo de comprobante: no se puede, y lo dice."""
        ventas = self._venta(1000.0) | self._venta(2000.0)
        self._facturar(ventas)
        orden = self._mandar(self._cambio(ventas, to_invoice=True))
        with self.assertRaises(UserError):
            orden.action_pos_order_invoice()
