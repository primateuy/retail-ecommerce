# -*- coding: utf-8 -*-
{
    "name": "POS Backend - Monto máximo FE por cliente",
    "summary": "El POS Backend respeta el monto máximo FE cargado en el contacto (pestaña «Control FE»).",
    "description": """
El tope por contacto del punto de venta estándar (`pos_uy_limite_ui`, pestaña
«Control FE»: control, moneda y monto sin IVA) aplicado a la venta del POS
Backend, con el mismo cálculo.

Se suma al piso de DGI que el POS Backend ya aplica (5.000 UI para un
e-Ticket sin receptor) y manda la regla más exigente. Si las dos aplican, el
motivo que ve el cajero es el de DGI: ese es el que frena la emisión.

`pos_backend` no depende de `pos_uy_limite_ui` ni de `point_of_sale`: este
módulo es el puente y se instala solo cuando están los dos.
    """,
    "author": "PRIMATE",
    "website": "https://www.primate.com",
    "category": "Point of Sale",
    "version": "19.0.1.0.0",
    "depends": [
        "pos_backend",
        "pos_uy_limite_ui",
    ],
    "auto_install": True,
    "data": [],
    "license": "LGPL-3",
}
