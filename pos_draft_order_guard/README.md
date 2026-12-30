# PdV - Protección de órdenes ya cobradas

**Si este control rechaza una orden que quedó en Nuevo, la sesión no se puede cerrar hasta que
soporte la termine.** Eso ya pasa hoy con cualquier orden en Nuevo; ahora además se avisa.

## El problema

Una orden cobrada puede quedar en **Nuevo** si algo falla al marcarla Pagada. Al recargar, la
caja la recibe otra vez y **descarta los productos que no tiene cargados**: aparece vacía o
incompleta. Si se valida así, Odoo borra las líneas guardadas y pone las que llegan (ticket 3934).

Si la orden ya estaba **Pagada**, no borra nada: crea **otra orden con el mismo recibo**.

## Qué hace

Rechaza la orden, y conserva líneas, pago y traslados, sólo si:

1. la guardada **ya está cobrada**: Pagada, Facturada o Contabilizada; o en Nuevo pero ya
   validada; o con pagos aprobados en la terminal por el total;
2. y **falta una línea guardada**, comparando el identificador de cada línea.

Si la guardada ya está Pagada, además tiene que ser **la misma venta**: mismo código de acceso,
transacción o línea. El número de recibo solo no alcanza, porque se repite.

No cuentan como línea que falta los premios, que la caja rehace, ni las líneas sin identificador,
como el descuento de una promoción OCA.

Si la misma venta quedó guardada dos veces y lo que llega está completo en una de las dos, no
rechaza: Odoo la descarta por repetida, como siempre.

En una venta nueva no hace ninguna consulta. Si la caja manda un **borrador** incompleto de una
orden cobrada, no lo guarda y lo deja en el registro del servidor, sin avisar.

## Qué ve la cajera

> Esta venta ya está cobrada y llegó incompleta (Orden 01234-001-0005).
>
> No la cobres de nuevo ni la borres. Avisá a soporte con ese número.
> Podés seguir vendiendo en una orden nueva.

Si el número es de **otra** venta cobrada, dice «no se pudo guardar: ya hay otra cobrada con el
mismo número».

## Qué hace soporte

**Estos pasos escriben en producción.** Van con la autorización de Primate, en el horario que se
acuerde (en Forum, desde las 22:30) y **sacando antes una foto de los datos**: estado, número,
líneas, pagos, traslados, factura y puntos de la clienta.

Primero, mirar la orden en el servidor por su número de recibo.

### A. Está en Nuevo

1. Anotar líneas, pago y traslados. Buscar en el registro `Could not fully process the POS Order`:
   ahí está la causa.
2. Corregir la causa. Después, terminarla desde la consola del servidor:

   ```python
   orden = env["pos.order"].search([("pos_reference", "=", "Orden 01234-001-0005"),
                                    ("state", "=", "draft")])
   orden.ensure_one()
   orden.action_pos_order_paid()
   env.cr.commit()
   ```

3. Comprobar que quedó Pagada, con número y con las mismas líneas, pago y traslados.
4. En la caja, sacar la copia vieja (abajo).
5. Facturarla desde el servidor, si corresponde.

**No usar el botón «Pago» del servidor:** con el Odoo de producción genera **otro traslado**.
Medido: de 1 a 2. Con los pasos de arriba, siguió en 1, no cambiaron los puntos y la sesión se
pudo cerrar.

**No validarla de nuevo desde la caja,** aunque esté completa: también repite el traslado, y en
Forum suma otra vez los puntos de la compra. Pasa igual sin este módulo.

### B. Ya está Pagada

En el servidor no hay nada que hacer: está completa y no frena el cierre. Sólo sacar la copia
vieja de la caja.

### C. El número es de otra venta

La primera quedó en Nuevo y la segunda es una venta buena, que está sólo en esa caja:

1. **No borrar la segunda ni cerrar esa pestaña.**
2. Terminar la primera con los pasos 1 a 3 de A.
3. En la caja, volver a validar la segunda **con el pago que ya tiene**, sin cobrar otra vez. Se
   guarda como otra orden.

### Sacar la copia vieja de la caja

El tacho no aparece si tiene un pago aprobado con tarjeta. En la consola del navegador de esa
caja (F12), y sólo cuando la del servidor ya está Pagada:

```js
orden = posmodel.orders.find((o) => o.name === "Orden 01234-001-0005");
posmodel.removeOrder(orden, false);
```

Este paso se leyó en el código y **no se probó en un navegador**.

## Encontrar las que quedaron en Nuevo

En Órdenes del punto de venta, filtro personalizado: **Estado = Nuevo** y **Cobrada y quedó en
Nuevo = sí**. El campo (`pdog_cobro_sin_terminar`) lo ve sólo el administrador del punto de venta.

Las que ya estaban trabadas **antes de instalar** no tienen la marca. Se protegen igual si tienen
traslados o una tarjeta aprobada por el total. Queda sin protección una en efectivo, en una caja
que mueve el stock al cerrar.

## Límites

- **Vuelve vacía, en efectivo y sin código de acceso:** no hay con qué reconocerla y Odoo crea
  otra, como hoy. Se ven dos órdenes con el mismo recibo, una sin líneas. En una copia de Forum
  había 6 sin código entre 8.470. Avisar a soporte antes de cerrar la sesión.
- **Menos cantidad en una línea:** no se detecta, si la línea sigue estando.
- **Se saca un producto a propósito** de una orden ya cobrada: se rechaza. La plata y el stock ya
  se movieron; corresponde una devolución.
- **La misma orden Pagada que vuelve completa** pero distinta (otro pago, una línea más): Odoo crea
  otra, como hoy. Pasa al reintentar un cobro con promoción OCA.
- No hace que la caja traiga los productos que le faltan.

## Instalar

`-i pos_draft_order_guard`. Agrega una columna sin valor por defecto ni índice. No hace falta
recargar las cajas. Depende sólo de `point_of_sale`.
