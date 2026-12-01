"""A4c-2: franjas globales con horas por día (migración 12). `tmp_path` o `:memory:`, datos inventados."""

import json
import logging
import re
import sqlite3
from datetime import datetime
from pathlib import Path

import pytest

import v10_sintetica as v10
from leonradio_core import db, entities, estaciones, sdk
from leonradio_core.estaciones.programacion import entidades, migraciones, parrilla

REPO = Path(__file__).resolve().parents[2]
PROG = REPO / "core" / "src" / "leonradio_core" / "estaciones" / "programacion"
DATOS = Path(__file__).parent / "data" / "celdas_v10.json"
TABLAS = ("parrilla", "daypart", "reloj", "reloj_slot", "assets", "commitments", "programa")


def run(host, name, **args):
    return host.run_command(name, args)


def err(host, name, **args) -> str:
    with pytest.raises(ValueError) as exc:
        run(host, name, **args)
    return str(exc.value)


def conteos(conn) -> dict:
    return {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in TABLAS}


def crear_v11(ruta) -> None:
    """Base sintética v10 migrada solo hasta m11 (lo que tiene hoy el dueño antes de A4c-2)."""
    v10.crear(ruta)
    real = db.MIGRATIONS
    db.MIGRATIONS = real[:11]
    try:
        db.connect(ruta).close()
    finally:
        db.MIGRATIONS = real


@pytest.fixture
def v11_db(tmp_path):
    ruta = tmp_path / "v11.db"
    crear_v11(ruta)
    return ruta


@pytest.fixture
def host():
    h = sdk.Host(":memory:")
    estaciones.register_all(h)
    return h


# --- migración m12 -----------------------------------------------------------------------------------------------------------
def test_base_v11_sintetica(v11_db):
    c = sqlite3.connect(str(v11_db))
    assert c.execute("PRAGMA user_version").fetchone()[0] == 11
    assert c.execute("SELECT COUNT(*) FROM parrilla").fetchone()[0] == 58
    assert "daypart_horario" not in {r[0] for r in c.execute("SELECT name FROM sqlite_master")}
    c.close()


def test_migracion12_desde_v11_conserva_todo_y_es_idempotente(v11_db):
    viejo = sqlite3.connect(str(v11_db))
    viejo.row_factory = sqlite3.Row
    antes = conteos(viejo)
    filas = [tuple(r) for r in viejo.execute(
        "SELECT id, dia_semana, daypart_id, reloj_id, programa_id, hora_desde, hora_hasta, semana_id, archived "
        "FROM parrilla ORDER BY id")]
    originales = [tuple(r) for r in viejo.execute("SELECT id, nombre, desde, hasta FROM daypart ORDER BY id")]
    viejo.close()
    conn = db.connect(v11_db)
    assert db.version(conn) == len(db.MIGRATIONS) >= 12
    despues = conteos(conn)
    assert despues == {**antes, "daypart": 20} and despues["parrilla"] == 58
    # cuatro globales activas con sus horas y las 16 originales archivadas, con su id y nombre
    activas = [tuple(r) for r in conn.execute("SELECT nombre, desde, hasta FROM daypart WHERE archived = 0 ORDER BY desde")]
    assert activas == [("Madrugada", "00:00", "06:00"), ("Mañana", "06:00", "12:00"), ("Tarde", "12:00", "19:00"),
                       ("Noche", "19:00", "00:00")]
    assert [tuple(r) for r in conn.execute("SELECT id, nombre, desde, hasta FROM daypart WHERE id <= 16 ORDER BY id")] == originales
    assert conn.execute("SELECT COUNT(*) FROM daypart WHERE archived = 1").fetchone()[0] == 16
    assert conn.execute("SELECT COUNT(*) FROM daypart WHERE id <= 16 AND archived = 0").fetchone()[0] == 0
    # las 58 filas: mismo id y mismo contenido; solo cambian daypart_id (a una de las 4) y el rastro daypart_legado_id
    nuevas = [tuple(r) for r in conn.execute(
        "SELECT id, dia_semana, daypart_id, reloj_id, programa_id, hora_desde, hora_hasta, semana_id, archived "
        "FROM parrilla ORDER BY id")]
    assert [(f[0], f[1], *f[3:]) for f in nuevas] == [(f[0], f[1], *f[3:]) for f in filas]
    globales = {r[0] for r in conn.execute("SELECT id FROM daypart WHERE archived = 0")}
    assert {f[2] for f in nuevas} == globales
    assert [r[0] for r in conn.execute("SELECT daypart_legado_id FROM parrilla ORDER BY id")] == [f[2] for f in filas]
    # solo los días con horas distintas del predeterminado
    horas = [tuple(r) for r in conn.execute(
        "SELECT d.nombre, h.dia_semana, h.desde, h.hasta, h.created_by FROM daypart_horario h JOIN daypart d ON d.id = h.daypart_id "
        "ORDER BY d.desde, h.dia_semana")]
    assert horas == [("Madrugada", 6, "02:00", "08:00", "sistema"), ("Mañana", 6, "08:00", "13:00", "sistema"),
                     ("Tarde", 4, "12:00", "18:00", "sistema"), ("Tarde", 6, "13:00", "19:00", "sistema"),
                     ("Noche", 4, "18:00", "00:00", "sistema"), ("Noche", 5, "19:00", "02:00", "sistema")]
    assert entities.check_declaration(conn, entidades.DAYPART_HORARIO) == []
    assert entities.check_declaration(conn, entidades.PARRILLA) == []
    esquema = conn.execute("SELECT sql FROM sqlite_master ORDER BY name").fetchall()
    datos = ([tuple(r) for r in conn.execute("SELECT * FROM daypart ORDER BY id")],
             [tuple(r) for r in conn.execute("SELECT * FROM parrilla ORDER BY id")],
             [tuple(r) for r in conn.execute("SELECT * FROM daypart_horario ORDER BY id")])
    migraciones.m12_franjas_globales(conn)                                  # idempotente
    assert conn.execute("SELECT sql FROM sqlite_master ORDER BY name").fetchall() == esquema
    assert ([tuple(r) for r in conn.execute("SELECT * FROM daypart ORDER BY id")],
            [tuple(r) for r in conn.execute("SELECT * FROM parrilla ORDER BY id")],
            [tuple(r) for r in conn.execute("SELECT * FROM daypart_horario ORDER BY id")]) == datos
    conn.close()


def test_migracion12_que_falla_deja_v11(v11_db, monkeypatch):
    def m12_rota(conn):
        migraciones.m12_franjas_globales(conn)
        raise RuntimeError("falla a medias")
    monkeypatch.setattr(db, "MIGRATIONS", [*db.MIGRATIONS[:11], m12_rota])
    with pytest.raises(RuntimeError):
        db.connect(v11_db)
    viejo = sqlite3.connect(str(v11_db))
    assert viejo.execute("PRAGMA user_version").fetchone()[0] == 11
    assert "daypart_horario" not in {r[0] for r in viejo.execute("SELECT name FROM sqlite_master")}
    assert "daypart_legado_id" not in {r[1] for r in viejo.execute("PRAGMA table_info(parrilla)")}
    assert viejo.execute("SELECT COUNT(*) FROM daypart").fetchone()[0] == 16
    assert viejo.execute("SELECT COUNT(*) FROM parrilla WHERE daypart_id <= 16").fetchone()[0] == 58
    viejo.close()


def test_celdas_identicas_tras_migrar_a_v12(v11_db):
    base = json.loads(DATOS.read_text(encoding="utf-8"))          # generado con `celda_en` de A4a (main) sobre la base v10
    h = sdk.Host(str(v11_db))                                     # abre y migra v11 → v12
    estaciones.register_all(h)
    assert db.version(h.db) >= 12
    despues = v10.celdas(h)
    assert len(base) == len(despues) == 336
    assert [(a, b) for a, b in zip(base, despues) if a != b] == []
    h.db.close()


def test_migracion12_con_franjas_modificadas_por_el_usuario(tmp_path, caplog):
    """El usuario cambió nombres y horas: lo que no encaja se deja igual (con aviso) y no se pierde ni cambia ninguna fila."""
    ruta = tmp_path / "usuario.db"
    real = db.MIGRATIONS
    db.MIGRATIONS = real[:11]
    try:
        conn = db.connect(ruta)
    finally:
        db.MIGRATIONS = real
    ahora = "2026-06-01T00:00:00Z"
    std = (ahora, ahora, "prueba", "prueba")
    franjas = [("Matinal", "06:00", "12:00"), ("Mañana", "06:00", "10:00"), ("Mañana Sábado", "07:00", "10:00"),
               ("Tarde Semana", "12:00", "19:00"), ("Tarde Viernes", "12:00", "17:00"),
               ("Noche Semana", "19:00", "00:00"), ("Noche Extra", "20:00", "00:00")]
    with conn:
        for n, d, h in franjas:
            conn.execute("INSERT INTO daypart (nombre, nombre_norm, desde, hasta, created_at, updated_at, created_by, updated_by) "
                         "VALUES (?,?,?,?,?,?,?,?)", (n, n.casefold(), d, h, *std))
        conn.execute("INSERT INTO reloj (nombre, nombre_norm, created_at, updated_at, created_by, updated_by) VALUES ('R','r',?,?,?,?)", std)
        conn.execute("INSERT INTO semana (nombre, nombre_norm, vigente_desde, created_at, updated_at, created_by, updated_by) "
                     "VALUES ('Parrilla 2026','parrilla 2026','2026-01-01',?,?,?,?)", std)
        # «Mañana» (ya global) y «Mañana Sábado» el lunes con horas distintas, y «Noche Semana» y «Noche Extra» también:
        # la segunda de cada par choca y no se une; «Tarde Viernes» sí (el viernes de la Tarde queda en 12–17)
        for dp, dia in ((1, 0), (2, 0), (3, 0), (4, 0), (5, 4), (6, 0), (7, 0), (7, 1)):
            conn.execute("INSERT INTO parrilla (dia_semana, daypart_id, reloj_id, semana_id, vigente_desde, created_at, updated_at, "
                         "created_by, updated_by) VALUES (?,?,1,1,'2026-01-01',?,?,?,?)", (dia, dp, *std))
    antes = [tuple(r) for r in conn.execute("SELECT id, dia_semana, reloj_id, semana_id FROM parrilla ORDER BY id")]
    conn.close()
    with caplog.at_level(logging.WARNING, logger="leonradio.programacion"):
        conn = db.connect(ruta)
    assert [tuple(r) for r in conn.execute("SELECT id, dia_semana, reloj_id, semana_id FROM parrilla ORDER BY id")] == antes
    estado = {r["nombre"]: r["archived"] for r in conn.execute("SELECT nombre, archived FROM daypart")}
    assert estado["Matinal"] == 0                                         # no se reconoce: se deja igual
    assert estado["Mañana"] == 0 and estado["Tarde"] == 0 and estado["Noche"] == 0     # «Mañana» ya era global; las otras se crean
    assert estado["Tarde Semana"] == estado["Tarde Viernes"] == estado["Noche Semana"] == 1
    assert estado["Mañana Sábado"] == 0 and estado["Noche Extra"] == 0                   # chocan: no se unen
    ids = {r["nombre"]: r["id"] for r in conn.execute("SELECT id, nombre FROM daypart")}
    assert conn.execute("SELECT daypart_id FROM parrilla WHERE id = 3").fetchone()[0] == ids["Mañana Sábado"]    # sin tocar
    assert tuple(conn.execute("SELECT daypart_id, daypart_legado_id FROM parrilla WHERE id = 5").fetchone()) == (ids["Tarde"], 5)
    assert [tuple(r) for r in conn.execute("SELECT dia_semana, desde, hasta FROM daypart_horario WHERE daypart_id = ?",
                                           (ids["Tarde"],))] == [(4, "12:00", "17:00")]
    assert conn.execute("SELECT COUNT(*) FROM parrilla").fetchone()[0] == 8
    avisos = [r.getMessage() for r in caplog.records if r.name == "leonradio.programacion"]
    assert any("«Mañana Sábado» no se unió" in a for a in avisos) and any("«Noche Extra» no se unió" in a for a in avisos)
    assert any("no se reconoce" in a for a in avisos)
    conn.close()


# --- entidad y horario efectivo ----------------------------------------------------------------------------------------------
def test_entidad_horario_solo_programacion(host):
    assert entities.check_declaration(host.db, entidades.DAYPART_HORARIO) == []
    with pytest.raises(sdk.PermissionDenied):
        host.entities.writer("direccion").create("daypart_horario", {"daypart_id": 1, "dia_semana": 0, "desde": "06:00",
                                                                     "hasta": "12:00"}, who="local")


def nuevas(host):
    """Cuatro franjas globales, un reloj con un espacio y una semana vigente."""
    ids = {n: run(host, "daypart.crear", nombre=n, desde=d, hasta=h) for n, d, h in
           (("Madrugada", "00:00", "06:00"), ("Mañana", "06:00", "12:00"), ("Tarde", "12:00", "19:00"), ("Noche", "19:00", "00:00"))}
    run(host, "semana.crear", nombre="Parrilla 2026", vigente_desde="2026-12-01")
    reloj = run(host, "reloj.crear", nombre="Reloj Rock Uno")
    run(host, "slot.crear", reloj_id=reloj, tipo="musica", duracion_obj_s=210)
    return ids, reloj


def viernes_largo(host, ids):
    """Viernes como en la emisora de ejemplo: Tarde 12–18 y Noche 18–00."""
    run(host, "horario.ajustar", daypart_id=ids["Tarde"], dias=[4], desde="12:00", hasta="18:00")
    run(host, "horario.ajustar", daypart_id=ids["Noche"], dias=[4], desde="18:00", hasta="00:00")


def test_horario_efectivo_es_el_unico_que_decide(host):
    ids, reloj = nuevas(host)
    man = host.entities.get("daypart", ids["Mañana"])
    assert parrilla.horario_efectivo(man, 4, {})["desde"] == "06:00" and parrilla.horario_efectivo(man, None, {})["hasta"] == "12:00"
    run(host, "horario.ajustar", daypart_id=ids["Mañana"], dias=[4], desde="07:00", hasta="12:00")
    hor = parrilla.horarios_de(host.entities)
    viernes, lunes = parrilla.horario_efectivo(man, 4, hor), parrilla.horario_efectivo(man, 0, hor)
    assert (viernes["desde"], viernes["hasta"], viernes["nombre"]) == ("07:00", "12:00", "Mañana")
    assert (lunes["desde"], lunes["hasta"]) == ("06:00", "12:00")
    assert (man["desde"], man["hasta"]) == ("06:00", "12:00")              # la franja guardada no cambia
    # ningún otro sitio de las reglas lee las horas de una franja directamente
    texto = (PROG / "parrilla.py").read_text(encoding="utf-8")
    assert not re.search(r"\b(dp2?|dayparts\[[^\]]+\])\[[\"'](desde|hasta)[\"']\]", texto)


def test_celda_en_usa_las_horas_del_dia(host):
    ids, reloj = nuevas(host)
    run(host, "parrilla.crear", dias=[0, 4], daypart_id=ids["Mañana"], reloj_id=reloj)
    run(host, "horario.ajustar", daypart_id=ids["Mañana"], dias=[4], desde="07:00", hasta="11:00")
    celda = lambda d, h: parrilla.celda_en(host, datetime(2026, 12, d, h))      # 7 = lunes, 11 = viernes  # noqa: E731
    assert celda(7, 6) is not None and celda(7, 12) is None                     # lunes: 06–12
    assert celda(11, 6) is None and celda(11, 10) is not None and celda(11, 11) is None      # viernes: 07–11
    assert celda(11, 10)["daypart"]["desde"] == "07:00"


def test_ajustar_validaciones(host):
    ids, reloj = nuevas(host)
    man = ids["Mañana"]
    assert err(host, "horario.ajustar", daypart_id=man, dias=[4], desde="07:30", hasta="13:00") == "las horas van en punto, por ejemplo 06:00"
    assert "misma hora" in err(host, "horario.ajustar", daypart_id=man, dias=[4], desde="07:00", hasta="07:00")
    assert err(host, "horario.ajustar", daypart_id=man, dias=[], desde="07:00", hasta="13:00") == "elige los días"
    assert err(host, "horario.ajustar", daypart_id=999, dias=[4], desde="07:00", hasta="12:00") == "elige una franja activa"
    assert host.entities.list("daypart_horario")["total"] == 0
    run(host, "horario.ajustar", daypart_id=man, dias=[4], desde="07:00", hasta="12:00")
    run(host, "horario.ajustar", daypart_id=man, dias=[4], desde="08:00", hasta="12:00")              # reajusta: no duplica
    assert host.entities.list("daypart_horario")["total"] == 1
    run(host, "horario.ajustar", daypart_id=man, dias=[4], desde="06:00", hasta="12:00")              # iguala al predeterminado
    assert host.entities.list("daypart_horario")["total"] == 0
    run(host, "horario.ajustar", daypart_id=man, dias=[5], desde="06:00", hasta="12:00")              # y no guarda nada
    assert host.entities.list("daypart_horario")["total"] == 0
    run(host, "horario.ajustar", daypart_id=man, dias=[0, 1], desde="07:00", hasta="12:00")
    run(host, "horario.quitar", daypart_id=man, dias=[0])
    assert [h["dia_semana"] for h in host.entities.list("daypart_horario")["items"]] == [1]
    assert host.db.execute("SELECT COUNT(*) FROM daypart_horario").fetchone()[0] == 3                  # nada se borra: se archiva
    run(host, "daypart.archivar", id=man)
    assert err(host, "horario.ajustar", daypart_id=man, dias=[4], desde="07:00", hasta="12:00") == "elige una franja activa"


def test_franjas_que_se_pisan(host):
    ids, reloj = nuevas(host)
    noche, madru, tarde = ids["Noche"], ids["Madrugada"], ids["Tarde"]
    msg = err(host, "horario.ajustar", daypart_id=noche, dias=[4], desde="19:00", hasta="02:00")      # la cola pisa la Madrugada del sábado
    assert msg == "«Noche» y «Madrugada» se pisarían el sábado: ajusta las horas para que una termine cuando empieza la otra"
    assert host.entities.list("daypart_horario")["total"] == 0                                        # todo o nada
    run(host, "horario.ajustar", daypart_id=madru, dias=[5], desde="02:00", hasta="06:00")            # dejarle lugar a la cola
    run(host, "horario.ajustar", daypart_id=noche, dias=[4], desde="19:00", hasta="02:00")
    assert "«Noche» y «Madrugada» se pisarían el sábado" in err(host, "horario.ajustar", daypart_id=noche, dias=[4],
                                                                  desde="19:00", hasta="03:00")
    assert "«Madrugada» y «Noche» se pisarían el sábado" in err(host, "horario.quitar", daypart_id=madru, dias=[5])   # volver al 00:00 las pisa
    assert "«Tarde» y «Noche» se pisarían el lunes" in err(host, "horario.ajustar", daypart_id=tarde, dias=[0], desde="12:00", hasta="20:00")
    assert sorted((h["dia_semana"], h["desde"], h["hasta"]) for h in host.entities.list("daypart_horario")["items"]) == [
        (4, "19:00", "02:00"), (5, "02:00", "06:00")]
    # los huecos no son error: se avisan en el panel
    run(host, "horario.ajustar", daypart_id=tarde, dias=[0], desde="12:00", hasta="17:00")
    textos = [n.get("text") for n in _tab(host.draw_editor("programacion.parrilla"), "Franjas") if n["t"] == "label"]
    assert any(t and t.startswith("Hay horas sin franja: de lunes 17:00 a lunes 19:00") for t in textos)


def test_programa_anidado_fuera_de_la_franja_efectiva_del_dia(host):
    ids, reloj = nuevas(host)
    prog = host.entities.writer("direccion").create("programa", {"nombre": "Programa Prueba"}, who="local")
    noche = ids["Noche"]
    viernes_largo(host, ids)
    run(host, "parrilla.crear", dias=[4], daypart_id=noche, programa_id=prog, hora_desde="18:00", hora_hasta="20:00")   # cabe el viernes
    assert "debe quedar dentro de la franja «Noche» (19:00–00:00) el lunes" in err(
        host, "parrilla.crear", dias=[0], daypart_id=noche, programa_id=prog, hora_desde="18:00", hora_hasta="20:00")  # el lunes no
    msg = err(host, "horario.ajustar", daypart_id=noche, dias=[4], desde="19:00", hasta="00:00")       # igualar al predeterminado
    assert msg == ("«Programa Prueba» dejaría de quedar dentro de «Noche» el viernes (19:00–00:00): cambia las horas del programa "
                   "antes de ajustar la franja")
    assert err(host, "horario.quitar", daypart_id=noche, dias=[4]) == msg
    assert [(h["dia_semana"], h["desde"]) for h in host.entities.list("daypart_horario")["items"]
            if h["daypart_id"] == noche] == [(4, "18:00")]                                              # sin cambios
    fila = host.entities.list("parrilla")["items"][0]
    run(host, "parrilla.editar", id=fila["id"], hora_desde="19:00")
    run(host, "horario.quitar", daypart_id=noche, dias=[4])
    assert [h for h in host.entities.list("daypart_horario")["items"] if h["daypart_id"] == noche] == []


def test_solape_usa_las_horas_de_cada_dia(host):
    ids, reloj = nuevas(host)
    extra = run(host, "daypart.crear", nombre="Media mañana", desde="10:00", hasta="14:00")
    run(host, "horario.ajustar", daypart_id=ids["Mañana"], dias=[1], desde="06:00", hasta="09:00")     # martes: 06–09
    run(host, "parrilla.crear", dias=[0, 1], daypart_id=ids["Mañana"], reloj_id=reloj)
    assert "ya hay «Mañana» el lunes en esa semana" in err(host, "parrilla.crear", dias=[0], daypart_id=extra, reloj_id=reloj)
    assert run(host, "parrilla.crear", dias=[1], daypart_id=extra, reloj_id=reloj)                     # martes la Mañana termina a las 09
    assert "«Mañana» y «Media mañana» se pisarían el martes" in err(host, "horario.ajustar", daypart_id=ids["Mañana"], dias=[1],
                                                                      desde="06:00", hasta="11:00")


def test_restaurar_una_franja_archivada_que_se_cruza(host):
    ids, reloj = nuevas(host)
    vieja = run(host, "daypart.crear", nombre="Mañana Viernes", desde="06:00", hasta="12:00")
    run(host, "daypart.archivar", id=vieja)
    assert err(host, "daypart.restaurar", id=vieja) == ("«Mañana Viernes» se cruzaría con «Mañana» el lunes: archiva o ajusta una de las "
                                                        "dos antes de restaurar")
    assert host.entities.get("daypart", vieja)["archived"] == 1


# --- panel ------------------------------------------------------------------------------------------------------------------
def _walk(node):
    yield node
    for ch in node.get("children", []):
        yield from _walk(ch)
    for tab in node.get("tabs", []):
        for ch in tab.get("children", []):
            yield from _walk(ch)


def _tab(tree, label):
    tabs = next(n for n in _walk(tree) if n["t"] == "tabs")
    tab = next(t for t in tabs["tabs"] if t["label"] == label)
    return [n for ch in tab["children"] for n in _walk(ch)]


def test_panel_franjas_rejilla_y_formulario(host):
    ids, reloj = nuevas(host)
    run(host, "horario.ajustar", daypart_id=ids["Tarde"], dias=[6], desde="13:00", hasta="19:00")
    run(host, "horario.ajustar", daypart_id=ids["Mañana"], dias=[6], desde="08:00", hasta="13:00")
    run(host, "horario.ajustar", daypart_id=ids["Madrugada"], dias=[6], desde="00:00", hasta="08:00")     # sin hueco el domingo
    nodos = _tab(host.draw_editor("programacion.parrilla"), "Franjas")
    rejilla = next(n for n in nodos if n["t"] == "table" and n["columns"][:2] == ["Franja", "Predeterminado"] and len(n["columns"]) == 9)
    assert rejilla["columns"][2:] == ["Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom"] and len(rejilla["rows"]) == 4
    manana = next(r for r in rejilla["rows"] if r[0] == "Mañana")
    assert manana[1] == "06:00–12:00" and manana[2] == "06:00–12:00" and manana[8] == "• 08:00–13:00"      # el día que difiere se marca
    assert any(n["t"] == "label" and n["text"].startswith("Los días con •") for n in nodos)
    assert not any(n["t"] == "label" and n["tone"] == "warn" for n in nodos)                       # 4 franjas parejas: sin huecos ni cruces
    form = next(n for n in nodos if n["t"] == "form" and {f["key"] for f in n["fields"]} == {"franja", "dias", "desde", "hasta"})
    dias = next(f for f in form["fields"] if f["key"] == "dias")
    assert dias["options"][1:6] == ["Lunes a jueves", "Viernes", "Sábado", "Domingo", "Todos"]
    # ajustar desde el formulario
    assert err(host, "parrilla.horario_aplicar") == "elige la franja"
    assert host.state["parrilla.aviso"] == "No se guardó: elige la franja."
    run(host, "horario.ajustar", daypart_id=ids["Tarde"], dias=[4], desde="12:00", hasta="18:00")
    for k, v in (("franja", "Noche"), ("dias", "Viernes"), ("desde", "18:00"), ("hasta", "00:00")):
        run(host, "parrilla.horario_campo", **{k: v})
    run(host, "parrilla.horario_aplicar")
    assert host.state["parrilla.listo"] == "Horas de «Noche» ajustadas (Viernes: 18:00–00:00)."
    assert [(h["dia_semana"], h["desde"]) for h in host.entities.list("daypart_horario")["items"]
            if h["daypart_id"] == ids["Noche"]] == [(4, "18:00")]
    run(host, "parrilla.horario_quitar")
    assert host.state["parrilla.listo"] == "«Noche» vuelve a sus horas predeterminadas (Viernes)."
    run(host, "parrilla.horario_campo", dias="Lunes a jueves", desde="19:00", hasta="19:00")
    assert "misma hora" in err(host, "parrilla.horario_aplicar")
    assert host.state["parrilla.aviso"].startswith("No se guardó: la franja no puede empezar")
    with pytest.raises(ValueError):
        run(host, "parrilla.horario_campo", mal="x")


def test_hoja_semana_usa_las_franjas_globales_y_sus_horas(host):
    ids, reloj = nuevas(host)
    run(host, "parrilla.crear", dias=[0, 4], daypart_id=ids["Noche"], reloj_id=reloj)
    viernes_largo(host, ids)
    nodo = next(n for n in _tab(host.draw_editor("programacion.parrilla"), "Semana") if n["t"] == "custom")
    bloques = {b["dia"]: (b["desde_min"], b["hasta_min"]) for b in nodo["props"]["bloques"]}
    assert bloques == {0: (1140, 1440), 4: (1080, 1440)}                        # el viernes la Noche empieza a las 18:00
    franjas = [(f["nombre"], f["desde_min"], f["hasta_min"]) for f in nodo["props"]["franjas"] if f["dia"] == 4]
    assert franjas == [("Madrugada", 0, 360), ("Mañana", 360, 720), ("Tarde", 720, 1080), ("Noche", 1080, 1440)]


def test_migracion12_ignora_las_franjas_ya_archivadas_de_una_siembra_anterior(tmp_path):
    """Forma de la base real: 10 franjas archivadas de antes (con filas archivadas) + las 16 activas; las archivadas no cuentan."""
    ruta = tmp_path / "real.db"
    v10.crear(ruta)
    real = db.MIGRATIONS
    db.MIGRATIONS = real[:11]
    try:
        conn = db.connect(ruta)
    finally:
        db.MIGRATIONS = real
    ahora = "2026-06-01T00:00:00Z"
    std = (ahora, ahora, "prueba", "prueba")
    viejas = [("Tarde Semana x", "12:00", "19:00"), ("Noche Semana x", "19:00", "00:00"), ("Madrugada y mañana", "00:00", "10:00"),
              ("Media mañana", "09:00", "12:00"), ("Mediodía", "12:00", "14:00"), ("Primera tarde", "14:00", "16:00"),
              ("Media tarde", "16:00", "18:00"), ("Última tarde", "18:00", "20:00"), ("Atardecer", "19:00", "21:00"),
              ("Día fin de semana", "08:00", "20:00"), ("Madrugada Sábado y", "00:00", "10:00")]
    with conn:
        for n, d, h in viejas:
            conn.execute("INSERT INTO daypart (nombre, nombre_norm, desde, hasta, archived, created_at, updated_at, created_by, "
                         "updated_by) VALUES (?,?,?,?,1,?,?,?,?)", (n, n.casefold(), d, h, *std))
        # filas archivadas apuntando a las franjas archivadas; la franja archivada «Madrugada Sábado y» sí empieza por una palabra base
        for dp in range(17, 17 + len(viejas)):
            conn.execute("INSERT INTO parrilla (dia_semana, daypart_id, reloj_id, semana_id, vigente_desde, archived, created_at, "
                         "updated_at, created_by, updated_by) VALUES (1,?,1,1,'2026-01-01',1,?,?,?,?)", (dp, *std))
    archivadas = [tuple(r) for r in conn.execute("SELECT id, dia_semana, daypart_id, archived FROM parrilla WHERE daypart_id >= 17")]
    conn.close()
    assert len(archivadas) == len(viejas)
    c = db.connect(ruta)
    activas = [r["nombre"] for r in c.execute("SELECT nombre FROM daypart WHERE archived = 0 ORDER BY desde")]
    assert sorted(activas) == sorted(["Madrugada", "Mañana", "Tarde", "Noche"])
    assert [tuple(r) for r in c.execute("SELECT id, dia_semana, daypart_id, archived FROM parrilla WHERE daypart_id >= 17 "
                                        "AND daypart_legado_id IS NULL")] == archivadas      # siguen apuntando a su franja archivada
    horas = [tuple(r) for r in c.execute("SELECT dia_semana FROM daypart_horario ORDER BY id")]
    assert len(horas) == 6                                                                   # solo los de siempre: ninguno espurio
    assert c.execute("SELECT COUNT(*) FROM daypart WHERE archived = 0 AND id <= 16").fetchone()[0] == 0
    assert c.execute("SELECT COUNT(*) FROM parrilla WHERE daypart_id <= 16").fetchone()[0] == 0
    c.close()
    h = sdk.Host(str(ruta))
    estaciones.register_all(h)
    base = json.loads(DATOS.read_text(encoding="utf-8"))
    assert [(a, b) for a, b in zip(base, v10.celdas(h)) if a != b] == []
    h.db.close()
