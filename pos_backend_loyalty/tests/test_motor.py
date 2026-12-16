"""Bloque 2: el sombra y el recálculo en cada cambio del ticket."""
import logging
import statistics
import time
from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.pos_backend.tests.test_pos_backend_t8_egreso import TC_DOLAR

from .common import LoyaltyBase

_logger = logging.getLogger(__name__)


@tagged("post_install", "-at_install")
class TestMotor(LoyaltyBase):

    def test_un_descuento_sobre_productos_que_no_estan_no_rompe_el_ticket(self):
        """Programa 10 % solo sobre la Camisa. Un ticket con solo la Media:
        el motor de Ventas dice «No hay nada para descontar»; antes eso
        cortaba el alta de la línea. Ahora no corresponde y nada más, como
        en el estándar; al agregar la Camisa, el premio aparece."""
        self._programa("10 solo Camisa", {
            "reward_type": "discount", "discount": 10, "discount_mode": "percent",
            "discount_applicability": "specific",
            "discount_product_ids": [(6, 0, self.camisa.ids)]})
        pedido = self._pedido((self.media, 1))
        self.assertEqual(len(self._productos(pedido)), 1)
        self.assertFalse(self._premios(pedido))
        self.assertAlmostEqual(pedido.amount_total, 50.0)
        self.env["pos_backend.order.line"].with_user(self.user_a).create({
            "order_id": pedido.id, "product_id": self.camisa.id, "quantity": 1,
            "price_unit": 100.0})
        self.assertEqual(len(self._premios(pedido)), 1)
        self.assertAlmostEqual(pedido.amount_total, 140.0)

    def test_automatico_por_pedido(self):
        self._porcentaje("Auto 10", 10)
        pedido = self._pedido((self.camisa, 2))
        premio = self._premios(pedido)
        self.assertEqual(len(premio), 1)
        self.assertTrue(premio.is_reward_line)
        self.assertAlmostEqual(premio.price_unit * premio.quantity, -20.0)
        self.assertAlmostEqual(pedido.amount_total, 180.0)

    def test_una_linea_de_premio_por_grupo_de_impuestos(self):
        self._porcentaje("Auto 10 IVA", 10)
        pedido = self._pedido((self.p22, 1), (self.p10, 1))
        premios = self._premios(pedido)
        self.assertEqual(len(premios), 2)
        self.assertEqual(set(premios.mapped(lambda l: l.tax_ids)), {self.iva22, self.iva10})
        self.assertAlmostEqual(pedido.amount_total, 232.0 * 0.9)

    def test_cambiar_la_cantidad_rehace_el_premio(self):
        self._porcentaje("Auto 10", 10)
        pedido = self._pedido((self.camisa, 1))
        self.assertAlmostEqual(pedido.amount_total, 90.0)
        self._productos(pedido).with_user(self.user_a).write({"quantity": 3.0})
        self.assertAlmostEqual(pedido.amount_total, 270.0)
        self._productos(pedido).with_user(self.user_a).unlink()
        self.assertFalse(self._premios(pedido), "sin productos no hay premio")

    def test_minimo_de_compra(self):
        self._porcentaje("Desde 300", 10, {"minimum_amount": 300.0})
        pedido = self._pedido((self.camisa, 2))
        self.assertFalse(self._premios(pedido))
        self._productos(pedido).with_user(self.user_a).write({"quantity": 3.0})
        self.assertTrue(self._premios(pedido))

    def test_dos_por_uno_el_regalo_sale_en_cero(self):
        self._dos_por_uno(self.media)
        pedido = self._pedido((self.media, 2))
        regalo = self._premios(pedido)
        self.assertEqual(regalo.product_id, self.media)
        self.assertEqual(regalo.quantity, 1.0)
        self.assertAlmostEqual(regalo.price_unit, 50.0, msg="precio de lista del pedido")
        self.assertEqual(regalo.discount, 100.0)
        self.assertAlmostEqual(regalo.price_total, 0.0)
        self.assertAlmostEqual(pedido.amount_total, 100.0)
        self.assertEqual(self._productos(pedido).quantity, 2.0, "la paga no se toca")

    def test_dos_por_uno_en_dolares_el_regalo_tambien_en_cero(self):
        """El 0,74 del spike: $ 30 en una lista en dólares. Con la lista del
        pedido el regalo sale a su precio en dólares y en cero."""
        self._dos_por_uno(self.media)
        pedido = self._pedido((self.media, 2, 50.0 / TC_DOLAR), lista=self.lista_usd)
        regalo = self._premios(pedido)
        self.assertAlmostEqual(regalo.price_total, 0.0)
        self.assertEqual(regalo.discount, 100.0)
        self.assertAlmostEqual(pedido.amount_total, 2 * 50.0 / TC_DOLAR, places=2)

    def test_tope_del_descuento(self):
        programa = self._porcentaje("50 con tope", 50)
        programa.reward_ids.discount_max_amount = 30.0
        pedido = self._pedido((self.camisa, 2))
        self.assertAlmostEqual(pedido.amount_total, 170.0)

    def test_monto_fijo_en_pesos_sobre_un_pedido_en_dolares(self):
        self._programa("Menos 406,10", {
            "reward_type": "discount", "discount": 406.1, "discount_mode": "per_order",
            "discount_applicability": "order"})
        pedido = self._pedido((self.camisa, 1, 100.0), lista=self.lista_usd)
        self.assertAlmostEqual(pedido.amount_total, 100.0 - 406.1 / TC_DOLAR, places=2)

    def test_solo_con_la_lista_del_programa(self):
        otra = self.env["product.pricelist"].create(
            {"name": "Mayorista B2", "currency_id": self.pesos.id, "company_id": self.company.id})
        self._porcentaje("Solo mayorista", 10, pricelist_ids=[(6, 0, otra.ids)])
        self.assertFalse(self._premios(self._pedido((self.camisa, 1))))
        self.assertTrue(self._premios(self._pedido((self.camisa, 1), lista=otra)))

    def test_vencida_no_aplica(self):
        ayer = fields.Date.context_today(self.env.user) - timedelta(days=1)
        self._porcentaje("Vencida", 10, date_to=ayer)
        self.assertFalse(self._premios(self._pedido((self.camisa, 1))))

    def test_de_otra_compania_no_aplica(self):
        otra = self.env["res.company"].create({"name": "Otra compañía B2"})
        self._porcentaje("De la otra", 10, company_id=otra.id)
        self.assertFalse(self._premios(self._pedido((self.camisa, 1))))

    def test_gana_el_mejor_descuento_global(self):
        self._porcentaje("Auto 10", 10)
        self._con_codigo("Código 15", "B2-QUINCE", 15)
        pedido = self._pedido((self.camisa, 2))
        self.assertEqual(pedido.with_user(self.user_a).loyalty_add_code("B2-QUINCE"), {})
        premios = self._premios(pedido)
        self.assertEqual(premios.sudo().loyalty_program_id.name, "Código 15")
        self.assertAlmostEqual(pedido.amount_total, 170.0)

    def test_el_premio_no_se_edita_a_mano(self):
        self._porcentaje("Auto 10", 10)
        pedido = self._pedido((self.camisa, 1))
        premio = self._premios(pedido)
        with self.assertRaisesRegex(UserError, "no se edita a mano"):
            premio.sudo().with_context(pos_backend_authorized=True).write({"price_unit": -1.0})
        with self.assertRaisesRegex(UserError, "no se edita a mano"):
            premio.sudo().with_context(pos_backend_authorized=True).unlink()

    def test_el_autoguardado_de_la_pantalla_deja_el_premio(self):
        self._porcentaje("Auto 10", 10)
        pedido = self._pedido((self.camisa, 1))
        app = self.env["pos_backend.app"].with_user(self.user_a)
        datos = app.get_order_data(pedido.id)
        pantalla = [(5, 0, 0)] + [
            (0, 0, {"product_id": l["product_id"], "description": l["description"],
                    "quantity": 2.0, "qty_to_deliver": 0.0, "price_unit": l["price_unit"],
                    "discount": l["discount"], "source_line_id": l["id"]})
            for l in datos["lines"] if not l["is_reward_line"]]
        datos = app.save_order(pedido.id, {"line_ids": pantalla})
        self.assertEqual(len(self._premios(pedido)), 1)
        self.assertAlmostEqual(pedido.amount_total, 180.0)
        self.assertAlmostEqual(datos["amount_total"], 180.0)

    def test_congelado_con_las_lineas_trabadas(self):
        programa = self._porcentaje("Auto 10", 10)
        pedido = self._pedido((self.camisa, 1))
        premio = self._premios(pedido)
        programa.active = False
        Order = type(pedido)
        with patch.object(Order, "_get_lines_locked_reason", lambda self: "cobrado"):
            pedido._loyalty_recompute(force=True)
        self.assertEqual(self._premios(pedido), premio, "lo cobrado no se recalcula")
        pedido._loyalty_recompute(force=True)
        self.assertFalse(self._premios(pedido), "sin traba, el programa archivado sale")

    def test_sin_programas_no_corre_el_motor(self):
        pedido = self._pedido((self.camisa, 1))
        Order = type(pedido)
        with patch.object(Order, "_loyalty_shadow", side_effect=AssertionError("corrió")):
            self._productos(pedido).with_user(self.user_a).write({"quantity": 2.0})

    def test_la_firma_evita_el_recalculo_repetido(self):
        self._porcentaje("Auto 10", 10)
        pedido = self._pedido((self.camisa, 1))
        Order = type(pedido)
        with patch.object(Order, "_loyalty_shadow", side_effect=AssertionError("corrió")):
            pedido._loyalty_recompute()

    # -- El sombra no deja rastro -----------------------------------------
    def _rastro(self):
        cr = self.env.cr
        cr.flush()
        secuencia = self.env["ir.sequence"].sudo().search([("code", "=", "sale.order")])
        cuentas = {}
        for tabla in ("sale_order", "sale_order_line", "loyalty_card", "loyalty_history",
                      "mail_message", "mail_followers", "mail_mail", "stock_move",
                      "stock_picking", "bus_bus"):
            cr.execute(f"SELECT count(*) FROM {tabla}")
            cuentas[tabla] = cr.fetchone()[0]
        cuentas["secuencia"] = [s.number_next_actual for s in secuencia]
        return cuentas

    def test_el_sombra_no_deja_rastro_despues_de_n_recalculos(self):
        self._porcentaje("Auto 10", 10)
        self._dos_por_uno(self.media)
        self._con_codigo("Código 15", "B2-QUINCE", 15)
        pedido = self._pedido((self.camisa, 2), (self.media, 2))
        pedido.with_user(self.user_a).loyalty_add_code("B2-QUINCE")
        antes = self._rastro()
        # Lo que el cajero dejó pendiente en la misma llamada (el chatter, un
        # aviso después del commit) sigue ahí: revertir el savepoint vacía
        # esas listas, y el sombra las repone. El PRECOMMIT es distinto: abrir
        # el savepoint ya lo corre (flush), así que tiene que haber corrido
        # UNA vez, no estar de vuelta en la lista para correr otra (C1: así
        # se duplicaban las notas de seguimiento).
        cr = self.env.cr
        corridas = []
        cr.precommit.add(lambda: corridas.append(1))
        centinelas = {}
        for nombre in ("postcommit", "postrollback"):
            def centinela():
                return None
            getattr(cr, nombre).add(centinela)
            getattr(cr, nombre).data["pos_backend_loyalty.centinela"] = nombre
            centinelas[nombre] = centinela
        for _vez in range(10):
            pedido._loyalty_recompute(force=True)
        self.assertEqual(self._rastro(), antes)
        cr.flush()
        self.assertEqual(len(corridas), 1, "el precommit pendiente corre una sola vez")
        for nombre, centinela in centinelas.items():
            lista = getattr(cr, nombre)
            self.assertIn(centinela, list(lista._funcs), nombre)
            self.assertEqual(lista.data.get("pos_backend_loyalty.centinela"), nombre)
            lista._funcs.remove(centinela)
            lista.data.pop("pos_backend_loyalty.centinela")
        self.assertEqual(len(self._premios(pedido)), 2, "15 % y el regalo")

    # -- La medida que pide B37 (condición 5) ------------------------------
    def test_medida_ticket_de_40_lineas(self):
        self._porcentaje("Auto 10", 10)
        self._dos_por_uno(self.media)
        productos = [self.camisa, self.media, self.p22, self.p10]
        pedido = self._pedido(*[(productos[i % 4], 1 + i % 3) for i in range(40)])
        tiempos = []
        for _vez in range(7):
            inicio = time.monotonic()
            pedido._loyalty_recompute(force=True)
            tiempos.append((time.monotonic() - inicio) * 1000)
        _logger.info("MEDIDA B2: recálculo de 40 líneas, primera %.0f ms, mediana %.0f ms, "
                     "máxima %.0f ms", tiempos[0], statistics.median(tiempos), max(tiempos))
        self.assertTrue(self._premios(pedido))
