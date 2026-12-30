# PdV - Protección de órdenes ya cobradas

> **Límites importantes**
>
> 1. **Una orden que quedó en Nuevo no deja cerrar la sesión** hasta que soporte la termine. Ya era así
>    sin este módulo.
> 2. **Si la cajera la validó sin internet, esa caja no puede cerrar desde su pantalla,** ni ese día ni los
>    siguientes. Ver «D. La caja no puede cerrar».

## El problema

Una orden cobrada puede quedar en **Nuevo** si algo falla al marcarla Pagada. Al recargar, la caja la
recibe otra vez y **descarta los productos que no tiene cargados**: aparece vacía o incompleta. Si se
valida así, Odoo borra las líneas guardadas y pone las que llegan (ticket 3934).

Si la orden ya estaba **Pagada**, no borra nada: crea **otra orden con el mismo recibo**. Y si la cajera
le carga productos nuevos, salen pagados con la plata de la venta anterior.

## Qué hace

Rechaza la orden, y conserva líneas, pago y traslados, sólo si:

1. la guardada **ya está cobrada**: Pagada, Facturada o Contabilizada; o en Nuevo pero ya validada; o con
   pagos aprobados en la terminal por el total;
2. y **falta una línea guardada**, comparando el identificador de cada línea.

Si la guardada ya está Pagada, además tiene que ser **la misma venta**: mismo número de orden en el
servidor, código de acceso, transacción o línea. El número de recibo solo no alcanza, porque se repite.

No cuentan como línea que falta los premios, que la caja rehace, ni las líneas sin identificador, como el
descuento de una promoción OCA.

Si la misma venta quedó guardada dos veces y lo que llega está completo en una de las dos, no rechaza:
Odoo la descarta por repetida, como siempre.

En una venta nueva no hace ninguna consulta. Si la caja manda un **borrador** incompleto de una orden
cobrada, no lo guarda y lo deja en el registro del servidor, sin avisar.

## Qué ve la cajera

| caso | aviso |
|---|---|
| Llega vacía o incompleta | «Esta venta ya está cobrada y llegó incompleta (…)» |
| Trae productos nuevos | «Esta orden ya estaba cobrada de antes (…). Lo que agregaste ahora NO se guardó. Si recién cobraste, con tarjeta o en efectivo, ese cobro ya está hecho: no lo repitas. No entregues la mercadería…» |
| El número es de otra venta cobrada | «Esta venta no se pudo guardar: ya hay otra cobrada con el mismo número (…)» |

Los tres dicen que no la borre, que avise a soporte con ese número y que puede seguir vendiendo en una
orden nueva.

## Qué hace soporte

**Estos pasos escriben en producción.** Van con la autorización de Primate, en el horario que se acuerde
(en Forum, desde las 22:30) y **sacando antes una foto de los datos**: estado, número, líneas, pagos,
traslados, factura y puntos de la clienta.

Primero, mirar la orden en el servidor por su número de recibo. **La orden que quedó en la caja no se
toca ni se usa:** si alguien la valida, se vuelve a rechazar.

### A. Está en Nuevo

1. Anotar líneas, pagos y traslados: puede haber más de uno. Buscar en el registro
   `Could not fully process the POS Order`: ahí está la causa.
2. Corregir la causa. Después, terminarla desde la consola del servidor:

   ```python
   orden = env["pos.order"].search([("pos_reference", "=", "Orden 01234-001-0005"),
                                    ("state", "=", "draft")])
   orden.ensure_one()
   orden.action_pos_order_paid()
   print(orden.state, orden.name, len(orden.lines), orden.payment_ids.mapped("amount"),
         orden.picking_ids.mapped(lambda p: (p.name, p.state)))
   ```

3. **Todavía no se guardó nada.** Comprobar que diga `paid`, que tenga número y las mismas líneas, pagos y
   traslados que se anotaron. Si algo no es lo esperado: `env.cr.rollback()` y frenar.
4. Recién con todo bien: `env.cr.commit()`.
5. Facturarla desde el servidor, si corresponde.

**No usar el botón «Pago» del servidor:** con el Odoo de producción genera **otro traslado**. Con los pasos
de arriba no cambian traslados ni puntos, y la sesión se puede cerrar.

**No validarla de nuevo desde la caja,** aunque esté completa: también repite el traslado, y en Forum suma
otra vez los puntos de la compra. Pasa igual sin este módulo.

### B. Ya está Pagada

En el servidor no hay nada que hacer: está completa y no frena el cierre.

### C. Le cargaron productos nuevos, y quizás cobraron otra vez

1. Anotar de la pantalla de la caja, sin tocarla: productos, cliente, pagos nuevos y autorización.
2. Si la original está en Nuevo, terminarla con los pasos A.
3. Buscar el cobro nuevo. Con OCA: transacción aprobada y sin orden, por fecha y monto. Con otra tarjeta,
   por el comprobante.
4. En una orden **nueva**, cargar los productos y el cliente correcto. La tarjeta que ya se cobró va por
   **POS Manual** con su autorización, sin pasarla otra vez. Se cobra sólo lo que falta.
5. **Anotarlo para el control de tarjetas:** la transacción de OCA original queda aprobada y sin orden,
   porque el pago va como manual. Que nadie la devuelva creyendo que sobró.
6. Comprobar que haya una venta nueva con sus pagos y que la original esté igual que antes.

**Si el número es de otra venta,** la que está en la caja es buena y está sólo ahí: no borrarla ni cerrar
esa pestaña. Terminar la primera con los pasos A y volver a validar la segunda con el pago que ya tiene.

### D. La caja no puede cerrar

Pasa si la validaron **sin internet**. La orden queda pendiente de envío, el servidor la rechaza siempre y
la ventana de cierre avisa **«Offline Orders»** y no sigue. Las ventas siguientes se mandan bien.

**Vuelve en cada sesión:** al abrir la siguiente, la caja la manda otra vez y tampoco deja cerrar.

Antes de cerrar por otro lado, comprobar que **no haya otra venta sin mandar** en esa caja:

1. El número que muestra el ícono de sincronización de la caja es la cantidad de órdenes pendientes.
2. Cada pendiente que el servidor rechazó queda guardada entera en los **adjuntos de la sesión**, con el
   nombre `pos_order_save_<recibo>…json`, y con una actividad. Ahí están sus productos y sus pagos.
3. Tienen que coincidir. Si el ícono muestra más, hay ventas que el servidor no vio: **no seguir**.
4. Abrir el adjunto y mirar si trae productos o pagos que la original no tiene. Si trae, es el caso C.

Con la original ya Pagada, la sesión se puede cerrar **desde la consola del servidor**. El botón de cierre
no aparece mientras la sesión sigue abierta:

```python
sesion = env["pos.session"].browse(ID)
sesion.post_closing_cash_details(EFECTIVO_CONTADO)   # sólo si la caja controla efectivo
sesion.update_closing_control_state_session("Cierre por soporte")
print(sesion.close_session_from_ui(), sesion.state)
```

Todavía no se guardó nada. Tiene que decir `{'successful': True} closed`; si no, `env.cr.rollback()` y frenar.
Recién con eso, `env.cr.commit()`.

- **El efectivo hay que contarlo y pasarlo.** Si se saltea, Odoo toma lo que tenga cargado y registra la
  diferencia.
- Medido con tarjeta. Con efectivo está leído, no probado.
- Esto cierra **ese** día. El pendiente sigue en la caja.

## Encontrar las que quedaron en Nuevo

En Órdenes del punto de venta, filtro personalizado: **Estado = Nuevo** y **Cobrada y quedó en Nuevo =
sí**. El campo (`pdog_cobro_sin_terminar`) lo ve sólo el administrador del punto de venta.

Las que ya estaban trabadas **antes de instalar** no tienen la marca. Se protegen igual si tienen
traslados o una tarjeta aprobada por el total. Queda sin protección una en efectivo, en una caja que mueve
el stock al cerrar.

## Otros límites

- **Pagada en efectivo, sin código de acceso y sin número del servidor:** no hay con qué reconocerla y Odoo
  crea otra, como hoy. Se ven dos órdenes con el mismo recibo. En una copia de Forum había 6 sin código
  entre 8.470.
- **Menos cantidad en una línea:** no se detecta, si la línea sigue estando.
- **Se saca un producto a propósito** de una orden ya cobrada: se rechaza. La plata y el stock ya se
  movieron; corresponde una devolución.
- **La misma orden Pagada que vuelve completa** pero distinta (otro pago, una línea más): Odoo crea otra,
  como hoy. Pasa al reintentar un cobro con promoción OCA.
- No hace que la caja traiga los productos que le faltan.

## Instalar

`-i pos_draft_order_guard`. Agrega una columna sin valor por defecto ni índice. No hace falta recargar las
cajas. Depende sólo de `point_of_sale`.
