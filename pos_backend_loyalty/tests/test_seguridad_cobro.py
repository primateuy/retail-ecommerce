"""Decisión 99, punto 3c: el recálculo de promociones antes del cobro.

`get_payment_screen_data` y el primer `add_payment_line` corren el motor en
sudo y reescriben las líneas de premio. Antes lo hacían ANTES de mirar quién
llamaba: el permiso lo miraba recién `super`. Ahora primero se pide poder
escribir el pedido (y, para cobrar, que lo haya tomado la caja de quien
opera) y después corre el motor.
"""

from contextlib import contextmanager
from unittest.mock import patch

from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged

from .common import LoyaltyBase


@tagged("post_install", "-at_install")
class TestSeguridadCobro(LoyaltyBase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Users = cls.env["res.users"].with_context(no_reset_password=True)

        def persona(login, grupo, rol):
            user = Users.create({"name": login, "login": login,
                                 "email": f"{login}@example.com",
                                 "group_ids": [(6, 0, [cls.env.ref(grupo).id])]})
            ficha = cls.env["hr.employee"].create(
                {"name": login, "user_id": user.id, "pos_backend_role": rol})
            return user, ficha

        cls.cajero, f_cajero = persona("cajero_99c_loy", "pos_backend.group_pos_cashier", "cashier")
        cls.cajero2, f_cajero2 = persona("cajero2_99c_loy", "pos_backend.group_pos_cashier", "cashier")
        cls.vendedor, f_vendedor = persona("vend_99c_loy", "pos_backend.group_pos_seller", "seller")
        cls.caja_a.responsible_employee_ids = [(4, f_cajero.id)]
        cls.caja_b.responsible_employee_ids = [(4, f_cajero2.id)]
        cls.local.cashier_ids = [(4, f_cajero.id), (4, f_cajero2.id)]
        cls.local.seller_ids = [(4, f_vendedor.id)]
        for user, ficha in ((cls.cajero, f_cajero), (cls.cajero2, f_cajero2),
                            (cls.vendedor, f_vendedor)):
            user.pos_backend_active_employee_id = ficha
            user.pos_backend_active_local_id = cls.local
        # Un cajero de OTRO local (revisión independiente, hallazgo 4).
        cls.otro_local = cls.env["pos_backend.local"].create({"name": "Otro local 99c loy"})
        cls.caja_otra = cls.env["pos_backend.box"].create(
            {"name": "Caja otra 99c loy", "local_id": cls.otro_local.id})
        cls.cajero_otro, f_otro = persona("cajero_otro_99c_loy", "pos_backend.group_pos_cashier", "cashier")
        cls.caja_otra.responsible_employee_ids = [(4, f_otro.id)]
        cls.otro_local.cashier_ids = [(4, f_otro.id)]
        cls.cajero_otro.pos_backend_active_employee_id = f_otro
        cls.cajero_otro.pos_backend_active_local_id = cls.otro_local

    def setUp(self):
        super().setUp()
        self._porcentaje("Auto 10 99c", 10)
        self._abrir(self.caja_a, self.cajero)
        self._abrir(self.caja_b, self.cajero2)
        self.pedido = self.env["pos_backend.order"].with_user(self.vendedor).create({
            "partner_id": self.partner.id, "local_id": self.local.id,
            "pricelist_id": self.lista_pesos.id})
        self.env["pos_backend.order.line"].with_user(self.vendedor).create({
            "order_id": self.pedido.id, "product_id": self.camisa.id, "quantity": 1,
            "price_unit": 100.0, "tax_ids": [(6, 0, self.camisa.taxes_id.ids)]})
        self.pedido.with_user(self.vendedor).action_send_to_collect()
        self.pedido.with_user(self.cajero).action_take()

    @contextmanager
    def _espiar_motor(self):
        """Cuenta las corridas del motor. El rollback del error borra lo que
        escribió, así que el orden (¿corrió antes de cortar?) solo se ve
        contando: con el código anterior, el motor corría y después cortaba."""
        Order = type(self.env["pos_backend.order"])
        original = Order._loyalty_recompute
        corridas = []

        def espia(this, *args, **kwargs):
            corridas.append(this.ids)
            return original(this, *args, **kwargs)

        with patch.object(Order, "_loyalty_recompute", espia), \
                patch.object(Order, "_loyalty_check_return_specs",
                             lambda this, *a, **k: corridas.append(("specs", this.ids))):
            yield corridas

    def test_el_cajero_que_lo_tomo_cobra_con_la_promocion(self):
        app = self.env["pos_backend.app"].with_user(self.cajero)
        self.assertTrue(app.get_payment_screen_data(self.pedido.id))
        total = self.pedido.sudo().amount_total
        self.assertTrue(self.pedido.sudo().line_ids.filtered("loyalty_reward_id"))
        app.add_payment_line(self.pedido.id, self.efectivo_a.id, total)
        app.finalize_order(self.pedido.id, change_payment_method_id=self.efectivo_a.id)
        self.assertEqual(self.pedido.sudo().state, "finalizado")

    def test_quien_no_escribe_el_pedido_no_dispara_el_motor(self):
        """El vendedor lee el pedido tomado de su local, no lo escribe."""
        with self._espiar_motor() as corridas:
            with self.assertRaises(AccessError), self.env.cr.savepoint():
                self.env["pos_backend.app"].with_user(self.vendedor).get_payment_screen_data(
                    self.pedido.id)
        self.assertEqual(corridas, [], "el motor no corre antes del permiso")

    def test_otra_caja_no_cobra_ni_recalcula(self):
        with self._espiar_motor() as corridas:
            with self.assertRaisesRegex(UserError, "otra caja"), self.env.cr.savepoint():
                self.env["pos_backend.app"].with_user(self.cajero2).add_payment_line(
                    self.pedido.id, self.efectivo_b.id, 10.0)
        self.assertEqual(corridas, [], "el motor no corre antes de mirar la caja")
        self.assertFalse(self.pedido.sudo().payment_line_ids)

    # -- Revisión independiente del bloque ---------------------------------
    def test_h3_otra_caja_no_recalcula_al_abrir_el_cobro(self):
        """Hallazgo 3: la caja B, que puede escribir los pedidos tomados del
        local, abría el cobro del pedido que tomó la caja A y el motor le
        reescribía los premios en sudo mientras A cobraba."""
        with self._espiar_motor() as corridas:
            try:
                with self.env.cr.savepoint():
                    self.env["pos_backend.app"].with_user(self.cajero2).get_payment_screen_data(
                        self.pedido.id)
            except UserError:
                pass  # la pantalla de B no tiene nada que leer de la sesión de A
        self.assertEqual(corridas, [], "el motor no corre para otra caja")

    def test_h4_la_vista_previa_de_devolucion_no_corre_el_motor_sin_leer(self):
        """Hallazgo 4: `preview_refund_split` corría el motor de devolución en
        sudo sobre cualquier id antes de mirar si el usuario lee el pedido."""
        app = self.env["pos_backend.app"].with_user(self.cajero)
        total = self.pedido.sudo().amount_total
        app.get_payment_screen_data(self.pedido.id)
        app.add_payment_line(self.pedido.id, self.efectivo_a.id, self.pedido.sudo().amount_total)
        app.finalize_order(self.pedido.id, change_payment_method_id=self.efectivo_a.id)
        self.assertTrue(total)
        linea = self.pedido.sudo().line_ids.filtered(lambda l: not l.loyalty_reward_id)[:1]
        with self._espiar_motor() as corridas:
            with self.assertRaises(AccessError), self.env.cr.savepoint():
                self.env["pos_backend.app"].with_user(self.cajero_otro).preview_refund_split(
                    self.pedido.id, [{"line_id": linea.id, "quantity": 1.0}])
        self.assertEqual(corridas, [], "nada corre en sudo antes de poder leer")


    # -- Las promociones del pedido: quién las cambia (086) -----------------
    def _total_y_codigo(self):
        self._con_codigo("Mitad 086", "MITAD086", 50)
        self.env["pos_backend.app"].with_user(self.cajero).get_payment_screen_data(self.pedido.id)
        return self.pedido.sudo().amount_total

    def test_quien_solo_lee_no_cambia_las_promociones_por_el_modelo(self):
        """Los métodos `loyalty_*` del pedido son públicos por RPC y escriben
        en sudo: el vendedor, que LEE el pedido tomado pero no lo escribe, le
        aplicaba un código de 50 % llamándolos directo."""
        total = self._total_y_codigo()
        pedido = self.pedido.with_user(self.vendedor)
        for nombre, llamada in (("agregar", lambda: pedido.loyalty_add_code("MITAD086")),
                                ("sacar", lambda: pedido.loyalty_remove_code("MITAD086"))):
            with self.subTest(nombre), self.assertRaises(AccessError), self.env.cr.savepoint():
                llamada()
        self.assertEqual(self.pedido.sudo().amount_total, total)
        self.assertFalse(self.pedido.sudo()._loyalty_get_codes())

    def test_otra_caja_no_cambia_las_promociones_del_pedido_que_tomo_a(self):
        """La caja B escribe los pedidos tomados del local (3a), pero las
        promociones del pedido que cobra A no son suyas: «lo tomó otra caja»,
        por la app y por el modelo."""
        total = self._total_y_codigo()
        app = self.env["pos_backend.app"].with_user(self.cajero2)
        for nombre, llamada in (
                ("app", lambda: app.loyalty_apply_code(self.pedido.id, "MITAD086")),
                ("modelo", lambda: self.pedido.with_user(self.cajero2).loyalty_add_code("MITAD086"))):
            with self.subTest(nombre), self.assertRaisesRegex(UserError, "otra caja"), \
                    self.env.cr.savepoint():
                llamada()
        self.assertEqual(self.pedido.sudo().amount_total, total)
        # Contraprueba: la caja que lo tomó sí.
        resultado = self.env["pos_backend.app"].with_user(self.cajero).loyalty_apply_code(
            self.pedido.id, "MITAD086")
        self.assertFalse(resultado["error"])
        self.assertLess(self.pedido.sudo().amount_total, total)
