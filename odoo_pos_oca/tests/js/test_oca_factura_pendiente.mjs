// Tests del aviso «cobro hecho, factura no emitida» (ticket 3738).
//     node odoo_pos_oca/tests/js/test_oca_factura_pendiente.mjs
// Corre sin Odoo: oca_factura_pendiente.js no tiene dependencias.
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {test} from "node:test";

const fuente = readFileSync(
    new URL("../../static/src/app/oca_factura_pendiente.js", import.meta.url), "utf8"
);
const {ocaFilaFacturaPendiente, ocaMotivoFacturaPendiente} = await import(
    "data:text/javascript;base64," + Buffer.from(fuente).toString("base64")
);

test("encuentra la venta cobrada que quedó sin factura (Atlántico, 04313-001-0004)", () => {
    const res = [
        {id: 1, pos_reference: "Orden 04313-001-0004", account_move: false,
            oca_factura_pendiente: true, oca_factura_error: "Una e-Factura necesita un receptor"},
    ];
    assert.equal(ocaFilaFacturaPendiente(res), res[0]);
});

test("venta facturada o sin la marca: no hay aviso", () => {
    assert.equal(ocaFilaFacturaPendiente([{id: 1, account_move: 5}]), null);
    assert.equal(ocaFilaFacturaPendiente([{id: 1, oca_factura_pendiente: false}]), null);
});

test("resultado vacío, falso o de otra forma no rompe", () => {
    for (const res of [undefined, null, false, [], {}, [null]]) {
        assert.equal(ocaFilaFacturaPendiente(res), null, JSON.stringify(res));
    }
});

test("el motivo sale en una línea y recortado", () => {
    assert.equal(ocaMotivoFacturaPendiente({oca_factura_error: "  falta\n  el RUT  "}), "falta el RUT");
    const largo = ocaMotivoFacturaPendiente({oca_factura_error: "x".repeat(1000)});
    assert.equal(largo.length, 300);
    assert.ok(largo.endsWith("…"));
    assert.equal(ocaMotivoFacturaPendiente({}), "");
    assert.equal(ocaMotivoFacturaPendiente(null), "");
});
