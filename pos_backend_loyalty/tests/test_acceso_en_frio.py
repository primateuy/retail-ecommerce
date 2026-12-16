"""Decisión 97: el acceso al pedido, con la caché vacía.

Un test que crea el pedido y lo lee en la misma transacción lo encuentra en
la caché del ORM: lo que el usuario no puede leer por las reglas no lo ve
nadie. En la pantalla cada llamada es un pedido HTTP con la caché vacía.
Acá cada llamada va después de `env.invalidate_all()`, con un programa
apagado y prendido (la línea del premio es nueva: no está en caché).

Lo que tiene que pasar sigue pasando; lo que no, sigue saliendo como
AccessError: el borrador ajeno y el pedido de otro local son la seguridad.
"""
from odoo.exceptions import AccessError
from odoo.tests import tagged

from .common import LoyaltyBase


@tagged("post_install", "-at_install")
class TestAccesoEnFrio(LoyaltyBase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Users = cls.env["res.users"].with_context(no_reset_password=True)

        def usuario(login, grupo):
            return Users.create({"name": login, "login": login,
                                 "email": f"{login}@example.com",
                                 "group_ids": [(6, 0, [cls.env.ref(grupo).id])]})

        def empleado(user, nombre):
            return cls.env["hr.employee"].create({"name": nombre, "user_id": user.id})

        cls.cajero = usuario("cajero_frio_97", "pos_backend.group_pos_cashier")
        cls.supervisor = usuario("supervisor_frio_97", "pos_backend.group_pos_supervisor")
        cls.vendedor = usuario("vendedor_frio_97", "pos_backend.group_pos_seller")
        e_cajero = empleado(cls.cajero, "Cajero Frío 97")
        e_supervisor = empleado(cls.supervisor, "Supervisor Frío 97")
        e_vendedor = empleado(cls.vendedor, "Vendedor Frío 97")
        cls.caja_a.responsible_employee_ids = [(4, e_cajero.id), (4, e_supervisor.id)]
        cls.local.seller_ids = [(4, e_vendedor.id)]
        cls.local.cashier_ids = [(4, e_cajero.id)]
        for user, emp in ((cls.cajero, e_cajero), (cls.supervisor, e_supervisor),
                          (cls.vendedor, e_vendedor)):
            user.pos_backend_active_employee_id = emp
            user.pos_backend_active_local_id = cls.local
        # El otro local con los mismos tipos de pedido: sus pedidos se
        # mandan a cobrar por la acción, como en la realidad.
        cls.otro_local = cls.env["pos_backend.local"].create({
            "name": "Otro Local Frío 97",
            "order_type_ids": [(6, 0, (cls.local.order_type_ids | cls.caja_a.order_type_ids).ids)]})
        cls.env["pos_backend.box"].create({"name": "Caja Otro Frío 97",
                                           "local_id": cls.otro_local.id})

    def setUp(self):
        super().setUp()
        self.programa = self._porcentaje("Auto 10 Frío 97", 10)

    # -- Ayudas -----------------------------------------------------------
    def _armar(self, usuario, local=None):
        """Un borrador de `usuario` con una camisa."""
        pedido = self.env["pos_backend.order"].with_user(usuario).create({
            "partner_id": self.partner.id, "local_id": (local or self.local).id,
            "pricelist_id": self.lista_pesos.id})
        self.env["pos_backend.order.line"].with_user(usuario).create({
            "order_id": pedido.id, "product_id": self.camisa.id, "quantity": 1,
            "price_unit": 100.0, "tax_ids": [(6, 0, self.camisa.taxes_id.ids)]})
        return pedido

    def _en_cobro(self, pedido, autor):
        """El pedido llega a «pendiente de cobro» como en la realidad: quien
        lo armó lo manda a cobrar (revisión de la decisión 97)."""
        self.env.invalidate_all()
        pedido.with_user(autor).action_send_to_collect()
        self.assertEqual(pedido.state, "pendiente_cobro")

    def _leer(self, usuario, pedido):
        """La pantalla abre el pedido: un pedido HTTP nuevo."""
        self.env.invalidate_all()
        return self.env["pos_backend.app"].with_user(usuario).get_order_data(pedido.id)

    def _agregar(self, usuario, pedido):
        self.env.invalidate_all()
        self.env["pos_backend.order.line"].with_user(usuario).create({
            "order_id": pedido.id, "product_id": self.media.id, "quantity": 1,
            "price_unit": 50.0})

    def _con_y_sin_programa(self, caso):
        for prendido in (False, True):
            self.programa.active = prendido
            with self.subTest(programa="prendido" if prendido else "apagado"):
                caso(prendido)

    def _premios_en(self, datos):
        return [l for l in datos["lines"] if l.get("loyalty_reward_id")]

    # -- Cajero -----------------------------------------------------------
    def test_cajero(self):
        self._con_y_sin_programa(self._caso_cajero)

    def _caso_cajero(self, prendido):
        suyo = self._armar(self.cajero)
        self._agregar(self.cajero, suyo)
        datos = self._leer(self.cajero, suyo)
        self.assertEqual(bool(self._premios_en(datos)), prendido)
        # Un pedido de su local que llega a cobro.
        del_local = self._armar(self.vendedor)
        self._en_cobro(del_local, self.vendedor)
        datos = self._leer(self.cajero, del_local)
        self.assertEqual(bool(self._premios_en(datos)), prendido)
        # La seguridad: el borrador ajeno y el de otro local.
        ajeno = self._armar(self.vendedor)
        with self.assertRaisesRegex(AccessError, r"\(pos_backend\.order\)"):
            self._leer(self.cajero, ajeno)
        de_otro_local = self._armar(self.user_a, self.otro_local)
        self._en_cobro(de_otro_local, self.user_a)
        with self.assertRaisesRegex(AccessError, r"\(pos_backend\.order\)"):
            self._leer(self.cajero, de_otro_local)

    # -- Supervisor -------------------------------------------------------
    def test_supervisor(self):
        self._con_y_sin_programa(self._caso_supervisor)

    def _caso_supervisor(self, prendido):
        del_local = self._armar(self.vendedor)
        self._agregar(self.supervisor, del_local)
        datos = self._leer(self.supervisor, del_local)
        self.assertEqual(len(datos["lines"]), 3 if prendido else 2)
        de_otro_local = self._armar(self.user_a, self.otro_local)
        with self.assertRaisesRegex(AccessError, r"\(pos_backend\.order\)"):
            self._leer(self.supervisor, de_otro_local)

    # -- Vendedor ---------------------------------------------------------
    def test_vendedor(self):
        self._con_y_sin_programa(self._caso_vendedor)

    def _caso_vendedor(self, prendido):
        suyo = self._armar(self.vendedor)
        self._agregar(self.vendedor, suyo)
        datos = self._leer(self.vendedor, suyo)
        self.assertEqual(bool(self._premios_en(datos)), prendido,
                         "la línea del premio sale en el payload")
        # Con caja asignada ya no lo edita (regla de pos_backend).
        # Dato de prueba: la caja se asigna al tomar el pedido; acá se
        # pone directo (el ORM solo deja cambiarla por las acciones).
        self.env.flush_all()
        self.env.cr.execute("UPDATE pos_backend_order SET box_id = %s WHERE id = %s",
                            (self.caja_a.id, suyo.id))
        with self.assertRaisesRegex(AccessError, r"'crear'[\s\S]*\(pos_backend\.order\.line\)"):
            self._agregar(self.vendedor, suyo)
        de_otro_local = self._armar(self.user_a, self.otro_local)
        with self.assertRaisesRegex(AccessError, r"\(pos_backend\.order\)"):
            self._leer(self.vendedor, de_otro_local)
