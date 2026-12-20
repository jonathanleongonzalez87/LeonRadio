# B2d — Reportes de pauta (contratado vs emitido) y de operación

## Objetivo
Que Producción pueda **exportar a Excel**, para un mes elegido, dos reportes que hoy no existen como archivo: (1) la **constancia de pauta por cliente** (lo contratado vs lo que realmente salió al aire) y (2) la **auditoría de operación** (todo lo que se emitió en el mes: fallas, saltos, interrupciones, fuente y salida). Son solo lectura del historial y de los contratos; no tocan los derechos musicales.

## Frontera con A6b (qué NO se rehace)
A6b ya entregó el panel **«Cumplimiento de pauta»** (`produccion/cumplimiento.py` + `CumplimientoPanel` en `paneles.py`): la vista **en pantalla**, en vivo, del estado de cada compromiso (por empezar / en curso / atrasado / cumplido / vencido), contando «emitido» sobre **toda la vigencia** del compromiso, con caché por `host` y filtro Vigentes/Todos.

B2d **no reimplementa** ese cálculo ni el estado:
- Para los números de ciclo de vida (contratado total, emitido acumulado, faltan, estado) **importa y llama a `cumplimiento.calcular(host, solo_vigentes=False)`** — única fuente de verdad.
- A6b sigue siendo la vista viva en pantalla; B2d agrega lo que falta: **el archivo `.xlsx`**, el agrupado **por cliente**, el **% de cumplimiento**, el **recorte a un mes** (emitido dentro del mes + detalle cronológico de esas emisiones) y la **auditoría de operación** (que A6b no cubre en absoluto).
- Lo único verdaderamente nuevo del cálculo de pauta es **«Emitido en el mes»** (A6b cuenta sobre toda la vigencia, no por mes). Para no duplicar la lógica de atribución de emisiones a compromisos (etiqueta `commitment_id` → ese compromiso; sin etiqueta → cada compromiso vigente de esa cuña dentro de ventana y franja), se **extrae un helper de `cumplimiento.py`** (`emitido_en_rango`) que usan tanto `_computar` (toda la vigencia) como B2d (rango del mes). `comercial.py` y `paneles.py` **no se tocan**.

## Partición recomendada (importante)
B2d, tal como está en el ROADMAP, cubre **dos reportes completos**. B2b —un solo reporte exportable— fue una tarea de 2 puntos entera. Dos reportes con sus consultas por mes, previsualización, export, y pruebas de reconciliación **no caben en un ciclo**. Propongo partir B2d en dos filas y **implementar primero la pauta en esta rama** (`feat/B2d-reportes-pauta`, el nombre ya lo anticipa):

| id | tier | ptos | criterio de cierre |
|---|---|---|---|
| **B2d-1** | B | 2 | Reporte de pauta por cliente (contratado vs emitido) del mes, exportable a `.xlsx`. Incluye el helper `xlsx.py` (builder OOXML de N hojas) y el extract `cumplimiento.emitido_en_rango`. |
| **B2d-2** | B | 1 | Reporte de operación (auditoría de lo emitido) del mes, exportable a `.xlsx`, reutilizando `xlsx.py` de B2d-1. |

Este plan detalla **B2d-1 a nivel de implementación** (el ciclo a hacer ahora) y **B2d-2 a nivel de diseño**. Los criterios de aceptación cubren ambos. Si el dueño prefiere no partir, el plan sirve igual como una sola tarea más grande; la recomendación es partir.

## Diseño

### Datos de origen (esquema real citado)
- **`playlog`** (`core/src/leonradio_core/db.py` líneas 56-77): `started_at` (ISO UTC), `played_ms`, `asset_id`, `kind`, `file_type`, `title`, `artist`, `isrc`, `composer`, `publisher`, `source` (`auto`/`live`/`cart`/`manual`), `output` (`fm`/`stream`/`all`), `commitment_id` (→ `commitments`), `status` (`completed`/`skipped`/`interrupted`/`failed`). Índices `idx_playlog_started`, `idx_playlog_commit`.
- **`commitments`** (entidad `compromiso`): `contrato_id`, `asset_id` (cuña), `plays_required` (contratado), `window_start`/`window_end` (vigencia, UTC), `daypart_start`/`daypart_end` (franja, HH:MM local), `campaign`, `client`/`contract_ref` (solo filas v1). Índice `idx_commitments_contrato`.
- **`contrato`** (A6a): `codigo`, `cliente_id`, `tipo`, `desde`, `hasta`, `valor_cop`. **`cliente`**: `nombre`.
- La resolución compromiso → contrato (`codigo`) → cliente (`nombre`) **ya la hace `cumplimiento.calcular`** y la devuelve en cada fila (`contrato`, `cliente`). B2d la reutiliza; no vuelve a unir tablas para eso.
- Zona de la emisora: `America/Bogota` (UTC-5, sin verano), vía `comercial.zona` / los helpers de `reporte_musical` (`_rango_mes`, `_tz`).

### Módulos nuevos / cambios
1. **`xlsx.py` (nuevo, común de Producción)** — builder OOXML genérico de **N hojas**: `build(sheets: list[Sheet]) -> bytes`, donde `Sheet = (nombre, columnas: list[str], filas: list[list])`. Content-types, `workbook.xml`, rels y estilos se generan **dinámicos** según el nº de hojas. Copia la escritura de celda y el **saneo de XML ya probado** en `reporte_musical` (`_XML_INVALIDO` + `_esc`, que arregló el «.xlsx dañado» por caracteres de control; `_col`, `_celda`, números como `<v>`). Motivo de módulo nuevo y no tocar B2b: `reporte_musical.construir_xlsx` está cableado a 2 hojas fijas y ya está mergeado y probado; migrarlo al helper queda como **deuda**, no en este PR.

2. **`reporte_pauta.py` (nuevo) — B2d-1.** Panel `ReportePautaPanel` (id `produccion.reporte_pauta`, estación `produccion`) + comandos `produccion.rpauta_campo` (recuerda mes/carpeta, `risk="normal"`) y `produccion.rpauta_exportar` (`risk="archivos"`). Reusa de `reporte_musical`: selección de mes por lista (`_meses_recientes`, `_mes_default`, `_mes_efectivo`), selección de carpeta por `ctx._host.places()` (`_carpeta_efectiva`), `_rango_mes`, el patrón de avisos atados al mes (`rep_msg_mes`) y `ctx.safe_path(..., "dir")` + nombre de archivo fijo.
   - `datos(host, mes)` devuelve `{periodo, clientes:[...], emisiones:[...]}`:
     - Base: `cumplimiento.calcular(host, solo_vigentes=False)` → contratado, emitido acumulado, faltan, estado, cuña, franja, contrato, cliente por compromiso.
     - Filtro **del mes**: se queda con los compromisos cuya vigencia **intersecta** el mes (`window_start < fin_mes` y `window_end > ini_mes`, con las marcas UTC del rango).
     - **«Emitido en el mes»**: `cumplimiento.emitido_en_rango(host, coms_del_mes, ini, fin)` (helper extraído; misma atribución que A6b, acotada al rango).
     - **% cumplimiento** = `round(100 * emitido_acumulado / contratado)` (contratado ≥ 1).
     - Detalle cronológico: emisiones `spot` del mes atribuibles a esos compromisos (por `commitment_id`, o por cuña dentro de ventana+franja), con fecha/hora en Bogotá.
   - `.xlsx` con **dos hojas** (`xlsx.build`):
     - **«Pauta por cliente»**: `Cliente · Contrato · Cuña · Franja · Vigencia · Contratado · Emitido en el mes · Emitido acumulado · Faltan · % cumplimiento · Estado`. Orden: Cliente, Contrato, compromiso_id.
     - **«Emisiones del mes»**: `Fecha · Hora · Cliente · Contrato · Cuña · Franja contratada · Estado de emisión`.
   - Nombre de archivo fijo: `pauta-AAAA-MM.xlsx`.

3. **`cumplimiento.py` (cambio mínimo)** — extraer `emitido_en_rango(host, coms, ini_utc, fin_utc) -> dict[compromiso_id, int]` a partir del bloque de consulta+atribución de `_computar` (líneas ~88-114), y hacer que `_computar` lo llame con `[lo, hi]`. **Sin cambio de comportamiento**: las pruebas de A6b deben seguir verdes; el panel y la caché no cambian. Es el único archivo existente que se modifica del cálculo; `comercial.py` y `paneles.py` quedan intactos.

4. **`reporte_operacion.py` (nuevo) — B2d-2.** Panel `ReporteOperacionPanel` (id `produccion.reporte_operacion`) + comandos `produccion.roper_campo` / `produccion.roper_exportar`. Misma selección de mes/carpeta/zona/avisos que la pauta.
   - `datos(host, mes)` lee **todo** el `playlog` del mes (todos los `kind` y todos los `status` — «todo lo que suena se registra», `historial-de-emision.md` §4), una sola consulta por `idx_playlog_started`.
   - `.xlsx` con **dos hojas**:
     - **«Resumen de operación»**: total de eventos; desglose por estado (completadas / saltadas / interrumpidas / fallidas); desglose por tipo (`kind`); horas al aire (Σ `played_ms` de `completed`); % de completadas.
     - **«Registro cronológico»**: `Fecha · Hora · Tipo · Título · Artista/Detalle · Duración · Estado · Salida · Fuente · Cliente/Contrato` (Cliente/Contrato solo si la fila trae `commitment_id`).
   - Nombre de archivo fijo: `operacion-AAAA-MM.xlsx`.

5. **`produccion/__init__.py` (cambio)** — registrar los paneles y comandos nuevos **al final** del `register`, después de B2b, para no chocar con el orden de A6b (mismo criterio que los comentarios existentes del archivo).

### Entidad / migración
**No se agrega ninguna.** B2d es lectura de `contrato`/`cliente`/`compromiso` (A6a) + `playlog`. Lo único que se guarda es estado de UI (mes/carpeta/avisos elegidos), como en B2b.

## Archivos
- **Crear** `core/src/leonradio_core/estaciones/produccion/xlsx.py` — builder OOXML de N hojas (saneo de XML copiado de B2b). *(B2d-1)*
- **Crear** `core/src/leonradio_core/estaciones/produccion/reporte_pauta.py` — datos + panel + export de la pauta por cliente del mes. *(B2d-1)*
- **Crear** `core/src/leonradio_core/estaciones/produccion/reporte_operacion.py` — datos + panel + export de la auditoría de operación. *(B2d-2)*
- **Modificar** `core/src/leonradio_core/estaciones/produccion/cumplimiento.py` — extraer `emitido_en_rango`; `_computar` lo usa. Sin cambio de comportamiento. *(B2d-1)*
- **Modificar** `core/src/leonradio_core/estaciones/produccion/__init__.py` — registrar paneles/comandos nuevos al final. *(B2d-1 y B2d-2)*
- **Crear** `core/tests/test_produccion_reporte_pauta.py` *(B2d-1)*.
- **Crear** `core/tests/test_produccion_reporte_operacion.py` *(B2d-2)*.
- **No tocar:** `comercial.py`, `paneles.py`, `reporte_musical.py` (B2b, ya mergeado).

## Pasos (B2d-1, orden de implementación)
1. **Prueba primero** del extract: `emitido_en_rango` con el rango `[min window, max window]` da exactamente lo mismo que el `_emitido` actual de A6b (y las pruebas de `test_produccion_cumplimiento.py` siguen verdes).
2. Extraer `emitido_en_rango` en `cumplimiento.py` y enganchar `_computar`.
3. `xlsx.py` + su prueba (N hojas, caracteres de control saneados, números como número).
4. `reporte_pauta.datos`: filtro del mes, «emitido en el mes», %, detalle cronológico. Pruebas de reconciliación y de borde de mes.
5. Panel `ReportePautaPanel` + comandos + registro en `__init__.py`. Prueba «no escribe».
6. Suite completa de `core` verde.

## Pruebas (datos inventados, `:memory:`, sin datos personales ni claves)
**B2d-1 (pauta):**
- **Extract sin regresión**: `emitido_en_rango` sobre toda la vigencia == comportamiento previo; toda la suite de A6b verde.
- **Reconciliación «emitido en el mes»**: sembrar cliente/contrato/compromiso + emisiones dentro y fuera del mes (con y sin `commitment_id`); «Emitido en el mes» del reporte == conteo directo al `playlog` acotado al rango; «Emitido acumulado» == `cumplimiento.calcular`.
- **Borde de mes en Bogotá**: emisión a las 23:30 del día 31 cuenta en ese mes; 00:30 del 1 del mes siguiente, no (calca el criterio de B2b).
- **% y faltan**: coherentes con contratado/emitido; contratado=0 no rompe.
- **Agrupado por cliente** y orden estable; compromisos sin contrato (filas v1, `client`) aparecen bajo su cliente de texto.
- **`.xlsx` abre**: las dos hojas existen con los encabezados definidos (parseo del XML de cada hoja, como `test_produccion_reporte_musical`).
- **No escribe**: `datos()` y el dibujo del panel no tocan la base (análogo a `test_panel_cumplimiento_no_escribe`).
- **Mes inválido** → mensaje claro; **sin carpetas** → aviso, sin exportar; **nombre de archivo fijo** `pauta-AAAA-MM.xlsx` dentro de la carpeta permitida (`safe_path`).

**B2d-2 (operación):**
- **Cuenta todo**: emisiones de varios `kind` y todos los `status`; los totales del resumen reconcilian con consultas directas (por estado, por tipo, Σ `played_ms`).
- **Hora de la emisora** en el cronológico (borde de mes Bogotá).
- **Cliente/Contrato** aparece solo cuando la fila trae `commitment_id`.
- **`.xlsx` abre** con las dos hojas y encabezados; **no escribe**; nombre fijo `operacion-AAAA-MM.xlsx`.

## Riesgos
- **Seguridad:** solo lectura; SQL parametrizado (nunca f-strings con datos externos; las marcas `IN (?,…)` se arman solo con nº de parámetros, como en `cumplimiento`/`reporte_musical`). Escritura a disco únicamente vía `ctx.safe_path(ruta, "dir")` a carpetas permitidas y nombre de archivo fijo (sin texto del usuario). Sin dependencia nueva (`.xlsx` a mano con `zipfile`). Sin datos personales en logs ni en el repo; los tests usan nombres y contratos inventados.
- **Rendimiento y costo:** una sola consulta indexada por mes (`idx_playlog_started`); un mes típico de emisora ronda ~decenas de miles de filas de `playlog` → lectura y armado del `.xlsx` en el orden de cientos de ms. La pauta reutiliza la caché de `cumplimiento.calcular`. Si el panel pasa a vista siempre-activa, cachear `datos()` por huella `(MAX(playlog.id), mes)` como ya se anotó para B2b (deuda, no en este PR).
- **UX:** los dos reportes son archivos nuevos (no pisan material del usuario); el nombre es determinístico, así que re-exportar el mismo mes **reemplaza en silencio** el archivo previo (igual que B2b; aceptable, es un archivo que crea la app). Previsualización antes de exportar con los totales clave.
- **Riesgo del extract de `cumplimiento.py`:** es el único cambio sobre código con caché y prueba «no escribe» de A6b; mitigado con la prueba de no-regresión del paso 1. Si se prefiere **no tocar A6b**, la alternativa es duplicar ~15 líneas de atribución en `reporte_pauta.py` (kit: duplicación aceptable antes que abstracción forzada) — menos limpio pero sin riesgo sobre A6b. **[por confirmar]** cuál se prefiere; la recomendación es el extract.

## Decisiones abiertas (requieren confirmación del dueño)
- **[por confirmar] Significado de «por mes» en la pauta.** Recomendado: **no prorratear** el contratado por mes. El reporte muestra el **contratado total** del compromiso + su **vigencia** + **emitido en el mes** + **emitido acumulado**, y el lector ve si el mes es toda la ventana o una parte. El % de cumplimiento se calcula sobre el acumulado, no sobre un prorrateo mensual (que sería ambiguo para campañas que cruzan meses). Si el dueño quiere un «contratado del mes» prorrateado, es otra columna y otra regla a definir.
- **[por confirmar] Alcance de la auditoría de operación.** Recomendado: **todas** las filas del `playlog` del mes (todos los `kind` y `status`), porque el valor de la auditoría son justamente fallas/saltos/interrupciones. Confirmar si quiere excluir algún tipo o limitar a `status != completed`.
- **[por confirmar] `#10`.** El ROADMAP cita «(#10)» como referencia del dueño. No hay un issue/nota con ese número en el repo (`docs/`); el contenido de operación se tomó de `docs/historial-de-emision.md` §«Operación y auditoría» y §Reportes. Si `#10` apunta a algo concreto del dueño, confirmarlo antes de cerrar.
- **[por confirmar] ¿Incluir `valor_cop`/importe en la pauta?** Recomendado **no** en B2d (el foco es contratado-vs-emitido en conteos); queda como posible columna futura.

## Fuera de alcance
- Mapear estos reportes a formatos oficiales de terceros (eso es otra línea, la de ACINPRO/SAYCO en B2c).
- Derechos musicales (ya están en B2b/B2c).
- Alertas antes del vencimiento de pauta (F4, futuro).
- Prorrateo mensual del contratado (ver decisiones abiertas).
- Importes/valores en los reportes (ver decisiones abiertas).
- Migrar `reporte_musical` (B2b) al nuevo `xlsx.py`; estética del Excel (negritas, anchos). → deuda.

## Deuda para los próximos ciclos
(se completa al cerrar)
- Heredada de B2b, aplica también aquí: si el panel pasa a vista siempre-activa, cachear `datos()` por huella `(MAX(playlog.id), mes)`.
- Heredada de B2b: `write_bytes` reemplaza en silencio un reporte del mismo mes (nombre determinístico); si molesta, avisar o versionar.
- Migrar `reporte_musical.construir_xlsx` (B2b) al `xlsx.py` genérico para no tener dos builders OOXML.

### Deuda abierta en la ronda de correcciones de B2d-1 (2026-12-15)
- **[por confirmar dueño]** El acumulado y el estado se calculan «a hoy» (toda la vigencia, vía `cumplimiento.calcular`), no «al cierre del mes». Para esta ronda se arregló solo el **texto** (encabezados «Emitido acumulado (hasta hoy)» / «Estado (hoy)» y la línea «…calculados al dd/mm/aaaa» en el éxito). Si el dueño quiere que una constancia de un mes pasado sea estable, hay que calcular acumulado/estado con `ahora = fin del mes` (parametrizar `calcular`/`emitido_en_rango`), no solo cambiar el texto.
- **[por confirmar dueño]** Si este Excel se entrega al cliente como constancia, ¿la hoja «Emisiones del mes» debería listar solo «Emitida» y dejar saltadas/interrumpidas/fallidas para la auditoría de operación (B2d-2)? En esta ronda se mantienen las 4 clases (decisión tomada), con avisos claros de que «Emitido en el mes» solo cuenta emitidas.
- Tercera hoja «Cómo leerlo» (leyenda de estados + fecha de generación), en vez de la nota al pie de la hoja 1 y las notas en el panel.
- Unificar la atribución de emisiones (`emitido_en_rango` / `_emisiones_mes` de B2d + el conteo de A6b) en un solo generador a futuro; `xlsx.py` sin tope de tamaño del libro.

### Deuda abierta en la ronda de correcciones de B2d-2 (2026-12-16)
- **[por confirmar dueño]** «Horas al aire» suma solo `played_ms` de las emisiones `completed`. Una emisión **«Interrumpida»** salió al aire en parte (tiene `played_ms`), pero **no suma** a «Horas al aire»; hoy la nota del panel lo explica. Si el dueño quiere que las horas incluyan el tiempo parcial de las interrumpidas, hay que sumar su `played_ms` (y aclarar la etiqueta).
- **[por confirmar dueño]** La atribución Cliente/Contrato del cronológico queda **en blanco si el compromiso está archivado**, porque se hereda de `cumplimiento.calcular(solo_vigentes=False)` (que solo trae compromisos vivos). Si se quiere mostrar el cliente/contrato de emisiones etiquetadas contra compromisos ya archivados, hay que resolverlos aparte.
- **Reemplazo silencioso** del reporte del mismo mes (nombre determinístico); `write_bytes` sigue un symlink si lo hubiera. Patrón heredado de B2b/B2d-1; si molesta, avisar/versionar o romper symlinks antes de escribir.
- La **ruta completa** del archivo (incluye el nombre de usuario de Windows) se muestra en el mensaje de éxito. Patrón aceptado (igual que B2b/B2d-1); el reporte se guarda en una carpeta que el usuario eligió.
