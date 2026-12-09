/** @odoo-module */
/**
 * Codigos de barra adicionales en el Punto de Venta.
 *
 * ATENCION: este es uno de los dos archivos atados a la version del PDV.
 *
 * En 17.0 el catalogo del PDV vive en PosDB: el escaneo resuelve contra el
 * indice `product_by_barcode` y el buscador contra `category_search_string`,
 * que se arma con `_product_search_string(product)`. Enganchando en esos dos
 * puntos no hace falta reemplazar el buscador del core.
 *
 * En 18.0 / 19.0 PosDB ya no existe. Los equivalentes exactos son:
 *   - indice de escaneo -> pos.models["product.product"].getBy("barcode", x)
 *   - cadena de busqueda -> getter `searchString` del modelo product.product
 * Ver el README.
 */
import { PosStore } from "@point_of_sale/app/store/pos_store";
import { PosDB } from "@point_of_sale/app/store/db";
import { patch } from "@web/core/utils/patch";

patch(PosStore.prototype, {
    async _processData(loadedData) {
        // El indice se deja en la PosDB ANTES de llamar al super, porque es
        // el super el que da de alta los productos y arma la cadena de
        // busqueda por categoria: si llegara despues, la cadena ya estaria
        // construida sin los codigos adicionales.
        const indice = loadedData["pos_forum_alt_barcodes"] || {};
        this.db.forumAltBarcodes = indice;

        // Vuelta inversa: id de producto -> lista de codigos, que es lo que
        // necesita _product_search_string para indexar.
        const porProducto = {};
        for (const [barcode, productId] of Object.entries(indice)) {
            (porProducto[productId] ||= []).push(barcode);
        }
        this.db.forumAltBarcodesByProduct = porProducto;

        await super._processData(...arguments);

        // El escaneo resuelve contra product_by_barcode. Se indexa despues
        // del super, cuando los productos ya estan cargados. El codigo
        // nativo siempre gana: un adicional nunca pisa un principal.
        for (const [barcode, productId] of Object.entries(indice)) {
            if (this.db.product_by_barcode[barcode]) {
                continue;
            }
            const product = this.db.get_product_by_id(productId);
            if (product) {
                this.db.product_by_barcode[barcode] = product;
            }
        }
    },
});

patch(PosDB.prototype, {
    /**
     * Suma los codigos adicionales a la cadena que indexa el buscador.
     *
     * No se toca `search_product_in_category`: el core ya busca sobre esta
     * cadena, asi que alcanza con que el codigo este adentro.
     */
    _product_search_string(product) {
        let cadena = super._product_search_string(...arguments);
        const adicionales = this.forumAltBarcodesByProduct?.[product.id];
        if (!adicionales?.length) {
            return cadena;
        }
        // La cadena del core termina en "\n" y empieza con "<id>:". Los
        // codigos se insertan antes del salto para no romper el formato que
        // despues parsea la expresion regular del buscador.
        const salto = cadena.endsWith("\n") ? "\n" : "";
        if (salto) {
            cadena = cadena.slice(0, -1);
        }
        // El core saca ":" y saltos de linea del contenido antes de armar
        // el prefijo "<id>:", asi que los codigos se limpian igual para no
        // romper la expresion regular del buscador.
        const limpios = adicionales.map((c) => c.replace(/[\n:]/g, ""));
        return cadena + "|" + limpios.join("|") + salto;
    },
});
