/** @odoo-module **/

/**
 * Tope de cantidad por línea.
 *
 * El caso real: el cajero deja el cursor en la celda de cantidad, pasa el lector por la
 * bolsa y la línea sale con 9.065.002.026.000 unidades. Como la bolsa va a precio cero, el
 * ticket cierra bien y nadie se entera; lo que queda roto es el stock de la sucursal.
 *
 * El control va en `set_quantity`, que es por donde entran el teclado numérico, el lector y
 * cualquier otro camino que cambie la cantidad de una línea. Devolver `false` deja la línea
 * como estaba, igual que hace el core cuando la cantidad de una devolución no es válida.
 *
 * Las devoluciones (cantidades negativas) no se tocan: el core ya las limita a lo que se
 * vendió.
 */

import { patch } from "@web/core/utils/patch";
import { Orderline } from "@point_of_sale/app/store/models";
import { ErrorPopup } from "@point_of_sale/app/errors/popups/error_popup";
import { _t } from "@web/core/l10n/translation";
import { parseFloat as oParseFloat } from "@web/views/fields/parsers";

patch(Orderline.prototype, {
    /**
     * Tope que le corresponde a esta línea: el del producto, o el general.
     * @returns {number} 0 significa sin control.
     */
    forumTopeCantidad() {
        const delProducto = this.product && this.product.forum_qty_tope;
        if (delProducto && delProducto > 0) {
            return delProducto;
        }
        const general = this.pos && this.pos.config && this.pos.config.forum_qty_tope_global;
        return general > 0 ? general : 0;
    },

    set_quantity(quantity, keep_price) {
        const tope = this.forumTopeCantidad();
        if (tope > 0) {
            const cantidad =
                typeof quantity === "number"
                    ? quantity
                    : oParseFloat("" + (quantity ? quantity : 0));
            if (cantidad > tope) {
                this.env.services.popup.add(ErrorPopup, {
                    title: _t("Cantidad demasiado alta"),
                    body: _t(
                        "No se puede vender %s unidades de %s en una sola línea: el tope es %s.\n\n" +
                            "Si el número salió de pasar el lector con el cursor en la celda de " +
                            "cantidad, borralo y volvé a escanear el producto. Si la cantidad es " +
                            "correcta de verdad, dividila en varias líneas o pedí que suban el tope.",
                        cantidad,
                        this.get_full_product_name(),
                        tope
                    ),
                });
                return false;
            }
        }
        return super.set_quantity(quantity, keep_price);
    },
});
