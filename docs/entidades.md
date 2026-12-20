# Entidades compartidas

Una **entidad** es un dato que existe una sola vez y que varias estaciones usan. Regla de oro: **la crea y modifica solo su dueño; las demás la leen.** Si otra estación necesita un cambio, lo pide (issue) o lo hace el dueño.

Estado: `existe` = ya está en el código; `pendiente` = por crear. El marco común (S8) está en `core/src/leonradio_core/entities.py`; el panel **Entidades** muestra lo declarado, con su dueño y sus cantidades.

| Entidad | Qué es | Dueño (escribe) | La leen | Estado |
|---|---|---|---|---|
| **Pieza** (asset) | Archivo de audio de la biblioteca (música, jingle, pisador, separador, cuña) | Programación | Al Aire, Producción | existe (`assets`) |
| **Registro de emisión** | Qué sonó, cuándo y por dónde (historial) | Al Aire (se genera solo) | Programación, Producción, Dirección | existe (`playlog`, solo lectura en el marco) |
| **Artista / Álbum / Género** | Catálogo musical | Programación | Al Aire, Dirección | existe (`artista`, `album`, `genero`) |
| **Reloj / Parrilla / Franja** | Estructura horaria de la emisión: franjas del día, relojes de una hora con sus espacios y qué reloj va cada día y qué programas tienen su propio horario dentro de una franja | Programación | Al Aire, Dirección, Producción, A4b (generador) | existe (`daypart`, `reloj`, `reloj_slot`, `parrilla` con `reloj_programa_id` (A4c-3); las asignaciones cuelgan de una **Semana**; las franjas son **globales**, ver abajo). Lo lee A4b (existe): `parrilla.celda_en` da el reloj o programa de cada hora y `generador.proponer` propone la cola sin escribir |
| **Horario de la franja en un día** | Ajuste de las horas de una franja global (Madrugada, Mañana, Tarde, Noche) para un día de la semana; sin ajuste vale el horario predeterminado de la franja (`daypart.desde/hasta`). Lo decide un único `horario_efectivo(franja, día)` | Programación | Al Aire, Dirección, Producción | existe (`daypart_horario`; migración 12, que archiva las 16 franjas «Mañana Viernes»… y reapunta las filas con `parrilla.daypart_legado_id` como rastro) |
| **Semana** | Plantilla de la parrilla con nombre y vigencia («Parrilla 2026», desde–hasta): la vigencia es de la semana, no de cada asignación | Programación | Al Aire, Dirección, Producción | existe (`semana`; migración 11; dos semanas activas no pueden cruzar fechas) |
| **Reloj de una hora** | Reloj distinto al de la asignación para una hora concreta (`HH:00`) de un programa de varias horas o de una franja base; sin cambio vale el reloj de la fila (`parrilla.reloj_id`, o `parrilla.reloj_programa_id` si es un programa). Un programa de 1 h lleva un solo reloj | Programación | Al Aire, Dirección, Producción | existe (`parrilla_hora`; migración 13; índice único parcial por fila y hora; se archiva, no se borra) |
| **Categoría de música** | Grupo de música con criterios que define cada emisora (década, género…; el espacio de un reloj apunta a una categoría) | Programación | Al Aire, Dirección | existe (`categoria`, `categoria_criterio`) |
| **Momento** | Tipo de espacio del reloj que define la emisora, sin lista fija (tanda, cápsula, cuña protegida, mención, jingle, noticias, hora y clima, apertura…): nombre, color de la paleta, duración típica, `protegido` y un **comportamiento** de lista cerrada (`biblioteca` con su `kind`, `hueco`, `nota`, `marcador`). Cada espacio del reloj puede apuntar a uno (`reloj_slot.momento_id`); la música no es un momento | Programación | A4b (generador), A4d-3 (Al Aire), A5, A7 | existe (`momento`, migración 14; lo lee A4b (existe); 14 sembrados, todos editables y archivables; se edita en Parrilla ▸ «Momentos»). **Regla para A4b:** si `momento_id` no es NULL manda el `comportamiento` del momento, nunca `tipo` (el `tipo` del espacio es solo respaldo para el color y los espacios anteriores a A4d; `nota` y `marcador` comparten `tipo='mencion'`) |
| **Fórmula de música** | Regla que dice qué categoría de música toca en cada espacio de música de un reloj: un patrón de pasos («1 y 1», «2 y 1», «1 ska + 1 reggae»; `formula_paso` = categoría × repeticiones) o un Top con ranking (cuenta regresiva o en orden). Se asigna al reloj completo (`reloj.formula_id`, NULL = sin fórmula); un espacio con categoría propia manda y no gasta turno. Sin lista fija | Programación | A4b (generador), A5 | existe (`formula`, `formula_paso`, migración 15; lo lee A4b (existe); ninguna sembrada; se edita en Parrilla ▸ «Fórmulas»). **Contrato con A4b:** llamar `formulas.resolver_musica(reloj)` **una vez por reloj y hora**: si una entrada trae `pieza_id` (Top) esa pieza **es** la elegida (A5 nunca reordena un Top); si trae `categoria_id`, filtrar la biblioteca con `dimensiones.condicion_sql` de esa categoría; si trae `None`, sin restricción. `offset` permite continuar el patrón de una hora a otra. **Bloque de música:** un espacio de música largo (> 6:00) trae `canciones` (una por canción estimada, `DURACION_CANCION_S = 240`); A4b debe llamar `resolver_musica` por hora y **llenar el bloque con las canciones de su lista**, una por una, hasta completar la duración real del espacio (las estimadas son solo la guía de categorías o posiciones del Top) |
| **Ranking** | Lista numerada de canciones elegida a mano (Top 5, 10, 20, 40, 50, 100… cualquier tamaño de 1 a 200) con vigencia opcional; guarda solo el id de cada pieza (`ranking_item`), sin repetir canción | Programación | A4b (generador), A5 | existe (`ranking`, `ranking_item`, migración 15; lo lee A4b (existe: el Top respeta `pieza_id`); se edita en Parrilla ▸ «Rankings»; calcularlo del historial de emisión queda para cuando A5 lo use) |
| **Programa** | Espacio con concepto, formato, estado y responsable, más su identidad y línea artística (público, tono, eslogan, qué suena, qué se evita) (el horario es de la parrilla) | Dirección | todas | existe (`programa`; con color de la paleta; identidad y línea artística en B3a, migración 23; se edita en el panel «Programas» de Dirección, que también edita las personas) |
| **Persona / Talento** | Locutores, productores, equipo (solo nombre, rol y notas) | Dirección | todas | existe (`persona`) |
| **Invitado** | Persona que participa en un programa (solo nombre y notas) | Al Aire | Producción, Dirección | existe (`invitado`) |
| **Escaleta / Guion** | Plan de un programa en emisión | Al Aire | Programación, Dirección | pendiente |
| **Cliente / Anunciante** | Quien contrata pauta o patrocinio (solo nombre y notas: sin teléfonos, correos ni documentos) | Producción | Programación, Al Aire | existe (`cliente`) |
| **Compromiso** | Cuñas contratadas: cuántas, de qué pieza, en qué vigencia y franja, de qué contrato | Producción | Programación (tandas), Al Aire | existe (`commitments`, gestionada por Producción desde A6) |
| **Contrato / Pauta** | Contratos y patrocinios, con vigencia y valor en pesos | Producción | Programación (tandas), Al Aire | existe (`contrato`; tipo pauta o patrocinio) |
| **Equipo** | Equipos de estudio o técnicos de la emisora (micrófonos, consolas, computadores, audífonos, reproducción, cableado, transmisión, mobiliario): categoría, ubicación, estado, marca/modelo/serie y valor. Sin datos personales | Producción | Dirección (y las demás) | existe (`equipo`; migración 17; se edita en el panel «Inventario» ▸ Equipos; no se puede archivar con mantenimientos activos) |
| **Mantenimiento** | Mantenimiento de un equipo: tipo (preventivo/correctivo), estado (programado/hecho), fecha, descripción, costo en pesos, próxima revisión, responsable interno (por id de Persona) o proveedor (empresa); notas. Sin datos personales como texto | Producción | Dirección (y las demás) | existe (`mantenimiento`; migración 18; referencia `equipo_id` y, opcional, `responsable_id`→Persona; se edita en el panel «Inventario» ▸ Mantenimientos) |
| **Cotización** | Propuesta comercial a un cliente, previa al contrato: código, cliente (por id), tipo (pauta/patrocinio), fecha, vigencia de la oferta («válido hasta»), estado (borrador/enviada/aceptada/rechazada), `iva_pct` (0–100, por defecto 19; 0 = exenta) y descripción. «Vencida» se deriva al dibujar, no se guarda. Totales calculados (neto + IVA), no guardados. Sin NIT ni datos fiscales | Producción | Dirección (y las demás) | existe (`cotizacion`; migración 19; referencia `cliente_id` y, opcional, `contrato_id`→Contrato, que usa B1c-2; se edita en el panel «Cotizaciones») |
| **Cotización-ítem** | Una línea de una cotización: concepto, cantidad (≥1), valor unitario en pesos (≥0) y descuento por línea en porcentaje (0–100). El subtotal se calcula, no se guarda | Producción | Dirección (y las demás) | existe (`cotizacion_item`; migración 19; referencia `cotizacion_id`→Cotización; se edita en la sub-tabla del panel «Cotizaciones») |
| **Factura** | Registro de facturas que RRC ya emitió en su contable externo, ligadas a un contrato: número, contrato (por id; el cliente se deriva de ahí, no se copia), fecha de emisión, vencimiento y pago (opcionales), valor en pesos (≥0, tal como se emitió), estado de pago (pendiente/pagada; por defecto pendiente) y notas. «Vencida» se deriva al dibujar (pendiente con vencimiento pasado), no se guarda. Sin emitir, sin DIAN, sin PDF; sin NIT ni datos fiscales | Producción | Dirección (y las demás) | existe (`factura`; migración 20; referencia `contrato_id`→Contrato; se edita en el panel «Facturas») |
| **Trámite de derechos** | Paso de la regularización de derechos musicales ante SAYCO y ACINPRO: sociedad (SAYCO/ACINPRO/General), clave corta del paso (no única: el paso mensual se repite), título, estado (pendiente/en curso/hecho/no aplica; por defecto pendiente), fecha límite y de cumplimiento (opcionales), responsable (área o rol, sin datos personales), nota (el contacto que escriba el usuario; nunca una clave de portal ni enlaces fijos) y evidencia (radicado, factura o enlace). Los pasos se siembran editables (§3 de docs/planes/B2.md); al marcar «hecho» el paso mensual se crea el del mes siguiente. Guía de producto, no asesoría legal | Producción | Dirección (y las demás) | existe (`tramite_derechos`; migración 22; se edita en el panel «Derechos musicales») |
| **Ajuste de programación** | Valor entero por clave de las reglas de Programación; hoy los minutos de «no repetir canción» (defecto 120) y «no repetir artista» (defecto 60) del generador de cola. Tabla simple, no entidad con CRUD | Programación | A4b (generador) | existe (`ajuste_programacion`, migración 24; solo `generador.reglas`, `risk="datos"`, la escribe; sin fila rige el defecto; no hay borrado) |
| **Usuario / Rol / Permiso** | Quién entra y qué puede hacer | Núcleo | todas | pendiente |

## Al crear o cambiar una entidad
1. Mira esta tabla: si ya existe, úsala; no crees otra parecida.
2. Si es nueva, agrégala aquí **en el mismo PR**, con dueño y lectores.
3. Modelo y tablas en el núcleo (S5/S8), con **migración**; nunca tablas privadas de una estación para datos compartidos. **Cambiar el esquema = agregar una función al final de `MIGRATIONS` (`core/src/leonradio_core/db.py`) + una prueba; nunca se edita una migración ya publicada** (la versión vive en `PRAGMA user_version`). El catálogo musical es la migración 3 y Cliente, Contrato y Compromiso la 4 (A6); Programa, Persona e Invitado llegan en la tarea S10.
4. Nombres en español, singular, sin tildes en los identificadores (`programa`, `compromiso`).
5. Datos de prueba inventados; nunca datos personales reales en el repositorio.

Aviso de privacidad: los campos `notas` son texto libre y pueden acabar con datos sensibles; no escribas teléfonos, correos ni documentos de personas ahí.

## Declarar una entidad nueva
Para agregar una entidad nueva a tu estación (ejemplo ficticio: **Sala** de grabación, dueña Producción):

1. **Mira esta tabla**: si existe, úsala (referénciala por id).
2. **Declárala** en `estaciones/produccion/entidades.py`:
```python
from ...entities import Entity, Field
SALA = Entity("sala", "sala", owner="produccion", label="Sala de grabación", about="Espacio donde se graba",
              fields=(Field("nombre", required=True), Field("nombre_norm", derived_from="nombre", unique=True),
                      Field("capacidad", "int"), Field("estado", choices=("libre", "ocupada"))))
# en estaciones/produccion/__init__.py:
def register(host):
    host.entities.declare(SALA)
    entities.register_crud(host, "produccion", ["sala"])      # sala.crear / .editar / .archivar / .restaurar
```
3. **Migración** en `estaciones/produccion/migraciones.py` (solo `sqlite3`, SQL literal, idempotente) y agregada al **final** de `MIGRATIONS` en `db.py` con el nombre `m<N>_…` (N = su posición):
```python
def m6_sala(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS sala (id INTEGER PRIMARY KEY,
        nombre TEXT NOT NULL, nombre_norm TEXT NOT NULL UNIQUE, capacidad INTEGER, estado TEXT,
        archived INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0,1)),
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL, created_by TEXT NOT NULL, updated_by TEXT NOT NULL)""")
```
   Nunca se edita una migración ya publicada; para cambiar una tabla, otra migración (`ALTER TABLE … ADD COLUMN`).
4. **Referencias por id**: un campo `Field("cliente_id", "int", ref="cliente")` y `REFERENCES cliente(id)` en el SQL. Jamás copies el nombre del cliente a tu tabla. Leer la entidad de otra estación: `ctx.entities.list("cliente")`; escribirla: no se puede (pídelo a su dueña).
5. **Borrado**: no existe; `archivar` (y `restaurar`). Los comandos propios que escriban llevan `risk="datos"` y usan `host.entities.writer("produccion")` con `ctx.principal`.
6. **Prueba** (`core/tests/test_<tu_estacion>_entidades.py`, base `:memory:`, datos inventados):
```python
def test_sala(host):                               # fixture: Host(":memory:") con register_all
    assert entities.check_declaration(host.db, SALA) == []          # el SQL de la migración coincide con la declaración
    w = host.entities.writer("produccion")
    sid = w.create("sala", {"nombre": "Sala Uno", "capacidad": 4}, who="local")
    w.archive("sala", sid, who="local")
    assert host.entities.list("sala")["total"] == 0                 # archivada: sigue en la base
    with pytest.raises(sdk.PermissionDenied): host.entities.writer("direccion").create("sala", {"nombre": "X"}, who="local")
```
7. Agrega la fila a esta tabla (`existe`) **en el mismo PR**; una prueba del núcleo falla si falta.

La misma prueba de ejemplo vive en `core/tests/test_entities.py` con una entidad ficticia propia, de modo que el contrato está comprobado por el propio marco.

## Límites conocidos (S8)
- **Única excepción a «solo por el `writer`»:** `catalogo.sync` escribe `assets.artista_id/album_id` directamente con `host.db`; `assets` no es entidad gestionada y su dueña, Programación, es quien lo hace (la creación de artistas y álbumes sí pasa por el `writer`). Igual `meta.guardar` (A11, «Editar Metadatos»): tras sobrescribir o copiar un archivo actualiza su fila con `library.refresh_asset` / `library.add_file` y deja el re-vínculo a `catalogo.sync`.
- **Addons no aislados:** `entities.read` no impide que un addon malicioso llegue a `host` y tome un `writer`; se resuelve con la tarea C1 (aislamiento de addons), igual que la nota de S6.
- **`risk="datos"` es hoy solo una etiqueta:** S7 debe hacerlo cumplir con permisos por usuario y rol.
- **Migración m3:** su relleno carga todas las piezas en memoria (~10 s y ~170 MB con 200.000 piezas) y debe seguir corriendo al abrir la base, antes de `playout.start()`.

## Deuda anotada (S10)
- `persona.nombre_norm` no es único (dos personas pueden llamarse igual); evaluar aviso de duplicado en la pantalla de Dirección.
- Archivar una persona o un programa deja referencias (`responsable_id`, `invitado.*_id`) apuntando a un registro archivado: las pantallas deben tolerarlo.
- `notas` es texto libre: la pantalla debe avisar que no se escriban teléfonos, correos ni documentos.
