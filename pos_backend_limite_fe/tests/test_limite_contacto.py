"""B39: el tope «Control FE» del contacto en el POS Backend.

Sin emisión: se mira lo que la venta pide y dónde frena (cobro y cierre).
"""
from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import tagged
from odoo.tools.misc import formatLang

from odoo.addons.pos_backend.tests.test_pos_backend_t8_egreso import TC_DOLAR, T8Base

PESOS_POR_UI = 6.72  # 5.000 UI = $ 33.600


@tagged("post_install", "-at_install")
class TestLimiteContacto(T8Base):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Moneda = cls.env["res.currency"].with_context(active_test=False)
        cls.uyi = Moneda.search([("name", "=", "UYI")], limit=1) or Moneda.create(
            {"name": "UYI", "symbol": "UI", "active": False})
        cls.env["res.currency.rate"].search([("currency_id", "=", cls.uyi.id)]).unlink()
        cls.env["res.currency.rate"].create({
            "currency_id": cls.uyi.id, "name": fields.Date.context_today(cls.uyi),
            "inverse_company_rate": PESOS_POR_UI, "company_id": cls.company.id})
        uy = cls.env.ref("base.uy")
        cls.consumidor = cls.env["res.partner"].create(
            {"name": "Consumidor Final B39", "country_id": uy.id})
        cls.con_cedula = cls.env["res.partner"].create(
            {"name": "Cliente con documento B39", "country_id": uy.id, "vat": "219999830019"})
        if "es_receptor" in cls.con_cedula._fields:
            cls.con_cedula.es_receptor = True
        cls.cajero = cls._usuario("cajero_b39", cls.env.ref("pos_backend.group_pos_cashier"))
        empleado = cls.env["hr.employee"].create({
            "name": "Cajero B39", "user_id": cls.cajero.id, "pos_backend_role": "cashier"})
        cls.caja_a.responsible_employee_ids = [(4, empleado.id)]
        cls.local.cashier_ids = [(4, empleado.id)]
        cls.servicio = cls.env["product.product"].create(
            {"name": "Servicio B39", "type": "service", "taxes_id": [(5, 0, 0)],
             "sale_ok": True})

    def setUp(self):
        super().setUp()
        self._abrir(self.caja_a, self.cajero)

    def _tope(self, partner, monto, moneda=None):
        partner.write({"pos_fe_amount_limit_control": True,
                       "pos_fe_max_amount_currency_id": (moneda or self.uyi).id,
                       "pos_fe_max_amount": monto})

    def _pedido(self, partner, importe, lista=None, usuario=None):
        """`usuario`: quien arma el pedido. El cajero que después lo cobra
        tiene que poder leerlo por las reglas (lo arma él, o le llega en
        pendiente de cobro): un borrador ajeno no lo ve (decisión 97). La
        línea con su importe la carga siempre `user_a` (back office): el
        cajero no elige el precio unitario."""
        pedido = self.env["pos_backend.order"].with_user(usuario or self.user_a).create({
            "partner_id": partner.id, "local_id": self.local.id,
            "pricelist_id": (lista or self.lista_pesos).id})
        self.env["pos_backend.order.line"].with_user(self.user_a).create({
            "order_id": pedido.id, "product_id": self.servicio.id, "quantity": 1,
            "price_unit": importe, "qty_to_deliver": 0.0})
        return pedido

    def _rotulo(self, moneda, monto):
        """El rótulo del tope: código de la moneda y el monto con el formato
        del idioma de quien lo ve (en el test, el del entorno)."""
        return "%s %s" % (moneda.name, formatLang(self.env, monto, digits=moneda.decimal_places))

    def _requisito(self, pedido):
        return pedido.with_user(self.user_a)._get_receptor_requirement()

    def test_sin_control_no_cambia_nada(self):
        requisito = self._requisito(self._pedido(self.con_cedula, 50000.0))
        self.assertFalse(requisito["needs_document"])
        self.assertNotIn("partner_limit", requisito)

    def test_bajo_el_tope_pasa(self):
        self._tope(self.consumidor, 1000.0)  # $ 6.720
        self.assertFalse(self._requisito(self._pedido(self.consumidor, 6700.0))["needs_document"])

    def test_sobre_el_tope_pide_y_frena_el_cobro_y_el_cierre(self):
        self._tope(self.consumidor, 1000.0)  # $ 6.720, muy por debajo del piso de DGI
        pedido = self._pedido(self.consumidor, 6800.0)
        requisito = self._requisito(pedido)
        self.assertTrue(requisito["needs_document"])
        self.assertEqual(requisito["partner_limit"], self._rotulo(self.uyi, 1000.0))
        self.assertIn("monto máximo FE de Consumidor Final B39 (%s, sin IVA)"
                      % self._rotulo(self.uyi, 1000.0), requisito["reason"])
        # Primera barrera: no va a la cola de cobro (el botón lo dice antes).
        self.assertEqual(pedido.with_user(self.user_a)._get_queue_blocked_reason(),
                         "Pedile la cédula al cliente.")
        with self.assertRaisesRegex(UserError, "no se puede mandar a cobrar"):
            pedido.with_user(self.user_a).action_send_to_collect()

    def test_el_tope_que_aparece_con_el_pedido_en_caja_frena_cobro_y_cierre(self):
        """El pedido ya está tomado y el cajero cambia al cliente por el
        genérico (con tope), o alguien carga el tope en ese momento."""
        pedido = self._pedido(self.consumidor, 6800.0, usuario=self.cajero)
        pedido.with_user(self.cajero).action_send_to_collect()
        pedido.with_user(self.cajero).action_take()
        self._tope(self.consumidor, 1000.0)
        app = self.env["pos_backend.app"].with_user(self.cajero)
        # Antes del primer peso.
        with self.assertRaisesRegex(UserError, "monto máximo FE"):
            app.add_payment_line(pedido.id, self.efectivo_a.id, 6800.0)
        # Y en el cierre, que es el punto único de los dos caminos de cobro.
        with self.assertRaisesRegex(UserError, "monto máximo FE"):
            pedido.with_user(self.cajero)._check_receptor_identified()

    def test_el_tope_vale_aunque_el_contacto_tenga_documento(self):
        """Como en el estándar: el tope es del contacto, no del documento. Y
        entonces la salida no es pedir la cédula (ya la tiene): es otro
        cliente, y el botón y el cartel lo dicen."""
        self._tope(self.con_cedula, 1000.0)
        pedido = self._pedido(self.con_cedula, 6800.0)
        requisito = self._requisito(pedido)
        self.assertTrue(requisito["needs_document"])
        self.assertTrue(requisito["is_identified"])
        self.assertIn("rige aunque tenga documento", requisito["reason"])
        self.assertNotIn("Pedile la cédula", requisito["reason"])
        self.assertEqual(pedido.with_user(self.user_a)._get_queue_blocked_reason(),
                         "Elegí otro cliente.")

    def test_el_aviso_de_la_ui_no_acompana_al_tope_del_contacto(self):
        """Sin cotización de la UI el piso de DGI trae un aviso de
        configuración; un freno que es SOLO del tope del contacto no lo
        lleva, porque no lo explica."""
        self.env["res.currency.rate"].search([("currency_id", "=", self.uyi.id)]).unlink()
        self._tope(self.con_cedula, 1000.0)
        requisito = self._requisito(self._pedido(self.con_cedula, 6800.0))
        self.assertTrue(requisito["needs_document"])
        self.assertEqual(requisito["config_warning"], "")

    def test_devolucion_y_cambio_quedan_afuera(self):
        """Como el estándar (`isRefund`): la venta devuelta ya pasó el control."""
        self._tope(self.consumidor, 1000.0)  # $ 6.720
        devolucion = self.env["pos_backend.order"].with_user(self.user_a).create({
            "partner_id": self.consumidor.id, "local_id": self.local.id,
            "pricelist_id": self.lista_pesos.id, "is_return": True})
        self.env["pos_backend.order.line"].with_user(self.user_a).create({
            "order_id": devolucion.id, "product_id": self.servicio.id,
            "quantity": -1, "price_unit": 9000.0, "qty_to_deliver": 0.0})
        self.assertTrue(devolucion.is_return)
        self.assertLess(devolucion.amount_untaxed, 0)
        self.assertIsNone(devolucion._get_partner_fe_limit())
        self.assertFalse(self._requisito(devolucion)["needs_document"])

    def test_tope_en_dolares_convertido_a_hoy(self):
        self._tope(self.consumidor, 100.0, self.usd)  # USD 100 = $ 4.061
        self.assertFalse(self._requisito(self._pedido(self.consumidor, 4000.0))["needs_document"])
        requisito = self._requisito(self._pedido(self.consumidor, 4100.0))
        self.assertTrue(requisito["needs_document"])
        self.assertEqual(requisito["partner_limit"], self._rotulo(self.usd, 100.0))

    def test_pedido_en_dolares(self):
        self._tope(self.consumidor, 1000.0)  # $ 6.720 = USD 165,48
        self.assertFalse(self._requisito(self._pedido(
            self.consumidor, 160.0, self.lista_usd))["needs_document"])
        self.assertTrue(self._requisito(self._pedido(
            self.consumidor, 170.0, self.lista_usd))["needs_document"])

    def test_un_tope_mayor_que_dgi_no_afloja_el_piso(self):
        """10.000 UI en el contacto: igual frena a las 5.000 UI, con el motivo
        de DGI (gana la localización)."""
        self._tope(self.consumidor, 10000.0)
        requisito = self._requisito(self._pedido(self.consumidor, 5100 * PESOS_POR_UI))
        self.assertTrue(requisito["needs_document"])
        self.assertIn("5.000 UI", requisito["reason"])
        self.assertNotIn("partner_limit", requisito)

    def test_el_generico_de_la_caja_con_tope(self):
        """El cliente de entrada del POS Backend es el genérico de la caja: el
        tope cargado ahí aplica solo (el «cliente por defecto» del estándar)."""
        self.caja_a.generic_partner_id = self.consumidor
        self._tope(self.consumidor, 1000.0)
        pedido = self._pedido(self.caja_a.generic_partner_id, 6800.0)
        self.assertTrue(self._requisito(pedido)["needs_document"])

    def test_la_pantalla_y_el_cobro_como_cajero(self):
        """El cajero no tiene acceso a la ficha del contacto: la pantalla
        recibe el aviso y el cobro frena igual, corriendo COMO cajero."""
        self._tope(self.consumidor, 1000.0)
        pedido = self._pedido(self.consumidor, 6800.0, usuario=self.cajero)
        app = self.env["pos_backend.app"].with_user(self.cajero)
        datos = app.get_order_data(pedido.id)
        self.assertTrue(datos["receptor"]["needs_document"])
        self.assertEqual(datos["receptor"]["partner_limit"], self._rotulo(self.uyi, 1000.0))
        self.assertIn("monto máximo FE", datos["receptor"]["reason"])
        # Que el tope aparezca con el pedido ya en caja (se carga ahora).
        self.consumidor.pos_fe_amount_limit_control = False
        pedido.with_user(self.cajero).action_send_to_collect()
        pedido.with_user(self.cajero).action_take()
        self.consumidor.pos_fe_amount_limit_control = True
        with self.assertRaisesRegex(UserError, "monto máximo FE"):
            app.add_payment_line(pedido.id, self.efectivo_a.id, 6800.0)
        self.assertFalse(pedido.payment_line_ids)

    def test_si_los_dos_aplican_el_motivo_es_el_de_dgi(self):
        """Tope del contacto en 1.000 UI y una venta de 5.100 UI: superan los
        dos. El cajero ve el de DGI, que es el que frena la emisión."""
        self._tope(self.consumidor, 1000.0)
        requisito = self._requisito(self._pedido(self.consumidor, 5100 * PESOS_POR_UI))
        self.assertTrue(requisito["needs_document"])
        self.assertIn("5.000 UI", requisito["reason"])
        self.assertNotIn("monto máximo FE", requisito["reason"])
