// Ticket 3934: aviso de que una devolución de dos ventas quedó sin factura.
//     node --test pos_forum_refund_scope/tests/js/test_refund_invoice.mjs
// Corre el patch real de pos_store.js con la caja simulada.
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {test} from "node:test";

const leer = (ruta) => readFileSync(new URL(ruta, import.meta.url), "utf8");
const sinImports = (s) => s.replace(/^import[\s\S]*?;\s*$/gm, "").replace(/^export /gm, "");
const codigo = `
class PosStore { async _save_to_server(orders) { this.enviadas = orders; return this.respuesta; } }
const ErrorPopup = {name: "ErrorPopup"};
const _t = (s, ...a) => { let i = 0; return s.replace(/%s/g, () => a[i++]); };
const patch = (destino, extension) => {
    const base = {};
    for (const k of Object.getOwnPropertyNames(extension)) { base[k] = destino[k]; }
    Object.setPrototypeOf(extension, base);
    for (const k of Object.getOwnPropertyNames(extension)) {
        Object.defineProperty(destino, k, {value: extension[k], configurable: true});
    }
};
${sinImports(leer("../../static/src/utils/refund_invoice.js"))}
${sinImports(leer("../../static/src/overrides/pos_store.js"))}
globalThis.PosStore = PosStore;`;
await import("data:text/javascript;base64," + Buffer.from(codigo).toString("base64"));

const RECIBO = "Orden 06445-004-0015";
const orden = (devueltas, toInvoice = true) => ({id: "1", data: {
    name: RECIBO, to_invoice: toInvoice,
    lines: [...devueltas.map((id) => [0, 0, {refunded_orderline_id: id}]), [0, 0, {}]]}});

async function mandar(ordenes, {sinFactura = [RECIBO], options = {}, falla, respuesta} = {}) {
    const caja = new globalThis.PosStore();
    const preguntas = [];
    const avisos = [];
    Object.assign(caja, {
        respuesta: respuesta || [{id: 9}],
        orm: {silent: {call: async (modelo, metodo, args) => {
            preguntas.push([modelo, metodo, args]);
            if (falla) {
                throw new Error("sin conexión");
            }
            return sinFactura;
        }}},
        popup: {add: (tipo, props) => avisos.push(props)},
    });
    const resultado = await caja._save_to_server(ordenes, options);
    return {resultado, preguntas, avisos};
}

test("dos ventas sin factura: un aviso, con el número de la orden", async () => {
    const r = await mandar([orden([11, 21])]);
    assert.deepEqual(r.preguntas, [["pos.order", "forum_devoluciones_sin_factura", [[RECIBO]]]]);
    assert.equal(r.avisos.length, 1);
    assert.ok(r.avisos[0].body.includes(RECIBO));
    assert.match(r.avisos[0].body, /no es un comprobante fiscal/);
    assert.deepEqual(r.resultado, [{id: 9}]);
});

test("reintento: el servidor no devuelve la orden y el aviso sale igual", async () => {
    const r = await mandar([orden([11, 21])], {respuesta: [], options: {printedOrders: true}});
    assert.equal(r.avisos.length, 1);
    assert.deepEqual(r.resultado, []);
});

test("venta común, una línea devuelta o sin pedir factura: ni se pregunta", async () => {
    for (const o of [orden([]), orden([11]), orden([11, 21], false)]) {
        const r = await mandar([o]);
        assert.equal(r.preguntas.length, 0);
        assert.equal(r.avisos.length, 0);
    }
});

test("dos líneas de la misma venta: pregunta y no avisa", async () => {
    const r = await mandar([orden([11, 12])], {sinFactura: []});
    assert.equal(r.preguntas.length, 1);
    assert.equal(r.avisos.length, 0);
});

test("borrador: ni se pregunta", async () => {
    const r = await mandar([orden([11, 21])], {options: {draft: true}});
    assert.equal(r.preguntas.length, 0);
});

test("si no se puede preguntar, la venta sigue", async (t) => {
    t.mock.method(console, "error", () => {});
    const r = await mandar([orden([11, 21])], {falla: true});
    assert.deepEqual(r.resultado, [{id: 9}]);
    assert.equal(r.avisos.length, 0);
});
