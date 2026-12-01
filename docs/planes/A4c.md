# A4c — Programación: semana como plantilla, franjas globales con horario por día y reloj por hora

Sin BLOQUEO (hay 6 decisiones del dueño al final; ninguna impide empezar con la recomendación). Infraestructura: corre local en el PC de la emisora (Windows), SQLite en `%LOCALAPPDATA%`, sin hosting, cron ni dominio; zona `America/Bogota`. `git fetch` + `git log origin/main` (2026-12-01): último merge `29c5121` (PR #55, v0.3.1); A4a (`m8`, `m9`) y `m10_color_programa` ya están en `main`: `MIGRATIONS` llega a **m10**. Rama `feat/a4c-semana-plantilla`. Base de pruebas: 319 + 1 omitida (`CLAUDE.md`).

Deuda heredada de A4 que entra aquí: «medias horas, excepciones por fecha y copiar semana» siguen fuera (ver Fuera de alcance), pero el diseño deja el gancho de las excepciones; «promover `zona()`/`hoy()` al núcleo» no aplica (no aparece una tercera estación); «selección y borrador por servidor (A9)» se mantiene. De A4a: `reloj_al_aire` solo servía a relojes base (aquí se amplía a las horas de un programa).

## Partición (recomendada: tres PR, cada uno sobre el anterior ya mergeado; cada PR lleva su migración)
Es un cambio de modelo con migración de datos reales (16 franjas, 58 filas, 7 programas, 2 relojes). Se parte para que cada migración se pueda revisar y probar sola. Filas del ROADMAP: ya agregadas en `docs/ROADMAP.md`.

| id | tier | pts | tarea | criterios | depende |
|---|---|---|---|---|---|
| A4c-1 | A | 1 | **Semana como plantilla** (B): entidad `semana` con nombre y vigencia, `parrilla.semana_id`, `m11_semana`, selector en el panel; la vigencia pasa de cada fila a la semana | 1–8 | A4a |
| A4c-2 | A | 2 | **Franjas globales** (A): Madrugada/Mañana/Tarde/Noche + horario por día, `m12_franjas_globales` (reemplaza las 16 sin borrar), pestaña «Franjas» y hoja «Semana» con las horas de cada día | 9–17 | A4c-1 |
| A4c-3 | A | 1 | **Reloj por hora** (C): reloj por defecto del programa + cambios hora a hora, `m13_reloj_por_hora`, formulario y hoja «Semana» | 18–24 | A4c-2 |

Si el dueño prefiere un solo PR, el orden de pasos es el mismo (se parte en tres migraciones igual). Respecto de lo pedido («m11 y m12 si la partes») se usan **tres** migraciones porque la de franjas (la delicada) no debe cargar también con las columnas del reloj por hora.

## Objetivo
Que la parrilla se arme como la piensa la emisora: una **semana plantilla con nombre y vigencia** («Parrilla 2026»), con **cuatro franjas fijas** (Madrugada, Mañana, Tarde, Noche) cuyas horas cada día de la semana puede ajustar, y programas de varias horas con **un reloj por hora** (el mismo repetido por defecto, cambiable en una hora). Todo lo que suena hoy a cada hora de cada día sigue sonando igual tras migrar, y la hoja «Semana» y el panel lo muestran.

## Jerarquía resultante
Semana (plantilla con vigencia) > Día (0–6) > Franja (global; horas por día) > Programa (horas dentro de la franja) > Reloj (uno por hora). La música sigue siendo lo principal dentro del reloj (A4d).

## Criterios de aceptación
Todas las pruebas con `Host(":memory:")` o `tmp_path`, datos inventados. Comando: `cd core` y `C:\Users\leont\.venvs\leonradio\Scripts\python -m pytest -q`. Las pruebas existentes que crean asignaciones con `vigente_desde` o que llaman `bloques_semana(..., hoy_iso)` se actualizan una por una (cambio mecánico; se anota cuáles en el PR): la vigencia pasa a la semana.

### A4c-1 — Semana plantilla (m11)
- [ ] 1. `pytest -q` pasa entero (319 + nuevas; 1 omitida). `test_migraciones_nombre_y_orden` pasa con `m11_semana`.
- [ ] 2. `m11_semana` sobre una base v10 sintética (3 franjas, 6 filas de parrilla con la misma vigencia, 1 con otra, 2 programas): `connect()` deja `user_version == 11`; existe `semana` y `parrilla.semana_id`; se crean **2 semanas** (una por par distinto de `vigente_desde/vigente_hasta`, nombradas «Parrilla AAAA» y, si se repite el nombre, «Parrilla AAAA (2)») con las vigencias originales; **toda** fila de `parrilla` (activa o archivada) queda con `semana_id`; conteos de `parrilla`, `daypart`, `reloj`, `assets`, `commitments` iguales antes y después; ejecutarla otra vez no cambia nada (idempotente); una falla a medias deja `user_version == 10` y sin tablas sueltas. Copia previa automática (`backup.py`): existe en `copias\` (prueba con `tmp_path`).
- [ ] 3. Entidad: `semana` (nombre único normalizado, `vigente_desde` requerida, `vigente_hasta`, `notas`); `entities.check_declaration(host.db, "semana") == []`; `writer("direccion").create("semana", …)` lanza `sdk.PermissionDenied`.
- [ ] 4. Comandos `semana.crear/editar/archivar/restaurar` (`risk="datos"`), con la capa de reglas. Rechazos en español: sin nombre; fechas que no sean dd/mm/aaaa válidas o fuera de 2000–2100; `vigente_hasta` anterior a `vigente_desde`; **otra semana activa con vigencia que se cruza** («ya hay la semana «Parrilla 2026» en esas fechas»). Con vigencias contiguas (31/12/2026 y 01/01/2027) se acepta. `restaurar` aplica el mismo cruce. Archivar una semana la saca de la resolución (no borra, `COUNT(*)` no baja) y avisa cuántas asignaciones deja de aplicar.
- [ ] 5. `parrilla.crear` pide `semana_id` (activa); si hay **una sola** semana activa y no se pasa, usa esa; sin semana o con varias sin elegir → «elige la semana». Ya no acepta `vigente_desde/hasta` (los toma de la semana al crear la fila solo para cumplir la columna `NOT NULL`, que queda **sin leerse**). Los solapes se comprueban **dentro de la misma semana**.
- [ ] 6. Resolución: `celda_en` solo considera filas cuya semana está activa y vigente el día en que empezó la franja (la vigencia de la fila ya no se lee). Con la parrilla de A4a migrada, lunes 08:15, 10:00 exacto, sábado, 01:30 del martes con franja que cruza, vigencia vencida, semana archivada y UTC vs local dan lo mismo que antes (se reusan los casos del criterio 13 de A4 reescritos con `semana_id`).
- [ ] 7. Panel: pestaña «Semana» con selector «Semana: <nombre>» (por defecto la vigente hoy, o la de `vigente_desde` más reciente), botones «Nueva semana», «Editar», «Archivar»; el formulario de asignación ya no pide vigencia (la hereda); la hoja solo dibuja las filas de la semana elegida. El árbol no contiene «Jonathan».
- [ ] 8. `grep -rn "DROP TABLE\|RENAME\|DELETE FROM" core/src/leonradio_core/estaciones/programacion` no muestra nada nuevo; todos los comandos `semana.*` figuran en la prueba de `risk` (datos) y `parrilla.ver` etc. siguen en `normal`.

### A4c-2 — Franjas globales y horario por día (m12)
- [ ] 9. `m12_franjas_globales` sobre una base **v11 sintética que imita la real** (16 franjas «Madrugada/Mañana/Tarde/Noche × Semana/Viernes/Sábado/Domingo» con sus horas, 58 filas, 7 programas anidados con `hora_desde/hasta`, 2 relojes): queda `user_version == 12`; hay **4 franjas activas** (Madrugada 00–06, Mañana 06–12, Tarde 12–19, Noche 19–00) más, **archivadas**, las 16 originales (siguen en la tabla, con sus ids y nombres); las 58 filas siguen existiendo (mismo `id`, mismo `COUNT(*)`), con `daypart_id` apuntando a una de las 4 y `daypart_legado_id` a la original; `daypart_horario` solo guarda los días cuyo horario difiere del predeterminado de la franja. Idempotente; falla a medias deja `user_version == 11`. Una franja que no se reconoce (nombre que no empieza por una de las cuatro) **no se toca**; si un día chocaría con otro horario ya guardado de la misma franja, esa franja original no se funde y se deja una advertencia en el log (sin datos personales).
- [ ] 10. **Equivalencia de lo que suena (criterio explícito de datos reales).** Antes de tocar código se genera con el `celda_en` de A4a (en `main`) el archivo `core/tests/data/celdas_v10.json`: para la base sintética del criterio 9, cada hora de 14 días consecutivos en hora de Bogotá (336 instantes, más 00:00–02:00 del día siguiente a cada franja que cruza) → `(reloj_id, programa_id, inicio_hora, fin_hora, nombre base de la franja)`. La prueba migra v10→v12 y exige que `celda_en` nuevo devuelva **exactamente lo mismo en los 336 instantes** (la franja se compara por su palabra base: «Mañana Viernes» → «Mañana»). Casos que el fixture debe contener: viernes con Noche más larga que otros días, domingo con Mañana distinta, programa de 2 h dentro de una franja, programa que cruza la medianoche, fila archivada, vigencia vencida.
- [ ] 11. Verificación con la copia de la base real (ver Pruebas): mismo comando sobre las 336 horas antes (worktree de `main`) y después (rama) da diferencias = 0; `select count(*) from parrilla` = 58 antes y después; 16 franjas archivadas visibles en «Archivados».
- [ ] 12. Entidad `daypart_horario` (`daypart_id`, `dia_semana` 0–6, `desde`, `hasta`; índice único parcial `(daypart_id, dia_semana) WHERE archived=0`); `check_declaration == []`; solo Programación escribe.
- [ ] 13. Reglas: `horario.ajustar(daypart_id, dias, desde, hasta)` y `horario.quitar(daypart_id, dias)` (`risk="datos"`); horas en punto (`HH:00`, mismo mensaje de A4a); `desde == hasta` rechazado; si el ajuste iguala al predeterminado no guarda nada. **Franjas que se pisan**: tras el cambio, ninguna pareja de franjas activas puede cruzarse un mismo día (incluida la cola después de medianoche del día anterior: Noche viernes 19:00–02:00 choca con Madrugada sábado 01:00–06:00) → `ValueError` que nombra las dos franjas y el día. Los huecos entre franjas se aceptan (aviso en el panel).
- [ ] 14. Los programas anidados se revisan al ajustar un horario: un programa que dejaría de quedar dentro de su franja ese día → `ValueError` que nombra programa, día y franja (el ajuste no se guarda).
- [ ] 15. `celda_en`, `_intervalos`, `_rel`, `_dentro`, `_revisar_solape` y `bloques_semana` usan el **horario efectivo** `(franja, día)` = ajuste del día o predeterminado; ningún sitio lee `daypart.desde/hasta` directamente salvo para obtener el predeterminado (una prueba de `grep` lo vigila: solo `horario_efectivo` los lee).
- [ ] 16. Panel «Franjas»: tabla 4 filas × (Franja · Predeterminado · Lun…Dom) con las horas efectivas de cada día; los días que difieren se marcan; formulario «Ajustar horas»: franja, días (preajustes «Lunes a jueves», «Viernes», «Sábado», «Domingo», «Todos» y cada día suelto), desde, hasta; «Quitar ajuste». Aviso `warn` si hay huecos o cruces. Una franja nueva (cinco o más) sigue pudiéndose crear.
- [ ] 17. Hoja «Semana»: las bandas de franja de cada columna usan el horario del **día** (viernes con Noche 19–02 se ve distinto de lunes); `bloques_semana(filas, dayparts, horarios, relojes, programas)` sigue siendo función pura, sin vigencia (el panel pasa solo las filas de la semana elegida).

### A4c-3 — Reloj por hora (m13)
- [ ] 18. `m13_reloj_por_hora`: agrega `parrilla.reloj_programa_id` (reloj por defecto de las horas de un programa) y la tabla `parrilla_hora` (`parrilla_id`, `hora` «HH:00», `reloj_id`; índice único parcial `(parrilla_id, hora) WHERE archived=0`); sin relleno. Sobre la base v12 sintética `celda_en` da lo mismo (programa con `reloj_id None`, como hoy). Idempotente; falla a medias deja `user_version == 12`.
- [ ] 19. API: una asignación de programa acepta `reloj_programa_id` (opcional: reloj activo con espacios); una base (sin programa) sigue usando `reloj_id`; reloj y programa siguen excluyentes **en la columna `reloj_id`** (el CHECK de la tabla no cambia). Rechaza `reloj_programa_id` sin programa. Un programa de 1 hora con reloj → exactamente un reloj; de 3 horas con `reloj_programa_id=A` → `celda_en` a las tres horas devuelve `reloj_id == A`.
- [ ] 20. `parrilla.hora_reloj(parrilla_id, hora, reloj_id|None)` (`risk="datos"`): fija o quita (archiva) el reloj de **una** hora concreta; `hora` en punto y dentro del rango de la fila (programa: sus horas; base: las de la franja ese día); reloj activo con espacios. Con la fila del criterio 19 y el reloj B puesto en la 2.ª hora: `celda_en` devuelve A, B, A; quitar el cambio vuelve a A, A, A. Al editar las horas, el día o la franja de la fila, las horas sueltas que quedan fuera se archivan (el mensaje las cuenta), no se borran.
- [ ] 21. Resolución: `celda_en` devuelve `reloj_id` = reloj **efectivo de esa hora** (cambio de la hora, si no el de la fila) y `programa_id` si hay programa; `inicio_hora/fin_hora` siguen siendo los del bloque del programa o de la hora. `reloj_al_aire` sirve también a los relojes de las horas de un programa (el puntero de minuto sigue funcionando).
- [ ] 22. Panel: al elegir programa aparece «Reloj de sus horas»; al editar una fila con más de una hora hay una fila «Reloj de las HH:00» por hora con select («(el de arriba)» = el de la fila). El resumen de la fila dice «Reloj Rock (3 h)» o «Reloj Rock · 2.ª h: Reloj Acústico».
- [ ] 23. Hoja «Semana»: el bloque de programa muestra en el detalle los relojes por hora cuando no son iguales; el bloque base de una franja muestra, además del reloj por defecto, «2.ª h: …» si hay cambios (cambio de `semana.js`: el bloque de reloj muestra `detalle`, ≤ 5 líneas).
- [ ] 24. Documentación y marca (en cada PR lo que le toca): `docs/entidades.md` (filas `semana`, `daypart_horario`, `parrilla_hora`; la fila Reloj/Parrilla/Franja se actualiza); `docs/arquitectura.md` («Parrilla y categorías»: jerarquía, semana plantilla, horario efectivo, reloj por hora, dónde engancharía una excepción por fecha); `CLAUDE.md` (número nuevo de pruebas); `docs/estaciones.md` sin cambio de estado. `node scripts/avance.mjs` no se rompe. `python -I -c "import leonradio_core.db"` y `…sdk` funcionan. Textos de UI en español con tildes, sin «Jonathan León».

## Diseño

### Entidades (`estaciones/programacion/entidades.py`, dueña Programación; todo por id, ningún nombre copiado)
```python
SEMANA = Entity("semana", "semana", owner="programacion", label="Semana", about="Plantilla de parrilla con nombre y vigencia",
    fields=(Field("nombre", required=True), Field("nombre_norm", derived_from="nombre", unique=True),
            Field("vigente_desde", "date", required=True), Field("vigente_hasta", "date"), Field("notas", max_len=2000)))
DAYPART_HORARIO = Entity("daypart_horario", "daypart_horario", owner="programacion", label="Horario de la franja en un día",
    about="Ajuste de las horas de una franja para un día de la semana", title="dia_semana",
    fields=(Field("daypart_id", "int", ref="daypart", required=True), Field("dia_semana", "int", required=True),
            Field("desde", required=True, max_len=5), Field("hasta", required=True, max_len=5)))
PARRILLA_HORA = Entity("parrilla_hora", "parrilla_hora", owner="programacion", label="Reloj de una hora",
    about="Reloj distinto al de la fila para una hora concreta", title="hora",
    fields=(Field("parrilla_id", "int", ref="parrilla", required=True), Field("hora", required=True, max_len=5),
            Field("reloj_id", "int", ref="reloj", required=True)))
# PARRILLA suma: semana_id (ref semana), daypart_legado_id (int, solo trazabilidad), reloj_programa_id (ref reloj)
```
`daypart.desde/hasta` pasan a ser el **horario predeterminado** de la franja (no se renombran: sin migración de columnas). `parrilla.vigente_desde/hasta` quedan como **columnas legadas sin leer** (SQLite no borra columnas con comodidad y el repo prohíbe `DROP`); la capa de reglas las rellena con las de la semana al crear solo para cumplir `NOT NULL`; deuda: retirarlas con una reconstrucción de tabla cuando convenga.

### Migraciones (SQL literal, solo `sqlite3`, `MIGRATIONS.append(...)` en `db.py`; la copia previa de S5 se hace sola)
- **m11_semana** (A4c-1): `CREATE TABLE IF NOT EXISTS semana` con columnas estándar; `ALTER TABLE parrilla ADD COLUMN semana_id INTEGER REFERENCES semana(id)` si falta; `UPDATE` de las filas con `semana_id IS NULL` agrupando por `(vigente_desde, vigente_hasta)` (una semana por par, «Parrilla AAAA» del año de `vigente_desde`, sufijo « (2)» si se repite; `created_by='sistema'`). No toca nada más.
- **m12_franjas_globales** (A4c-2): `CREATE TABLE IF NOT EXISTS daypart_horario` + índice parcial; `ALTER … ADD COLUMN daypart_legado_id`. En Python, por **cada franja original** y en una sola transacción por franja: reconoce la palabra base con `nombre_norm` (`madrugada|mañana|tarde|noche` seguida de fin o espacio; copia congelada de `norm`, como `m3`); busca o crea la franja global (`nombre_norm` único) con su predeterminado; para cada día en que la original tiene filas, si sus horas difieren del predeterminado guarda el `daypart_horario` (si ya hay uno distinto → no la funde, avisa en el log y sigue); reapunta sus filas de `parrilla` (`daypart_id` ← global, `daypart_legado_id` ← original) y archiva la original (`archived=1`, `updated_by='sistema'`). Equivalencia por construcción: el horario efectivo de cada `(franja, día)` con filas es el mismo de la original, por lo que `_rel`/`celda_en` dan igual. Cada fila conserva su `id`.
- **m13_reloj_por_hora** (A4c-3): `ALTER … ADD COLUMN reloj_programa_id`; `CREATE TABLE IF NOT EXISTS parrilla_hora` + índice parcial.
- Regla anti-choque de S8: si otra rama toma «m11/m12/m13», la segunda en mergear renumera.

### Capa de reglas (`programacion/parrilla.py`; archivos nuevos pequeños si crece de 1 000 líneas: `semana.py` para la plantilla y `horarios.py` para el horario efectivo)
- `horario_efectivo(dp, dia, horarios) -> {**dp, "desde", "hasta"}`: **único** lugar que decide las horas de una franja un día. `horarios` = `{(daypart_id, dia): fila}` leído una vez por llamada. Todo lo que hoy recibe `dp` y una fila (`_rel`, `_intervalos_fila`, `_dentro`, `_revisar_solape`, `celda_en`, `bloques_semana`) lo recibe ya resuelto con `horario_efectivo(dp, fila["dia_semana"], horarios)`. Cambio mecánico; es donde está el riesgo, de ahí el criterio 10.
- `semana_para(host, fecha)`: devuelve la semana activa vigente ese día, o `None`. **Es el gancho de las excepciones por fecha**: más adelante una `semana_excepcion(fecha, …)` (festivo «tratar como domingo» o «usar otra semana») entra aquí sin tocar `celda_en` ni el panel. No se construye nada de eso ahora.
- Validaciones nuevas (mensajes con etiquetas del formulario, nunca columnas ni SQL): cruce de semanas, cruce de franjas por día, programas dentro del horario del día, horas sueltas fuera de rango, reloj con espacios.
- Comandos nuevos (`risk="datos"`): `semana.crear/editar/archivar/restaurar`, `horario.ajustar/quitar`, `parrilla.hora_reloj`. Los de vista (`parrilla.ver/abrir/cerrar/archivados`, y el nuevo `parrilla.semana` que fija la semana mostrada) son `normal`; la prueba de `risk` los recorre.

### Resolución (`celda_en`)
`cuando` → hora de Bogotá → `semana_para(día de la franja)` (hoy y, para la cola de medianoche, ayer) → filas de esa semana con `dia_semana` correcto → horario efectivo del día de inicio → programa que cubre la hora, si no la base → reloj efectivo de esa hora (cambio de hora → `reloj_programa_id` o `reloj_id` de la fila). Empates (datos heredados con semanas cruzadas): gana la de `vigente_desde` más reciente, igual que hoy. No escribe.

### Panel y hoja «Semana»
- Pestaña «Semana»: selector de semana (estado `parrilla.semana`, uno por servidor como el resto del panel), «Nueva/Editar/Archivar semana», tabla de asignaciones de esa semana, hoja `semana` con `bloques_semana`; la etiqueta «Ahora: …» sigue saliendo de `celda_en`.
- Pestaña «Franjas»: rejilla de horarios por día y formulario «Ajustar horas» (criterio 16); lista de franjas con Editar/Archivar y «Archivados» (aquí quedan las 16 viejas, restaurables solo si no chocan).
- Formulario de asignación: franja (de las activas), días con preajustes, programa → horas + «Reloj de sus horas», reloj para las franjas base; ya sin vigencia. Edición: filas «Reloj de las HH:00».
- `semana.js`: solo el detalle de los bloques de reloj (criterio 23). No cambia el contrato del resto de las props.

### Qué se elimina o archiva (sin borrar)
Nada se borra. Se **archivan** las 16 franjas originales (siguen con su id y nombre; `parrilla.daypart_legado_id` deja el rastro) y la vigencia por fila queda **legada** (columna sin leer). Las tablas `daypart`, `parrilla` y el resto se conservan. Volver atrás = restaurar las franjas y reapuntar con `daypart_legado_id` (script de soporte, no de la UI).

## Archivos
Crear:
- `core/tests/test_semana_plantilla.py` (A4c-1), `core/tests/test_franjas_globales.py` (A4c-2: m12 + equivalencia + horario), `core/tests/test_reloj_por_hora.py` (A4c-3).
- `core/tests/data/celdas_v10.json` — resultado de `celda_en` de A4a sobre la base sintética (generado **antes** de cambiar código; es la verdad de referencia del criterio 10).
- `core/src/leonradio_core/estaciones/programacion/semana.py`, `horarios.py` solo si `parrilla.py` pasa de ~1 000 líneas (hoy 949); si no, todo en `parrilla.py`.
Modificar:
- `…/programacion/entidades.py` — `SEMANA`, `DAYPART_HORARIO`, `PARRILLA_HORA`; campos nuevos de `PARRILLA`; `ALL`.
- `…/programacion/migraciones.py` — `m11_semana`, `m12_franjas_globales`, `m13_reloj_por_hora`.
- `core/src/leonradio_core/db.py` — **toca el núcleo**: tres líneas `MIGRATIONS.append(...)`, una por PR.
- `…/programacion/parrilla.py` — horario efectivo, semana, solapes por semana, `celda_en`, `bloques_semana`, `reloj_al_aire`, comandos nuevos.
- `…/programacion/panel_parrilla.py` — selector de semana, pestaña «Franjas», formulario de asignación.
- `ui/src/js/components/semana.js` — detalle en bloques de reloj.
- `core/tests/test_parrilla.py` — se actualizan las pruebas que crean filas con vigencia y las de `bloques_semana`; ninguna se borra.
- `docs/entidades.md`, `docs/arquitectura.md`, `CLAUDE.md`.
No se tocan: `entities.py`, `server.py`, `library.py`, `engine/*`, tablas de otras estaciones, `programas.py`/`panel_programas.py` (Dirección: solo se lee el programa por id).

## Pasos
1. **A4c-1.** Generar primero `celdas_v10.json` con el código de `main` (sirve a los tres PR). Pruebas rojas de `m11`, validaciones de semana, resolución con semana. `m11` + entidades + reglas + comandos + `celda_en`; adaptar `test_parrilla.py`. Selector y formulario sin vigencia. Docs. `pytest -q`. Cierre.
2. **A4c-2.** Pruebas rojas: `m12` sobre v11 sintética, equivalencia (criterio 10), cruces de franjas, programas anidados, `horario_efectivo` único. `m12`, `horario_efectivo` propagado, comandos `horario.*`, pestaña «Franjas», hoja. Verificación con copia real. `pytest -q`. Cierre.
3. **A4c-3.** Pruebas rojas: `m13`, `reloj_programa_id`, `hora_reloj`, resolución por hora, archivado de horas fuera de rango. Reglas, panel, `semana.js`. Docs. `pytest -q`. Cierre.

## Pruebas
Unitarias con datos inventados (franjas «Mañana Semana», «Noche Viernes», programas «Programa Prueba», relojes «Reloj Rock Uno»), `Host(":memory:")` o `tmp_path`; nunca la base real. Casos borde obligatorios: franja que cruza medianoche y su cola del día siguiente, viernes con Noche extendida, vigencias contiguas de dos semanas, semana archivada, programa de 1/2/3 h con y sin cambio de hora, reloj sin espacios, hora suelta fuera de rango tras editar, franja original no reconocida, conflicto de horarios al fundir.

Verificación con datos reales (QA o dueño; **nunca sobre la base original ni el puerto 8765**):
1. Copiar `%LOCALAPPDATA%\LeonRadio\leonradio.db` a una carpeta temporal (se imprime solo conteos, nunca contenido de config ni claves). Un `git worktree` de `main` y la rama, cada uno con su venv/`PYTHONPATH`, ambos apuntando a **copias distintas** de esa base.
2. Con `main` sobre su copia (v10): script que recorre las 336 horas desde el lunes próximo a las 00:00 y escribe `(reloj_id, programa_id, inicio, fin, palabra base de la franja)` a un JSON; con la rama sobre la otra copia (se migra sola, deja respaldo en `copias\`): el mismo script. `diff` de los dos JSON = vacío. Anotar `count(*)` de `daypart` (16 → 4 activas + 16 archivadas), `parrilla` (58 → 58) y `daypart_horario`.
3. Arrancar con `--audio null` en otro puerto sobre la copia migrada: la hoja «Semana» muestra «Parrilla 2026» (o el nombre acordado) y los mismos programas y relojes que antes; ajustar el viernes de Noche, poner un programa de 2 h con otro reloj en la 2.ª hora y ver el detalle. Esto es lo que el dueño aprueba para `verificado`.

## Riesgos
- Seguridad: sin identificadores de tabla/columna desde la petición (marco de S8); `hora`, `dia_semana` y fechas se validan con las mismas expresiones de A4a; errores 400 con mensaje redactado, sin SQL ni `IntegrityError`; la migración usa SQL literal sin texto de la base interpolado (las palabras base salen de una lista fija en código). Dueño de todo: Programación; Dirección solo lee. Sin datos personales nuevos (`notas` lleva el aviso de privacidad de siempre). La migración **reescribe `daypart_id` de 58 filas**: por eso copia previa obligatoria (ya automática), prueba de equivalencia y `daypart_legado_id`.
- Rendimiento y costo: decenas de filas (4 franjas × 7 días ≈ 28 horarios; ≤ ~100 filas de parrilla; pocas horas sueltas). `celda_en` pasa de 2 a 4 lecturas pequeñas (semanas, horarios, horas sueltas): < 5 ms; la hoja se redibuja cada ~1 s con ~7 lecturas pequeñas, < 10 ms. Migración: < 100 ms. Sin costo de APIs.
- UX: el riesgo más alto es que la rejilla de franjas por día confunda; por eso los preajustes («Lunes a jueves»…) y marcar los días que difieren. Huecos o cruces entre franjas: cruce = error; hueco = aviso (la emisora puede tener minutos sin definir). Un solo operador por servidor (como hoy).
- Riesgo de modelo: la hora suelta se guarda por `HH:00` absoluta; en una franja que cruza la medianoche no se repite (rango ≤ 24 h), por eso es inequívoca. Si el dueño usa **medias horas** (hoy fuera de alcance) habrá que ampliar `hora` a `HH:30` y el reloj por hora pasa a «por bloque»: queda avisado.
- Convivencia: `playout.py` y `sdk.py` no se tocan; A4b/A5/A7 consumen `celda_en`, cuyo contrato **suma** claves (`semana_id`) y cambia el significado de `reloj_id` en un programa (ahora puede venir informado): se anota en `docs/arquitectura.md` y en el PR.

## Fuera de alcance
- Excepciones por fecha (festivos) y copiar/duplicar una semana a otra (`semana.duplicar`): el gancho `semana_para` queda; se hace en un ciclo propio.
- Medias horas, relojes que no sean de 60 min, arrastrar y soltar, historial de cambios, permisos (A9), el generador de la cola (A4b), tandas (A7), escaleta del programa (A8).
- Retirar las columnas legadas (`parrilla.vigente_*`).
- Todo lo de A4d (abajo).

## Deuda para los próximos ciclos
(se completa al cerrar)
- Heredada y abierta: concurrencia optimista e historial por campo (S8); borradores por usuario (A9); medias horas.
- Nueva a vigilar: retirar `parrilla.vigente_*`; `semana.duplicar` y excepciones por fecha; revisar si `daypart.desde/hasta` merece renombrarse a `predeterminado` cuando haya una migración de reconstrucción de todos modos.

---

# A4d — Fórmulas de programación musical y catálogo de momentos del reloj (diseño y filas; el detalle se escribe al empezar cada una)

**Orden:** A4c-3 → **A4d-1 y A4d-2** → A4b (generador; depende de las dos) → A4d-3 (menciones en Al Aire, necesita la cola que arma A4b) → A5. La música es lo más importante en un reloj: A4b elegirá piezas sobre lo que defina A4d, no sobre `tipo` fijo.

## Qué se pide
1. **Catálogo editable de momentos** del reloj, sin límite (como las categorías): tanda comercial (hueco para A7), cápsula, cuña o anuncio protegido (posición garantizada, fuera de la tanda), mención (la lee el locutor), jingle/identificación, pisador, separador, noticias/boletín, hora y clima, autopromoción, concurso/llamada, saludos y pedidos, apertura/cierre de programa. Cada emisora agrega los suyos.
2. **Fórmulas** dentro de los relojes: un patrón de categorías que se repite sobre los espacios de música (1 español + 1 inglés, 1 vieja + 1 nueva, 1 ska + 1 reggae) y fórmulas tipo **Top N con ranking** (Top 5/10/20/40/50/100).
3. Las **categorías** salen de los metadatos de la canción (género, subgénero, idioma, década, país/ciudad de origen, ámbito anglo/latino/otros): registro `dimensiones.py` (issue #51, A10). Una dimensión nueva = una entrada del registro + su columna en `assets`; las fórmulas no cambian.

## Diseño (nivel de decisión)
- **`momento`** (Programación; `nombre` único, `comportamiento`, `kind` de pieza si es de audio, `protegido` sí/no, `duracion_defecto_s`, `descripcion`; color de la paleta como `programa`). `comportamiento` ∈ {`musica`, `audio` (pieza de un `kind`: jingle, pisador, separador, cápsula, cuña), `hueco` (tanda → A7), `lectura` (mención, noticias, hora y clima, concurso: nota para el locutor)}. `reloj_slot` suma `momento_id`; **la columna `tipo` y su CHECK no cambian** (SQLite no altera CHECK): `tipo` guarda el comportamiento base (`musica|jingle|pisador|separador|tanda|mencion`) y `momento_id` el momento concreto. `m14` siembra los 6 momentos de siempre (`sistema`) y rellena `reloj_slot.momento_id` de los espacios existentes por su `tipo`: los relojes actuales siguen iguales.
- **Protegido**: un momento con `protegido=1` (cuña/anuncio con posición garantizada) **no se mueve, no se recorta y no se mezcla en la tanda**; la regla la hará cumplir A4b y la tanda de A7 (aquí solo el dato y el aviso del panel).
- **Fórmula** (`formula`: nombre, `modo` ∈ `patron|top`, `descripcion`; `formula_paso`: `formula_id`, `orden`, `categoria_id`, `cantidad`; para `top`: `top_n` ∈ {5,10,20,40,50,100} y `ranking_id`). Se asigna al **reloj** (`reloj.formula_id`, opcional): el i-ésimo espacio de música **sin categoría propia** recibe `paso[(i) mod N]` (cada paso repite `cantidad` veces); un espacio con categoría propia gana. «1 español + 1 inglés» son dos pasos con las categorías «Español» (`idioma=es`) e «Inglés» (`idioma=en`). Resolución pura `formulas.categoria_para(reloj, indice_musica)`, sin tocar la base de piezas.
- **Top N con ranking**: `ranking` (nombre, `vigente_desde`) y `ranking_item` (`ranking_id`, `posicion`, `pieza_id`, por id). El reloj con fórmula `top` toma las posiciones en orden (descendente, cuenta regresiva, o ascendente) hasta agotar los espacios de música; si hay menos espacios que N se avisa «solo se cubren N de M posiciones»; sin ranking vigente, aviso y sin relleno silencioso. El origen del ranking (manual, importado, calculado del historial de emisión) se decide antes de empezar A4d-2 (decisión 5).
- **Dimensiones nuevas** (idioma, país, ciudad, ámbito, subgénero) necesitan columnas en `assets` y datos de las piezas: son de A3/A10. A4d-1 y A4d-2 se hacen y se verifican con las dos dimensiones que hoy existen (década y género); las de idioma/ámbito se enchufan solas cuando existan (decisión 6).
- **Menciones y lecturas**: el momento `lectura` produce una nota (`other_file("note", …)`) en la cola; el panel de Al Aire que las muestra al locutor es A4d-3 (estación Al Aire, mismo dueño del proyecto).
- **Excluido**: reglas de rotación (separación de artista/título, anti-repetición: A5), contenido de tandas (A7), el generador (A4b). Persistencia, migración, solo-propietario, 400 con mensaje y las pruebas de datos sintéticos siguen el mismo patrón de A4a/A4c.

## Filas del ROADMAP (ya agregadas)
| id | tier | pts | tarea | depende |
|---|---|---|---|---|
| A4d-1 | A | 2 | Catálogo editable de momentos del reloj (`momento`, `m14`, panel «Momentos», espacios por momento, protegidos) | A4c-3 |
| A4d-2 | A | 2 | Fórmulas de programación musical (patrón de categorías y Top N con ranking) en los relojes | A4c-3 |
| A4d-3 | A | 1 | Al Aire: panel de menciones (lo que el locutor debe leer en el reloj en curso) | A4d-1, A4b |
`A4b` pasa a depender de `A4d-1, A4d-2`; A5 y A7 siguen dependiendo de A4b.

## Decisiones que necesita el dueño
1. **Horas de cada día: ¿por día suelto o por «tipo de día» fijo (Semana, Viernes, Sábado, Domingo)?** Recomendación: por día (7) con preajustes «Lunes a jueves», «Viernes», «Sábado», «Domingo»: cubre lo que se simula hoy con 16 franjas y deja espacio a un festivo.
2. **¿Dos semanas pueden estar vigentes a la vez?** Recomendación: no; el sistema avisa si las fechas se cruzan (una «Parrilla 2026» hasta el 31/12 y otra desde el 01/01/2027). Los festivos irán después como excepción por fecha, no como una segunda semana.
3. **Nombre de la semana migrada y destino de las 16 franjas viejas.** Recomendación: «Parrilla 2026» con la vigencia actual (la fecha se lee de la copia, se confirma al verificar) y las 16 franjas **archivadas**, visibles en «Archivados», no conservadas activas.
4. **¿El reloj por hora también vale para una franja sin programa?** Recomendación: sí (mismo mecanismo, cuesta lo mismo): un martes de 06:00 a 12:00 puede usar un reloj distinto en una hora puntual.
5. **(A4d) Origen del ranking del Top N: manual, importado de archivo o calculado del historial de emisión.** Recomendación: lista editable a mano (posición → pieza) primero; calcularlo del historial queda para cuando A5 use el historial.
6. **(A4d) Idioma, ámbito y país no existen aún en las piezas.** ¿Se adelanta una mini-tarea de metadatos (idioma, ámbito anglo/latino/otros, país) o la fórmula «español + inglés» espera a A10? Recomendación: A4d no espera (se prueba con década y género), y A10 trae esas dimensiones; si el dueño las necesita antes, que A10 se parta y salga primero la parte de metadatos de pieza.
