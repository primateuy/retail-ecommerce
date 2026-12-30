# POS Forum - Alcance del reembolso

> **Límite importante (ticket 3934).** Una devolución de dos ventas que **no se puede facturar** (ver
> abajo cuáles) queda cobrada y **sin factura**. El ticket sale como siempre, sin tipo, serie, número ni
> QR, y **no dice que no es fiscal: puede parecer una factura**. La caja avisa, pero sólo si se recargó.

Corrige el cartel **«Se seleccionaron varias órdenes facturadas»** que corta la
devolución en el PDV sin motivo visible para el cajero.

## El problema

Al pulsar **Reembolso**, `ticket_screen.js::onDoRefund` junta las líneas marcadas con
`_getRefundableDetails(partner)`, que **no filtra por la orden seleccionada**: devuelve
todas las líneas con cantidad a reembolsar > 0, sin orden destino asignada y **del mismo
cliente**, vengan de la orden que vengan. Si entre ellas hay dos órdenes `invoiced`
distintas, el core corta con ese popup.

Esas marcas viven en `pos.toRefundLines`, y `pos_store.js` las guarda en el
`localStorage` del navegador (`TO_REFUND_LINES`) en el `beforeunload`, recargándolas en
`after_load_server_data`. **Sobreviven al cierre del PDV, al cierre de sesión y al
reinicio del equipo.** Sólo se borran al cobrar el reembolso, al borrar la orden destino
o al poner la cantidad en 0.

Se ensucia cuando alguien marca una cantidad en la pantalla de Órdenes y se va sin pulsar
Reembolso: se equivocó de orden, el cliente cambió de idea, o hizo el canje a mano con el
`+/-` en vez de con el flujo de reembolso. Como el cartel «Por reembolsar: N» sólo se ve
abriendo esa orden puntual, el cajero no tiene forma de saber cuál quedó marcada.

En FORUM pega fuerte porque la autofactura deja **prácticamente todas** las órdenes en
`invoiced` —así que el chequeo del core está siempre armado— y porque *Consumidor Final*
concentra una porción grande de las ventas: una marca colgada envenena todas las
devoluciones de ese cliente en esa terminal.

## Qué hace este módulo

Parchea `_getRefundableDetails` para quedarse sólo con los detalles cuyo
`orderBackendId` sea el de la orden seleccionada.

Con eso:

- desaparece el cartel, haya la basura que haya acumulada en el `localStorage`;
- se tapa el caso silencioso: si la orden vieja **no** está en el caché de la pantalla no
  sale ningún cartel y el core crea **dos** órdenes de reembolso, una por cada origen, de
  las que el cajero sólo ve la última;
- no se pierde funcionalidad: el reembolso multi-orden del core sólo opera entre órdenes
  **no** facturadas, que en FORUM no existen;
- y al abrir el PDV se descartan las marcas abandonadas que hayan quedado, así que las
  terminales ya sucias se limpian solas con el deploy (ver más abajo).

`_getRefundableDetails` tiene un único uso en todo el código (core y custom), así que el
patch es acotado.

## Una devolución por compra (ticket 3934)

Desde una devolución abierta se podía volver a tocar **Reembolso**, elegir **otra venta** del mismo
cliente y sumarla. Esa orden devuelve dos facturas y no se puede facturar. Ahora la caja avisa y no
la suma:

> **Una devolución por compra**
> La orden abierta ya tiene la devolución de otra compra. Terminala primero y después hacé la de esta.

- Sumar otro artículo de la **misma** venta, o hacer un cambio, sigue igual.
- El Odoo de 2026 ya no las mezcla: abre otra orden sin decir nada. Con este módulo la cajera ve el
  mismo aviso, una sola vez, en las dos versiones.
- **Hay que recargar la caja.** Una sin recargar las sigue mezclando.

Pruebas, sin navegador:

```sh
CORE=<odoo>/addons/point_of_sale/static/src/app/screens/ticket_screen/ticket_screen.js \
    node --test pos_forum_refund_scope/tests/js/test_refund_origin.mjs
```

### Si igual llegan dos ventas

Puede venir de una caja sin recargar. Antes, el módulo de puntos fallaba y la orden quedaba en
Nuevo, sin número. Ahora queda **Pagada**, con el número de las dos ventas, y con los puntos bien:

- se restan los de todo lo devuelto, una vez;
- los puntos canjeados se devuelven una sola vez por venta (campo `check`, el que ya usaba el módulo
  de puntos).

Con una sola venta de origen no cambia nada.

### La factura, con dos facturas de origen

Sale **un solo comprobante por la diferencia**, con las devoluciones en negativo, igual que con una sola
venta. Con total cero también. Las dos facturas quedan nombradas en la referencia y en «facturas
devueltas», que sale en el PDF de Odoo. No van en el CFE; con una sola venta tampoco.

**No se factura si:**

- el total es a favor del cliente: una nota de crédito lleva una sola factura de origen;
- una de las facturas es de otra empresa, otra moneda u otro cliente (se compara el cliente comercial de
  cada factura con el de la orden);
- son de tipos distintos, **e-Factura con e-Ticket**, o una no tiene tipo. Se compara el código de DGI
  (`dgi_cfe_type`).

En esos casos la caja no la intenta, porque un error desharía la venta ya cobrada. La orden queda Pagada,
con el motivo en **Notas internas**, y la caja muestra:

> **Venta guardada: la factura NO se emitió**
> La Orden 01234-001-0005 devuelve dos compras facturadas y no se puede facturar desde la caja. No la
> vuelvas a cobrar. El ticket que sale no es un comprobante fiscal. Avisá a administración con ese
> número.

La nota se borra sola cuando la orden recibe su factura, y no pasa a la factura. Lo que haya escrito la
tienda en esas notas queda.

**Cómo listarlas:** en Órdenes del punto de venta, filtro personalizado **Notas internas contiene
«SIN FACTURA»** y **Factura no está establecida**.

Límites:

- Con dos facturas se pierde el enlace en la ficha de la factura original («factura revertida»), porque
  admite una sola. Sí quedan nombradas en la referencia y en «facturas devueltas».
- Pedir a mano una que no se puede muestra el motivo y no factura.
- Si la factura falla por otra causa (un dato del cliente, el diario), pasa lo mismo que con una sola
  venta: con un cobro OCA la venta queda Pagada y la caja avisa; con otro medio, no se guarda y la caja
  muestra el error.
- En programas que dan puntos «por orden» se mira una sola de las dos ventas. El de Forum es por
  importe.

## Limpiar las marcas viejas

Las marcas que ya quedaron colgadas **se borran solas**: el módulo las descarta al abrir el
PDV (`pos_store.js::after_load_server_data`) y persiste el resultado.

Esto importa porque **esas marcas no están en la base**: viven en el `localStorage` del
navegador de cada caja. No se pueden borrar desde el servidor, ni por XML-RPC, ni desde la
consola de otra máquina — abrir el PDV desde otra PC mira otro `localStorage`. Desplegar
este módulo es la única vía remota, justamente porque es código que sale del servidor y
corre en el navegador de la caja. Alcanza con que la cajera abra el PDV como todos los días.

Se borra **sólo lo que no tiene orden destino asignada**, que es exactamente la marca
abandonada. En cuanto el cajero pulsa Reembolso, `onDoRefund` le asigna el
`destinationOrderUid`, y a partir de ahí la entrada la necesitan `set_quantity` (para topear
la cantidad a devolver), `removeOrder` y `_after_flush_orders`: esas no se tocan.

Efecto lateral buscado: una cantidad marcada y no confirmada ya no sobrevive a un reinicio
del PDV. Es la semántica correcta — es estado de pantalla, no un dato del negocio.

### A mano, si hace falta destrabar una caja antes del deploy

- **Desde el PDV**: abrir la orden, seleccionar la línea y pulsar `⌫` hasta que la marca
  desaparezca.
- **Desde la consola del navegador de esa PC** (F12), cuando no se sabe qué orden es:

  ```js
  posmodel.toRefundLines                       // lista las pendientes (ver orderBackendId)
  Object.keys(posmodel.toRefundLines)
      .forEach((k) => delete posmodel.toRefundLines[k]);
  ```

  y cerrar la pestaña: el borrado se persiste solo en el `beforeunload`. Esto no toca las
  órdenes sin sincronizar, a diferencia de vaciar el `localStorage` entero.

## Verificado

Replicado y corregido el 15/12/2026 sobre una copia de la base de FORUM:

| Caso | Resultado sin el módulo |
|---|---|
| Devolver una orden de canje (−1 / +1) con el navegador limpio | funciona: el canje **no** es la causa |
| Marcar una línea de otra orden del mismo cliente, salir sin reembolsar, y después devolver el canje | **el cartel** |
| Marcar y recargar el PDV entero | la marca vuelve desde el `localStorage` |
| Abrir la orden culpable, seleccionar la línea y pulsar `⌫` | se destraba |
