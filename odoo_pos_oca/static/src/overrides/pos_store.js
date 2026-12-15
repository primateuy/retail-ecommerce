/** @odoo-module */

import {PosStore} from "@point_of_sale/app/store/pos_store";
import {patch} from "@web/core/utils/patch";
import {_t} from "@web/core/l10n/translation";
import {ocaOrdenBloqueada} from "@odoo_pos_oca/app/oca_bloqueo";
import {ocaFilaFacturaPendiente, ocaMotivoFacturaPendiente} from "@odoo_pos_oca/app/oca_factura_pendiente";
import {ErrorPopup} from "@point_of_sale/app/errors/popups/error_popup";

patch(PosStore.prototype, {
    // La orden se modifica en la pantalla de productos. Con un cobro OCA en curso o aprobado
    // no se entra ahí: se queda en la de pago, que retoma el cobro. Cubre la recarga de la
    // caja (que abre la pantalla de productos), el botón «volver» y cualquier otro camino
    // (Forum, 2026-11-20).
    showScreen(name, props) {
        if (name === "ProductScreen" && ocaOrdenBloqueada(this.get_order())) {
            this.env.services.notification?.add(
                _t("Esta orden tiene un cobro con tarjeta en curso o aprobado: no se puede modificar."),
                {type: "warning"}
            );
            return super.showScreen("PaymentScreen");
        }
        return super.showScreen(...arguments);
    },

    // Ticket 3738 (Forum, 02/12/2026): venta con RUT cobrada con OCA cuya factura falló. El
    // servidor deja la orden pagada y sin factura para no perder el cobro, pero la cajera no
    // se enteraba y el cliente se iba sin comprobante. El flujo sigue igual (recibo incluido);
    // sólo se agrega el aviso.
    async push_single_order(order) {
        const res = await super.push_single_order(...arguments);
        const fila = ocaFilaFacturaPendiente(res);
        if (fila) {
            this._ocaAvisarFacturaPendiente(fila);
        }
        return res;
    },

    _ocaAvisarFacturaPendiente(fila) {
        try {
            const motivo = ocaMotivoFacturaPendiente(fila);
            // Sin await, a propósito: mientras dura push_single_order el velo de ui.block()
            // de _finalizeValidation sigue puesto, y esperar acá el «Ok» dejaría la caja
            // trabada con el aviso abajo del velo.
            this.popup.add(ErrorPopup, {
                title: _t("Cobro hecho: la factura NO se emitió"),
                // Un solo literal: el extractor de traducciones no toma cadenas concatenadas.
                // prettier-ignore
                body: _t("El cobro con tarjeta de la venta %(orden)s quedó aprobado: no lo vuelvas a cobrar. La factura no se pudo emitir, así que el ticket que sale no es un comprobante fiscal. Avisá a administración para que la generen desde el backend (filtro «Cobradas sin factura (OCA)»).", {orden: fila.pos_reference || ""}) + (motivo ? " " + _t("Motivo: %s", motivo) : ""),
            });
        } catch (error) {
            // El aviso no puede romper la venta: la orden ya está guardada y marcada.
            console.error("OCA: no se pudo mostrar el aviso de factura pendiente", error);
        }
    },
});
