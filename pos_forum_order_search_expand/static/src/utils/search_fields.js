/** @odoo-module */

// Clave del campo de búsqueda "Todo" del buscador de órdenes. Vive acá y no en
// el override de TicketScreen para que el patch de PosStore no importe un
// override desde otro override.
export const ALL_SEARCH_FIELD = "ALL";

// Campos que se buscan con números cortos: nº de orden (3 cifras) y fecha.
const NUMERIC_SEARCH_FIELDS = ["TRACKING_NUMBER", "DATE"];

/**
 * Indica si el término es demasiado corto para consultar al servidor.
 *
 * Un término como "." recorre las órdenes de todas las cajas y los clientes
 * (ticket 3836). Hacen falta 3 letras o números; en nº de orden y fecha alcanza
 * con un dígito. El buscador vacío no se limita: lista las órdenes de la caja.
 * search_paid_order_ids repite esta regla para las cajas sin recargar.
 *
 * @param {string} fieldName campo activo del buscador.
 * @param {string} searchTerm término tecleado.
 * @returns {boolean}
 */
export function isSearchTermTooShort(fieldName, searchTerm) {
    if (!searchTerm) {
        return false;
    }
    if (NUMERIC_SEARCH_FIELDS.includes(fieldName)) {
        return !/[0-9]/.test(searchTerm);
    }
    return (searchTerm.match(/[\p{L}\p{N}]/gu) || []).length < 3;
}
