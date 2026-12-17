"""A4c-3: reloj por hora (migración 13). `tmp_path` o `:memory:`, datos inventados."""

import json
import sqlite3
from datetime import datetime
from pathlib import Path

import pytest

import v10_sintetica as v10
from leonradio_core import db, entities, estaciones, sdk
from leonradio_core.estaciones.programacion import entidades, migraciones, parrilla

DATOS = Path(__file__).parent / "data" / "celdas_v10.json"
LUNES = 7                                                       # 7 de diciembre de 2026 es lunes


def run(host, name, **args):
    return host.run_command(name, args)


def err(host, name, **args) -> str:
    with pytest.raises(ValueError) as exc:
        run(host, name, **args)
    return str(exc.value)


@pytest.fixture
def host():
    h = sdk.Host(":memory:")
    estaciones.register_all(h)
    return h


def armar(host):
    """Franjas globales, semana vigente, relojes A y B con espacios, uno sin espacios y un programa 'Programa Prueba'."""
    ids = {n: run(host, "daypart.crear", nombre=n, desde=d, hasta=h) for n, d, h in
           (("Madrugada", "00:00", "06:00"), ("Mañana", "06:00", "12:00"), ("Tarde", "12:00", "19:00"), ("Noche", "19:00", "00:00"))}
    run(host, "semana.crear", nombre="Parrilla 2026", vigente_desde="2026-12-01")
    r = {}
    for n in ("Reloj Rock Uno", "Reloj Acústico"):
        r[n] = run(host, "reloj.crear", nombre=n)
        run(host, "slot.crear", reloj_id=r[n], tipo="musica", duracion_obj_s=210)
    r["vacío"] = run(host, "reloj.crear", nombre="Reloj Sin Espacios")
    prog = host.entities.writer("direccion").create("programa", {"nombre": "Programa Prueba"}, who="local")
    return ids, r, prog


def programa_3h(host):
    ids, r, prog = armar(host)
    fila = run(host, "parrilla.crear", dias=[0], daypart_id=ids["Mañana"], programa_id=prog, hora_desde="08:00",
               hora_hasta="11:00", reloj_programa_id=r["Reloj Rock Uno"])[0]
    return ids, r, prog, fila


def celda(host, h, m=0):
    return parrilla.celda_en(host, datetime(2026, 12, LUNES, h, m))


# --- migración --------------------------------------------------------------------------------------------------------
def crear_v12(ruta) -> None:
    v10.crear(ruta)
    real = db.MIGRATIONS
    db.MIGRATIONS = real[:12]
    try:
        db.connect(ruta).close()
    finally:
        db.MIGRATIONS = real


@pytest.fixture
def v12_db(tmp_path):
    ruta = tmp_path / "v12.db"
    crear_v12(ruta)
    return ruta


def test_migracion13_desde_v12_conserva_todo_y_es_idempotente(v12_db):
    viejo = sqlite3.connect(str(v12_db))
    assert viejo.execute("PRAGMA user_version").fetchone()[0] == 12
    assert "parrilla_hora" not in {r[0] for r in viejo.execute("SELECT name FROM sqlite_master")}
    filas = [tuple(r) for r in viejo.execute("SELECT * FROM parrilla ORDER BY id")]
    otras = {t: [tuple(r) for r in viejo.execute(f"SELECT * FROM {t} ORDER BY id")]
             for t in ("daypart", "daypart_horario", "reloj", "programa", "semana")}
    assert len(filas) == 58
    viejo.close()
    conn = db.connect(v12_db)
    assert db.version(conn) == len(db.MIGRATIONS) >= 13
    cols = [r["name"] for r in conn.execute("PRAGMA table_info(parrilla)")]
    assert "reloj_programa_id" in cols
    nuevas = [tuple(r) for r in conn.execute("SELECT * FROM parrilla ORDER BY id")]
    assert len(nuevas) == 58
    idx = cols.index("reloj_programa_id")
    assert [f[:idx] + f[idx + 1:] for f in nuevas] == filas                 # solo se agrega la columna; todo igual
    assert all(f[idx] is None for f in nuevas)                              # sin relleno
    assert conn.execute("SELECT COUNT(*) FROM parrilla_hora").fetchone()[0] == 0
    # Columnas añadidas después de v12 (m15: reloj.formula_id; m23: identidad y línea artística del programa): se comparan sin ellas.
    posteriores = {"formula_id", "publico", "tono", "slogan", "suena", "evita"}
    for t, datos in otras.items():
        cols_t = [r["name"] for r in conn.execute(f"PRAGMA table_info({t})") if r["name"] not in posteriores]
        assert [tuple(r) for r in conn.execute(f"SELECT {', '.join(cols_t)} FROM {t} ORDER BY id")] == datos
    assert entities.check_declaration(conn, entidades.PARRILLA) == []
    assert entities.check_declaration(conn, entidades.PARRILLA_HORA) == []
    esquema = conn.execute("SELECT sql FROM sqlite_master ORDER BY name").fetchall()
    migraciones.m13_reloj_por_hora(conn)                                    # idempotente
    assert conn.execute("SELECT sql FROM sqlite_master ORDER BY name").fetchall() == esquema
    assert [tuple(r) for r in conn.execute("SELECT * FROM parrilla ORDER BY id")] == nuevas
    conn.close()


def test_migracion13_que_falla_deja_v12(v12_db, monkeypatch):
    def m13_rota(conn):
        migraciones.m13_reloj_por_hora(conn)
        raise RuntimeError("falla a medias")
    monkeypatch.setattr(db, "MIGRATIONS", [*db.MIGRATIONS[:12], m13_rota])
    with pytest.raises(RuntimeError):
        db.connect(v12_db)
    viejo = sqlite3.connect(str(v12_db))
    assert viejo.execute("PRAGMA user_version").fetchone()[0] == 12
    assert "parrilla_hora" not in {r[0] for r in viejo.execute("SELECT name FROM sqlite_master")}
    assert "reloj_programa_id" not in {r[1] for r in viejo.execute("PRAGMA table_info(parrilla)")}
    assert viejo.execute("SELECT COUNT(*) FROM parrilla").fetchone()[0] == 58
    viejo.close()


def test_celdas_identicas_en_los_336_instantes_tras_migrar_a_v13(v12_db):
    base = json.loads(DATOS.read_text(encoding="utf-8"))          # línea base generada con `celda_en` de A4a sobre la base v10
    h = sdk.Host(str(v12_db))                                     # abre y migra v12 → v13
    estaciones.register_all(h)
    assert db.version(h.db) >= 13
    despues = v10.celdas(h)
    assert len(base) == len(despues) == 336
    assert [(a, b) for a, b in zip(base, despues) if a != b] == []
    h.db.close()


def test_entidad_solo_programacion(host):
    assert entities.check_declaration(host.db, entidades.PARRILLA_HORA) == []
    with pytest.raises(sdk.PermissionDenied):
        host.entities.writer("direccion").create("parrilla_hora", {"parrilla_id": 1, "hora": "08:00", "reloj_id": 1}, who="local")


# --- reloj por defecto y por hora -----------------------------------------------------------------------------------------
def test_programa_de_una_hora_tiene_un_reloj(host):
    ids, r, prog = armar(host)
    run(host, "parrilla.crear", dias=[0], daypart_id=ids["Mañana"], programa_id=prog, hora_desde="09:00", hora_hasta="10:00",
        reloj_programa_id=r["Reloj Rock Uno"])
    assert celda(host, 9)["reloj_id"] == r["Reloj Rock Uno"] and celda(host, 9)["programa_id"] == prog
    assert celda(host, 10) is None


def test_programa_de_tres_horas_repite_el_reloj_por_defecto(host):
    ids, r, prog, fila = programa_3h(host)
    A = r["Reloj Rock Uno"]
    assert [celda(host, h)["reloj_id"] for h in (8, 9, 10)] == [A, A, A]
    c = celda(host, 9, 30)
    assert (c["programa_id"], c["inicio_hora"].hour, c["fin_hora"].hour, c["parrilla_id"]) == (prog, 8, 11, fila)
    f = host.entities.get("parrilla", fila)
    assert f["reloj_programa_id"] == A and f["reloj_id"] is None


def test_cambiar_el_reloj_de_una_sola_hora(host):
    ids, r, prog, fila = programa_3h(host)
    A, B = r["Reloj Rock Uno"], r["Reloj Acústico"]
    run(host, "parrilla.hora_reloj", parrilla_id=fila, hora="09:00", reloj_id=B)
    assert [celda(host, h)["reloj_id"] for h in (8, 9, 10)] == [A, B, A]
    assert celda(host, 9)["inicio_hora"].hour == 8 and celda(host, 9)["fin_hora"].hour == 11     # el bloque sigue siendo el del programa
    run(host, "parrilla.hora_reloj", parrilla_id=fila, hora="09:00", reloj_id=A)               # cambiar otra vez: actualiza
    run(host, "parrilla.hora_reloj", parrilla_id=fila, hora="09:00", reloj_id=B)
    assert host.db.execute("SELECT COUNT(*) FROM parrilla_hora WHERE archived = 0").fetchone()[0] == 1
    run(host, "parrilla.hora_reloj", parrilla_id=fila, hora="09:00", reloj_id=None)            # quitar: vuelve a A, A, A
    assert [celda(host, h)["reloj_id"] for h in (8, 9, 10)] == [A, A, A]
    assert host.db.execute("SELECT COUNT(*) FROM parrilla_hora").fetchone()[0] == 1             # se archivó, no se borró
    run(host, "parrilla.hora_reloj", parrilla_id=fila, hora="09:00", reloj_id=None)            # quitar lo que no hay: no pasa nada


def test_programa_sin_reloj_por_defecto_y_una_hora_con_reloj(host):
    ids, r, prog = armar(host)
    fila = run(host, "parrilla.crear", dias=[0], daypart_id=ids["Mañana"], programa_id=prog, hora_desde="08:00", hora_hasta="10:00")[0]
    assert celda(host, 8)["reloj_id"] is None                                  # como hoy: un programa sin reloj
    run(host, "parrilla.hora_reloj", parrilla_id=fila, hora="09:00", reloj_id=r["Reloj Acústico"])
    assert [celda(host, h)["reloj_id"] for h in (8, 9)] == [None, r["Reloj Acústico"]]


def test_reloj_por_hora_en_una_franja_sin_programa(host):
    ids, r, prog = armar(host)
    A, B = r["Reloj Rock Uno"], r["Reloj Acústico"]
    fila = run(host, "parrilla.crear", dias=[0], daypart_id=ids["Mañana"], reloj_id=A)[0]
    run(host, "parrilla.hora_reloj", parrilla_id=fila, hora="08:00", reloj_id=B)
    assert [celda(host, h)["reloj_id"] for h in (6, 7, 8, 9, 11)] == [A, A, B, A, A]
    assert celda(host, 8)["programa_id"] is None
    assert err(host, "parrilla.hora_reloj", parrilla_id=fila, hora="12:00", reloj_id=B).startswith("las 12:00 no están")


def test_franja_que_cruza_la_medianoche_usa_la_hora_absoluta(host):
    ids, r, prog = armar(host)
    B = r["Reloj Acústico"]
    fila = run(host, "parrilla.crear", dias=[0], daypart_id=ids["Noche"], reloj_id=r["Reloj Rock Uno"])[0]
    run(host, "parrilla.hora_reloj", parrilla_id=fila, hora="23:00", reloj_id=B)
    assert celda(host, 23)["reloj_id"] == B and celda(host, 22)["reloj_id"] == r["Reloj Rock Uno"]


def test_validaciones_de_hora_y_reloj(host):
    ids, r, prog, fila = programa_3h(host)
    B = r["Reloj Acústico"]
    assert err(host, "parrilla.hora_reloj", parrilla_id=fila, hora="07:00", reloj_id=B) == \
        "las 07:00 no están dentro de esta asignación (08:00–11:00): elige una hora de ese rango"
    assert err(host, "parrilla.hora_reloj", parrilla_id=fila, hora="11:00", reloj_id=B).startswith("las 11:00 no están")
    assert err(host, "parrilla.hora_reloj", parrilla_id=fila, hora="09:30", reloj_id=B) == "las horas van en punto, por ejemplo 06:00"
    assert "no tiene espacios" in err(host, "parrilla.hora_reloj", parrilla_id=fila, hora="09:00", reloj_id=r["vacío"])
    assert err(host, "parrilla.hora_reloj", parrilla_id=fila, hora="09:00", reloj_id=999) == "elige un reloj activo"
    assert err(host, "parrilla.hora_reloj", parrilla_id=999, hora="09:00", reloj_id=B) == "elige una asignación activa"
    run(host, "reloj.archivar", id=B)
    assert err(host, "parrilla.hora_reloj", parrilla_id=fila, hora="09:00", reloj_id=B) == "elige un reloj activo"
    assert host.db.execute("SELECT COUNT(*) FROM parrilla_hora").fetchone()[0] == 0           # todo o nada
    run(host, "parrilla.archivar", id=fila)
    assert err(host, "parrilla.hora_reloj", parrilla_id=fila, hora="09:00", reloj_id=r["Reloj Rock Uno"]) == "elige una asignación activa"


def test_reloj_programa_id_se_valida(host):
    ids, r, prog = armar(host)
    base = dict(dias=[0], daypart_id=ids["Mañana"])
    assert err(host, "parrilla.crear", **base, reloj_id=r["Reloj Rock Uno"], reloj_programa_id=r["Reloj Acústico"]) == \
        "«Reloj de sus horas» es solo para programas: quítalo si la fila es de un reloj"
    prog_ok = dict(base, programa_id=prog, hora_desde="08:00", hora_hasta="10:00")
    assert "no tiene espacios" in err(host, "parrilla.crear", **prog_ok, reloj_programa_id=r["vacío"])
    assert err(host, "parrilla.crear", **prog_ok, reloj_programa_id=999) == "elige un reloj activo"
    assert err(host, "parrilla.crear", **prog_ok, reloj_id=r["Reloj Rock Uno"]) == "elige solo uno: reloj o programa"
    fila = run(host, "parrilla.crear", **prog_ok, reloj_programa_id=r["Reloj Acústico"])[0]
    # pasar la fila a un reloj quita el reloj de sus horas; no se pueden mezclar
    run(host, "parrilla.editar", id=fila, reloj_id=r["Reloj Rock Uno"])
    f = host.entities.get("parrilla", fila)
    assert (f["reloj_id"], f["programa_id"], f["reloj_programa_id"], f["hora_desde"]) == (r["Reloj Rock Uno"], None, None, None)


def test_archivar_un_reloj_usado_por_una_hora_o_por_defecto(host):
    ids, r, prog, fila = programa_3h(host)
    A, B = r["Reloj Rock Uno"], r["Reloj Acústico"]
    assert "está en 1 asignación" in err(host, "reloj.archivar", id=A)                           # reloj por defecto
    run(host, "parrilla.hora_reloj", parrilla_id=fila, hora="10:00", reloj_id=B)
    assert "está en 1 asignación" in err(host, "reloj.archivar", id=B)                           # hora suelta
    run(host, "parrilla.hora_reloj", parrilla_id=fila, hora="10:00", reloj_id=None)
    run(host, "reloj.archivar", id=B)                                                           # ya nadie lo usa
    assert host.entities.get("reloj", B)["archived"] == 1


def test_editar_las_horas_archiva_las_sueltas_que_quedan_fuera(host):
    ids, r, prog, fila = programa_3h(host)
    B = r["Reloj Acústico"]
    run(host, "parrilla.hora_reloj", parrilla_id=fila, hora="08:00", reloj_id=B)
    run(host, "parrilla.hora_reloj", parrilla_id=fila, hora="10:00", reloj_id=B)
    assert run(host, "parrilla.editar", id=fila, hora_desde="08:00", hora_hasta="10:00") == 1      # la de las 10:00 queda fuera
    assert [h["hora"] for h in host.entities.list("parrilla_hora")["items"]] == ["08:00"]
    assert host.db.execute("SELECT COUNT(*) FROM parrilla_hora").fetchone()[0] == 2               # archivada, no borrada
    assert [celda(host, h)["reloj_id"] for h in (8, 9)] == [B, r["Reloj Rock Uno"]]
    # cambiar de franja (Mañana 06–12 → Tarde 12–19) deja fuera las horas que no caben
    assert run(host, "parrilla.editar", id=fila, daypart_id=ids["Tarde"], hora_desde="13:00", hora_hasta="15:00") == 1
    assert host.entities.list("parrilla_hora")["total"] == 0


# --- reloj al aire y hoja ---------------------------------------------------------------------------------------------------
def test_reloj_al_aire_sirve_a_las_horas_de_un_programa(host):
    ids, r, prog, fila = programa_3h(host)
    A, B = r["Reloj Rock Uno"], r["Reloj Acústico"]
    run(host, "parrilla.hora_reloj", parrilla_id=fila, hora="09:00", reloj_id=B)
    assert parrilla.reloj_al_aire(host, A, datetime(2026, 12, LUNES, 8, 10))["minuto"] == 10
    assert parrilla.reloj_al_aire(host, B, datetime(2026, 12, LUNES, 8, 10)) is None
    assert parrilla.reloj_al_aire(host, B, datetime(2026, 12, LUNES, 9, 30)) == {"minuto": 30, "angulo": 180.0}
    assert parrilla.reloj_al_aire(host, A, datetime(2026, 12, LUNES, 9, 30)) is None
    assert parrilla.reloj_al_aire(host, A, datetime(2026, 12, LUNES, 10, 59))["minuto"] == 59


def test_bloques_semana_muestran_los_relojes_por_hora(host):
    ids, r, prog, fila = programa_3h(host)
    A, B = r["Reloj Rock Uno"], r["Reloj Acústico"]
    ids_b = run(host, "parrilla.crear", dias=[0], daypart_id=ids["Mañana"], reloj_id=A)
    ents = host.entities
    args = lambda: (parrilla.todas(ents, "parrilla"), {d["id"]: d for d in parrilla.todas(ents, "daypart")}, {},   # noqa: E731
                    {x["id"]: x for x in parrilla.todas(ents, "reloj")}, {x["id"]: x for x in parrilla.todas(ents, "programa")})
    sin = parrilla.bloques_semana(*args())
    assert [b["detalle"] for b in sin] == ["", ""]                                              # sin cambios: nada que decir
    run(host, "parrilla.hora_reloj", parrilla_id=fila, hora="09:00", reloj_id=B)
    run(host, "parrilla.hora_reloj", parrilla_id=ids_b[0], hora="07:00", reloj_id=B)
    base, programa = parrilla.bloques_semana(*args(), parrilla.sueltas_de(ents))
    assert (base["tipo"], base["titulo"], base["detalle"]) == ("reloj", "Reloj Rock Uno", "2.ª h: Reloj Acústico")
    assert (programa["tipo"], programa["detalle"]) == ("programa", "Reloj Rock Uno · 2.ª h: Reloj Acústico")


# --- panel -------------------------------------------------------------------------------------------------------------------
def _walk(node):
    yield node
    for ch in node.get("children", []):
        yield from _walk(ch)
    for tab in node.get("tabs", []):
        for ch in tab.get("children", []):
            yield from _walk(ch)


def _semana(host):
    tree = host.draw_editor("programacion.parrilla")
    tabs = next(n for n in _walk(tree) if n["t"] == "tabs")
    tab = next(t for t in tabs["tabs"] if t["label"] == "Semana")
    return [n for ch in tab["children"] for n in _walk(ch)]


def _campos(nodos) -> dict:
    form = next((n for n in nodos if n["t"] == "form" and any(f["key"] == "daypart_id" for f in n["fields"])), None)
    return {f["key"]: f for f in form["fields"]} if form else {}


def _por_hora(campos) -> list:
    return sorted(k for k in campos if k.startswith("hora_") and k[5:].isdigit())


def _resumen(host) -> list:
    tabla = next(n for n in _semana(host) if n["t"] == "table" and n["columns"][:3] == ["Día", "Franja", "Qué suena"])
    return [fila[2] for fila in tabla["rows"]]


def test_panel_reloj_de_sus_horas_al_elegir_programa(host):
    ids, r, prog = armar(host)
    run(host, "parrilla.ver", entidad="parrilla")
    assert "reloj_programa_id" not in _campos(_semana(host))
    run(host, "parrilla.campo", programa_id="Programa Prueba")
    campo = _campos(_semana(host))["reloj_programa_id"]
    assert campo["label"] == "Reloj de sus horas" and campo["options"][0] == "(ninguno)" and "Reloj Acústico" in campo["options"]
    for k, v in (("dias", "Lunes"), ("daypart_id", "Mañana (06:00–12:00)"), ("hora_desde", "08:00"), ("hora_hasta", "11:00"),
                 ("reloj_programa_id", "Reloj Rock Uno")):
        run(host, "parrilla.campo", **{k: v})
    run(host, "parrilla.guardar")
    fila = host.entities.list("parrilla")["items"][0]
    assert fila["reloj_programa_id"] == r["Reloj Rock Uno"] and celda(host, 9)["reloj_id"] == r["Reloj Rock Uno"]
    assert _resumen(host) == ["Programa: Programa Prueba · Reloj Rock Uno (3 h)"]
    # elegir un reloj en lugar del programa limpia «Reloj de sus horas» del borrador
    run(host, "parrilla.ver", entidad="parrilla")
    run(host, "parrilla.campo", programa_id="Programa Prueba", reloj_programa_id="Reloj Acústico")
    run(host, "parrilla.campo", reloj_id="Reloj Rock Uno")
    assert host.state["parrilla.sel"]["borrador"]["reloj_programa_id"] == ""


def test_panel_una_fila_por_hora_al_editar(host):
    ids, r, prog, fila = programa_3h(host)
    run(host, "parrilla.ver", entidad="parrilla", id=fila)
    campos = _campos(_semana(host))
    assert _por_hora(campos) == ["hora_08", "hora_09", "hora_10"]
    assert campos["hora_09"]["label"] == "Reloj de las 09:00" and campos["hora_09"]["value"] == "(el de arriba)"
    assert campos["hora_09"]["options"][0] == "(el de arriba)"
    assert campos["reloj_programa_id"]["value"] == "Reloj Rock Uno"
    run(host, "parrilla.campo", hora_09="Reloj Acústico")
    assert celda(host, 9)["reloj_id"] == r["Reloj Acústico"]
    assert _campos(_semana(host))["hora_09"]["value"] == "Reloj Acústico"
    assert _resumen(host) == ["Programa: Programa Prueba · Reloj Rock Uno · 2.ª h: Reloj Acústico"]
    run(host, "parrilla.campo", hora_09="(el de arriba)")
    assert celda(host, 9)["reloj_id"] == r["Reloj Rock Uno"]
    run(host, "parrilla.campo", hora_hasta="09:00")                                  # queda una sola hora: ya no hay filas por hora
    assert _por_hora(_campos(_semana(host))) == []
    # editar las horas deja fuera una hora con cambio: el aviso la cuenta
    run(host, "parrilla.campo", hora_hasta="11:00")
    run(host, "parrilla.campo", hora_10="Reloj Acústico")
    run(host, "parrilla.campo", hora_hasta="10:00")
    assert host.state["parrilla.listo"].startswith("Se archivó 1 reloj de una hora que quedó fuera")


def test_panel_fila_base_con_varias_horas_y_cambio(host):
    ids, r, prog = armar(host)
    fila = run(host, "parrilla.crear", dias=[0], daypart_id=ids["Mañana"], reloj_id=r["Reloj Rock Uno"])[0]
    run(host, "parrilla.ver", entidad="parrilla", id=fila)
    assert len(_por_hora(_campos(_semana(host)))) == 6
    run(host, "parrilla.campo", hora_07="Reloj Acústico")
    assert _resumen(host) == ["Reloj Rock Uno · 2.ª h: Reloj Acústico"]
    nodo = next(n for n in _semana(host) if n["t"] == "custom")
    assert nodo["props"]["bloques"][0]["detalle"] == "2.ª h: Reloj Acústico"
    with pytest.raises(ValueError):
        run(host, "parrilla.campo", hora_20="Reloj Acústico")                         # fuera del rango de la fila
