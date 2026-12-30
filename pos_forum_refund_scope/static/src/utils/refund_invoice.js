/** @odoo-module */

// Sin dependencias a propósito: se prueba con node (tests/js/test_refund_invoice.mjs).

/**
 * Recibos que podrían haber quedado sin factura por devolver dos ventas (ticket 3934).
 *
 * Sólo descarta: con una línea devuelta, o sin pedir factura, no puede pasar. Si las líneas
 * son de una venta o de dos lo sabe el servidor.
 *
 * @param {Array} orders - órdenes como se mandan al servidor ({ data: {...} }).
 * @returns {Array<string>} números de recibo por los que hay que preguntar.
 */
export function forumRecibosAPreguntar(orders) {
    return (orders || [])
        .map((order) => order?.data)
        .filter((data) => {
            const devueltas = (data?.lines || []).filter((line) => line[2]?.refunded_orderline_id);
            return data?.to_invoice && devueltas.length > 1;
        })
        .map((data) => data.name);
}
