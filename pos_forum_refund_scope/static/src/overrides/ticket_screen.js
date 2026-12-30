/** @odoo-module */

import { TicketScreen } from "@point_of_sale/app/screens/ticket_screen/ticket_screen";
import { ErrorPopup } from "@point_of_sale/app/errors/popups/error_popup";
import { _t } from "@web/core/l10n/translation";
import { patch } from "@web/core/utils/patch";
import { forumYaDevuelveOtraVenta } from "@pos_forum_refund_scope/utils/refund_origin";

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
    /**
     * No deja sumar una segunda venta a una devolucion abierta (ticket 3934).
     *
     * El Odoo de produccion (2025) agrega las lineas a la orden abierta si es del mismo
     * cliente, y esa mezcla no se puede facturar. El de 2026 abre otra orden sin decir
     * nada. Aca se avisa y no se sigue, asi que en los dos la cajera ve lo mismo, una vez.
     * Con otro cliente los dos abren otra orden: no hay nada que avisar.
     */
    async onDoRefund() {
        const elegida = this.getSelectedOrder();
        const abierta = this.props?.destinationOrder;
        if (
            elegida &&
            abierta &&
            elegida.get_partner() === abierta.get_partner() &&
            forumYaDevuelveOtraVenta(abierta.get_orderlines(), elegida.get_orderlines())
        ) {
            this.popup.add(ErrorPopup, {
                title: _t("Una devolución por compra"),
                // Un solo literal: el extractor de traducciones no toma concatenados.
                // prettier-ignore
                body: _t("La orden abierta ya tiene la devolución de otra compra. Terminala primero y después hacé la de esta."),
            });
            return;
        }
        return super.onDoRefund(...arguments);
    },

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
