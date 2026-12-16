import { Component, useState } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { Dialog } from "@web/core/dialog/dialog";
import { useAutofocus } from "@web/core/utils/hooks";

/**
 * «Ingresar código» de «+ Operaciones» (I37 C2, B37 §3.3).
 *
 * Sirve para códigos de programa y de cupón. El que decide es el motor de
 * Ventas: si rechaza el código, el motivo se muestra TAL CUAL lo dice Ventas
 * («código inválido», «vencido», «ya usado»…) y el diálogo queda abierto
 * para corregirlo. Si lo acepta, el diálogo se cierra y el ticket ya trae
 * las líneas de premio y la pastilla del código.
 */
export class LoyaltyCodeDialog extends Component {
    static template = "pos_backend_loyalty.LoyaltyCodeDialog";
    static components = { Dialog };
    static props = {
        close: Function,
        apply: Function,
    };

    setup() {
        this.state = useState({ code: "", error: "", applying: false });
        useAutofocus();
    }

    get canApply() {
        return Boolean(this.state.code.trim()) && !this.state.applying;
    }

    onKeydown(ev) {
        if (ev.key === "Enter") {
            ev.preventDefault();
            this.confirm();
        }
    }

    async confirm() {
        if (!this.canApply) {
            return;
        }
        this.state.applying = true;
        this.state.error = "";
        try {
            const error = await this.props.apply(this.state.code.trim());
            if (error) {
                this.state.error = error;
                return;
            }
            this.props.close();
        } catch (error) {
            this.state.error = error.data?.message || _t("No se pudo aplicar el código.");
        } finally {
            this.state.applying = false;
        }
    }
}
