"""Base v10 SINTÉTICA (datos inventados) que imita la forma de la parrilla de una emisora: 16 franjas, 58 filas, programas
anidados, una franja que cruza la medianoche, filas archivadas y vigencias distintas. Solo SQL literal: no usa las reglas
del producto, para poder generar la línea base con el código de `main` y compararla después de migrar."""

from datetime import datetime, timedelta

from leonradio_core import db

AHORA = "2026-06-01T00:00:00Z"
STD = (AHORA, AHORA, "prueba", "prueba")
LUNES = datetime(2026, 12, 7)                    # lunes: 14 días × 24 h = 336 instantes (hora de la emisora)

# nombre, desde, hasta (la «Semana» vale de lunes a jueves; viernes, sábado y domingo difieren)
FRANJAS = [
    ("Madrugada Semana", "00:00", "06:00"), ("Madrugada Viernes", "00:00", "06:00"),
    ("Madrugada Sábado", "00:00", "06:00"), ("Madrugada Domingo", "02:00", "08:00"),
    ("Mañana Semana", "06:00", "12:00"), ("Mañana Viernes", "06:00", "12:00"),
    ("Mañana Sábado", "06:00", "12:00"), ("Mañana Domingo", "08:00", "13:00"),
    ("Tarde Semana", "12:00", "19:00"), ("Tarde Viernes", "12:00", "18:00"),
    ("Tarde Sábado", "12:00", "19:00"), ("Tarde Domingo", "13:00", "19:00"),
    ("Noche Semana", "19:00", "00:00"), ("Noche Viernes", "18:00", "00:00"),
    ("Noche Sábado", "19:00", "02:00"), ("Noche Domingo", "19:00", "00:00"),
]
PROGRAMAS = ["Programa Alfa", "Programa Beta", "Programa Gama", "Programa Delta", "Programa Épsilon", "Programa Zeta"]


def _franja(nombre: str) -> int:
    return 1 + [f[0] for f in FRANJAS].index(nombre)


def filas() -> list[tuple]:
    """(dia, daypart_id, reloj_id, programa_id, hora_desde, hora_hasta, vigente_desde, vigente_hasta, archived)"""
    out: list[tuple] = []
    desde = "2026-01-01"
    dias_franja = {"Semana": (0, 1, 2, 3), "Viernes": (4,), "Sábado": (5,), "Domingo": (6,)}
    for base in ("Madrugada", "Mañana", "Tarde", "Noche"):                       # 28 filas base, vigentes todo 2026 en adelante
        for sufijo, dias in dias_franja.items():
            for d in dias:
                out.append((d, _franja(f"{base} {sufijo}"), 1, None, None, None, desde, None, 0))
    sem = (0, 1, 2, 3)
    out += [(d, _franja("Mañana Semana"), None, 1, "08:00", "10:00", desde, None, 0) for d in sem]        # programa de 2 h
    out += [(d, _franja("Mañana Semana"), None, 2, "10:00", "12:00", desde, None, 0) for d in sem]
    out += [(d, _franja("Tarde Semana"), None, 3, "15:00", "18:00", desde, None, 0) for d in sem]
    out += [(d, _franja("Noche Semana"), None, 4, "22:00", "00:00", desde, None, 0) for d in sem]        # llega a medianoche
    out += [(4, _franja("Noche Viernes"), None, 4, "21:00", "00:00", desde, None, 0)]
    out += [(6, _franja("Mañana Domingo"), None, 5, "10:00", "13:00", desde, None, 0)]
    out += [(5, _franja("Noche Sábado"), None, 6, "23:00", "02:00", desde, None, 0)]                      # cruza la medianoche
    out += [(d, _franja("Mañana Semana"), 2, None, None, None, desde, None, 1) for d in (1, 2, 3)]        # archivadas
    out += [(d, _franja("Tarde Semana"), 2, None, None, None, desde, "2026-06-30", 0) for d in (0, 1, 3)]  # vigencia vencida
    out += [(2, _franja("Tarde Semana"), 2, None, None, None, "2026-12-10", None, 0)]                     # empieza a mitad de la ventana
    out += [(d, _franja("Madrugada Semana"), 2, None, None, None, "2027-01-01", None, 0) for d in sem]    # por empezar
    return out


def crear(path) -> None:
    """Crea la base v10 en `path` (con las migraciones reales hasta m10 y luego filas a mano)."""
    completas = db.MIGRATIONS
    db.MIGRATIONS = completas[:10]
    try:
        conn = db.connect(path)
    finally:
        db.MIGRATIONS = completas
    with conn:
        for nombre, d, h in FRANJAS:
            conn.execute("INSERT INTO daypart (nombre, nombre_norm, desde, hasta, archived, created_at, updated_at, created_by, "
                         "updated_by) VALUES (?, ?, ?, ?, 0, ?, ?, ?, ?)", (nombre, nombre.casefold(), d, h, *STD))
        for nombre in ("Reloj Rock Uno", "Reloj Acústico"):
            conn.execute("INSERT INTO reloj (nombre, nombre_norm, archived, created_at, updated_at, created_by, updated_by) "
                         "VALUES (?, ?, 0, ?, ?, ?, ?)", (nombre, nombre.casefold(), *STD))
        for reloj, tipo, dur in ((1, "musica", 210), (1, "tanda", 180), (2, "musica", 200), (2, "jingle", 15)):
            conn.execute("INSERT INTO reloj_slot (reloj_id, orden, tipo, duracion_obj_s, archived, created_at, updated_at, "
                         "created_by, updated_by) VALUES (?, ?, ?, ?, 0, ?, ?, ?, ?)", (reloj, dur, tipo, dur, *STD))
        for nombre in PROGRAMAS:
            conn.execute("INSERT INTO programa (nombre, nombre_norm, archived, created_at, updated_at, created_by, updated_by) "
                         "VALUES (?, ?, 0, ?, ?, ?, ?)", (nombre, nombre.casefold(), *STD))
        for dia, dp, reloj, prog, hd, hh, vd, vh, arch in filas():
            conn.execute("INSERT INTO parrilla (dia_semana, daypart_id, reloj_id, programa_id, hora_desde, hora_hasta, "
                         "vigente_desde, vigente_hasta, archived, created_at, updated_at, created_by, updated_by) "
                         "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (dia, dp, reloj, prog, hd, hh, vd, vh, arch, *STD))
    conn.close()


def instantes() -> list[datetime]:
    return [LUNES + timedelta(hours=h) for h in range(14 * 24)]


def celdas(host) -> list:
    """`celda_en` en los 336 instantes → [[instante, null | [reloj_id, programa_id, inicio, fin, palabra base de la franja]]]."""
    from leonradio_core.estaciones.programacion import parrilla
    out = []
    for cuando in instantes():
        c = parrilla.celda_en(host, cuando)
        out.append([cuando.isoformat(), None if c is None else [
            c["reloj_id"], c["programa_id"], c["inicio_hora"].isoformat(), c["fin_hora"].isoformat(),
            c["daypart"]["nombre"].split()[0]]])
    return out
