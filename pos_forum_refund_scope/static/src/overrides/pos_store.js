/** @odoo-module */

import { PosStore } from "@point_of_sale/app/store/pos_store";
import { patch } from "@web/core/utils/patch";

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
