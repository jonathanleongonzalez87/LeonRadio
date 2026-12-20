"""Migraciones de Programación. SQL literal: una migración publicada no cambia nunca (solo `sqlite3` y `unicodedata`)."""

import logging
import sqlite3
import unicodedata
from collections import Counter
from datetime import datetime, timezone


def _norm(text: str) -> str:          # copia congelada de entities.norm: la migración no depende del marco
    return " ".join(unicodedata.normalize("NFC", text).casefold().split())


def _clean(value) -> str:
    return (value or "").strip()[:200]


def _best(counter: Counter) -> str:
    return sorted(counter.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]


def m3_catalogo_musical(conn: sqlite3.Connection) -> None:
    std = """archived INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0,1)),
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL, created_by TEXT NOT NULL, updated_by TEXT NOT NULL"""
    conn.execute(f"""CREATE TABLE IF NOT EXISTS genero (id INTEGER PRIMARY KEY,
        nombre TEXT NOT NULL, nombre_norm TEXT NOT NULL UNIQUE, {std})""")
    conn.execute(f"""CREATE TABLE IF NOT EXISTS artista (id INTEGER PRIMARY KEY,
        nombre TEXT NOT NULL, nombre_norm TEXT NOT NULL UNIQUE, notas TEXT, {std})""")
    conn.execute(f"""CREATE TABLE IF NOT EXISTS album (id INTEGER PRIMARY KEY,
        titulo TEXT NOT NULL, titulo_norm TEXT NOT NULL, artista_id INTEGER REFERENCES artista(id),
        anio INTEGER, {std})""")
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_album_artista_titulo ON album(COALESCE(artista_id, 0), titulo_norm)")
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(assets)")}
    if "artista_id" not in cols:
        conn.execute("ALTER TABLE assets ADD COLUMN artista_id INTEGER REFERENCES artista(id)")
    if "album_id" not in cols:
        conn.execute("ALTER TABLE assets ADD COLUMN album_id INTEGER REFERENCES album(id)")
    if "genero_id" not in cols:
        conn.execute("ALTER TABLE assets ADD COLUMN genero_id INTEGER REFERENCES genero(id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_assets_artista ON assets(artista_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_assets_album ON assets(album_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_assets_genero ON assets(genero_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_assets_title ON assets(title, id)")      # listado paginado de piezas
    conn.execute("CREATE INDEX IF NOT EXISTS idx_album_artista ON album(artista_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_album_titulo ON album(titulo, id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_artista_nombre ON artista(nombre, id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_genero_nombre ON genero(nombre, id)")

    # Relleno en Python (el lower() de SQLite no une «Beyoncé»/«BEYONCÉ»). Los textos de assets no se tocan.
    now = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
    rows = conn.execute("SELECT id, artist, album FROM assets").fetchall()
    names: dict[str, Counter] = {}
    for r in rows:
        a = _clean(r["artist"])
        if a:
            names.setdefault(_norm(a), Counter())[a] += 1
    for key, counter in names.items():
        conn.execute("INSERT OR IGNORE INTO artista (nombre, nombre_norm, created_at, updated_at, created_by, updated_by) "
                     "VALUES (?,?,?,?,'sistema','sistema')", (_best(counter), key, now, now))
    artist_id = {r["nombre_norm"]: r["id"] for r in conn.execute("SELECT id, nombre_norm FROM artista")}
    link_a: list[tuple] = []
    albums: dict[tuple, Counter] = {}
    per_row: list[tuple] = []
    for r in rows:
        a, b = _clean(r["artist"]), _clean(r["album"])
        aid = artist_id.get(_norm(a)) if a else None
        if aid:
            link_a.append((aid, r["id"]))
        if b:
            albums.setdefault((aid, _norm(b)), Counter())[b] += 1
            per_row.append((r["id"], aid, _norm(b)))
    conn.executemany("UPDATE assets SET artista_id = ? WHERE id = ? AND artista_id IS NULL", link_a)
    for (aid, key), counter in albums.items():
        conn.execute("INSERT OR IGNORE INTO album (titulo, titulo_norm, artista_id, created_at, updated_at, created_by, updated_by) "
                     "VALUES (?,?,?,?,?,'sistema','sistema')", (_best(counter), key, aid, now, now))
    album_id = {(r["a"], r["titulo_norm"]): r["id"]
                for r in conn.execute("SELECT id, COALESCE(artista_id, 0) AS a, titulo_norm FROM album")}
    conn.executemany("UPDATE assets SET album_id = ? WHERE id = ? AND album_id IS NULL",
                     [(album_id[(aid or 0, key)], rid) for rid, aid, key in per_row])


def m7_analisis(conn: sqlite3.Connection) -> None:
    """A1: versión del análisis de cada pieza (NULL = pendiente, -1 = no se pudo analizar)."""
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(assets)")}
    if "analisis_v" not in cols:
        conn.execute("ALTER TABLE assets ADD COLUMN analisis_v INTEGER")


def m8_parrilla(conn: sqlite3.Connection) -> None:
    """A4a: franjas del día, relojes, espacios, parrilla y categorías de música. Solo agrega tablas."""
    std = """archived INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0,1)),
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL, created_by TEXT NOT NULL, updated_by TEXT NOT NULL"""
    conn.execute(f"""CREATE TABLE IF NOT EXISTS daypart (id INTEGER PRIMARY KEY,
        nombre TEXT NOT NULL, nombre_norm TEXT NOT NULL UNIQUE, desde TEXT NOT NULL, hasta TEXT NOT NULL, {std})""")
    conn.execute(f"""CREATE TABLE IF NOT EXISTS reloj (id INTEGER PRIMARY KEY,
        nombre TEXT NOT NULL, nombre_norm TEXT NOT NULL UNIQUE, notas TEXT, {std})""")
    conn.execute(f"""CREATE TABLE IF NOT EXISTS categoria (id INTEGER PRIMARY KEY,
        nombre TEXT NOT NULL, nombre_norm TEXT NOT NULL UNIQUE, descripcion TEXT, {std})""")
    conn.execute(f"""CREATE TABLE IF NOT EXISTS categoria_criterio (id INTEGER PRIMARY KEY,
        categoria_id INTEGER NOT NULL REFERENCES categoria(id), dimension TEXT NOT NULL, valor TEXT NOT NULL, {std})""")
    conn.execute(f"""CREATE TABLE IF NOT EXISTS reloj_slot (id INTEGER PRIMARY KEY,
        reloj_id INTEGER NOT NULL REFERENCES reloj(id), orden INTEGER NOT NULL,
        tipo TEXT NOT NULL CHECK (tipo IN ('musica','jingle','pisador','separador','tanda','mencion')),
        categoria_id INTEGER REFERENCES categoria(id),
        duracion_obj_s INTEGER NOT NULL CHECK (duracion_obj_s BETWEEN 1 AND 1800), etiqueta TEXT, {std})""")
    conn.execute(f"""CREATE TABLE IF NOT EXISTS parrilla (id INTEGER PRIMARY KEY,
        dia_semana INTEGER NOT NULL CHECK (dia_semana BETWEEN 0 AND 6),
        daypart_id INTEGER NOT NULL REFERENCES daypart(id),
        reloj_id INTEGER REFERENCES reloj(id), programa_id INTEGER REFERENCES programa(id),
        vigente_desde TEXT NOT NULL, vigente_hasta TEXT, notas TEXT, {std},
        CHECK ((reloj_id IS NULL) <> (programa_id IS NULL)))""")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_slot_reloj ON reloj_slot(reloj_id, orden)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_parrilla_dia ON parrilla(dia_semana, daypart_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_criterio_categoria ON categoria_criterio(categoria_id)")


def m9_programa_en_franja(conn: sqlite3.Connection) -> None:
    """A4a (enmienda 2): un programa tiene su propio horario dentro de una franja. Solo agrega dos columnas a `parrilla`."""
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(parrilla)")}
    for nombre in ("hora_desde", "hora_hasta"):
        if nombre not in cols:
            conn.execute(f"ALTER TABLE parrilla ADD COLUMN {nombre} TEXT")


def m11_semana(conn: sqlite3.Connection) -> None:
    """A4c-1: la semana como plantilla con nombre y vigencia. Solo agrega (tabla `semana`, columna `parrilla.semana_id`) y
    apunta cada fila de la parrilla a una semana, una por par distinto de vigencia. La vigencia de la fila queda sin leerse."""
    std = """archived INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0,1)),
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL, created_by TEXT NOT NULL, updated_by TEXT NOT NULL"""
    conn.execute(f"""CREATE TABLE IF NOT EXISTS semana (id INTEGER PRIMARY KEY,
        nombre TEXT NOT NULL, nombre_norm TEXT NOT NULL UNIQUE,
        vigente_desde TEXT NOT NULL, vigente_hasta TEXT, notas TEXT, {std})""")
    if "semana_id" not in {r["name"] for r in conn.execute("PRAGMA table_info(parrilla)")}:
        conn.execute("ALTER TABLE parrilla ADD COLUMN semana_id INTEGER REFERENCES semana(id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_parrilla_semana ON parrilla(semana_id)")
    # la vigencia más usada se queda con «Parrilla AAAA»; las demás, con sufijo si el nombre se repite
    grupos = conn.execute("SELECT vigente_desde, vigente_hasta, COUNT(*) AS n FROM parrilla WHERE semana_id IS NULL "
                          "GROUP BY vigente_desde, vigente_hasta ORDER BY n DESC, vigente_desde, vigente_hasta").fetchall()
    grupos = grupos[:1] + sorted(grupos[1:], key=lambda g: (g["vigente_desde"], g["vigente_hasta"] or "9999"))
    now = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
    for g in grupos:
        base = f"Parrilla {g['vigente_desde'][:4]}"
        nombre, n = base, 1
        while conn.execute("SELECT 1 FROM semana WHERE nombre_norm = ?", (_norm(nombre),)).fetchone():
            n += 1
            nombre = f"{base} ({n})"
        cur = conn.execute("INSERT INTO semana (nombre, nombre_norm, vigente_desde, vigente_hasta, created_at, updated_at, "
                           "created_by, updated_by) VALUES (?,?,?,?,?,?,'sistema','sistema')",
                           (nombre, _norm(nombre), g["vigente_desde"], g["vigente_hasta"], now, now))
        conn.execute("UPDATE parrilla SET semana_id = ? WHERE semana_id IS NULL AND vigente_desde = ? AND vigente_hasta IS ?",
                     (cur.lastrowid, g["vigente_desde"], g["vigente_hasta"]))


# A4c-2: las cuatro franjas globales (palabra base → nombre y horas estándar). Lista fija en código: nada de la base se interpola.
_GLOBALES = {"madrugada": ("Madrugada", "00:00", "06:00"), "mañana": ("Mañana", "06:00", "12:00"),
             "tarde": ("Tarde", "12:00", "19:00"), "noche": ("Noche", "19:00", "00:00")}


def _palabra_base(nombre: str) -> str | None:
    n = _norm(nombre)
    return next((b for b in _GLOBALES if n == b or n.startswith(b + " ")), None)


def m12_franjas_globales(conn: sqlite3.Connection) -> None:
    """A4c-2: franjas globales (Madrugada, Mañana, Tarde, Noche) con horas por día. Solo agrega y archiva: crea las globales
    que hagan falta, guarda en `daypart_horario` los días cuyas horas difieren del predeterminado, reapunta las filas de la
    parrilla (cada una conserva su id; `daypart_legado_id` guarda la franja de antes) y archiva las franjas originales.
    Una franja que no se reconoce, o que chocaría con las horas ya reclamadas por otra, no se toca (queda un aviso en el log)."""
    log = logging.getLogger("leonradio.programacion")
    std = """archived INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0,1)),
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL, created_by TEXT NOT NULL, updated_by TEXT NOT NULL"""
    conn.execute(f"""CREATE TABLE IF NOT EXISTS daypart_horario (id INTEGER PRIMARY KEY,
        daypart_id INTEGER NOT NULL REFERENCES daypart(id), dia_semana INTEGER NOT NULL CHECK (dia_semana BETWEEN 0 AND 6),
        desde TEXT NOT NULL, hasta TEXT NOT NULL, {std})""")
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_daypart_horario_dia ON daypart_horario(daypart_id, dia_semana) "
                 "WHERE archived = 0")
    if "daypart_legado_id" not in {r["name"] for r in conn.execute("PRAGMA table_info(parrilla)")}:
        conn.execute("ALTER TABLE parrilla ADD COLUMN daypart_legado_id INTEGER")
    now = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
    franjas = conn.execute("SELECT id, nombre, desde, hasta, archived FROM daypart ORDER BY id").fetchall()
    globales: dict[str, dict] = {}          # palabra base → {id, desde, hasta} (la franja que se llama exactamente así)
    bloqueadas: set[str] = set()
    for f in franjas:
        base = _palabra_base(f["nombre"])
        if base and _norm(f["nombre"]) == base:
            if f["archived"]:
                bloqueadas.add(base)
            else:
                globales[base] = {"id": f["id"], "desde": f["desde"], "hasta": f["hasta"]}
    reclamado: dict[tuple[str, int], tuple[str, str]] = {}      # (base, día) → horas que ya dejó fijas alguien
    for base, g in globales.items():
        for (dia,) in conn.execute("SELECT DISTINCT dia_semana FROM parrilla WHERE daypart_id = ?", (g["id"],)):
            reclamado[(base, dia)] = (g["desde"], g["hasta"])
        for h in conn.execute("SELECT dia_semana, desde, hasta FROM daypart_horario WHERE daypart_id = ? AND archived = 0",
                              (g["id"],)):
            reclamado[(base, h["dia_semana"])] = (h["desde"], h["hasta"])
    for f in franjas:
        if f["archived"]:
            continue                                            # las ya archivadas no se tocan ni dan horas a nadie
        base = _palabra_base(f["nombre"])
        if base is None:
            log.warning("Programación: la franja con id %s no se reconoce como Madrugada, Mañana, Tarde o Noche; se deja igual",
                        f["id"])
            continue
        if _norm(f["nombre"]) == base:
            continue                                            # ya es la global
        if base in bloqueadas:
            log.warning("Programación: la franja «%s» no se unió porque su franja global está archivada", f["nombre"])
            continue
        quiere = (f["desde"], f["hasta"])
        dias = [r[0] for r in conn.execute("SELECT DISTINCT dia_semana FROM parrilla WHERE daypart_id = ?", (f["id"],))]
        if any(reclamado.get((base, d), quiere) != quiere for d in dias):
            log.warning("Programación: la franja «%s» no se unió: sus horas chocan con otras de la misma franja global", f["nombre"])
            continue
        if base not in globales:
            nombre, desde, hasta = _GLOBALES[base]
            cur = conn.execute("INSERT INTO daypart (nombre, nombre_norm, desde, hasta, created_at, updated_at, created_by, "
                               "updated_by) VALUES (?,?,?,?,?,?,'sistema','sistema')", (nombre, base, desde, hasta, now, now))
            globales[base] = {"id": cur.lastrowid, "desde": desde, "hasta": hasta}
        g = globales[base]
        for d in dias:
            if (base, d) not in reclamado and quiere != (g["desde"], g["hasta"]):
                conn.execute("INSERT INTO daypart_horario (daypart_id, dia_semana, desde, hasta, created_at, updated_at, "
                             "created_by, updated_by) VALUES (?,?,?,?,?,?,'sistema','sistema')",
                             (g["id"], d, quiere[0], quiere[1], now, now))
            reclamado[(base, d)] = quiere
        conn.execute("UPDATE parrilla SET daypart_legado_id = daypart_id, daypart_id = ? WHERE daypart_id = ?",
                     (g["id"], f["id"]))
        conn.execute("UPDATE daypart SET archived = 1, updated_at = ?, updated_by = 'sistema' WHERE id = ?", (now, f["id"]))


def m13_reloj_por_hora(conn: sqlite3.Connection) -> None:
    """A4c-3: reloj por hora. Solo agrega: `parrilla.reloj_programa_id` (reloj por defecto de las horas de un programa) y la
    tabla `parrilla_hora` (el reloj de una hora concreta de una fila). Sin relleno: todo suena como antes."""
    std = """archived INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0,1)),
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL, created_by TEXT NOT NULL, updated_by TEXT NOT NULL"""
    if "reloj_programa_id" not in {r["name"] for r in conn.execute("PRAGMA table_info(parrilla)")}:
        conn.execute("ALTER TABLE parrilla ADD COLUMN reloj_programa_id INTEGER REFERENCES reloj(id)")
    conn.execute(f"""CREATE TABLE IF NOT EXISTS parrilla_hora (id INTEGER PRIMARY KEY,
        parrilla_id INTEGER NOT NULL REFERENCES parrilla(id), hora TEXT NOT NULL,
        reloj_id INTEGER NOT NULL REFERENCES reloj(id), {std})""")
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_parrilla_hora ON parrilla_hora(parrilla_id, hora) WHERE archived = 0")


# Fuera de orden a propósito: las pruebas de «solo agrega» de m14 y m15 leen el archivo desde su función hasta el final.
def m16_bloque_musica(conn: sqlite3.Connection) -> None:
    """A4d-bloque: un espacio de música puede ser un BLOQUE de varias canciones (hasta 60:00). Solo cambia el tope de
    `reloj_slot.duracion_obj_s` de 30:00 a 60:00: SQLite no cambia un CHECK en su sitio, así que se reconstruye la tabla con las
    mismas columnas y se copian todas las filas tal cual (mismos id, mismo orden). Nadie la referencia con clave foránea."""
    sql = conn.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'reloj_slot'").fetchone()[0]
    if "BETWEEN 1 AND 3600" in sql:
        return
    std = """archived INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0,1)),
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL, created_by TEXT NOT NULL, updated_by TEXT NOT NULL"""
    conn.execute("DROP TABLE IF EXISTS reloj_slot_nueva")
    conn.execute(f"""CREATE TABLE reloj_slot_nueva (id INTEGER PRIMARY KEY,
        reloj_id INTEGER NOT NULL REFERENCES reloj(id), orden INTEGER NOT NULL,
        tipo TEXT NOT NULL CHECK (tipo IN ('musica','jingle','pisador','separador','tanda','mencion')),
        categoria_id INTEGER REFERENCES categoria(id),
        duracion_obj_s INTEGER NOT NULL CHECK (duracion_obj_s BETWEEN 1 AND 3600), etiqueta TEXT, {std},
        momento_id INTEGER REFERENCES momento(id))""")
    cols = "id, reloj_id, orden, tipo, categoria_id, duracion_obj_s, etiqueta, archived, created_at, updated_at, created_by, updated_by, momento_id"
    conn.execute(f"INSERT INTO reloj_slot_nueva ({cols}) SELECT {cols} FROM reloj_slot ORDER BY id")
    conn.execute("DROP TABLE reloj_slot")
    conn.execute("ALTER TABLE reloj_slot_nueva RENAME TO reloj_slot")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_slot_reloj ON reloj_slot(reloj_id, orden)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_slot_momento ON reloj_slot(momento_id)")



# A4d-1: catálogo inicial de momentos (nombre, comportamiento, kind, color de la paleta, duración típica en s, protegido).
# Literal congelado: no importa la paleta ni las reglas. Los cinco primeros equivalen a un `tipo` y llevan su mismo color.
_MOMENTOS = (
    ("Jingle", "biblioteca", "jingle", "mostaza", 15, 0), ("Pisador", "biblioteca", "pisador", "verde-oliva", 8, 0),
    ("Separador", "biblioteca", "separador", "azul-polvo", 5, 0), ("Tanda", "hueco", None, "borgona", 180, 0),
    ("Mención", "nota", None, "lavanda-gris", 30, 0), ("Cápsula", "biblioteca", "voice", "ciruela", 60, 0),
    ("Cuña protegida", "biblioteca", "spot", "terracota", 30, 1), ("Noticias / boletín", "nota", None, "azul-petroleo", 180, 0),
    ("Hora y clima", "nota", None, "turquesa-apagado", 30, 0), ("Autopromoción", "biblioteca", "spot", "durazno", 30, 0),
    ("Concurso / llamada", "nota", None, "bronce", 120, 0), ("Saludos y pedidos", "nota", None, "salvia", 60, 0),
    ("Apertura de programa", "marcador", None, "azul-pizarra", 30, 0), ("Cierre de programa", "marcador", None, "grafito", 30, 0),
)


def m14_momentos(conn: sqlite3.Connection) -> None:
    """A4d-1: catálogo editable de momentos del reloj. Solo agrega: la tabla `momento`, la columna `reloj_slot.momento_id`
    (NULL en todos los espacios existentes) y los 14 momentos iniciales (`INSERT OR IGNORE` por nombre y solo si la
    tabla está vacía: lo que la emisora renombró o archivó no se repone ni se duplica)."""
    std = """archived INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0,1)),
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL, created_by TEXT NOT NULL, updated_by TEXT NOT NULL"""
    conn.execute(f"""CREATE TABLE IF NOT EXISTS momento (id INTEGER PRIMARY KEY,
        nombre TEXT NOT NULL, nombre_norm TEXT NOT NULL UNIQUE, descripcion TEXT,
        comportamiento TEXT NOT NULL CHECK (comportamiento IN ('biblioteca','hueco','nota','marcador')),
        kind TEXT, color TEXT,
        duracion_defecto_s INTEGER CHECK (duracion_defecto_s IS NULL OR duracion_defecto_s BETWEEN 1 AND 1800),
        protegido INTEGER NOT NULL DEFAULT 0 CHECK (protegido IN (0,1)), {std})""")
    if "momento_id" not in {r["name"] for r in conn.execute("PRAGMA table_info(reloj_slot)")}:
        conn.execute("ALTER TABLE reloj_slot ADD COLUMN momento_id INTEGER REFERENCES momento(id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_slot_momento ON reloj_slot(momento_id)")
    if conn.execute("SELECT 1 FROM momento LIMIT 1").fetchone():
        return                                   # ya hay catálogo (sembrado o de la emisora): lo renombrado o archivado no se repone
    now = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
    for nombre, comp, kind, color, dur, prot in _MOMENTOS:
        conn.execute("INSERT OR IGNORE INTO momento (nombre, nombre_norm, comportamiento, kind, color, duracion_defecto_s, "
                     "protegido, created_at, updated_at, created_by, updated_by) VALUES (?,?,?,?,?,?,?,?,?,'sistema','sistema')",
                     (nombre, _norm(nombre), comp, kind, color, dur, prot, now, now))


def m15_formulas(conn: sqlite3.Connection) -> None:
    """A4d-2: fórmulas de programación musical y rankings. Solo agrega: cuatro tablas VACÍAS (`ranking`, `ranking_item`, `formula`,
    `formula_paso`: nada se siembra, la emisora define las suyas) y `reloj.formula_id` (NULL en todos los relojes existentes: sin
    fórmula todo suena y se ve como antes). No toca ninguna fila."""
    std = """archived INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0,1)),
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL, created_by TEXT NOT NULL, updated_by TEXT NOT NULL"""
    conn.execute(f"""CREATE TABLE IF NOT EXISTS ranking (id INTEGER PRIMARY KEY,
        nombre TEXT NOT NULL, nombre_norm TEXT NOT NULL UNIQUE, descripcion TEXT,
        tamano INTEGER NOT NULL CHECK (tamano BETWEEN 1 AND 200), vigente_desde TEXT, vigente_hasta TEXT, {std})""")
    conn.execute(f"""CREATE TABLE IF NOT EXISTS ranking_item (id INTEGER PRIMARY KEY,
        ranking_id INTEGER NOT NULL REFERENCES ranking(id), posicion INTEGER NOT NULL CHECK (posicion >= 1),
        pieza_id INTEGER NOT NULL REFERENCES assets(id), {std})""")
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_item_posicion ON ranking_item(ranking_id, posicion) WHERE archived = 0")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_item_ranking ON ranking_item(ranking_id)")
    conn.execute(f"""CREATE TABLE IF NOT EXISTS formula (id INTEGER PRIMARY KEY,
        nombre TEXT NOT NULL, nombre_norm TEXT NOT NULL UNIQUE, descripcion TEXT,
        tipo TEXT NOT NULL CHECK (tipo IN ('patron','top')), color TEXT, ranking_id INTEGER REFERENCES ranking(id),
        sentido TEXT NOT NULL DEFAULT 'regresivo' CHECK (sentido IN ('regresivo','progresivo')), {std})""")
    conn.execute(f"""CREATE TABLE IF NOT EXISTS formula_paso (id INTEGER PRIMARY KEY,
        formula_id INTEGER NOT NULL REFERENCES formula(id), orden INTEGER NOT NULL,
        categoria_id INTEGER NOT NULL REFERENCES categoria(id),
        repeticiones INTEGER NOT NULL DEFAULT 1 CHECK (repeticiones BETWEEN 1 AND 12), {std})""")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_paso_formula ON formula_paso(formula_id)")
    if "formula_id" not in {r["name"] for r in conn.execute("PRAGMA table_info(reloj)")}:
        conn.execute("ALTER TABLE reloj ADD COLUMN formula_id INTEGER REFERENCES formula(id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_reloj_formula ON reloj(formula_id)")



def m21_derechos(conn: sqlite3.Connection) -> None:
    """A3: base interna de derechos. Sello y notas en la pieza; sello copiado al historial. Solo esquema: nada se rellena aquí."""
    for tabla, columna in (("assets", "label"), ("assets", "rights_notes"), ("playlog", "label")):
        if columna not in {r["name"] for r in conn.execute(f"PRAGMA table_info({tabla})")}:
            conn.execute(f"ALTER TABLE {tabla} ADD COLUMN {columna} TEXT")


def m24_ajustes_programacion(conn: sqlite3.Connection) -> None:
    """Ajustes de Programación (clave → número entero), p. ej. los minutos de «no repetir» del generador. Solo esquema y VACÍA:
    sin fila manda el valor por defecto del código; solo Programación escribe aquí."""
    conn.execute("""CREATE TABLE IF NOT EXISTS ajuste_programacion (
        clave TEXT PRIMARY KEY, valor INTEGER NOT NULL, updated_at TEXT NOT NULL)""")
