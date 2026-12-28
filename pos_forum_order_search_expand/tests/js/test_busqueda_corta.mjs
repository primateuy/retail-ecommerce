// Ticket 3836: un término demasiado corto no consulta al servidor.
//     CORE=<.../point_of_sale/static/src/app/screens/ticket_screen/ticket_screen.js> \
//         node --test pos_forum_order_search_expand/tests/js/test_busqueda_corta.mjs
// Corre el TicketScreen real del core con el override del módulo; Owl y Odoo son stubs.
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {test} from "node:test";

const CORE = process.env.CORE;
assert.ok(CORE, "Falta CORE: ruta de point_of_sale/static/src/app/screens/ticket_screen/ticket_screen.js");
const SRC = new URL("../../static/src/", import.meta.url);

const STUBS = `
const luxon = {DateTime: {local: () => 0, fromMillis: () => 0}};
const Order = class { constructor(env, {json}) { this.id = json.id; } };
const registry = {category: () => ({add() {}})};
const useService = () => ({}); const deserializeDateTime = () => 1; const formatDateTime = (x) => x;
const parseDateTime = () => ({toFormat: () => "2026-10-02"}); const parseFloat = Number;
const _t = (s, ...a) => { let i = 0; return s.replace(/%s/g, () => a[i++]); };
const ErrorPopup = {}, ConfirmPopup = {}, ActionpadWidget = {}, InvoiceButton = {}, Orderline = {},
      OrderWidget = {}, CenteredIcon = {}, ReprintReceiptButton = {}, SearchBar = {}, Numpad = {},
      ReprintChangeTicketButton = {};
const usePos = () => ({}); class Component {}; const onMounted = () => {}; const useState = (x) => x;
const patch = (target, ext) => {
    const base = {};
    for (const k of Object.getOwnPropertyNames(ext)) {
        if (typeof ext[k] === "function") { base[k] = target[k]; }
    }
    Object.setPrototypeOf(ext, base);
    for (const k of Object.getOwnPropertyNames(ext)) {
        Object.defineProperty(target, k, {...Object.getOwnPropertyDescriptor(ext, k), configurable: true});
    }
};
`;
const sinImports = (s) => s.replace(/^import[\s\S]*?;\s*$/gm, "").replace(/^export /gm, "");
const leer = (ruta) => sinImports(readFileSync(ruta, "utf8"));
const codigo = [
    STUBS,
    leer(CORE),
    leer(new URL("utils/search_fields.js", SRC)),
    leer(new URL("utils/order_reference.js", SRC)),
    leer(new URL("overrides/ticket_screen.js", SRC)),
    "globalThis.TicketScreen = TicketScreen;",
].join("\n");
await import("data:text/javascript;base64," + Buffer.from(codigo).toString("base64"));
const TicketScreen = globalThis.TicketScreen;

// Pantalla con una orden ya listada, para ver si la lista se vacía.
function pantalla(fieldName, searchTerm) {
    const llamadas = [];
    const avisos = [];
    const ts = Object.create(TicketScreen.prototype);
    Object.assign(ts, {
        env: {services: {pos_notification: {add: (mensaje) => avisos.push(mensaje)}}},
        pos: {
            config: {id: 5},
            _loadMissingProducts: async () => {},
            _loadMissingPartners: async () => {},
        },
        orm: {
            call: async (modelo, metodo, args, kwargs) => {
                llamadas.push({metodo, kwargs});
                return metodo === "export_for_ui"
                    ? [{id: 9}]
                    : {ordersInfo: [[9, "2026-10-02 10:00:00"]], totalCount: 1};
            },
        },
        showCardholderName: () => false,
        _state: {
            ui: {filter: "SYNCED", searchDetails: {fieldName, searchTerm}},
            syncedOrders: {toShow: [{id: 1}], totalCount: 200, currentPage: 2, nPerPage: 80, cache: {}},
        },
    });
    return {ts, llamadas, avisos};
}

// Sin "%" en recibo y cliente (ilike ya los agrega); el nº de orden sí los lleva.
const todo = (t) => ["|", "|", ["tracking_number", "ilike", `%${t}%`],
    ["pos_reference", "ilike", t], ["partner_id.complete_name", "ilike", t]];

for (const [campo, termino] of [
    ["ALL", "."], ["ALL", "   "], ["ALL", "%%%"], ["ALL", "12"], ["ALL", "Li"], ["ALL", "Ñu"],
    ["ALL", "S.A."], ["RECEIPT_NUMBER", "."], ["RECEIPT_NUMBER", "04"], ["PARTNER", "Li"],
    ["TRACKING_NUMBER", "."], ["TRACKING_NUMBER", "ab"], ["DATE", "/"], [undefined, "."],
]) {
    test(`no consulta: «${termino}» en ${campo}`, async () => {
        const {ts, llamadas, avisos} = pantalla(campo, termino);
        await ts.onFilterSelected("SYNCED");
        assert.deepEqual(llamadas, []);
        assert.deepEqual(avisos, ["Type at least 3 letters or numbers to search."]);
        assert.deepEqual(ts._state.syncedOrders.toShow, []);
        assert.equal(ts._state.syncedOrders.totalCount, 0);
        assert.equal(ts.getPageNumber(), "1/1");
    });
}

for (const [campo, termino, dominio] of [
    ["ALL", "012", todo("012")],
    ["ALL", "Ana", todo("Ana")],
    ["ALL", "Ñuñ", todo("Ñuñ")],
    ["ALL", "001-0004", todo("001-0004")],
    ["ALL", "00697'001'0001", [["pos_reference", "ilike", "00697-001-0001"]]],
    ["PARTNER", "Ana", [["partner_id.complete_name", "ilike", "%Ana%"]]],
    ["TRACKING_NUMBER", "7", [["tracking_number", "ilike", "%7%"]]],
    ["DATE", "2/10", [["date_order", "ilike", "%2026-10-02%"]]],
    ["ALL", "", []],
    [undefined, undefined, []],
]) {
    test(`consulta: «${termino}» en ${campo}`, async () => {
        const {ts, llamadas, avisos} = pantalla(campo, termino);
        await ts._fetchSyncedOrders();
        assert.deepEqual(avisos, []);
        assert.equal(llamadas[0].metodo, "search_paid_order_ids");
        assert.deepEqual(llamadas[0].kwargs, {config_id: 5, domain: dominio, limit: 80, offset: 80});
        assert.deepEqual(ts._state.syncedOrders.toShow.map((o) => o.id), [9]);
        assert.equal(ts._state.syncedOrders.totalCount, 1);
    });
}

// Con los "%" repetidos, 3 letras podían caer en el plan lento de PostgreSQL.
test("«Todo» no repite los comodines en recibo ni en cliente", () => {
    for (const termino of ["ana", "012", "%012%", "a_b_c"]) {
        const dominio = pantalla("ALL", termino).ts._computeSyncedOrdersDomain();
        const valores = Object.fromEntries(dominio.slice(2).map(([campo, , valor]) => [campo, valor]));
        assert.equal(valores.pos_reference, termino);
        assert.equal(valores["partner_id.complete_name"], termino);
    }
});

test("el código escaneado no repite los comodines", () => {
    for (const codigo of ["00697'001'0001", "006970010001", "Orden 00697-001-0001"]) {
        assert.deepEqual(pantalla("PARTNER", codigo).ts._computeSyncedOrdersDomain(),
            [["pos_reference", "ilike", "00697-001-0001"]]);
    }
});

// _search_tracking_number saca un "%" de cada punta: tiene que sacar los de la
// caja y no los que tecleó el cajero.
test("«Todo» conserva los comodines en el nº de orden", () => {
    for (const termino of ["012", "%012%"]) {
        const [, , hoja] = pantalla("ALL", termino).ts._computeSyncedOrdersDomain();
        assert.equal(hoja[0], "tracking_number");
        assert.equal(hoja[2].replace(/^%(.*)%$/, "$1"), termino);
        assert.equal(hoja[2], `%${termino}%`);
    }
});

test("Enter con un término corto no consulta y vuelve a la primera página", async () => {
    const {ts, llamadas, avisos} = pantalla("ALL", "012");
    await ts.onSearch({fieldName: "ALL", searchTerm: "."});
    assert.deepEqual(llamadas, []);
    assert.equal(avisos.length, 1);
    assert.equal(ts._state.syncedOrders.currentPage, 1);
});
