import { Component, useState } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { Dialog } from "@web/core/dialog/dialog";

/**
 * «Cambiar» de una línea de premio (revisión de C2, punto 2): lo que el
 * cajero eligió se puede cambiar mientras el pedido se edita. Otro premio
 * del programa, u otro producto del premio. Lo actual va marcado.
 */
export class LoyaltyChoiceDialog extends Component {
    static template = "pos_backend_loyalty.LoyaltyChoiceDialog";
    static components = { Dialog };
    static props = {
        close: Function,
        choice: Object,
        choose: Function,
    };

    setup() {
        this.state = useState({ error: "", busy: false });
    }

    get title() {
        return _t("Cambiar el premio · %s", this.props.choice.program);
    }

    get rewards() {
        return (this.props.choice.rewards || []).map((r) => ({
            key: `r${r.id}`,
            label: r.description,
            current: r.id === this.props.choice.reward_id,
            rewardId: r.id,
            productId: false,
        }));
    }

    get products() {
        return (this.props.choice.products || []).map((p) => ({
            key: `p${p.id}`,
            label: p.name,
            current: p.id === this.props.choice.product_id,
            rewardId: this.props.choice.reward_id,
            productId: p.id,
        }));
    }

    get declineOption() {
        return { key: "sin", label: _t("Sin regalo"), current: false, decline: true };
    }

    async pick(opcion) {
        if (opcion.current || this.state.busy) {
            return;
        }
        this.state.busy = true;
        this.state.error = "";
        try {
            const error = await this.props.choose(opcion);
            if (error) {
                this.state.error = error;
                return;
            }
            this.props.close();
        } catch (error) {
            this.state.error = error.data?.message || _t("No se pudo cambiar el premio.");
        } finally {
            this.state.busy = false;
        }
    }
}
