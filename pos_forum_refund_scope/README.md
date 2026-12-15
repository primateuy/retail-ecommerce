# POS Forum - Alcance del reembolso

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
  **no** facturadas, que en FORUM no existen.

`_getRefundableDetails` tiene un único uso en todo el código (core y custom), así que el
patch es acotado.

## Limpiar las marcas viejas

El módulo las vuelve inofensivas, pero siguen mostrándose como «Por reembolsar: N» si se
abre esa orden. Para borrarlas:

- **Desde el PDV**: abrir la orden, seleccionar la línea y pulsar `⌫` hasta que la marca
  desaparezca.
- **Desde la consola del navegador**, cuando no se sabe qué orden es:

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
