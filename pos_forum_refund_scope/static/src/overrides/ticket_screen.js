/** @odoo-module */

import { TicketScreen } from "@point_of_sale/app/screens/ticket_screen/ticket_screen";
import { patch } from "@web/core/utils/patch";

/**
 * Acota el reembolso a la orden seleccionada.
 *
 * El core (ticket_screen.js::_getRefundableDetails) devuelve todas las lineas
 * pendientes de reembolso del mismo cliente, vengan de la orden que vengan. Esas
 * marcas viven en pos.toRefundLines, que pos_store.js persiste en el
 * localStorage ("TO_REFUND_LINES") en el beforeunload y recarga al abrir el PDV:
 * una cantidad marcada en la pantalla de Ordenes y abandonada sin pulsar
 * Reembolso queda ahi para siempre, invisible salvo que se abra justo esa orden.
 *
 * Con dos ordenes facturadas en juego, onDoRefund corta con «Se seleccionaron
 * varias ordenes facturadas»; sin el cartel (cuando la orden vieja no esta en el
 * cache de la pantalla) crea una orden de reembolso por cada origen y el cajero
 * solo ve la ultima.
 *
 * Filtrando por la orden seleccionada no se pierde nada: el reembolso
 * multi-orden del core solo funciona entre ordenes NO facturadas, y en FORUM la
 * autofactura deja facturadas practicamente todas.
 */
patch(TicketScreen.prototype, {
    _getRefundableDetails(partner) {
        const detalles = super._getRefundableDetails(...arguments);
        const ordenSeleccionada = this.getSelectedOrder();
        const idOrden = ordenSeleccionada?.backendId;
        // Sin orden sincronizada no hay nada que acotar: se respeta el core.
        if (!idOrden) {
            return detalles;
        }
        return detalles.filter(
            (detalle) => Number(detalle.orderline.orderBackendId) === Number(idOrden)
        );
    },
});
