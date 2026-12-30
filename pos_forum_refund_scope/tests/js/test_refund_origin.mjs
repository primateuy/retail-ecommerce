// Ticket 3934: la caja no suma una segunda venta a una devolución abierta.
//     CORE=<.../point_of_sale/static/src/app/screens/ticket_screen/ticket_screen.js> \
//         node --test pos_forum_refund_scope/tests/js/test_refund_origin.mjs
// Con SIN_ARREGLO=1 corre el core solo: con el Odoo de 2025 la orden queda con las dos ventas.
// Corre el onDoRefund real del core y el patch de este módulo; Owl y la caja son simulados.
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {test} from "node:test";

const CORE = process.env.CORE;
assert.ok(CORE, "Falta CORE: ruta de ticket_screen.js de point_of_sale");
const leer = (ruta) => readFileSync(new URL(ruta, import.meta.url), "utf8");

const STUBS = `
const luxon = {DateTime: {fromMillis: () => ({})}}; const Order = class {};
const registry = {category: () => ({add() {}})}; const useService = () => ({});
const deserializeDateTime = (x) => x, formatDateTime = (x) => x, parseDateTime = (x) => x;
const parseFloat = Number; const usePos = () => ({}); class Component {}
const onMounted = () => {}; const useState = (x) => x;
const _t = (s, ...a) => { let i = 0; return s.replace(/%s/g, () => a[i++]); };
const ErrorPopup = {name: "ErrorPopup"}, ConfirmPopup = {name: "ConfirmPopup"};
const ActionpadWidget = {}, InvoiceButton = {}, Orderline = {}, OrderWidget = {},
      CenteredIcon = {}, ReprintReceiptButton = {}, SearchBar = {}, Numpad = {};
const patch = (destino, extension) => {
    const base = {};
    for (const k of Object.getOwnPropertyNames(extension)) { base[k] = destino[k]; }
    Object.setPrototypeOf(extension, base);
    for (const k of Object.getOwnPropertyNames(extension)) {
        Object.defineProperty(destino, k, {value: extension[k], configurable: true});
    }
};
`;
const sinImports = (s) => s.replace(/^import[\s\S]*?;\s*$/gm, "").replace(/^export /gm, "");
let codigo = STUBS + sinImports(readFileSync(CORE, "utf8"));
if (!process.env.SIN_ARREGLO) {
    codigo += "\n" + sinImports(leer("../../static/src/utils/refund_origin.js"));
    codigo += "\n" + sinImports(leer("../../static/src/overrides/ticket_screen.js"));
}
codigo += "\nglobalThis.TicketScreen = TicketScreen;";
await import("data:text/javascript;base64," + Buffer.from(codigo).toString("base64"));
const TicketScreen = globalThis.TicketScreen;

const ANA = {id: 7, name: "Ana"};
const EVA = {id: 8, name: "Eva"};

function venta(backendId, cliente, idsLinea) {
    const lineas = idsLinea.map((id) => ({
        id, product: {id: 100 + id}, price: 100, quantity: 1, refunded_qty: 0,
        get_quantity: () => 1,
    }));
    return {backendId, uid: "v" + backendId, state: "invoiced", fiscal_position: false,
        get_partner: () => cliente, orderlines: lineas, get_orderlines: () => lineas};
}

/** Orden abierta en la caja. `devuelve`: ids de las líneas que ya devuelve. */
function abierta(cid, cliente, devuelve = []) {
    const lineas = devuelve.map((id) => ({refunded_orderline_id: id}));
    return {cid, uid: cid, get_partner: () => cliente, set_partner() {},
        get_orderlines: () => lineas,
        add_product: async (producto, opciones) => {
            const linea = {refunded_orderline_id: opciones.refunded_orderline_id};
            lineas.push(linea);
            return linea;
        }};
}

/** Marca una línea de `elegida` y toca «Reembolso» con `destino` abierta. */
async function reembolsar(elegida, destino, idLinea) {
    const avisos = [];
    const otras = [];
    const marca = {qty: 1, destinationOrderUid: false, orderline: {
        id: idLinea, productId: 100 + idLinea, price: 100, qty: 1, refundedQty: 0,
        orderBackendId: elegida.backendId, orderPartnerId: elegida.get_partner().id}};
    const pantalla = Object.create(TicketScreen.prototype);
    let cerrada = false;
    Object.assign(pantalla, {
        props: {destinationOrder: destino},
        pos: {
            toRefundLines: {[idLinea]: marca},
            isProductQtyZero: (q) => Math.abs(q) < 1e-9,
            doNotAllowRefundAndSales: () => false,
            db: {get_product_by_id: (id) => ({id})},
            getProductById: async (id) => ({id}),
            get_order: () => destino || {cid: "actual"},
            set_order() {},
        },
        popup: {add: (tipo, props) => avisos.push(props)},
        _state: {ui: {filter: "SYNCED", selectedOrder: elegida, selectedOrderlineIds: {}},
            syncedOrders: {cache: {[elegida.backendId]: elegida}}},
        _getEmptyOrder: (cliente) => {
            const nueva = abierta("nueva" + otras.length, cliente);
            otras.push(nueva);
            return nueva;
        },
        _doesOrderHaveSoleItem: () => false,
        _prepareRefundOrderlineOptions: (d) => ({refunded_orderline_id: d.orderline.id}),
        closeTicketScreen: () => { cerrada = true; },
    });
    await pantalla.onDoRefund();
    return {avisos, otras, cerrada, marca,
        ids: destino ? destino.get_orderlines().map((l) => l.refunded_orderline_id) : []};
}

test("segunda venta del mismo cliente: avisa una vez y la orden queda con una sola", async () => {
    const r = await reembolsar(venta(2, ANA, [21, 22]), abierta("dev", ANA, [11]), 21);
    assert.deepEqual(r.ids, [11]);
    assert.equal(r.avisos.length, 1);
    assert.match(r.avisos[0].body, /otra compra/);
    assert.equal(r.otras.length, 0);
    assert.equal(r.cerrada, false);
    assert.equal(r.marca.destinationOrderUid, false);
});

test("otro artículo de la misma venta: sin aviso, sigue como siempre", async () => {
    const r = await reembolsar(venta(1, ANA, [11, 12]), abierta("dev", ANA, [11]), 12);
    assert.equal(r.avisos.length, 0);
    assert.equal(r.cerrada, true);
    // En 2025 se suma a la abierta; en 2026 va a otra orden. En los dos, una sola venta.
    const juntas = r.ids.concat(...r.otras.map((o) => o.get_orderlines().map(
        (l) => l.refunded_orderline_id)));
    assert.deepEqual(juntas, [11, 12]);
});

test("orden abierta sin devoluciones (un cambio): sin aviso", async () => {
    const r = await reembolsar(venta(1, ANA, [11]), abierta("compra", ANA, []), 11);
    assert.equal(r.avisos.length, 0);
    assert.equal(r.cerrada, true);
});

test("otro cliente: sin aviso, Odoo abre otra orden", async () => {
    const r = await reembolsar(venta(2, EVA, [21]), abierta("dev", ANA, [11]), 21);
    assert.equal(r.avisos.length, 0);
    assert.deepEqual(r.ids, [11]);
    assert.equal(r.otras.length, 1);
});

test("desde el menú de órdenes, sin orden de destino: sin aviso", async () => {
    const r = await reembolsar(venta(2, ANA, [21]), null, 21);
    assert.equal(r.avisos.length, 0);
    assert.equal(r.otras.length, 1);
});
