// Puntos de lealtad en el ticket: impresión al cobrar y reimpresión (Forum, 2026-11-20).
//     node --test odoo_pos_no_invoice/tests/js/test_puntos_ticket.mjs
// Corre el getter templateProps de receipt_cfe_data.js con Owl y Odoo reemplazados por stubs.
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {test} from "node:test";

const fuente = readFileSync(new URL("../../static/src/js/receipt_cfe_data.js", import.meta.url), "utf8")
    .replace(/^import .*$/gm, "");
const stubs = "const OrderReceipt={prototype:{}};const patch=(t,o)=>{globalThis.__parche=o;};" +
    "const useState=(x)=>x;const onMounted=()=>{};const useService=()=>({});\n";
await import("data:text/javascript;base64," + Buffer.from(stubs + fuente).toString("base64"));
const templateProps = Object.getOwnPropertyDescriptor(globalThis.__parche, "templateProps").get;

const DEL_SERVIDOR = {card_id: 795814, antes: 210, despues: 228, generados: 18, canjeados: 0,
    es_devolucion: false, partner_category_ids: []};
const EN_MEMORIA = [{points: {won: 18, spent: 0, balance: 228, total: 228}}];

function ticket({viva, finalizada, enMemoria = [], servidor = {}, antes}) {
    const order = {name: viva, finalized: finalizada, get_partner: () => null, _forumPuntosAntes: antes,
        getLoyaltyPoints: () => enMemoria, _isRefundOrMixedOrder: () => false,
        get_orderlines: () => [], paymentlines: []};
    const ctx = {
        pos: {get_order: () => order, config: {name: "Shop"}, currency: {name: "UYU"}},
        state: {cfeData: {}, receiptData: null, ocaVoucher: {}, ocaVouchers: [], deductedPoints: []},
        props: {data: {name: "Orden 03256-001-0001", orderlines: [], paymentlines: [],
            _skipAsyncReload: true, legal_data: {}, adenda_data: {}, reprint_loyalty: servidor}},
        env: {services: {}},
    };
    const log = console.log;
    console.log = () => {};
    try {
        return templateProps.call(ctx).data;
    } finally {
        console.log = log;
    }
}

function puntos(data) {
    const p = data.loyaltyStats[0]?.points;
    return p && [data.loyalty_previous_balance, p.won, data.loyalty_current_balance];
}

test("reimprime con otra venta abierta en la caja", () => {
    const d = ticket({viva: "Orden 03256-001-0002", finalizada: false, servidor: DEL_SERVIDOR});
    assert.equal(d.loyalty_visible, true);
    assert.deepEqual(puntos(d), [210, 18, 228]);
});

test("reimprime la misma venta ya cobrada (validación, Shop/1417)", () => {
    const d = ticket({viva: "Orden 03256-001-0001", finalizada: true, servidor: DEL_SERVIDOR});
    assert.equal(d.loyalty_visible, true);
    assert.deepEqual(puntos(d), [210, 18, 228]);
});

test("imprime al cobrar: da lo mismo con o sin datos del servidor", () => {
    const con = ticket({viva: "Orden 03256-001-0001", finalizada: true, enMemoria: EN_MEMORIA, servidor: DEL_SERVIDOR});
    const sin = ticket({viva: "Orden 03256-001-0001", finalizada: true, enMemoria: EN_MEMORIA});
    assert.deepEqual(puntos(con), [210, 18, 228]);
    assert.deepEqual(puntos(sin), puntos(con));
});

test("reimprime una venta sin puntos: no muestra los de la venta en curso", () => {
    const d = ticket({viva: "Orden 03256-001-0002", finalizada: false, enMemoria: EN_MEMORIA});
    assert.equal(d.loyalty_visible, false);
});

test("devolución reimpresa: puntos perdidos y saldo nuevo", () => {
    const d = ticket({viva: "Orden 03256-001-0002", finalizada: false,
        servidor: {...DEL_SERVIDOR, antes: 228, despues: 210, generados: -18, es_devolucion: true}});
    assert.equal(d.loyalty_visible, true);
    assert.equal(d.loyalty_is_refund, true);
    assert.equal(d.points_lost, 18);
    assert.equal(d.loyalty_current_balance, 210);
});

// Ticket 3736 (Aventura Shopping, 08/12/2026): la clienta tenía 447, canjeó 447 y generó 51.
// El ticket salió «Puntos Acumulados 0 · Nuevo Total −396»; lo correcto es 447 y 51.
const CANJE_SERVIDOR = {card_id: 795815, antes: 447, despues: 51, generados: 51, canjeados: 447,
    es_devolucion: false, partner_category_ids: []};
// Después del push el caché ya tiene el saldo nuevo (51).
const CANJE_PUSHEADO = [{couponId: "795815", points: {won: 51, spent: 447, balance: 51, total: 51 + 51 - 447}}];
// Caja sin conexión: el push no terminó y el caché sigue con el saldo anterior (447).
const CANJE_OFFLINE = [{couponId: "795815", points: {won: 51, spent: 447, balance: 447, total: 447 + 51 - 447}}];

function saldos(data) {
    return [data.loyalty_previous_balance, data.loyaltyStats[0]?.points.won,
        data.loyaltyStats[0]?.points.spent, data.loyalty_current_balance];
}

test("3736: canje al cobrar, con el saldo guardado antes del push", () => {
    const d = ticket({viva: "Orden 03256-001-0001", finalizada: true, enMemoria: CANJE_PUSHEADO,
        antes: {795815: 447}});
    assert.deepEqual(saldos(d), [447, 51, 447, 51]);
});

test("3736: canje al cobrar, sin el saldo guardado (orden recargada)", () => {
    const d = ticket({viva: "Orden 03256-001-0001", finalizada: true, enMemoria: CANJE_PUSHEADO});
    assert.deepEqual(saldos(d), [447, 51, 447, 51]);
});

test("3736: canje en caja sin conexión (el push no actualizó el caché)", () => {
    const d = ticket({viva: "Orden 03256-001-0001", finalizada: true, enMemoria: CANJE_OFFLINE,
        antes: {795815: 447}});
    assert.deepEqual(saldos(d), [447, 51, 447, 51]);
});

test("3736: canje reimpreso, desde el servidor", () => {
    const d = ticket({viva: "Orden 03256-001-0002", finalizada: false, servidor: CANJE_SERVIDOR});
    assert.deepEqual(saldos(d), [447, 51, 447, 51]);
});

test("venta sin canje con el saldo guardado: lo mismo que hoy (210 → 228)", () => {
    const d = ticket({viva: "Orden 03256-001-0001", finalizada: true, enMemoria: EN_MEMORIA,
        antes: {795814: 210}});
    assert.deepEqual(puntos(d), [210, 18, 228]);
});

test("3736: caché viejo (compró en otra caja): manda el saldo real que trajo el push", () => {
    // La caja tenía 300 en caché; el servidor tenía 447 y después de la venta 51.
    const d = ticket({viva: "Orden 03256-001-0001", finalizada: true, enMemoria: CANJE_PUSHEADO,
        antes: {795815: 300}});
    assert.deepEqual(saldos(d), [447, 51, 447, 51]);
});

test("tarjeta nueva: acumulados 0 y nuevo total lo generado", () => {
    const d = ticket({viva: "Orden 03256-001-0001", finalizada: true, antes: {"-1": 0},
        enMemoria: [{couponId: "-1", points: {won: 18, spent: 0, balance: 0, total: 18}}]});
    assert.deepEqual(puntos(d), [0, 18, 18]);
});

test("puntos con decimales: sin restos de coma flotante", () => {
    const d = ticket({viva: "Orden 03256-001-0001", finalizada: true, antes: {795814: 10.1},
        enMemoria: [{couponId: "795814", points: {won: 0.2, spent: 0, balance: 10.1, total: 10.3}}]});
    assert.deepEqual(puntos(d), [10.1, 0.2, 10.3]);
});
