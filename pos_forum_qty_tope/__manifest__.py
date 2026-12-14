{
    "name": "POS Forum - Tope de cantidad por línea",
    "summary": "Bloquea en el PDV las líneas con una cantidad imposible (código de barras "
               "tecleado sobre la celda de cantidad)",
    "description": """
Tope de cantidad por línea en el punto de venta
===============================================

Un cajero con el cursor en la celda de cantidad escanea el producto y la venta sale con
9.065.002.026.000 unidades a precio cero: el ticket cierra bien, nadie se entera, y el stock
de la sucursal queda en rojo por miles de millones. En Forum pasó 25 veces en dos meses, con
tres productos de bolsas, y de ahí salieron 19 reglas de reabastecimiento pidiendo billones de
unidades.

Este módulo pone un tope por línea:

* un tope general, en Ajustes del punto de venta (parámetro `forum_qty_tope.tope_global`);
* un tope propio por producto, para los que nunca se venden de a muchos (las bolsas);
* el PDV no deja confirmar la línea por encima del tope y explica por qué.

El mismo parámetro lo lee `forum_reorder_origin` para controlar el mínimo y el máximo de las
reglas de reabastecimiento y para marcar la demanda sospechosa. Los dos módulos son
independientes: cada uno funciona sin el otro.
    """,
    "author": "PRIMATE",
    "website": "https://www.primate.com",
    "category": "Point of Sale",
    "version": "17.0.1.0.0",
    "depends": [
        "point_of_sale",
    ],
    "data": [
        "views/product_template_views.xml",
        "views/res_config_settings_views.xml",
    ],
    "assets": {
        "point_of_sale._assets_pos": [
            "pos_forum_qty_tope/static/src/overrides/**/*",
        ],
    },
    "license": "LGPL-3",
    "installable": True,
    "application": False,
}
