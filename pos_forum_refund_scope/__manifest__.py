{
    "name": "POS Forum - Alcance del reembolso",
    "summary": "El reembolso del PDV considera solo las lineas de la orden seleccionada",
    "description": """
        Corrige el cartel «Se seleccionaron varias ordenes facturadas» que corta
        la devolucion sin motivo visible para el cajero.

        El core junta, al pulsar Reembolso, TODAS las lineas marcadas del mismo
        cliente que sigan pendientes, sin importar de que orden son
        (_getRefundableDetails solo filtra por partner). Esas marcas se persisten
        en el localStorage del navegador y sobreviven al cierre del PDV, de la
        sesion y del equipo, asi que una cantidad marcada y abandonada en una
        orden vieja rompe todas las devoluciones futuras de ese cliente en esa
        terminal. Como en FORUM practicamente todas las ordenes quedan
        facturadas, el chequeo del core esta siempre armado.

        Este modulo acota el reembolso a la orden que el cajero tiene
        seleccionada. Eso elimina el cartel y, de paso, el caso silencioso en que
        el core crea DOS ordenes de reembolso —una por cada orden de origen— y el
        cajero solo ve la ultima.

        No se pierde funcionalidad: el reembolso multi-orden del core ya es
        imposible con ordenes facturadas, que es el 99,9% de las de FORUM.

        Ademas limpia solo, al abrir el PDV, las marcas abandonadas que hayan
        quedado en el localStorage de cada caja. Esas marcas no estan en la base:
        no se pueden borrar desde el servidor ni desde otra maquina, y este
        modulo es la unica via remota, porque es codigo que se despliega y corre
        en el navegador de la caja. Se borra solo lo que no tiene orden destino
        asignada; los reembolsos ya iniciados no se tocan.
    """,
    "author": "PRIMATE",
    "website": "https://www.primateuy.com",
    "category": "Point of Sale",
    "version": "17.0.1.2.0",
    # Los dos últimos, para quedar por encima de lo que redefinen: el módulo de puntos
    # (_compute_order_name y onDoRefund) y el de la búsqueda (refunded_order_ids).
    "depends": [
        "point_of_sale",
        "advanced_loyalty_management",
        "pos_forum_order_search_expand",
    ],
    "data": [],
    "assets": {
        "point_of_sale._assets_pos": [
            "pos_forum_refund_scope/static/src/utils/**/*",
            "pos_forum_refund_scope/static/src/overrides/**/*",
        ],
    },
    "license": "LGPL-3",
    "installable": True,
    "application": False,
}
