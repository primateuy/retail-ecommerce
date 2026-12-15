/** @odoo-module */

// Ticket 3738 (Forum, 02/12/2026): una venta con RUT se cobró con OCA, la factura falló y la
// cajera no se enteró. El servidor deja la orden pagada y sin factura (no se pierde el cobro);
// lo que viaja en create_from_ui es la marca para avisarle.
//
// Sin dependencias a propósito: se prueba con node (tests/js/test_oca_factura_pendiente.mjs).

const LARGO_MAXIMO_MOTIVO = 300;

/** Fila de create_from_ui de una venta cobrada con OCA que quedó sin factura, o null. */
export function ocaFilaFacturaPendiente(res) {
    if (!Array.isArray(res)) {
        return null;
    }
    return res.find((fila) => fila && fila.oca_factura_pendiente) || null;
}

/** Motivo del fallo legible en un aviso: una línea, sin traceback, recortado. */
export function ocaMotivoFacturaPendiente(fila) {
    const motivo = String(fila?.oca_factura_error || "").replace(/\s+/g, " ").trim();
    if (motivo.length <= LARGO_MAXIMO_MOTIVO) {
        return motivo;
    }
    return motivo.slice(0, LARGO_MAXIMO_MOTIVO - 1) + "…";
}
