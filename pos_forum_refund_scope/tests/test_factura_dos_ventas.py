# -*- coding: utf-8 -*-
"""
Factura de una devolución de dos ventas facturadas: un comprobante por la diferencia (3934).

NO SE EMITE NADA. Las facturas de origen quedan en borrador. La de la devolución se crea con
los datos reales y su confirmación se reemplaza; la emisión del CFE se reemplaza por un error,
así que si algo la llamara, la prueba falla.
"""
from unittest.mock import patch

from odoo.exceptions import UserError
from odoo.tests import tagged

from . import test_devolucion_dos_ventas as base


@tagged("post_install", "-at_install")
class TestFacturaDosVentas(base.DevolucionComun):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Move = type(cls.env["account.move"])
        if "dgi_cfe_type" not in cls.env["l10n_latam.document.type"]._fields:
            cls.skipTest(cls, "Sin la localización no hay tipo de comprobante.")

        def prohibido(*args, **kwargs):
            raise AssertionError("Se intentó emitir un CFE")

        for metodo in ("genera_xml_y_firma_factura", "_uy_programar_emision_cfe"):
            if hasattr(Move, metodo):
                cls._parchar(Move, metodo, prohibido)
        # Crear sí, confirmar no.
        cls._parchar(Move, "_post", lambda moves, soft=True: moves)
        cls._parchar(type(cls.env["pos.order"]), "_apply_invoice_payments",
                     lambda orden, is_reverse=False: orden.env["account.move"])
        cls._parchar(type(cls.env["pos.order"]), "_create_misc_reversal_move",
                     lambda orden, payment_moves: None)
        cls.env = cls.env(context=dict(cls.env.context, generate_pdf=False))

    @classmethod
    def _parchar(cls, clase, metodo, reemplazo):
        parche = patch.object(clase, metodo, reemplazo)
        parche.start()
        cls.addClassCleanup(parche.stop)

    def _tipo(self, codigo):
        return self.env["l10n_latam.document.type"].search([
            ("dgi_cfe_type", "=", codigo), ("internal_type", "=", "invoice")], limit=1)

    def _dos_facturadas(self, tipos=("101", "101"), **ventas):
        ventas = self._venta(1000.0, **ventas) | self._venta(2000.0)
        self._facturar(ventas)
        for venta, tipo in zip(ventas, tipos):
            venta.account_move.l10n_latam_document_type_id = self._tipo(tipo) if tipo else False
        return ventas

    def _con_diferencia(self, ventas, diferencia, **otros):
        datos = self._cambio(ventas, **otros)
        nueva = datos["lines"][-1][2]
        precio = nueva["price_unit"] - 780.0 + diferencia
        nueva.update(price_unit=precio, price_subtotal=precio, price_subtotal_incl=precio)
        datos.update(amount_total=diferencia, amount_paid=diferencia)
        datos["statement_ids"][0][2]["amount"] = diferencia
        if not diferencia:
            datos["statement_ids"] = []
        return datos

    def _assert_sin_factura(self, orden, motivo):
        """Lo mismo que antes de poder facturarlas: Pagada, con nota y con aviso en la caja."""
        self.assertEqual(orden.state, "paid")
        self.assertFalse(orden.account_move)
        self.assertFalse(orden.to_invoice)
        self.assertTrue(orden.note.startswith("SIN FACTURA:"))
        self.assertIn(motivo, orden.note)
        self.assertEqual(
            self.env["pos.order"].forum_devoluciones_sin_factura([orden.pos_reference]),
            [orden.pos_reference])
        with self.assertRaises(UserError) as error, self.env.cr.savepoint():
            orden.action_pos_order_invoice()
        self.assertIn(motivo, str(error.exception))
        self.assertFalse(orden.account_move)

    # -------------------------------------------------------------- se factura
    def test_un_comprobante_por_la_diferencia(self):
        ventas = self._dos_facturadas()
        orden = self._mandar(self._cambio(ventas, to_invoice=True))
        factura = orden.account_move
        self.assertEqual(orden.state, "invoiced")
        self.assertEqual((factura.move_type, factura.amount_total), ("out_invoice", 780.0))
        self.assertEqual(factura.pos_refunded_invoice_ids, ventas.account_move)
        self.assertFalse(factura.reversed_entry_id)
        for venta in ventas:
            self.assertIn(venta.account_move.name, factura.ref)
        self.assertEqual(sorted(factura.invoice_line_ids.mapped("price_subtotal")),
                         [-2000.0, -1000.0, 3780.0])
        self.assertFalse(orden.note)
        self.assertFalse(
            self.env["pos.order"].forum_devoluciones_sin_factura([orden.pos_reference]))

    def test_dos_e_factura_tambien(self):
        orden = self._mandar(self._cambio(self._dos_facturadas(("111", "111")), to_invoice=True))
        self.assertEqual(orden.state, "invoiced")

    def test_total_cero_se_factura(self):
        ventas = self._dos_facturadas()
        orden = self._mandar(self._con_diferencia(ventas, 0.0, to_invoice=True))
        self.assertEqual(orden.state, "invoiced")
        self.assertEqual(orden.account_move.move_type, "out_invoice")
        self.assertEqual(orden.account_move.amount_total, 0.0)

    def test_los_puntos_no_cambian_por_facturar(self):
        orden = self._mandar(self._cambio(self._dos_facturadas(), to_invoice=True))
        self.assertEqual(orden.state, "invoiced")
        self.assertEqual(self.tarjeta.points, 70)

    def test_una_sola_factura_aunque_se_repita(self):
        """El reintento de la caja y pedirla a mano después."""
        datos = self._cambio(self._dos_facturadas(), to_invoice=True)
        orden = self._mandar(datos)
        factura = orden.account_move
        self.assertTrue(factura)
        cuantas = self.env["account.move"].search_count([])
        self.assertEqual(self._mandar(datos), orden)
        orden.action_pos_order_invoice()
        self.assertEqual(orden.account_move, factura)
        self.assertEqual(self.env["account.move"].search_count([]), cuantas)

    # ----------------------------------------------------------- no se factura
    def test_total_negativo_queda_como_antes(self):
        ventas = self._dos_facturadas()
        orden = self._mandar(self._con_diferencia(ventas, -500.0, to_invoice=True))
        self._assert_sin_factura(orden, "nota de crédito")

    def test_e_factura_con_e_ticket_no_se_juntan(self):
        orden = self._mandar(self._cambio(self._dos_facturadas(("101", "111")), to_invoice=True))
        self._assert_sin_factura(orden, "tipos de comprobante distintos")

    def test_sin_tipo_de_comprobante_no_se_factura(self):
        for tipos in (("101", None), (None, None)):
            orden = self._mandar(self._cambio(self._dos_facturadas(tipos), to_invoice=True))
            self._assert_sin_factura(orden, "no tiene tipo de comprobante")

    def test_factura_de_otro_cliente(self):
        ventas = self._dos_facturadas()
        ventas[1].account_move.partner_id = self.env["res.partner"].create({
            "name": "Otra (test 3934)"})
        ventas[1].account_move.l10n_latam_document_type_id = self._tipo("101")
        orden = self._mandar(self._cambio(ventas, to_invoice=True))
        self._assert_sin_factura(orden, "otro cliente")

    def test_factura_a_un_contacto_del_mismo_cliente(self):
        """Se compara el cliente comercial: una dirección de facturación no es otro cliente."""
        ventas = self._dos_facturadas()
        ventas[1].account_move.partner_id = self.env["res.partner"].create({
            "name": "Facturación (test 3934)", "parent_id": self.clienta.id, "type": "invoice"})
        ventas[1].account_move.l10n_latam_document_type_id = self._tipo("101")
        orden = self._mandar(self._cambio(ventas, to_invoice=True))
        self.assertEqual(orden.state, "invoiced")

    def test_factura_en_otra_moneda(self):
        ventas = self._dos_facturadas()
        otra = self.env["res.currency"].with_context(active_test=False).search(
            [("id", "!=", self.env.company.currency_id.id)], limit=1)
        otra.active = True
        ventas[1].account_move.currency_id = otra
        orden = self._mandar(self._cambio(ventas, to_invoice=True))
        self._assert_sin_factura(orden, "otra moneda")

    def test_factura_de_otra_empresa(self):
        ventas = self._dos_facturadas()
        otra = self.env["res.company"].search([("id", "!=", self.env.company.id)], limit=1)
        if not otra:
            self.skipTest("Hay una sola empresa.")
        diario = self.env["account.journal"].search(
            [("type", "=", "sale"), ("company_id", "=", otra.id)], limit=1)
        ventas[1].account_move = self.env["account.move"].with_company(otra).create({
            "move_type": "out_invoice", "partner_id": self.clienta.id, "journal_id": diario.id,
            "currency_id": self.env.company.currency_id.id,
        })
        orden = self._mandar(self._cambio(ventas, to_invoice=True))
        self._assert_sin_factura(orden, "otra empresa")

    def test_sin_factura_por_otra_causa_no_da_nuestro_aviso(self):
        """Falló la factura, o no se pidió: «no se puede facturar desde la caja» no es cierto.

        Con un cobro OCA avisa el 3738. Dos avisos distintos confundirían a la cajera.
        """
        orden = self._mandar(self._cambio(self._dos_facturadas()))
        self.assertEqual((orden.state, bool(orden.account_move)), ("paid", False))
        self.assertFalse(
            self.env["pos.order"].forum_devoluciones_sin_factura([orden.pos_reference]))

    # ------------------------------------------------------------------- nota
    def test_ya_marcada_se_factura_y_pierde_solo_nuestro_renglon(self):
        """Marcada antes de esta versión, con otra nota escrita por la tienda."""
        orden = self._mandar(self._cambio(self._dos_facturadas()))
        orden.note = (
            "Retira el jueves\nSIN FACTURA: esta orden devuelve artículos de 2 ventas con "
            "facturas distintas (A, B) y eso no se puede facturar desde la caja. El cobro no se "
            "tocó. La factura la resuelve administración.\nLlamar antes")
        orden.action_pos_order_invoice()
        self.assertEqual(orden.state, "invoiced")
        self.assertEqual(orden.note, "Retira el jueves\nLlamar antes")
        self.assertNotIn("SIN FACTURA", orden.account_move.narration or "")
        self.assertIn("Retira el jueves", orden.account_move.narration)

    def test_ya_marcada_sin_otra_nota(self):
        orden = self._mandar(self._cambio(self._dos_facturadas()))
        orden.note = "SIN FACTURA: esta orden devuelve artículos de 2 ventas."
        orden.action_pos_order_invoice()
        self.assertFalse(orden.note)
        self.assertNotIn("SIN FACTURA", orden.account_move.narration or "")

    def test_la_nota_de_la_tienda_sigue_pasando_a_la_factura(self):
        """Con una sola venta no se toca nada."""
        venta = self._venta(1000.0)
        self._facturar(venta)
        orden = self._mandar(self._cambio(venta))
        orden.note = "Retira el jueves"
        orden.action_pos_order_invoice()
        self.assertEqual(orden.note, "Retira el jueves")
        self.assertIn("Retira el jueves", orden.account_move.narration)
        self.assertEqual(orden.account_move.reversed_entry_id, venta.account_move)
