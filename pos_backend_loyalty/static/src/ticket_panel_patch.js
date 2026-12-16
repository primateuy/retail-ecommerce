import { useState } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { patch } from "@web/core/utils/patch";
import { useService } from "@web/core/utils/hooks";
import { TicketPanel } from "@pos_backend/common/screens/order/ticket_panel";
import { LoyaltyChoiceDialog } from "./loyalty_choice_dialog";
import { loyaltyCall } from "./loyalty_rpc";

/**
 * El ticket con las promociones de Ventas (I37 C2, B37 §3.3).
 *
 * - La línea de premio dice el programa en su rótulo (el candado y el
 *   bloqueo del teclado son de pos_backend).
 * - Los códigos aplicados van como pastillas con ✕ en el resumen.
 * - Cuando la promoción ofrece más de un premio, o un premio con varios
 *   productos, el cajero elige (decisión 78): hasta entonces no se aplica
 *   ninguno, y el ticket lo dice.
 *
 * Los errores del motor se muestran tal cual.
 */
patch(TicketPanel.prototype, {
    setup() {
        super.setup(...arguments);
        this.orm = useService("orm");
        this.dialog = useService("dialog");
        // Una llamada a la vez: un doble toque no elige dos veces.
        this.loyaltyState = useState({ busy: false });
    },

    rewardLabel(line) {
        return line.loyalty_program || super.rewardLabel(line);
    },

    get loyalty() {
        return this.order?.loyalty || { codes: [], pending: [] };
    },

    get loyaltyCodes() {
        return this.loyalty.codes || [];
    },

    get loyaltyPending() {
        return this.loyalty.pending || [];
    },

    /** Las opciones de un pendiente: premios, o productos de un premio. */
    loyaltyOptions(pendiente) {
        if (pendiente.products?.length) {
            return pendiente.products.map((p) => ({
                key: `p${p.id}`,
                label: p.name,
                rewardId: pendiente.reward_id,
                productId: p.id,
            }));
        }
        return (pendiente.rewards || []).map((r) => ({
            key: `r${r.id}`,
            label: r.description,
            rewardId: r.id,
            productId: false,
        }));
    },

    /** Los «Sin regalo» que todavía le corresponden al ticket (decisión 98). */
    get loyaltyDeclined() {
        return this.loyalty.declined || [];
    },

    loyaltyDeclinedLabel(declinado) {
        const quien = declinado.employee || declinado.user;
        return quien
            ? _t("%(programa)s: sin regalo (eligió %(quien)s)", {
                  programa: declinado.program,
                  quien,
              })
            : _t("%(programa)s: sin regalo", { programa: declinado.program });
    },

    declineLoyalty(pendiente) {
        if (!this.canEditLines) {
            return;
        }
        return this._loyaltyRun("loyalty_decline_reward", [pendiente.program_id]);
    },

    undoDeclineLoyalty(declinado) {
        if (!this.canEditLines) {
            return;
        }
        return this._loyaltyRun("loyalty_undo_decline", [declinado.program_id]);
    },

    loyaltyPendingTitle(pendiente) {
        return pendiente.products?.length
            ? _t("%(programa)s · %(premio)s: elegí el producto", {
                  programa: pendiente.program,
                  premio: pendiente.reward,
              })
            : _t("%(programa)s: elegí el premio", { programa: pendiente.program });
    },

    get loyaltyBusy() {
        return this.loyaltyState.busy;
    },

    async _loyaltyRun(method, args) {
        if (this.loyaltyState.busy) {
            return;
        }
        this.loyaltyState.busy = true;
        try {
            const error = await loyaltyCall(this.store, this.orm, method, args);
            if (error) {
                this.notification.add(error, { type: "warning" });
            }
        } finally {
            this.loyaltyState.busy = false;
            this.store.focusCommand();
        }
    },

    /** Lo elegido en esta línea de premio que se puede cambiar, o null. */
    loyaltyChangeable(line) {
        if (!line.loyalty_reward_id) {
            return null;
        }
        return (
            (this.loyalty.changeable || []).find(
                (c) =>
                    c.reward_id === line.loyalty_reward_id &&
                    (!c.product_id || c.product_id === line.product_id)
            ) || null
        );
    },

    openLoyaltyChange(line) {
        const choice = this.loyaltyChangeable(line);
        if (!choice || !this.canEditLines) {
            return;
        }
        const { pbStore, services } = this.env;
        this.dialog.add(
            LoyaltyChoiceDialog,
            {
                choice,
                choose: (opcion) =>
                    opcion.decline
                        ? loyaltyCall(pbStore, services.orm, "loyalty_decline_reward", [
                              choice.program_id,
                          ])
                        : loyaltyCall(pbStore, services.orm, "loyalty_choose_reward", [
                              opcion.rewardId,
                              opcion.productId,
                          ]),
            },
            { onClose: () => pbStore.focusCommand() }
        );
    },

    removeLoyaltyCode(code) {
        if (!this.canEditLines) {
            return;
        }
        return this._loyaltyRun("loyalty_remove_code", [code]);
    },

    chooseLoyalty(opcion) {
        if (!this.canEditLines) {
            return;
        }
        return this._loyaltyRun("loyalty_choose_reward", [opcion.rewardId, opcion.productId]);
    },
});
