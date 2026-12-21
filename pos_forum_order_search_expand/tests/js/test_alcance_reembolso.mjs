// Ticket 3766: «Se seleccionaron varias órdenes facturadas» al devolver una sola orden.
// El arreglo es de pos_forum_refund_scope; acá se fija el reembolso parcial y el total.
//     CORE=<.../point_of_sale/static/src/app/screens/ticket_screen/ticket_screen.js> \
//         node --test pos_forum_order_search_expand/tests/js/test_alcance_reembolso.mjs
// Con SIN_ARREGLO=1 corre el core solo: fallan los dos casos con marca vieja.
// Corre el onDoRefund real del core con Owl y Odoo reemplazados por stubs.
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {test} from "node:test";

const CORE = process.env.CORE;
const PATCH = process.env.SIN_ARREGLO ? "" : new URL(
    "../../../pos_forum_refund_scope/static/src/overrides/ticket_screen.js", import.meta.url);
assert.ok(CORE, "Falta CORE: ruta de point_of_sale/static/src/app/screens/ticket_screen/ticket_screen.js");

const STUBS = `
const luxon = {DateTime: {local: () => ({}), fromMillis: () => ({})}}; const Order = class {}; const registry = {category: () => ({add() {}})};
const useService = () => ({}); const deserializeDateTime = (x) => x; const formatDateTime = (x) => x;
const parseDateTime = (x) => x; const parseFloat = Number;
const _t = (s, ...a) => { let i = 0; return s.replace(/%s/g, () => a[i++]); };
const ErrorPopup = {name: "ErrorPopup"}; const ConfirmPopup = {name: "ConfirmPopup"};
const ActionpadWidget = {}, InvoiceButton = {}, Orderline = {}, OrderWidget = {}, CenteredIcon = {},
      ReprintReceiptButton = {}, SearchBar = {}, Numpad = {}, ReprintChangeTicketButton = {};
const usePos = () => ({}); class Component {}; const onMounted = () => {}; const useState = (x) => x;
const formatOrderReferenceSearch = (x) => x; const parseOrderReference = () => null;
const normalizeScannedOrderReference = (x) => x; const ALL_SEARCH_FIELD = "ALL";
const patch = (target, ext) => {
    const base = {};
    for (const k of Object.getOwnPropertyNames(ext)) {
        const d = Object.getOwnPropertyDescriptor(ext, k);
        if (typeof d.value === "function") { base[k] = target[k]; }
    }
    Object.setPrototypeOf(ext, base);
    for (const k of Object.getOwnPropertyNames(ext)) {
        const d = Object.getOwnPropertyDescriptor(ext, k);
        Object.defineProperty(target, k, {...d, configurable: true});
    }
};
`;
const sinImports = (s) => s.replace(/^import[\s\S]*?;\s*$/gm, "").replace(/^export /gm, "");
let codigo = STUBS + sinImports(readFileSync(CORE, "utf8"));
if (PATCH) codigo += "\n" + sinImports(readFileSync(PATCH, "utf8"));
codigo += "\nglobalThis.TicketScreen = TicketScreen;";
await import("data:text/javascript;base64," + Buffer.from(codigo).toString("base64"));
const TicketScreen = globalThis.TicketScreen;

const CF = {id: 7, name: "Consumidor Final"};
function orden(backendId, lineas) {
    return {backendId, uid: "u" + backendId, state: "invoiced", fiscal_position: false,
        get_partner: () => CF, orderlines: lineas, get_orderlines: () => lineas};
}
function linea(id) {
    return {id, product: {id: 100 + id}, price: 100, quantity: 1, refunded_qty: 0,
        get_quantity: () => 1};
}
function detalle(lineaId, backendId, qty) {
    return {qty, orderline: {id: lineaId, productId: 100 + lineaId, price: 100, qty: 1, refundedQty: 0,
        orderUid: "u" + backendId, orderBackendId: backendId, orderPartnerId: CF.id}, destinationOrderUid: false};
}

// Caja: orden A (05167-001-0001) con una marca vieja; orden B, la que se devuelve ahora.
function caja(toRefundLines) {
    const A = orden(1, [linea(11), linea(12)]);
    const B = orden(2, [linea(21), linea(22), linea(23)]);
    const popups = [];
    const destinos = [];
    const pos = {
        toRefundLines,
        isProductQtyZero: (q) => Math.abs(q) < 1e-9,
        getProductById: async (id) => ({id}),
        get_order: () => ({cid: "actual"}),
        set_order: () => {},
    };
    const ts = Object.create(TicketScreen.prototype);
    Object.assign(ts, {
        pos,
        popup: {add: (p, props) => popups.push(props.title)},
        _state: {ui: {filter: "SYNCED", selectedOrder: B, selectedOrderlineIds: {2: 21}, highlightHeaderNote: false},
                 syncedOrders: {cache: {1: A, 2: B}}},
        _getEmptyOrder: () => {
            const d = {uid: "dest", cid: "dest", lineas: [], get_partner: () => null, set_partner() {},
                add_product: async (p) => { d.lineas.push(p.id); return {}; }};
            destinos.push(d);
            return d;
        },
        closeTicketScreen: () => {},
    });
    return {ts, popups, destinos, pos};
}


for (const [nombre, marcas, esperado] of [
  ["parcial: 1 de 3 lineas", () => ({21: detalle(21,2,1)}), [121]],
  ["total: las 3 lineas", () => ({21: detalle(21,2,1), 22: detalle(22,2,1), 23: detalle(23,2,1)}), [121,122,123]],
]) {
  test(nombre + ", con marca vieja en otra factura", async () => {
    const c = caja({11: detalle(11,1,1), ...marcas()});
    await c.ts.onDoRefund();
    assert.deepEqual(c.popups, []);
    assert.deepEqual(c.destinos.map((d) => d.lineas), [esperado]);
    assert.equal(c.pos.toRefundLines[11].destinationOrderUid, false);
  });
  test(nombre + ", sin marcas viejas", async () => {
    const c = caja(marcas());
    await c.ts.onDoRefund();
    assert.deepEqual(c.popups, []);
    assert.deepEqual(c.destinos.map((d) => d.lineas), [esperado]);
  });
}
