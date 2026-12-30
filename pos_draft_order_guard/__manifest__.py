# -*- coding: utf-8 -*-
{
    "name": "PdV - Protección de órdenes ya cobradas",
    "summary": "Rechaza una orden ya cobrada que vuelve de la caja con menos líneas",
    "description": """
        Cuando una orden cobrada queda en Nuevo por un error, la caja la vuelve a
        recibir y descarta los productos que no tiene cargados. Si se valida así, el
        servidor borra las líneas guardadas. Este módulo la rechaza y conserva las
        líneas y el pago. Ver README.md.
    """,
    "author": "PRIMATE",
    "website": "https://www.primateuy.com",
    "category": "Point of Sale",
    "version": "17.0.1.0.0",
    "depends": ["point_of_sale"],
    "data": [],
    "license": "LGPL-3",
    "installable": True,
    "application": False,
}
