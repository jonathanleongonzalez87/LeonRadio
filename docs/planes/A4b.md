# A4b — Programación: generador de la cola de la Emisión desde la parrilla

Estación: Programación · rama `feat/A4b-generador` · depende de A4d-1 y A4d-2 (hechas; el bloque de música `canciones[]` ya está en `main`, migración 16) · 1 pt, un solo PR (corte natural opcional en «Pasos»).
Sin BLOQUEO: corre local en el PC de la emisora (Windows, SQLite, sin hosting, cron ni dominio; zona `America/Bogota` de `station.json`). Sin claves ni material del usuario. `git fetch` + `git log origin/main` (2026-12-08): último merge `38cacab` (PR #68); A4a, A4c-1/2/3, A4d-1 y A4d-2 figuran `hecho` en el ROADMAP. Base de pruebas: la de `CLAUDE.md` (760 + 1 omitida); se actualiza al cerrar.

Deuda heredada que entra aquí: de A4 (criterios 15–21, ahora reescritos), de A4d-1 («A4b lee `comportamiento`, no `tipo`, si hay `momento_id`»; `marcador` y `nota` comparten `tipo='mencion'`), de A4d-2 («llamar `resolver_musica` una vez por reloj y hora; respetar `pieza_id` del Top; llenar el bloque con la duración REAL, una canción a la vez») y de A4c-3 («`celda_en` devuelve el reloj efectivo de la hora y `programa_id`; un programa puede traer reloj»).

## Objetivo
Que el operador pida «propón la cola» para la próxima hora (o para 1–4 horas desde el día y la hora que elija), vea la lista de canciones y demás ficheros que saldría con su duración total frente a la del espacio, y solo con el botón «Agregar al final de Emisión» esa lista se suma al final de lo que ya está en la cola, sin tocar lo que suena ni lo que ya espera.

## Criterios de aceptación
Todas las pruebas con `Host(":memory:")` o `tmp_path`, datos inventados («Reloj Rock Uno», «Artista Uno», «Pieza 001»…), `Playout` sobre `NullOutput` (nada suena), sin red. Comando: `cd core` y `C:\Users\leont\.venvs\leonradio\Scripts\python -m pytest -q`.

Función pura `generador.proponer(host, cuando, horas=1, semilla=None) -> dict`
- [ ] 1. **Pureza.** `proponer` no escribe: `host.db.total_changes` igual antes y después, ninguna llamada a `playout.add*` (se prueba con un `Playout` espía), y `host.state` sin cambios. Devuelve `{"semilla", "generado", "inicio", "fin", "horas": [{"inicio", "fin", "celda", "planeado_s", "real_s", "filas"}], "avisos": [str], "items": [fichero], "planeado_s", "real_s"}`. `filas` = lo que se muestra (incluye los espacios que no entran a la cola); `items` = solo lo que se cargaría, ficheros de `engine/files.py` (`audio_file`, `event_file("marker", …)`, `other_file("note", …)`).
- [ ] 2. **Qué horas.** `cuando` se redondea **hacia arriba a la hora en punto** en hora de Bogotá (08:15 → 09:00; 09:00:00 exacto → 09:00; un `cuando` UTC da lo mismo que su hora local equivalente); `horas` se valida 1–4 (`ValueError` «elige entre 1 y 4 horas» fuera de rango, `bool` o no entero). Cada hora se resuelve con `parrilla.celda_en` (una vez por hora, sin escribir).
- [ ] 3. **Determinismo.** Con la misma `semilla` y la misma base, dos llamadas devuelven la misma lista (mismos `id` de pieza en el mismo orden); con semillas distintas cambian las piezas (20 piezas sintéticas, reloj de 8 espacios). `semilla=None` genera una (entero de 32 bits) y la **devuelve** en `semilla`: llamar otra vez con ella reproduce la propuesta. Los candidatos se leen `ORDER BY id` (sin ese orden la semilla no reproduce).
- [ ] 4. **Comportamiento por espacio** (si el espacio trae `momento_id` manda `momentos.comportamiento`, nunca `tipo`; sin momento se usa `tipo`):
  - música → ver criterios 5–7;
  - `biblioteca` (o `tipo` jingle/pisador/separador) → una pieza activa con `kind` = el `kind` del momento (o el del tipo), `duration_ms > 0`;
  - `hueco` (tanda) → `event_file("marker", "Inicio de tanda comercial", duracion_obj_s=…, momento_id=…)`, sin audio (el título es el de la plantilla `marca-tanda`; un hueco de otro momento se titula «Hueco: <momento>»);
  - `nota` (y `tipo='mencion'` sin momento) → `other_file("note", <etiqueta del espacio o nombre del momento>, duracion_obj_s=…, momento_id=…)`;
  - `marcador` (apertura/cierre de programa) → **no entra en `items`** (decisión de A4d-1: no genera audio ni nota) pero sí figura en `filas` con `en_cola=False` y suma a `planeado_s`.
- [ ] 5. **Bloque de música con duración real.** Un espacio de música llama a `formulas.resolver_musica(reloj_plano)` **una vez por reloj y por hora** y llena su bloque canción por canción con la lista `canciones[]` del espacio (categoría o `pieza_id` del Top por canción). Agrega canciones mientras la suma real no alcance `duracion_obj_s` y **se detiene en la que deje la suma más cerca del objetivo** (no agrega una canción si el exceso que produciría es mayor que el faltante actual); siempre al menos una; tope de 40 canciones por espacio. No recorta ni mezcla piezas. Casos: 50:00 con canciones de 3:50 → 13 canciones (49:50), no 12 ni 14; 3:00 con una canción de 3:30 → una canción; espacio sin duración → una canción.
- [ ] 6. **Fórmulas y Top.** Con fórmula de patrón «1 y 1» (A, B) las canciones del bloque alternan A, B, A, B filtrando con `dimensiones.condicion_sql` de los criterios de cada categoría (categoría sin criterios = toda la música); si el bloque pide más canciones que la lista estimada, el patrón continúa cíclicamente. Con Top regresivo de 5 y un bloque de 5 sale la posición 5, 4, 3, 2, 1 con **la pieza del ranking** (se respeta `pieza_id`, no se vuelve a elegir por categoría); si la pieza del ranking está archivada o ya no es música activa, esa posición se omite con aviso «la posición 4 del ranking «X» no tiene una canción disponible»; si el bloque necesita más canciones que posiciones, **se detiene** con aviso «el Top cubre solo 5 de las N canciones de este espacio» (nunca repite ni rellena en silencio). Un espacio con categoría propia manda sobre la fórmula (ya lo resuelve `resolver_musica`).
- [ ] 7. **Sin candidatas: no se relaja el filtro.** Si ninguna pieza cumple (p. ej. categoría «90s» sin piezas) el espacio no genera nada y el aviso dice «sin piezas para música «Clásicos» (espacio 3 del reloj «Reloj Rock Uno»)». Con un momento **protegido** sin piezas, en lugar de omitirlo se emite un `marker` «FALTA: <momento> (sin piezas)» con `protegido=True` en su posición y el aviso va primero en la lista de avisos (la posición garantizada no se pierde sin que el operador lo vea).
- [ ] 8. **Sin repetir dentro de la propuesta.** Ninguna pieza (`id`) aparece dos veces en el mismo `proponer` mientras queden candidatas distintas en ese filtro (se cuenta entre horas). Si el filtro tiene menos candidatas que lugares, el sobrante se omite con aviso (nunca se repite). Eso es todo lo «anti-repetición» de A4b; la separación artista/título y la comparación con el historial y la cola actual son A5.
- [ ] 9. **Protegidos.** Un espacio con momento `protegido=1` conserva su posición exacta en la lista (el generador no reordena nada: el orden es el de `reloj_slot.orden`), no se recorta, y su fichero lleva `protegido=True` (clave nueva del fichero, ignorada por el motor; A5 y A7 la leerán). Prueba: reloj con [música, cuña protegida, música, tanda] → la cuña es el segundo fichero en orden y trae `protegido=True`.
- [ ] 10. **Sin celda / casos raros** (nunca lanzan excepción ni cortan las demás horas): hora sin celda → esa hora con `filas == []` y aviso «no hay reloj ni programa para sáb 09:00»; celda con reloj archivado o sin espacios → aviso «el reloj «X» no tiene espacios» y sigue; celda de **programa sin reloj** → un `marker` «Programa: <nombre> (HH:MM–HH:MM)» **una vez por bloque** (en la hora en que empieza, o en la primera hora de la propuesta si el bloque ya había empezado) y un aviso «el contenido de «<programa>» lo pone su escaleta»; programa **con** reloj efectivo → ese marcador más los ficheros del reloj de esa hora; programa archivado → aviso «el programa de esta hora está archivado»; propuesta completa sin ningún fichero → `items == []` y aviso general «no hay nada que proponer», y el botón de agregar no aparece.
- [ ] 11. **Duraciones.** Por hora: `planeado_s` = suma de `duracion_obj_s` de sus espacios; `real_s` = suma de `duration_ms/1000` de los ficheros de audio. Son informativos; el generador no rellena ni recorta hasta 3600 s. Aviso cuando `|real_s − planeado_s| > 10 %` de `planeado_s` («la hora de las 09:00 queda en 52:40 de 60:00») y cuando `planeado_s` de la hora ≠ 3600 s.
- [ ] 12. **Privacidad y rutas.** `filas` y todo lo que va a `host.state` o a un `ctx.state` trae solo `{tipo, titulo, artista, duracion_s, en_cola, espacio, hora}`: **ninguna** ruta (`path`) ni clave de archivo. Los ficheros completos (con `path`, que el motor necesita) viven **solo en el servidor**. Prueba con piezas cuyo `path` contiene «C:\\» y `.mp3`: `json.dumps(host.state)` no contiene ninguno.
- [ ] 13. **Rendimiento.** 10 000 piezas activas sintéticas, reloj de 20 espacios (con fórmula de 2 categorías), `horas=4`: `proponer` < 200 ms medido en la prueba; **a lo sumo una consulta de candidatas por combinación distinta** (`kind` + categoría) en toda la llamada (se cuenta con un espía de `host.db.execute`), y la consulta trae solo `id` (los datos completos de las piezas elegidas se leen en **una** consulta `IN (…)` al final; nunca `SELECT *` de las 10 000).

Comandos y Emisión
- [ ] 14. **Comandos** (prefijo `generador.`, para no mezclarse con `test_riesgo_de_comandos` de `parrilla.*`): `generador.campo` (`normal`; guarda día/hora/horas del formulario), `generador.proponer` (`normal`: solo calcula), `generador.descartar` (`normal`), `generador.cargar` (**`emision`**). Una prueba recorre los comandos que empiezan por `generador.` y exige exactamente ese reparto de `risk`. `host.command_risk["generador.cargar"] == "emision"`.
- [ ] 15. **`generador.proponer {dia?, hora?, horas?}`**: calcula con `proponer`, guarda la propuesta **completa en el servidor** (un solo lugar en memoria, `{generado, items, avisos, fin}`; una a la vez) y deja en `host.state["generador.propuesta"]` solo el resumen del criterio 12 más `avisos`, `semilla` y totales. Un nuevo «Proponer» reemplaza la anterior (y le pone otra semilla). Rechaza con 400 y mensaje: una hora de inicio anterior al inicio de la hora actual («esa hora ya pasó: elige la actual o una posterior»), día fuera de los próximos 7 días, `horas` fuera de 1–4.
- [ ] 16. **`generador.cargar`** agrega la propuesta guardada **al final** de la lista «emision» con `Playout.add_many("emision", items)` (método nuevo: una sola toma de `engine.lock`, un `_prefetch(force=True)` y un `_publish()` para todo el lote; valida todos los ficheros **antes** de insertar: todo o nada; copia cada fichero con `files.copy_of` para uids nuevos; tope de 400 ficheros). No vacía la cola, no cambia el fichero que suena, no inicia ni pausa la reproducción y devuelve `{agregados: k}`. Después descarta la propuesta y limpia `generador.propuesta` (un segundo clic: `ValueError("no hay propuesta: genera una")`). Rechaza: propuesta de hace más de 30 min («la propuesta es vieja: genérala otra vez»); propuesta cuya **última hora ya terminó** («la propuesta es de una hora que ya pasó»); `host.playout is None` («la emisión no está disponible»). Prueba con `Playout` sobre `NullOutput` y la cola con N ficheros y uno sonando: queda con N + k, los N primeros idénticos (mismos `uid`, mismo orden), `playing` y el `now` iguales que antes; con la cola vacía y en pausa: queda con k y **sigue en pausa**.
- [ ] 17. **Nunca reemplaza.** No existe en esta tarea ningún comando que vacíe, reordene o quite: `grep -n "clear\|remove\|move" core/src/leonradio_core/estaciones/programacion/generador.py` no encuentra llamadas al `Playout`; `add_many` no llama a `clear`.
- [ ] 18. **Errores en 400 con mensaje** (nunca «500»; sin SQL, rutas ni stack): vía HTTP `POST /api/commands/generador.cargar` sin propuesta devuelve 400 con «no hay propuesta: genera una». `created_by` no aplica (no escribe entidades).

Panel
- [ ] 19. **Panel «Generar cola»** (`programacion.generador`, estación Programación, archivo nuevo `panel_generador.py`; mismo patrón que `panel_metadatos`): `draw` sin excepción con (a) sin propuesta, (b) propuesta de 1 hora con avisos, (c) propuesta de 4 horas con una hora sin celda, (d) error de lectura (mensaje genérico, sin texto técnico). Contenido: selectores «Día» (hoy + 6 días, «lun 14/12»), «Hora» (00:00–23:00; por omisión la siguiente hora en punto) y «Horas» (1–4); botón «Proponer»; con propuesta: una tabla por hora (`Hora/Espacio · Tipo · Título · Artista · Duración`; los marcadores y huecos en gris y los `en_cola=False` rotulados «no entra en la cola»), debajo de cada hora «Propuesto 58:40 de 60:00 (−1:20)» (tono `warn` si difiere más de 10 %), el total, los avisos en `warn` (los protegidos faltantes primero), «Otra propuesta» (nueva semilla), «Descartar» y **«Agregar al final de Emisión»** (solo si hay ficheros). Línea gris fija: «Solo propone: no suena nada hasta que la agregues, y se suma al final de lo que ya está en la lista.». Estado vacío: «Elige el día y la hora y pulsa «Proponer»; verás la lista antes de agregar nada.». Sin campos de texto libre (solo selects y botones, por la regla del redibujado). El árbol no contiene «Jonathan», rutas ni `path`.
- [ ] 20. **Marca y textos**: isotipo y paleta del manual (usa los mismos `ui.*` que el resto), español con tildes, sin «Jonathan León».

Documentación y sistema
- [ ] 21. `docs/entidades.md`: la fila **Reloj / Parrilla / Franja** (y las de Momento/Fórmula/Ranking) agregan «lo lee A4b (existe)»; `docs/arquitectura.md`: la nota «Hueco de tanda» pasa de «A4b lo emitirá» a «A4b lo emite» y se agrega un párrafo «Generador (A4b)» (qué propone, cómo llena el bloque con la duración real, protegidos, qué NO hace: rotación A5, tandas A7, menciones A4d-3); `CLAUDE.md`: cifra nueva de pruebas.
- [ ] 22. `pytest -q` pasa entero (las existentes sin tocar, salvo si `test_entidades_declaradas_estan_en_docs` exige la fila). `python -I -c "import leonradio_core.db"` y `python -I -c "import leonradio_core.sdk"` siguen funcionando (`generador` importa `parrilla`/`formulas` dentro de `register`, patrón de la estación). `node scripts/avance.mjs` no se rompe. Sin dependencias nuevas.

## Diseño

### Decisiones de comportamiento
- **Propone, no carga.** Cargar es un segundo paso explícito (`generador.cargar`, `risk="emision"`), siempre **al final** de la cola. Una propuesta no sobrevive a un reinicio del servidor ni a 30 minutos.
- **Qué horas genera.** Un rango: **día + hora de inicio + 1–4 horas** (por omisión la próxima hora en punto y 1 hora). Es lo que cabe en una vista previa legible (4 h ≈ 60–100 renglones) y en una carga razonable. Una sola propuesta a la vez.
- **Cada hora arranca el patrón desde cero** (`offset=0`): es el criterio ya decidido en A4d-2 para que el reloj se repita igual. Continuarlo entre horas queda como decisión del dueño (abajo).
- **La duración real manda en el bloque, la estimación solo guía** (contrato de A4d-2): la lista `canciones[]` dice qué categoría o posición toca en cada canción; el generador agrega canciones hasta quedar lo más cerca posible de `duracion_obj_s`.
- **Sin cuña, sin truco**: no se relaja ningún filtro, no se rellena un Top, no se repite una canción para completar tiempo. Cada hueco que no se pudo llenar sale como aviso con el nombre del espacio.
- **Qué se hace con cada comportamiento**: ver criterio 4. `marcador` solo se muestra (no entra a la cola), `hueco` y programa sin reloj entran como `marker`, `nota` como nota, `biblioteca` como pieza.
- **Aleatoriedad**: `random.Random(semilla)` único por propuesta, consumido en el orden hora → espacio → canción. Candidatos por `ORDER BY id`. Elección por muestreo con rechazo (máx. 8 intentos) y, si no hay suerte, lista filtrada de los no usados: mismo resultado por semilla y sin O(n) por pieza.

### Módulo `programacion/generador.py` (nuevo)
```python
MAX_HORAS = 4; MAX_CANCIONES_ESPACIO = 40; VENCE_S = 30 * 60; MAX_FICHEROS = 400

def proponer(host, cuando, horas=1, semilla=None) -> dict          # puro (criterios 1–13)
def register(host) -> None                                          # comandos generador.* (criterio 14)
```
Flujo de `proponer`:
1. `inicio = ceil_a_la_hora(cuando local)`; `horas` validado.
2. Se lee **una vez** (con `parrilla.todas`): `momento` (por id, incluidos archivados), `categoria` y `categoria_criterio` (`parrilla.criterios_de`), y por cada `reloj_id` distinto que aparezca: sus espacios activos y `formulas.reloj_plano` (caché por `reloj_id`; el reloj plano y `resolver_musica` se calculan una vez por reloj y hora).
3. Por cada hora: `celda_en` → reloj efectivo (`celda["reloj_id"]`) o programa; avisos de los casos del criterio 10; por cada espacio, en orden `(orden, id)`, la función `_espacio(...)` devuelve `filas` y `items` según criterio 4.
4. **Candidatos**: `_candidatas(kind, criterios)` ejecuta `SELECT id FROM assets WHERE status='active' AND kind=? AND duration_ms>0 [AND <condicion_sql>] ORDER BY id`, cacheada en un dict por `(kind, tuple(criterios))` dentro de la llamada. `kind='music'` para música; para `biblioteca` sale del momento (o del tipo). Los nombres de columna salen solo de `dimensiones.condicion_sql`; todo valor va por `?`.
5. **Datos de las elegidas**: una consulta final `SELECT id, kind, title, artist, duration_ms, path, intro_ms, outro_ms FROM assets WHERE id IN (…)` (≤ ~400 ids) → `files.audio_file(row)` (conserva `intro_ms/outro_ms` para el *crossfade* existente). Las duraciones que necesita el criterio 5 mientras se elige el bloque salen de una segunda lectura barata (`id, duration_ms` de las candidatas **elegidas hasta ahora**) o, más simple, de incluir `duration_ms` en la consulta de candidatas (dos enteros por fila: 10 000 filas siguen < 30 ms; el criterio 13 lo vigila). El desarrollador elige la más simple que pase el criterio 13.
6. El fichero de música/biblioteca de un momento protegido lleva `protegido=True`; todo fichero lleva además `hora` (ISO de la hora a la que pertenece) en un dict `meta` interno **solo del servidor** para poder resumirlo; no se manda al navegador.

### Estado en el servidor
Un único `dict` en el cierre de `register` (no en `host.state`, que es público para la interfaz): `{"generado": ts, "items": [...], "fin": datetime, "avisos": [...]}`. Se vacía al cargar, al descartar y al proponer otra. Lo que sí va a `host.state` es el resumen sin rutas (criterio 12) y el borrador del formulario (`generador.borrador = {dia, hora, horas}`).

### Cómo llega Programación al `Playout`
`sdk.Host` no tiene `playout`. Se agrega `self.playout = None` en `Host.__init__` y `host.playout = playout` en `builtin.register` (una línea cada una; **toca el núcleo**, lo revisa Producción/Dirección en el PR). `Playout.add_many(target, items)` es un método **nuevo** que no altera `add`. El servidor llama `builtin.register` antes de `estaciones.register_all`, así que el atributo ya existe cuando se registran los comandos; se resuelve igual en tiempo de ejecución (`host.playout` al llamar, nunca al registrar).

### Comandos
| comando | risk | qué hace |
|---|---|---|
| `generador.campo {clave, valor}` | normal | guarda `dia`/`hora`/`horas` del formulario en `generador.borrador` (valida contra las opciones) |
| `generador.proponer {dia?, hora?, horas?}` | normal | calcula y guarda la propuesta (servidor) + resumen (estado); no toca la Emisión ni la base |
| `generador.descartar` | normal | vacía la propuesta y el resumen |
| `generador.cargar` | **emision** | `Playout.add_many("emision", items)` al final; descarta la propuesta |

### Panel (`programacion/panel_generador.py`, nuevo)
Panel propio y no pestaña de «Parrilla»: ya tiene siete pestañas (riesgo de ancho anotado en A4d-2), el estado de la vista previa es independiente del borrador de las entidades y `panel_parrilla.py` ya pasa de 640 líneas. Sigue el precedente de `panel_metadatos` (`sdk.register_editor(...)` en `programacion/__init__.py`). Solo selects y botones: sin campo de texto, así que el redibujado cada ~1 s no lo destruye. Lee de `ctx.state`; no consulta la base salvo el listado de relojes para el nombre en el título de cada hora, que viene ya en el resumen.

## Archivos
Crear:
- `core/src/leonradio_core/estaciones/programacion/generador.py` — `proponer`, estado de la propuesta, comandos `generador.*`.
- `core/src/leonradio_core/estaciones/programacion/panel_generador.py` — panel «Generar cola».
- `core/tests/test_parrilla_generador.py` — criterios 1–20.

Modificar:
- `core/src/leonradio_core/engine/playout.py` — **toca el núcleo/Al Aire**: método nuevo `add_many`.
- `core/src/leonradio_core/sdk.py` — **núcleo**: `Host.playout = None`.
- `core/src/leonradio_core/builtin/__init__.py` — **núcleo**: `host.playout = playout` en `register`.
- `core/src/leonradio_core/estaciones/programacion/__init__.py` — `generador.register(host)` y el panel (import tardío, como los demás).
- `docs/entidades.md`, `docs/arquitectura.md`, `CLAUDE.md` — criterio 21.

No se tocan: migraciones (**sin m17**: no hay datos nuevos), `entidades.py`, `parrilla.py`, `formulas.py`, `rankings.py`, `engine/files.py`, `ui/src/js/*`, el panel «Parrilla», `playlog.py`, tablas de otras estaciones. Si el desarrollador cree que hace falta un helper en `parrilla.py`/`formulas.py`, lo agrega **solo si es una función pura nueva** y lo anota en el PR.

## Pasos
1. Pruebas primero (rojo) de `proponer`: pureza (`total_changes`), redondeo y UTC, determinismo y semilla devuelta, comportamientos del criterio 4, bloque con duración real (50:00 → 13 de 3:50; 3:00 con 3:30), patrón «1 y 1» y Top (omisión, archivada, más canciones que posiciones), sin candidatas, protegido faltante, sin repetir, programa sin/con reloj, sin celda, reloj archivado, resumen sin rutas, rendimiento de 10 000 piezas.
2. `generador.proponer` hasta que pasen. **Corte natural**: si el ciclo se alarga, aquí se cierra A4b-1 («motor sin Emisión») y el resto va en otro PR; no se prevé partir de antemano.
3. `Playout.add_many`, `Host.playout`, `host.playout = playout`; pruebas de `add_many` (todo o nada con un fichero inválido a mitad, N + k, `playing` y `now` intactos, cola vacía en pausa sigue en pausa) con `NullOutput` como `test_playout.py` (`plain_host()`); además un `marker` y una `note` del lote atraviesan el motor sin bloquearlo (`run(playout, …)`).
4. Comandos `generador.*` (campo, proponer, descartar, cargar), estado en servidor, caducidad 30 min, hora vencida; prueba HTTP del 400.
5. `panel_generador.py` y su prueba de `draw`.
6. Docs, `pytest -q`, verificación con datos reales (abajo).

## Pruebas
Unitarias en `test_parrilla_generador.py`, con piezas sintéticas insertadas en `assets` (como `insert()` de `test_playout.py`), parrilla/relojes/momentos/fórmulas armados con los comandos de la estación y la hora fijada pasando `cuando` explícito (nunca el reloj del equipo). Casos borde obligatorios: `cuando` 09:00 exacto y 08:15; hora UTC; 1 y 4 horas; `horas=0` y `5`; día sin celda; reloj sin espacios; programa archivado; pieza única para dos espacios; Top con posición vacía y con pieza archivada; categoría sin piezas; protegido sin piezas; hueco de otro momento; `marcador` fuera de la cola; espacio de 50:00 con duraciones reales variadas; propuesta vieja (30 min, con `time` simulado) y de hora pasada; doble clic en «Agregar»; `Playout` con cola previa.

Verificación con datos reales (la hace QA o el dueño; **nunca** sobre la base definitiva ni el puerto 8765):
1. Copiar `leonradio.db` a una carpeta temporal y `leonradio serve --audio null --db <copia> --port <otro> --library "..\Rockland Radio"`. Anotar `select count(*) from assets` y la cola actual antes y después.
2. En «Generar cola» pedir la próxima hora y 4 horas: mirar que cada hora respete su reloj, que el bloque de música cierre cerca de la duración del espacio (anotar «propuesto vs espacio»), que no haya una canción repetida, que la tanda sea un hueco, que la cuña protegida esté en su lugar y que los avisos sean comprensibles. Anotar los milisegundos de «Proponer» con la biblioteca real (esperado < 200 ms).
3. «Agregar al final de Emisión»: la lista crece por el final; lo que sonaba y lo que ya estaba en cola no cambia; el estado pausa/play igual. Pulsar otra vez: no duplica. Esto es lo que el dueño aprueba para `verificado`.

## Riesgos
- **Seguridad**: las piezas se eligen por `id` de la base; el SQL va parametrizado y los nombres de columna salen solo de `dimensiones.py`. Los ficheros con `path` jamás van al navegador (estado público sin rutas; prueba del criterio 12). `generador.cargar` es `risk="emision"` (hoy cualquiera con acceso lo ejecuta; A9 lo hará cumplir). Los ficheros cargados salen de la base (misma confianza que `Playout.add_to`), no de la petición, y `add_many` valida su forma. Errores 400 con mensaje redactado, sin SQL ni rutas. Sin datos personales; los tests usan nombres inventados. Sin dependencias nuevas.
- **Rendimiento y costo**: una consulta de `id` por combinación (`kind`, categoría) sobre ~10 000 piezas ≈ 5–30 ms; reloj de 20 espacios con 2–6 combinaciones y 4 horas ≈ < 200 ms (criterio 13); una consulta `IN` final. `add_many`: una toma del `engine.lock` y un solo `_prefetch`/`_publish` (en lugar de 4 × 60 = 240). Sin APIs ni costo.
- **UX**: (1) la propuesta puede quedar vieja: caduca en 30 min y se suma **al final**, no al principio. (2) La duración real nunca clava la hora de 60:00: se muestra «propuesto vs espacio» y se avisa; ajustar a 60:00 es A5/A7. (3) Muchas veces habrá avisos «sin piezas» hasta que A3/A10 aporten idioma, ámbito y país: es información, no un defecto. (4) `marcador` no entra a la cola (decisión de A4d-1): la vista previa lo rotula para que no parezca que se perdió.
- **Archivos faltantes**: el generador no comprueba que el archivo exista en disco (costaría una lectura por pieza y el motor ya maneja la falla al reproducir). Queda en la deuda como «descartar piezas con archivo ausente al proponer» si el dueño lo ve en la verificación.
- **Convivencia con otros PR**: `playout.py`, `sdk.py` y `builtin/__init__.py` son núcleo y de Al Aire (mismo dueño del proyecto): se marca «toca el núcleo» en el PR; los cambios son aditivos. A4d-3 (menciones en Al Aire) leerá las notas que el generador deja en la cola (`other/note` con `meta.momento_id`).

## Fuera de alcance
- Reglas de rotación: separación de artista/título, categorías A/B/C, anti-repetición contra el historial (`playlog`) y contra la cola actual, balance por década → **A5**.
- Contenido y reparto de la tanda comercial, `commitment_id` → **A7** (aquí solo el marcador de hueco).
- Panel de menciones en Al Aire → **A4d-3** (aquí solo la nota en la cola).
- Ajustar la hora a 3600 s recortando, rellenando o mezclando; normalizar volumen por LUFS (el motor ya usa `intro_ms/outro_ms`; los LUFS medidos por A1 no se aplican aquí).
- Modo automático (mantener N horas cargadas, regenerar sola, `wait_until` por reloj de pared, reemplazar la cola), historial de propuestas, edición manual de la vista previa (quitar/cambiar una canción), comparar con la cola actual.
- Mover o recortar protegidos más allá de conservar su posición y marcarlos (la garantía dentro de la tanda es A5/A7).
- Cambios en datos, migraciones o en el panel «Parrilla».

## Decisiones para el dueño
Ninguna bloquea el inicio; cada una tiene recomendación por defecto y cambiarla después es barato.
1. **¿El patrón de la fórmula continúa de una hora a la siguiente o cada hora arranca de cero?** Recomendación: **de cero** (cada hora igual, como ya decidió A4d-2); si prefiere continuar, es pasar `offset` acumulado a `resolver_musica` (cambio de una línea).
2. **¿Cuántas horas como máximo en una propuesta?** Recomendación: **4** (vista previa legible y carga razonable); subirlo es cambiar la constante.
3. **Cuña protegida sin piezas: ¿marcador «FALTA» o solo aviso?** Recomendación: **marcador «FALTA: …» en su lugar** más aviso, para que la posición garantizada no desaparezca sin que lo vean; si lo prefiere, solo aviso y queda fuera de la cola.
4. **`marcador` (apertura/cierre de programa): ¿no entra en la cola?** Recomendación: **no entra** (lo decidió A4d-1: el locutor abre y cierra en vivo), pero se ve en la vista previa. Si quiere verlo en la cola de la Emisión, se emite como `marker` (una línea).
5. **¿Panel propio «Generar cola» o pestaña de «Parrilla»?** Recomendación: **panel propio** (ver Diseño); si lo prefiere como pestaña, se mueve el contenido sin cambiar la lógica.

## Deuda para los próximos ciclos
(se completa al cerrar) Anticipada:
- A5: anti-repetición contra `playlog` y la cola actual, separación artista/título, balance por década, y hacer cumplir la posición de los **protegidos** al reordenar.
- A7: reemplazar el marcador de hueco por las cuñas de los compromisos y asignar `commitment_id`; leer `protegido` para no mezclar en la tanda.
- A4d-3: mostrar al locutor las notas (`other/note`) del reloj en curso.
- Modo automático («mantener N horas cargadas»), continuidad del patrón entre horas, quitar/cambiar una canción de la vista previa, descartar piezas con archivo ausente.
- Distinguir dos momentos del mismo `kind` (Cuña protegida / Autopromoción son `spot`) cuando existan metadatos de pieza (A3/A10): hoy el generador elige por `kind`, así que ambos comparten el mismo universo de cuñas.
- Heredada y abierta: concurrencia optimista y borradores por usuario (A9); `risk="emision"` aún no se hace cumplir por usuario (A9).
