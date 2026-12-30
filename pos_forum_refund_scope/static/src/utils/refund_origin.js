/** @odoo-module */

// Sin dependencias a propósito: se prueba con node (tests/js/test_refund_origin.mjs).

/**
 * Indica si la orden abierta ya devuelve artículos de otra venta (ticket 3934).
 *
 * @param {Array} lineasAbierta - líneas de la orden abierta en la caja.
 * @param {Array} lineasElegida - líneas de la venta elegida en la lista de órdenes.
 * @returns {boolean}
 */
export function forumYaDevuelveOtraVenta(lineasAbierta, lineasElegida) {
    const propias = new Set((lineasElegida || []).map((linea) => linea.id));
    return (lineasAbierta || []).some(
        (linea) => linea.refunded_orderline_id && !propias.has(linea.refunded_orderline_id)
    );
}
