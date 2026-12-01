"""Base v13 SINTÉTICA (datos inventados) para A4d-1: 4 franjas globales, 2 semanas, 4 programas, una categoría, 2 relojes con
12 espacios (6 tipos, uno con categoría y uno archivado) y 100 asignaciones. Solo SQL literal y las migraciones hasta m13: no
usa las reglas del producto, así la línea base (`data/geometria_v13.json`) se generó con el código de `main`."""

from leonradio_core import db

AHORA = "2026-06-01T00:00:00Z"
STD = (AHORA, AHORA, "prueba", "prueba")
FRANJAS = (("Madrugada", "00:00", "06:00"), ("Mañana", "06:00", "12:00"), ("Tarde", "12:00", "19:00"),
           ("Noche", "19:00", "00:00"))
SEMANAS = (("Parrilla 2026", "2026-01-01", None), ("Parrilla Navidad", "2026-12-15", "2027-01-10"))
PROGRAMAS = ("Programa Alfa", "Programa Beta", "Programa Gama", "Programa Delta")
RELOJES = ("Reloj Rock Uno", "Reloj Acústico")
# (reloj, tipo, categoria, duracion, etiqueta, archived): el orden es el de los ids
ESPACIOS = (
    (1, "musica", 1, 210, None, 0), (1, "jingle", None, 15, "Identificación", 0), (1, "musica", None, 200, None, 0),
    (1, "pisador", None, 10, None, 0), (1, "tanda", None, 180, "Tanda uno", 0), (1, "mencion", None, 20, None, 0),
    (2, "musica", None, 210, None, 0), (2, "separador", None, 5, None, 0), (2, "tanda", None, 150, None, 0),
    (2, "jingle", None, 12, None, 0), (2, "mencion", None, 30, "Saludos", 0), (2, "pisador", None, 9, None, 1),
)
TABLAS = ("reloj_slot", "parrilla", "parrilla_hora", "reloj", "categoria", "semana", "daypart", "programa")


def asignaciones() -> list[tuple]:
    """(semana_id, dia, daypart_id, reloj_id, programa_id, hora_desde, hora_hasta): 56 de reloj + 44 de programa = 100."""
    out = [(s, d, dp, 1 + (d + dp) % 2, None, None, None) for s in (1, 2) for dp in (1, 2, 3, 4) for d in range(7)]
    out += [(s, d, 2, None, 1 + (d + s) % 4, f"{6 + 2 * k:02d}:00", f"{8 + 2 * k:02d}:00")
            for s in (1, 2) for d in range(7) for k in (0, 1) if (s, d, k) != (2, 6, 1)]
    out += [(1, d, 3, None, 3, "15:00", "18:00") for d in (0, 1, 2, 3, 4, 5, 6)]
    out += [(2, d, 4, None, 4, "20:00", "22:00") for d in (0, 1)]
    out += [(2, d, 3, None, 2, "13:00", "15:00") for d in range(7)] + [(1, 0, 4, None, 1, "19:00", "20:00")]
    return out


def crear(path):
    """Crea la base en versión 13 y devuelve la conexión abierta (migrada con las migraciones reales hasta m13)."""
    completas = db.MIGRATIONS
    db.MIGRATIONS = completas[:13]
    try:
        conn = db.connect(path)
    finally:
        db.MIGRATIONS = completas
    with conn:
        for nombre, d, h in FRANJAS:
            conn.execute("INSERT INTO daypart (nombre, nombre_norm, desde, hasta, created_at, updated_at, created_by, updated_by) "
                         "VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (nombre, nombre.casefold(), d, h, *STD))
        for nombre, d, h in SEMANAS:
            conn.execute("INSERT INTO semana (nombre, nombre_norm, vigente_desde, vigente_hasta, created_at, updated_at, "
                         "created_by, updated_by) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (nombre, nombre.casefold(), d, h, *STD))
        for nombre in PROGRAMAS:
            conn.execute("INSERT INTO programa (nombre, nombre_norm, created_at, updated_at, created_by, updated_by) "
                         "VALUES (?, ?, ?, ?, ?, ?)", (nombre, nombre.casefold(), *STD))
        for nombre in RELOJES:
            conn.execute("INSERT INTO reloj (nombre, nombre_norm, created_at, updated_at, created_by, updated_by) "
                         "VALUES (?, ?, ?, ?, ?, ?)", (nombre, nombre.casefold(), *STD))
        conn.execute("INSERT INTO categoria (nombre, nombre_norm, created_at, updated_at, created_by, updated_by) "
                     "VALUES ('Rock de los 80', 'rock de los 80', ?, ?, ?, ?)", STD)
        for n, (reloj, tipo, cat, dur, etq, arch) in enumerate(ESPACIOS, 1):
            conn.execute("INSERT INTO reloj_slot (reloj_id, orden, tipo, categoria_id, duracion_obj_s, etiqueta, archived, "
                         "created_at, updated_at, created_by, updated_by) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                         (reloj, n, tipo, cat, dur, etq, arch, *STD))
        for sem, dia, dp, reloj, prog, hd, hh in asignaciones():
            conn.execute("INSERT INTO parrilla (semana_id, dia_semana, daypart_id, reloj_id, programa_id, hora_desde, hora_hasta, "
                         "vigente_desde, created_at, updated_at, created_by, updated_by) "
                         "VALUES (?, ?, ?, ?, ?, ?, ?, '2026-01-01', ?, ?, ?, ?)", (sem, dia, dp, reloj, prog, hd, hh, *STD))
        conn.execute("INSERT INTO parrilla_hora (parrilla_id, hora, reloj_id, created_at, updated_at, created_by, updated_by) "
                     "VALUES (57, '06:00', 2, ?, ?, ?, ?)", STD)
    return conn


def geometrias(host) -> dict:
    """`geometria_reloj` de cada reloj con sus espacios activos → {nombre del reloj: geometría}."""
    from leonradio_core.estaciones.programacion import parrilla
    reg = host.entities
    cats = {c["id"]: c for c in parrilla.todas(reg, "categoria", include_archived=True)}
    return {r["nombre"]: parrilla.geometria_reloj(
        r["nombre"], parrilla.todas(reg, "reloj_slot", where={"reloj_id": r["id"]}), cats)
        for r in parrilla.todas(reg, "reloj")}
