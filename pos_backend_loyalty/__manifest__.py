# -*- coding: utf-8 -*-
{
    "name": "POS Backend - Promociones y programas de descuento",
    "summary": "Los programas de Ventas (loyalty) en el POS Backend, con el motor de sale_loyalty.",
    "description": """
Agrega «POS Backend» al «Disponible en» de los programas de promociones y los
aplica en la venta del POS Backend con el MISMO motor de Ventas
(`sale_loyalty`): reglas, recompensas (descuento, producto gratis), moneda,
lista de precios, vigencia y códigos.

Cómo: en cada cambio del ticket se arma un `sale.order` sombra dentro de un
savepoint que se revierte, se le corre el motor y el resultado se copia al
pedido del POS como líneas de premio. Al finalizar, el `sale.order` real corre
el mismo motor y se verifica que dé lo que se cobró: si no, no se asienta
nada.

`pos_backend` no depende de `sale_loyalty`: este módulo es el puente y se
instala solo cuando están los dos.
    """,
    "author": "PRIMATE",
    "website": "https://www.primate.com",
    "category": "Point of Sale",
    "version": "19.0.1.0.0",
    "depends": [
        "pos_backend",
        "sale_loyalty",
    ],
    "auto_install": True,
    "data": [
        "views/loyalty_program_views.xml",
        "views/pos_backend_order_views.xml",
    ],
    "assets": {
        # La pantalla (I37 C2): parches sobre los componentes de pos_backend.
        "web.assets_backend": [
            "pos_backend_loyalty/static/src/**/*",
        ],
    },
    "license": "LGPL-3",
}
