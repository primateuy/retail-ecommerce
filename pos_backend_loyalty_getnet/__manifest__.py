# -*- coding: utf-8 -*-
{
    "name": "POS Backend - Promociones de Ventas con promociones Getnet",
    "summary": "Devolución de una venta con programa y promoción de tarjeta: una sola cuenta.",
    "description": """
Puente entre `pos_backend_loyalty` (programas de Ventas en el POS Backend) y
`odoo_pos_getnet_promociones` (promociones por tarjeta). Se instala solo
cuando están los dos.

En la venta, la promoción de tarjeta se calcula sobre lo que queda después
del programa (decisión 76). Al devolver, cada producto lleva su parte del
programa (pos_backend_loyalty) y su parte de la tarjeta (Getnet); este
módulo agrega lo que ninguno de los dos ve solo:

- un ajuste de la tarjeta por grupo de impuestos: la tarjeta se calculó
  sobre lo que quedó después del programa, no sobre el precio lleno; la
  devolución que se lleva lo último de un grupo cierra al centavo contra lo
  que la tarjeta descontó en la venta;
- la parte de la tarjeta en el tope del regalo que deja de corresponder: la
  devolución nunca deja saldo a cobrar;
- la misma cuenta en la vista previa que en la devolución real, en cualquier
  orden de carga de los dos módulos.

El regalo que deja de corresponder no lleva parte de la tarjeta: en la venta
valía cero en la base de la tarjeta (I37 C1b, decisión 96).
    """,
    "author": "PRIMATE",
    "website": "https://www.primate.com",
    "category": "Point of Sale",
    "version": "19.0.1.0.0",
    "depends": [
        "pos_backend_loyalty",
        "odoo_pos_getnet_promociones",
    ],
    "auto_install": True,
    "data": [],
    "license": "LGPL-3",
}
