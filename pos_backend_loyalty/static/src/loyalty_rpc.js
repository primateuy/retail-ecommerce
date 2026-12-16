import { _t } from "@web/core/l10n/translation";

/**
 * Llama a una RPC de promociones del pedido en pantalla (I37 C2).
 *
 * Antes adelanta el autoguardado: la respuesta trae el pedido del server y
 * lo pone en pantalla, así que una cantidad tipeada medio segundo antes se
 * perdería (mismo motivo que flushOrderSave en precio y descuento).
 *
 * @param {Object} store pbStore.
 * @param {Object} orm Servicio orm.
 * @param {string} method loyalty_apply_code | loyalty_remove_code | loyalty_choose_reward |
 *     loyalty_decline_reward | loyalty_undo_decline.
 * @param {Array} args Lo que va después del id del pedido.
 * @returns {Promise<string>} El error de Ventas tal cual, o "".
 */
export async function loyaltyCall(store, orm, method, args) {
    const orderId = await store.flushOrderSave();
    if (!orderId) {
        // El motivo (falta el cliente, el pedido ya no se edita) ya lo dijo
        // el guardado en la barra de estado.
        return store.saveError || _t("El pedido no se pudo guardar: el código no se aplicó.");
    }
    const revision = store.orderRevision;
    const res = await orm.call("pos_backend.app", method, [orderId, ...args]);
    // Un escaneo o una cantidad tipeada MIENTRAS corría el motor: la
    // respuesta no la tiene y no la puede pisar. El autoguardado que dejó
    // programado la guarda, y su respuesta trae las promociones al día (lo
    // elegido ya quedó en el server). Mismo criterio que _saveDraftNow.
    if (store.orderRevision === revision) {
        store.order = res.order;
    }
    return res.error || "";
}
