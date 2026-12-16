# Dos cajas cierran a la vez una venta con el mismo programa de uso limitado.
# Se corre con: MODO=con_update|sin_update odoo-bin shell ... < concurrencia.py
# Crea sus propios datos, los confirma, y los borra al final pase lo que pase.
import os
import sys
import traceback

import psycopg2.errors
from odoo.exceptions import UserError
from odoo.addons.pos_backend.models.pos_backend_order import PosBackendOrder as Nucleo
from odoo.addons.pos_backend_loyalty.models import pos_backend_order as puente

MODO = os.environ.get("MODO", "con_update")
registry = env.registry
M = "B2 CONC " + MODO


def nuevo_env(cr):
    return odoo.api.Environment(cr, odoo.SUPERUSER_ID, {"allowed_company_ids": [1]})


# Los pedidos del script no tienen sesión (no se abre una caja ajena para
# esto): la compañía de la venta, que el núcleo toma de la sesión, se pone a
# mano. Es lo único que cambia respecto del camino real.
_prep_original = Nucleo._prepare_sale_order_vals


def _prep_con_compania(self):
    vals = _prep_original(self)
    vals["company_id"] = vals.get("company_id") or 1
    return vals


_lock_original = puente.PosBackendOrder._loyalty_lock_limited_programs


def _solo_traba(self):
    """La traba sin el UPDATE: lo que haría Odoo solo."""
    programas = self._loyalty_lines().loyalty_reward_id.program_id.sudo().filtered("limit_usage")
    self.env.cr.execute("SELECT id FROM loyalty_program WHERE id IN %s FOR UPDATE NOWAIT",
                        (tuple(programas.ids),))


def cerrar(cr, pedido_id):
    return nuevo_env(cr)["pos_backend.order"].browse(pedido_id)._create_sale_order()


# ---- Preparación ------------------------------------------------------------
ids = {}
with registry.cursor() as cr0:
    e = nuevo_env(cr0)
    local = e["pos_backend.local"].search([("company_id", "=", 1)], limit=1)
    producto = e["product.product"].create({
        "name": M + " producto", "list_price": 100.0, "type": "service",
        "taxes_id": [(5, 0, 0)], "sale_ok": True, "invoice_policy": "order"})
    cliente = e["res.partner"].create({"name": M + " cliente"})
    ids.update(producto=producto.id, cliente=cliente.id, pedidos=[], ventas=[])
    programa = e["loyalty.program"].create({
        "name": M + " programa", "program_type": "promotion", "trigger": "auto",
        "applies_on": "current", "pos_backend_ok": True, "sale_ok": False,
        "company_id": 1, "limit_usage": True, "max_usage": 1,
        "rule_ids": [(0, 0, {"reward_point_mode": "order", "reward_point_amount": 1,
                             "product_ids": [(6, 0, producto.ids)]})],
        "reward_ids": [(0, 0, {"reward_type": "discount", "discount": 10,
                               "discount_mode": "percent",
                               "discount_applicability": "order"})]})
    ids["programa"] = programa.id
    for _i in range(2):
        p = e["pos_backend.order"].create({"partner_id": cliente.id, "local_id": local.id,
                                           "pricelist_id": False})
        e["pos_backend.order.line"].create({"order_id": p.id, "product_id": producto.id,
                                            "quantity": 1, "price_unit": 100.0,
                                            "qty_to_deliver": 0.0})
        ids["pedidos"].append(p.id)
    pedidos = e["pos_backend.order"].browse(ids["pedidos"])
    print("PREPARADO", MODO, "premios:",
          [len(p.line_ids.filtered("loyalty_reward_id")) for p in pedidos],
          "totales:", pedidos.mapped("amount_total"))

Nucleo._prepare_sale_order_vals = _prep_con_compania
if MODO == "sin_update":
    puente.PosBackendOrder._loyalty_lock_limited_programs = _solo_traba
cr1, cr2 = registry.cursor(), registry.cursor()
try:
    # Caso 1: las dos a la vez; la primera todavía no confirmó.
    if MODO == "con_update":
        cerrar(cr1, ids["pedidos"][0])
        try:
            cerrar(cr2, ids["pedidos"][1])
            print("CASO 1: la segunda pasó (MAL)")
        except psycopg2.errors.LockNotAvailable as err:
            print("CASO 1: la segunda choca con la traba ->", type(err).__name__,
                  "(Odoo reintenta la llamada)")
        cr2.rollback()
        cr1.rollback()
    # Caso 2: la segunda tomó su foto de la base ANTES de que la primera
    # confirmara, y llega a la traba DESPUÉS.
    nuevo_env(cr2)["pos_backend.order"].browse(ids["pedidos"][1]).read(["name"])
    v1 = cerrar(cr1, ids["pedidos"][0])
    ids["ventas"].append(v1.id)
    print("CASO 2: la primera cierra:", v1.name, v1.amount_total)
    cr1.commit()
    try:
        v2 = cerrar(cr2, ids["pedidos"][1])
        print("CASO 2: la segunda cierra también:", v2.name, v2.amount_total,
              "-> el programa queda con 2 usos y límite 1 (MAL)")
        cr2.rollback()
    except (psycopg2.errors.SerializationFailure, psycopg2.errors.LockNotAvailable) as err:
        print("CASO 2: la segunda choca ->", type(err).__name__, "(Odoo reintenta la llamada)")
        cr2.rollback()
        cr3 = registry.cursor()
        try:
            cerrar(cr3, ids["pedidos"][1])
            print("CASO 2, reintento: cierra (MAL)")
        except UserError as err:
            print("CASO 2, reintento: frena ->", str(err)[:200])
        finally:
            cr3.rollback()
            cr3.close()
except Exception:
    print("FALLO")
    traceback.print_exc(file=sys.stdout)
finally:
    cr1.rollback()
    cr2.rollback()
    cr1.close()
    cr2.close()
    Nucleo._prepare_sale_order_vals = _prep_original
    puente.PosBackendOrder._loyalty_lock_limited_programs = _lock_original

    # ---- Limpieza: solo lo que creó este script ----------------------------
    with registry.cursor() as cr9:
        e = nuevo_env(cr9)
        ventas = e["sale.order"].browse(ids["ventas"]).exists()
        tarjetas = ventas.order_line.coupon_id | ventas.coupon_point_ids.coupon_id
        e["loyalty.history"].search([("order_id", "in", ventas.ids),
                                     ("order_model", "=", "sale.order")]).unlink()
        ventas._action_cancel()
        ventas.unlink()
        tarjetas.exists().unlink()
        cr9.execute("DELETE FROM pos_backend_order_line WHERE order_id IN %s",
                    (tuple(ids["pedidos"]),))
        cr9.execute("DELETE FROM pos_backend_order WHERE id IN %s", (tuple(ids["pedidos"]),))
        e.invalidate_all()
        programa = e["loyalty.program"].browse(ids["programa"])
        programa.active = False
        programa.unlink()
        e["product.product"].browse(ids["producto"]).unlink()
        e["res.partner"].browse(ids["cliente"]).unlink()
        print("LIMPIO")
