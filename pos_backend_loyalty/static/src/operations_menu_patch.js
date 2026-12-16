import { _t } from "@web/core/l10n/translation";
import { patch } from "@web/core/utils/patch";
import { OperationsMenu } from "@pos_backend/common/screens/order/operations_menu";
import { canEditLines } from "@pos_backend/common/utils/order_edit";
import { LoyaltyCodeDialog } from "./loyalty_code_dialog";
import { loyaltyCall } from "./loyalty_rpc";

/**
 * «+ Operaciones → Ingresar código» (F8 y 5) con las promociones de Ventas.
 *
 * Sin este módulo la opción se ve apagada con su motivo; con él se prende
 * cuando el pedido se puede editar y la compañía tiene algún programa con
 * «POS Backend» (lo dice el server en `loyalty.enabled`).
 */
patch(OperationsMenu.prototype, {
    /** Por qué no se puede ingresar un código ahora, o "". */
    get loyaltyCodeReason() {
        const order = this.order;
        if (!order?.lines?.length) {
            return _t("Agregá un producto: el código se aplica sobre el pedido.");
        }
        if (!canEditLines(order)) {
            return order.lines_locked_reason || _t("Los productos de este pedido no se pueden cambiar.");
        }
        // Sin guardar todavía no hay bloque: se guarda al aplicar y el
        // motor dice si el código vale.
        if (order.loyalty && !order.loyalty.enabled) {
            return _t("No hay promociones habilitadas para el POS Backend en esta compañía.");
        }
        return "";
    },

    get options() {
        return super.options.map((opcion) =>
            opcion.key === "code"
                ? { ...opcion, reason: this.loyaltyCodeReason, run: () => this.openLoyaltyCode() }
                : opcion
        );
    },

    openLoyaltyCode() {
        // El orm del env, no el de useService: el menú se desmonta al abrir
        // el diálogo, y useService corta las llamadas de un componente
        // destruido (la promesa no vuelve nunca o falla).
        const { pbStore, services } = this.env;
        this.dialog.add(
            LoyaltyCodeDialog,
            {
                apply: (code) => loyaltyCall(pbStore, services.orm, "loyalty_apply_code", [code]),
            },
            this.backToCommand
        );
    },
});
