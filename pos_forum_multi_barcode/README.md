# POS Forum - Códigos de barra múltiples

Permite cargar códigos de barra adicionales a un producto, además del nativo, y
que el Punto de Venta los encuentre **escaneando con pistola** y **tipeando en
el buscador**.

## Cómo se usa

En la ficha del producto hay una pestaña **Códigos de barra adicionales**. Cada
línea es un código más por el que ese producto se puede encontrar. El campo
*Nota* sirve para dejar asentado de dónde sale el código: proveedor, envase
viejo, etc.

Si el producto tiene **varias variantes**, la pestaña muestra además la columna
*Variante*: cada código pertenece a una variante concreta y hay que elegirla ahí
(también se puede cargar entrando a la variante, donde la columna no aparece
porque ya está implícita). Con una sola variante la columna se oculta y el
código se asigna solo.

El módulo **no tiene menú propio**: los códigos se cargan siempre desde la ficha
del producto.

Los códigos se cargan al abrir la sesión del PDV. Después de agregar uno hay que
**cerrar y volver a abrir la sesión** para que la caja lo tome.

## Reglas

- Un código adicional **no puede repetirse** dentro de la misma compañía, ni
  entre adicionales ni contra el código principal de otro producto.
- La unicidad es **por compañía**, no global: con varias compañías el mismo
  código puede pertenecer a productos distintos.
- El código principal **siempre gana**: un adicional nunca lo pisa.
- Si el producto tiene varias variantes, hay que indicar a cuál pertenece el
  código: no se puede dejar a nivel de plantilla.

## Migración a 18.0 / 19.0

El módulo está partido a propósito para que migrar no sea reescribirlo. **Solo
dos archivos están atados a la versión del PDV**:

| Archivo | Qué hay que hacer en v19 |
|---|---|
| `models/pos_session.py` | Reescribir entero |
| `static/src/js/multi_barcode.js` | Reescribir entero |

Todo lo demás —el modelo `product.barcode.alt`, los enlaces en `product.product`
y `product.template`, la seguridad y los tests del modelo— **no cambia**. Las
vistas solo necesitan `<tree>` → `<list>`.

### Equivalencias entre versiones

| Qué | 17.0 | 18.0 / 19.0 |
|---|---|---|
| Declarar el modelo a cargar | `pos.session._pos_ui_models_to_load()` | `pos.session._load_pos_data_models(config)` |
| Campos y dominio | `_loader_params_<modelo>()` | `_load_pos_data_fields()` / `_load_pos_data_domain()` en el propio modelo |
| Post-proceso del payload | `_pos_data_process(loaded_data)` | ya no existe: el índice se arma en el cliente |
| Índice de escaneo | `PosDB.product_by_barcode` | `pos.models["product.product"].getBy("barcode", x)` |
| Cadena de búsqueda | `PosDB._product_search_string(product)` | getter `searchString` en `product_product.js` |
| Fallback de producto no cargado | `pos.session.find_product_by_barcode()` | `pos.loadNewProducts([domain])` / `ProductScreen.loadProductFromDBDomain()` |

En v19 el enganche es incluso más corto: el getter `searchString` concatena
`display_name`, `barcode` y `default_code`, así que sumar los adicionales ahí
cubre el buscador completo, y `_getProductByBarcode()` cubre el escaneo.

### Por qué no se parchea el buscador

En 17.0 se engancha en `_product_search_string()`, que es lo que arma la cadena
que después indexa el core, **en vez de reemplazar `search_product_in_category()`**.
Reemplazar ese método es lo que hace el módulo de Cybrosys del que salió esta
idea, y trae dos problemas: se pierde el manejo de `;product_tmpl_id:` que usa
el selector de variantes, y la copia queda clavada a la versión del core del día
que se escribió.

## Diferencias con `multi_barcodes_pos` (Cybrosys)

Este módulo nace de ese, pero no comparte código ni modelo de datos. Lo que
cambia:

1. **El índice se deja donde se lee.** El original lo guarda en el `PosStore` y
   lo lee en el `PosDB`, que son objetos distintos: la búsqueda por código
   adicional nunca se ejecuta.
2. **El escaneo con pistola funciona.** El original solo parchea
   `DebugWidget.barcodeScan`, que es el input manual de la ventana de debug,
   visible únicamente en modo desarrollador.
3. **Un solo campo de enlace** (`product_id`), en vez de dos redundantes
   sincronizados con overrides de `create`/`write` que además usan `@api.model`
   en lugar de `@api.model_create_multi`.
4. **Unicidad por compañía**, no global.
5. **Validación contra el código nativo**, que el original no hace.
6. **El One2many no viaja en el loader de `product.product`**, que es lo que el
   original hace y engorda el payload de apertura del PDV.
