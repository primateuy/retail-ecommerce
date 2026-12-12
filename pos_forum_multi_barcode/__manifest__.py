{
    "name": "POS Forum - Codigos de barra multiples",
    "summary": "Varios codigos de barra por producto, buscables y escaneables en el PDV",
    "description": """
        Permite cargar codigos de barra adicionales a un producto, ademas del
        nativo, y que el Punto de Venta los encuentre tanto escaneando con
        pistola como tipeando en el buscador.

        La capa especifica de la version del PDV esta aislada en dos archivos
        —models/pos_session.py y static/src/js/multi_barcode.js— para que la
        migracion a v18/v19 no toque el modelo de datos ni las vistas. Ver el
        README.
    """,
    "author": "PRIMATE",
    "website": "https://www.primateuy.com",
    "category": "Point of Sale",
    "version": "17.0.1.1.0",
    "depends": [
        "point_of_sale",
    ],
    "data": [
        "security/ir.model.access.csv",
        "views/product_barcode_views.xml",
        "views/product_template_views.xml",
    ],
    "assets": {
        "point_of_sale._assets_pos": [
            "pos_forum_multi_barcode/static/src/js/multi_barcode.js",
        ],
    },
    "license": "LGPL-3",
    "installable": True,
    "application": False,
}
