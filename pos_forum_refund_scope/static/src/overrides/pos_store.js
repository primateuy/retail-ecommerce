/** @odoo-module */

import { PosStore } from "@point_of_sale/app/store/pos_store";
import { ErrorPopup } from "@point_of_sale/app/errors/popups/error_popup";
import { _t } from "@web/core/l10n/translation";
import { patch } from "@web/core/utils/patch";
import { forumRecibosAPreguntar } from "@pos_forum_refund_scope/utils/refund_invoice";

/**
 * Limpia, al abrir el PDV, las marcas de reembolso abandonadas.
 *
 * pos_store.js persiste `toRefundLines` en el localStorage ("TO_REFUND_LINES")
 * en el beforeunload y lo recarga en after_load_server_data. Una cantidad
 * marcada en la pantalla de Ordenes y abandonada sin pulsar Reembolso queda ahi
 * para siempre, invisible, y en cada terminal por separado: no esta en la base,
 * asi que no hay forma de limpiarla desde el servidor ni desde la consola de
 * otra maquina. Este patch es la unica via remota, porque es codigo que se
 * despliega desde el servidor y corre en el navegador de la caja.
 *
 * Se borra solo lo que NO tiene orden destino asignada. Eso es exactamente la
 * marca abandonada: en cuanto el cajero pulsa Reembolso, onDoRefund le pone el
 * destinationOrderUid, y de ahi en mas la entrada la necesitan set_quantity (para
 * topear la cantidad a devolver), removeOrder y _after_flush_orders. Esas no se
 * tocan.
 *
 * Que una marca sin confirmar no sobreviva a un reinicio del PDV es ademas la
 * semantica correcta: es estado de pantalla, no un dato del negocio.
 */
patch(PosStore.prototype, {
    /**
     * Avisa si una devolución de dos ventas quedó sin factura (ticket 3934).
     *
     * Va acá porque por acá pasan la venta, los reintentos y las que quedaron sin
     * mandar. El ticket sale igual que siempre, así que sin el aviso parece facturada.
     */
    async _save_to_server(orders, options) {
        const recibos = options?.draft ? [] : forumRecibosAPreguntar(orders);
        const resultado = await super._save_to_server(...arguments);
        if (recibos.length) {
            await this._forumAvisarSinFactura(recibos);
        }
        return resultado;
    },

    async _forumAvisarSinFactura(recibos) {
        try {
            const sinFactura = await this.orm.silent.call(
                "pos.order",
                "forum_devoluciones_sin_factura",
                [recibos]
            );
            for (const recibo of sinFactura) {
                // Sin await: el velo de la validación sigue puesto y esperar el «Ok»
                // dejaría la caja trabada con el aviso abajo.
                this.popup.add(ErrorPopup, {
                    title: _t("Venta guardada: la factura NO se emitió"),
                    // Un solo literal: el extractor de traducciones no toma concatenados.
                    // prettier-ignore
                    body: _t("La %s devuelve dos compras facturadas y no se puede facturar desde la caja. No la vuelvas a cobrar. El ticket que sale no es un comprobante fiscal. Avisá a administración con ese número.", recibo),
                });
            }
        } catch (error) {
            // El aviso no puede romper la venta, que ya está guardada y con su nota.
            console.error("pos_forum_refund_scope: no se pudo avisar que falta la factura", error);
        }
    },

    async after_load_server_data() {
        const resultado = await super.after_load_server_data(...arguments);
        this.forumLimpiarMarcasDeReembolsoAbandonadas();
        return resultado;
    },

    /**
     * Descarta las entradas de toRefundLines sin orden destino y persiste el
     * resultado, para que la limpieza valga aunque la pestana se cierre mal.
     */
    forumLimpiarMarcasDeReembolsoAbandonadas() {
        const abandonadas = Object.keys(this.toRefundLines).filter(
            (clave) => !this.toRefundLines[clave]?.destinationOrderUid
        );
        if (!abandonadas.length) {
            return;
        }
        for (const clave of abandonadas) {
            delete this.toRefundLines[clave];
        }
        this.db.save("TO_REFUND_LINES", this.toRefundLines);
    },
});
