"""A4a: franjas, relojes, espacios, categorías y parrilla (Programación). `:memory:` o carpetas temporales, datos inventados."""

import json
import re
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from leonradio_core import db, entities, estaciones, sdk
from leonradio_core.estaciones.programacion import dimensiones, entidades, migraciones, parrilla
from leonradio_core.server import create_app

REPO = Path(__file__).resolve().parents[2]
PROG = REPO / "core" / "src" / "leonradio_core" / "estaciones" / "programacion"
NUEVAS = ("daypart", "reloj", "reloj_slot", "parrilla", "categoria", "categoria_criterio")


@pytest.fixture
def host():
    h = sdk.Host(":memory:")
    estaciones.register_all(h)
    return h


def run(host, name, **args):
    return host.run_command(name, args)


def pieza(host, **kw) -> int:
    v = {"path": f"x/{len(kw)}-{kw.get('title', 'p')}.wav", "kind": "music", "title": "Pieza Uno", "status": "active", **kw}
    cur = host.db.execute(f"INSERT INTO assets ({', '.join(v)}) VALUES ({', '.join('?' * len(v))})", list(v.values()))
    host.db.commit()
    return cur.lastrowid


def base(host):
    """Semana «Parrilla 2026» (desde 01/12/2026), franja Mañana 06–10, reloj de rock con 6 espacios y la parrilla lunes a viernes."""
    run(host, "semana.crear", nombre="Parrilla 2026", vigente_desde="2026-12-01")
    man = run(host, "daypart.crear", nombre="Mañana", desde="06:00", hasta="10:00")
    reloj = run(host, "reloj.crear", nombre="Reloj Rock Uno")
    for tipo, dur in (("musica", 210), ("jingle", 15), ("musica", 200), ("pisador", 10), ("tanda", 180), ("mencion", 20)):
        run(host, "slot.crear", reloj_id=reloj, tipo=tipo, duracion_obj_s=dur)
    filas = run(host, "parrilla.crear", dias=[0, 1, 2, 3, 4], daypart_id=man, reloj_id=reloj)
    return man, reloj, filas


def err(host, name, **args) -> str:
    with pytest.raises(ValueError) as exc:
        run(host, name, **args)
    return str(exc.value)


# --- migración ---------------------------------------------------------------------------------------------------------
def base_v7(path, monkeypatch):
    monkeypatch.setattr(db, "MIGRATIONS", db.MIGRATIONS[:7])
    conn = db.connect(path)
    for i in range(3):
        conn.execute("INSERT INTO assets (path, kind, title) VALUES (?, 'music', ?)", (f"v{i}.mp3", f"Pieza {i}"))
    conn.commit()
    return conn


def test_migracion8_desde_v7(tmp_path, monkeypatch):
    base_v7(tmp_path / "v7.db", monkeypatch).close()
    monkeypatch.undo()
    conn = db.connect(tmp_path / "v7.db")
    assert db.version(conn) == len(db.MIGRATIONS) >= 9
    tablas = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert set(NUEVAS) <= tablas
    for t in NUEVAS:
        cols = {r["name"] for r in conn.execute(f"PRAGMA table_info({t})")}
        assert {"archived", "created_at", "updated_at", "created_by", "updated_by"} <= cols
    assert conn.execute("SELECT COUNT(*) FROM assets").fetchone()[0] == 3
    antes = conn.execute("SELECT sql FROM sqlite_master ORDER BY name").fetchall()
    migraciones.m8_parrilla(conn)            # idempotente
    assert conn.execute("SELECT sql FROM sqlite_master ORDER BY name").fetchall() == antes
    conn.close()


def test_migracion8_que_falla_deja_v7(tmp_path, monkeypatch):
    base_v7(tmp_path / "v7.db", monkeypatch).close()

    def m8_rota(conn):
        migraciones.m8_parrilla(conn)
        raise RuntimeError("falla a medias")
    monkeypatch.setattr(db, "MIGRATIONS", [*db.MIGRATIONS[:7], m8_rota])
    with pytest.raises(RuntimeError):
        db.connect(tmp_path / "v7.db")
    viejo = sqlite3.connect(str(tmp_path / "v7.db"))
    assert viejo.execute("PRAGMA user_version").fetchone()[0] == 7
    assert not {r[0] for r in viejo.execute("SELECT name FROM sqlite_master")} & set(NUEVAS)
    viejo.close()


def test_declaraciones_y_solo_agrega(host):
    for e in (entidades.DAYPART, entidades.RELOJ, entidades.RELOJ_ESPACIO, entidades.PARRILLA, entidades.CATEGORIA,
              entidades.CATEGORIA_CRITERIO, entidades.SEMANA):
        assert entities.check_declaration(host.db, e) == [], e.name
    for f in PROG.glob("*.py"):
        texto = f.read_text(encoding="utf-8")
        if f.name == "migraciones.py":               # la única que reconstruye una tabla: m16 (A4d-bloque, tope de 60:00 en música)
            ini = texto.index("def m16_bloque_musica")
            texto = texto[:ini] + texto[texto.index("# A4d-1: catálogo inicial"):]
        assert not re.search(r"DROP TABLE|RENAME|DELETE FROM", texto), f.name


def test_checks_de_la_tabla_parrilla(host):
    man = run(host, "daypart.crear", nombre="Mañana", desde="06:00", hasta="10:00")
    reloj = run(host, "reloj.crear", nombre="R")
    ahora = "2026-12-01T00:00:00Z"
    sql = ("INSERT INTO parrilla (dia_semana, daypart_id, reloj_id, programa_id, vigente_desde, created_at, updated_at, "
           "created_by, updated_by) VALUES (?, ?, ?, ?, '2026-12-01', ?, ?, 'x', 'x')")
    for args in ((0, 999, reloj, None), (0, man, reloj, 1), (0, man, None, None), (9, man, reloj, None)):
        with pytest.raises(sqlite3.IntegrityError):
            host.db.execute(sql, (*args, ahora, ahora))
    host.db.rollback()


# --- dueño y riesgo ----------------------------------------------------------------------------------------------------
def test_solo_programacion_escribe(host):
    man, reloj, _ = base(host)
    for estacion in ("direccion", "al_aire", "produccion"):
        w = host.entities.writer(estacion)
        for name, valores in (("reloj", {"nombre": "X"}), ("daypart", {"nombre": "X"}), ("reloj_slot", {"tipo": "tanda"}),
                              ("parrilla", {"dia_semana": 1}), ("categoria", {"nombre": "X"}), ("semana", {"nombre": "X"})):
            with pytest.raises(sdk.PermissionDenied):
                w.create(name, valores, who="local")
        ctx = sdk.Context(host, estacion, frozenset({"entities.read"}))
        assert ctx.entities.list("reloj")["total"] == 1 and ctx.entities.list("parrilla")["total"] == 5


DATOS = ["daypart.crear", "daypart.editar", "daypart.archivar", "daypart.restaurar", "reloj.crear", "reloj.editar",
         "reloj.archivar", "reloj.restaurar", "slot.crear", "slot.editar", "slot.archivar", "slot.restaurar", "slot.mover",
         "parrilla.crear", "parrilla.editar", "parrilla.archivar", "parrilla.restaurar", "categoria.crear",
         "categoria.editar", "categoria.archivar", "categoria.restaurar", "categoria.criterio_agregar",
         "categoria.criterio_quitar", "parrilla.campo", "parrilla.guardar", "parrilla.criterio", "semana.crear", "semana.editar",
         "semana.archivar", "semana.restaurar", "horario.ajustar", "horario.quitar", "parrilla.horario_aplicar",
         "parrilla.horario_quitar", "parrilla.hora_reloj", "parrilla.color"]
NORMAL = ["parrilla.ver", "parrilla.abrir", "parrilla.cerrar", "parrilla.archivados", "parrilla.semana",
          "parrilla.horario_campo"]


def test_riesgo_de_comandos(host):
    nuestros = [n for n in host.commands if n.split(".")[0] in ("daypart", "reloj", "slot", "parrilla", "categoria", "semana", "horario")]
    assert sorted(nuestros) == sorted(DATOS + NORMAL)
    assert all(host.command_risk[n] == "datos" for n in DATOS)
    assert all(host.command_risk[n] == "normal" for n in NORMAL)


def test_http_firma_y_errores_en_400(tmp_path, monkeypatch):
    monkeypatch.setenv("LEONRADIO_CONFIG", str(tmp_path / "ajustes" / "config.json"))
    monkeypatch.setenv("LEONRADIO_DB", str(tmp_path / "ajustes" / "leonradio.db"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "localappdata"))
    app = create_app(tick=False, ui_dir=Path("/nonexistent"), addon_dirs=[])
    with TestClient(app) as c:
        r = c.post("/api/commands/reloj.crear", json={"args": {"nombre": "Reloj Rock Uno"}})
        assert r.status_code == 200
        assert app.state.host.entities.get("reloj", r.json()["result"])["created_by"] == "local"
        dup = c.post("/api/commands/reloj.crear", json={"args": {"nombre": " reloj rock uno"}})
        assert dup.status_code == 400 and dup.json()["detail"] == "ya existe un registro igual"
        mal = c.post("/api/commands/daypart.crear", json={"args": {"nombre": "X", "desde": "06:30", "hasta": "07:00"}})
        assert mal.status_code == 400 and "IntegrityError" not in mal.text and "SELECT" not in mal.text


# --- franjas -----------------------------------------------------------------------------------------------------------
def test_daypart(host):
    run(host, "daypart.crear", nombre="Mañana", desde="06:00", hasta="10:00")
    assert err(host, "daypart.crear", nombre="  mañana ", desde="11:00", hasta="12:00") == "ya existe un registro igual"
    for malo in ("06:30", "6:00", "24:00"):
        assert err(host, "daypart.crear", nombre="X", desde=malo, hasta="10:00") == "las horas van en punto, por ejemplo 06:00"
    assert "misma hora" in err(host, "daypart.crear", nombre="Y", desde="06:00", hasta="06:00")
    assert run(host, "daypart.crear", nombre="Noche", desde="22:00", hasta="02:00")
    assert err(host, "daypart.crear", nombre="Z", desde="07:00") == "falta «hasta»"


# --- relojes y espacios -------------------------------------------------------------------------------------------------
def test_reloj_y_espacios(host):
    reloj = run(host, "reloj.crear", nombre="Reloj Rock Uno")
    cat = run(host, "categoria.crear", nombre="Rock 80")
    a = run(host, "slot.crear", reloj_id=reloj, tipo="musica", categoria_id=cat, duracion_obj_s=210)
    b = run(host, "slot.crear", reloj_id=reloj, tipo="jingle", duracion_obj_s=15)
    c = run(host, "slot.crear", reloj_id=reloj, tipo="tanda", duracion_obj_s=180, etiqueta="Tanda uno")
    orden = lambda: [s["id"] for s in sorted(host.entities.list("reloj_slot")["items"], key=lambda s: s["orden"])]  # noqa: E731
    assert orden() == [a, b, c]
    run(host, "slot.mover", id=c, delta=-1)
    assert orden() == [a, c, b]
    run(host, "slot.mover", id=a, delta=-1)          # extremo: no hace nada
    run(host, "slot.mover", id=b, delta=1)
    assert orden() == [a, c, b]
    casos = [
        (dict(tipo="coro", duracion_obj_s=10), "el tipo debe ser"),
        (dict(tipo="jingle", duracion_obj_s=0), "la duración va como mm:ss"),
        (dict(tipo="jingle", duracion_obj_s=1801), "la duración va como mm:ss"),
        (dict(tipo="jingle", duracion_obj_s=True), "la duración va como mm:ss"),
        (dict(tipo="jingle", duracion_obj_s=10, etiqueta="x" * 81), "la etiqueta admite hasta 80 caracteres"),
        (dict(tipo="jingle", duracion_obj_s=10, categoria_id=cat), "solo la música lleva categoría"),
        (dict(tipo="tanda", duracion_obj_s=10, categoria_id=cat), "solo la música lleva categoría"),
        (dict(tipo="musica", duracion_obj_s=10, categoria_id=999), "elige una categoría activa"),
    ]
    for valores, texto in casos:
        assert texto in err(host, "slot.crear", reloj_id=reloj, **valores)
    assert err(host, "slot.crear", reloj_id=999, tipo="tanda", duracion_obj_s=10) == "elige un reloj activo"
    run(host, "slot.archivar", id=b)
    assert orden() == [a, c]
    assert err(host, "categoria.archivar", id=cat) == ("«Rock 80» está en 1 espacio de relojes («Reloj Rock Uno»). "
                                                         "Cámbiala o quítala primero.")
    assert "solo la música" in err(host, "slot.editar", id=a, tipo="jingle")
    run(host, "reloj.archivar", id=reloj)
    assert "elige un reloj activo" == err(host, "slot.crear", reloj_id=reloj, tipo="tanda", duracion_obj_s=10)


def test_resumen_reloj_es_aviso(host):
    reloj = run(host, "reloj.crear", nombre="Reloj Rock Uno")
    for i in range(14):
        run(host, "slot.crear", reloj_id=reloj, tipo="musica", duracion_obj_s=210 if i < 13 else 60)
    r = parrilla.resumen_reloj(host, reloj)
    assert r["espacios"] == 14 and r["planeado_s"] == 13 * 210 + 60 and r["diferencia_s"] == r["planeado_s"] - 3600
    s = run(host, "slot.crear", reloj_id=reloj, tipo="musica", duracion_obj_s=1)      # sigue guardando aunque no sume 3600
    assert parrilla.resumen_reloj(host, reloj)["espacios"] == 15 and s


# --- parrilla -----------------------------------------------------------------------------------------------------------
def test_parrilla_crear_y_validaciones(host):
    man, reloj, filas = base(host)
    assert len(filas) == 5 and host.entities.list("parrilla")["total"] == 5
    sab = run(host, "parrilla.crear", dias=[5], daypart_id=man, reloj_id=reloj, notas="x")
    assert len(sab) == 1
    prog = host.entities.writer("direccion").create("programa", {"nombre": "Programa Prueba"}, who="local")
    assert run(host, "parrilla.crear", dias=[6], daypart_id=man, programa_id=prog, hora_desde="07:00", hora_hasta="09:00")
    vacio = run(host, "reloj.crear", nombre="Reloj Vacío")
    otra = run(host, "daypart.crear", nombre="Tarde", desde="14:00", hasta="18:00")
    ok = dict(daypart_id=otra, reloj_id=reloj)
    assert err(host, "parrilla.crear", dias=[1], daypart_id=otra, reloj_id=reloj, programa_id=prog) == "elige solo uno: reloj o programa"
    assert err(host, "parrilla.crear", dias=[1], daypart_id=otra) == "elige un reloj o un programa"
    for dias in ([], [1, 1], [7], [-1], [True], "1"):
        assert err(host, "parrilla.crear", dias=dias, **ok) == "elige los días"
    for k in ("vigente_desde", "vigente_hasta"):               # la vigencia ya no es de la asignación (A4c-1): es de la semana
        assert err(host, "parrilla.crear", dias=[1], **{**ok, k: "2026-12-01"}) == f"«Asignación» no tiene el campo «{k}»"
    msg = err(host, "parrilla.crear", dias=[1], **{**ok, "reloj_id": vacio})
    assert msg.startswith("el reloj «") and msg.endswith("no tiene espacios: ábrelo en la pestaña «Relojes», agrégalos y vuelve")
    assert err(host, "parrilla.crear", dias=[1], **{**ok, "reloj_id": 999}) == "elige un reloj activo"
    assert err(host, "parrilla.crear", dias=[1], **{**ok, "daypart_id": 999}) == "elige una franja activa"
    assert err(host, "parrilla.crear", dias=[1], daypart_id=otra, programa_id=999) == "elige un programa activo"
    assert host.entities.list("parrilla")["total"] == 7            # nada a medias


def test_crear_todo_o_nada(host):
    man, reloj, _ = base(host)
    n = host.entities.list("parrilla")["total"]
    # sábado libre pero lunes ocupado: la segunda fila choca y la primera se deshace
    assert "ya hay «Mañana» el lunes" in err(host, "parrilla.crear", dias=[5, 0], daypart_id=man, reloj_id=reloj)
    assert host.entities.list("parrilla")["total"] == n


def test_solapes(host):
    man, reloj, filas = base(host)
    media = run(host, "daypart.crear", nombre="Media mañana", desde="09:00", hasta="12:00")
    assert err(host, "parrilla.crear", dias=[0], daypart_id=media, reloj_id=reloj) == \
        "ya hay «Mañana» el lunes en esa semana: cambia la franja o archiva la otra asignación"
    # medianoche: lunes 22–02 choca con martes 01–03
    noche = run(host, "daypart.crear", nombre="Noche", desde="22:00", hasta="02:00")
    madru = run(host, "daypart.crear", nombre="Madrugada", desde="01:00", hasta="03:00")
    run(host, "parrilla.crear", dias=[0], daypart_id=noche, reloj_id=reloj)
    assert err(host, "parrilla.crear", dias=[1], daypart_id=madru, reloj_id=reloj) == \
        "ya hay «Noche» el lunes en esa semana: cambia la franja o archiva la otra asignación"
    assert run(host, "parrilla.crear", dias=[0], daypart_id=madru, reloj_id=reloj)   # lunes 01–03 no choca
    # domingo 22–02 se sigue en el lunes 00–02: choca con la Madrugada del lunes
    assert err(host, "parrilla.crear", dias=[6], daypart_id=noche, reloj_id=reloj) == \
        "ya hay «Madrugada» el lunes en esa semana: cambia la franja o archiva la otra asignación"
    # editar la franja y restaurar aplican la misma regla
    run(host, "parrilla.crear", dias=[5], daypart_id=media, reloj_id=reloj)
    run(host, "parrilla.crear", dias=[5], daypart_id=madru, reloj_id=reloj)
    assert "ya hay" in err(host, "daypart.editar", id=media, desde="02:00")           # 02–12 pisa la Madrugada del sábado
    run(host, "parrilla.archivar", id=filas[1])
    nueva = run(host, "parrilla.crear", dias=[1], daypart_id=media, reloj_id=reloj)
    assert "ya hay" in err(host, "parrilla.restaurar", id=filas[1]) and nueva
    # los solapes son dentro de UNA semana: en otra semana (con otras fechas) la misma franja y día caben
    run(host, "semana.editar", id=1, vigente_hasta="2026-12-31")
    otra = run(host, "semana.crear", nombre="Parrilla 2027", vigente_desde="2027-01-01")
    assert err(host, "parrilla.crear", dias=[0], daypart_id=media, reloj_id=reloj) == "elige la semana"   # ya hay dos
    assert run(host, "parrilla.crear", dias=[0], daypart_id=man, reloj_id=reloj, semana_id=otra)


def test_archivar_sin_borrar(host):
    man, reloj, filas = base(host)
    assert err(host, "daypart.archivar", id=man) == "«Mañana» está en 5 asignaciones de la pestaña «Semana». Quítalas primero."
    assert err(host, "reloj.archivar", id=reloj) == ("«Reloj Rock Uno» está en 5 asignaciones de la pestaña «Semana». "
                                                      "Quítalas primero.")
    assert host.state["parrilla.aviso"] == ("No se pudo archivar: «Reloj Rock Uno» está en 5 asignaciones de la pestaña "
                                            "«Semana». Quítalas primero.")
    total = host.db.execute("SELECT COUNT(*) FROM parrilla").fetchone()[0]
    for f in filas:
        run(host, "parrilla.archivar", id=f)
    assert host.db.execute("SELECT COUNT(*) FROM parrilla").fetchone()[0] == total
    assert host.entities.list("parrilla")["total"] == 0
    run(host, "daypart.archivar", id=man)
    run(host, "reloj.archivar", id=reloj)
    assert host.entities.list("daypart")["total"] == 0
    assert "archivada" in err(host, "parrilla.editar", id=filas[0], notas="x")
    assert "franja está archivada" in err(host, "parrilla.restaurar", id=filas[0])
    prog = host.entities.writer("direccion").create("programa", {"nombre": "Programa Prueba"}, who="local")
    run(host, "daypart.restaurar", id=man)
    fp = run(host, "parrilla.crear", dias=[6], daypart_id=man, programa_id=prog, hora_desde="07:00", hora_hasta="09:00")
    host.entities.writer("direccion").archive("programa", prog, who="local")       # Dirección puede archivar: no se bloquea
    assert "programa" in err(host, "parrilla.crear", dias=[5], daypart_id=man, programa_id=prog, hora_desde="07:00", hora_hasta="09:00")
    run(host, "parrilla.archivar", id=fp[0])
    assert "programa está archivado" in err(host, "parrilla.restaurar", id=fp[0])


# --- resolución ---------------------------------------------------------------------------------------------------------
def hora(y, m, d, h, mi=0):
    return datetime(y, m, d, h, mi)          # naive = hora local de la emisora


def test_celda_en(host):
    man, reloj, filas = base(host)
    assert hora(2026, 12, 7, 8).weekday() == 0
    c = parrilla.celda_en(host, hora(2026, 12, 7, 8, 15))
    assert (c["daypart"]["nombre"], c["reloj_id"], c["programa_id"]) == ("Mañana", reloj, None)
    assert (c["inicio_hora"].strftime("%H:%M"), c["fin_hora"].strftime("%H:%M")) == ("08:00", "09:00")
    assert parrilla.celda_en(host, hora(2026, 12, 7, 10)) is None            # el fin es exclusivo
    assert parrilla.celda_en(host, hora(2026, 12, 7, 5, 59)) is None
    assert parrilla.celda_en(host, hora(2026, 12, 12, 8)) is None            # sábado
    utc = datetime(2026, 12, 7, 13, 15, tzinfo=timezone.utc)
    assert parrilla.celda_en(host, utc)["parrilla_id"] == c["parrilla_id"]
    assert parrilla.celda_en(host, hora(2026, 11, 30, 8)) is None            # antes de la vigencia de la semana
    run(host, "parrilla.archivar", id=filas[1])
    assert parrilla.celda_en(host, hora(2026, 12, 8, 8)) is None             # archivada
    noche = run(host, "daypart.crear", nombre="Noche", desde="22:00", hasta="02:00")
    run(host, "parrilla.crear", dias=[0], daypart_id=noche, reloj_id=reloj)
    for cuando in (hora(2026, 12, 7, 23), hora(2026, 12, 8, 1, 30)):
        assert parrilla.celda_en(host, cuando)["daypart"]["nombre"] == "Noche"
    assert parrilla.celda_en(host, hora(2026, 12, 8, 2)) is None
    run(host, "semana.editar", id=1, vigente_hasta="2026-12-06")
    assert parrilla.celda_en(host, hora(2026, 12, 7, 8)) is None             # vigencia vencida: la lleva la semana
    run(host, "semana.editar", id=1, vigente_hasta=None)
    assert parrilla.celda_en(host, hora(2026, 12, 7, 8))["semana_id"] == 1
    run(host, "semana.archivar", id=1)
    assert parrilla.celda_en(host, hora(2026, 12, 7, 8)) is None             # semana archivada: no suena nada de ella


def test_celda_en_sin_zona(host, monkeypatch):
    base(host)
    monkeypatch.setitem(host.config, "timezone", "No/Existe")
    assert parrilla.celda_en(host, hora(2026, 12, 7, 8)) is not None      # sin zona usa la hora del equipo y no falla


# --- categorías y dimensiones --------------------------------------------------------------------------------------------
def test_categorias_y_dimensiones(host):
    gid = host.entities.writer("programacion").create("genero", {"nombre": "Rock"}, who="local")
    cid = run(host, "categoria.crear", nombre="Rock de los 80", descripcion="Prueba",
              criterios=[{"dimension": "decada", "valor": "80s"}, {"dimension": "genero", "valor": "rock"}])
    crit = parrilla.criterios_de(host.entities, cid)
    assert [(c["dimension"], c["valor"]) for c in crit] == [("decada", "80s"), ("genero", str(gid))]
    assert err(host, "categoria.criterio_agregar", categoria_id=cid, dimension="decada", valor="80S") == "ese criterio ya está en la categoría"
    assert "la década va como" in err(host, "categoria.criterio_agregar", categoria_id=cid, dimension="decada", valor="ochentas")
    assert "género activo" in err(host, "categoria.criterio_agregar", categoria_id=cid, dimension="genero", valor="Jazz")
    assert "dimensión válida" in err(host, "categoria.criterio_agregar", categoria_id=cid, dimension="ciudad", valor="x")
    run(host, "categoria.criterio_agregar", categoria_id=cid, dimension="decada", valor="90s")
    sql, params = dimensiones.condicion_sql(parrilla.criterios_de(host.entities, cid))
    assert sql == "decade IN (?, ?) AND genero_id IN (?)" and params == ["80s", "90s", gid]
    assert dimensiones.condicion_sql([]) == ("", [])
    run(host, "categoria.criterio_quitar", id=crit[0]["id"])
    assert len(parrilla.criterios_de(host.entities, cid)) == 2
    assert "ya existe" in err(host, "categoria.crear", nombre="rock de los 80")


# --- panel -----------------------------------------------------------------------------------------------------------------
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


def test_panel_parrilla(host):
    man, reloj, filas = base(host)
    run(host, "reloj.crear", nombre="Reloj Dos")
    run(host, "daypart.crear", nombre="Tarde", desde="14:00", hasta="18:00")
    prog = host.entities.writer("direccion").create("programa", {"nombre": "Programa Prueba"}, who="local")
    run(host, "parrilla.crear", dias=[6], daypart_id=man, programa_id=prog, hora_desde="07:00", hora_hasta="09:00")
    assert host.editors["programacion.parrilla"][0].station == "programacion"
    tree = host.draw_editor("programacion.parrilla")
    tabs = next(n for n in _walk(tree) if n["t"] == "tabs")
    assert [t["label"] for t in tabs["tabs"]] == ["Semana", "Relojes", "Franjas", "Categorías", "Momentos", "Fórmulas", "Rankings"]
    nodo = next(n for n in _tab(tree, "Semana") if n["t"] == "custom" and n["component"] == "semana")
    bl = nodo["props"]["bloques"]
    assert {(b["dia"], b["tipo"], b["titulo"]) for b in bl} == (
        {(d, "reloj", "Reloj Rock Uno") for d in range(5)} | {(6, "programa", "Programa Prueba")})
    assert nodo["props"]["command"] == "parrilla.ver" and set(nodo["props"]["ahora"]) == {"dia", "min"}
    run(host, "parrilla.abrir", id=reloj)
    nodes = _tab(host.draw_editor("programacion.parrilla"), "Relojes")
    tablas = [n for n in nodes if n["t"] == "table"]
    assert [r[:2] for r in tablas[0]["rows"]] == [["Reloj Dos", "0:00 de 60:00"], ["Reloj Rock Uno", "10:35 de 60:00"]]
    avisos = [n["text"] for n in nodes if n["t"] == "label" and n["tone"] == "warn"]
    assert len(avisos) == 1 and "Faltan 49:25: agrega o ajusta espacios." in avisos[0]     # sin aviso con 0 espacios
    espacios = tablas[1]
    assert [r[0] for r in espacios["rows"]] == ["1", "2", "3", "4", "5", "6"] and espacios["rows"][0][1] == "Música"
    assert [a["label"] for a in espacios["rows"][0][-1]["actions"]] == ["Bajar", "Editar", "Archivar"]
    assert [a["label"] for a in espacios["rows"][1][-1]["actions"]] == ["Subir", "Bajar", "Editar", "Archivar"]
    assert [a["label"] for a in espacios["rows"][-1][-1]["actions"]] == ["Subir", "Editar", "Archivar"]
    franjas = next(n for n in _tab(host.draw_editor("programacion.parrilla"), "Franjas") if n["t"] == "table")
    assert len(franjas["rows"]) == 2
    texto = json.dumps(host.draw_editor("programacion.parrilla"), ensure_ascii=False)
    assert "Jonathan" not in texto and '"path"' not in texto and "Error en el editor" not in texto


def test_panel_formularios_y_aviso(host):
    man, reloj, _ = base(host)
    run(host, "parrilla.ver", entidad="parrilla")
    run(host, "parrilla.campo", dias="Lunes a viernes")
    assert err(host, "parrilla.guardar").startswith("falta")
    assert host.state["parrilla.aviso"].startswith("No se guardó: falta")
    with pytest.raises(ValueError, match="no es un valor válido"):
        run(host, "parrilla.campo", notas=["x"])
    run(host, "parrilla.ver", entidad="daypart")
    run(host, "parrilla.campo", nombre="Tarde", desde="14:00", hasta="18:00")
    nuevo = run(host, "parrilla.guardar")
    assert host.state["parrilla.listo"] == "Franja «Tarde» creada."
    nodes = _tab(host.draw_editor("programacion.parrilla"), "Franjas")
    assert any(n["t"] == "form" for n in nodes)
    assert err(host, "parrilla.campo", hasta="19:30") == "las horas van en punto, por ejemplo 06:00"
    assert host.state["parrilla.aviso"] == "No se guardó: las horas van en punto, por ejemplo 06:00."
    assert host.entities.get("daypart", nuevo)["hasta"] == "18:00"
    # asignación nueva desde el formulario, con textos de la pantalla
    run(host, "parrilla.ver", entidad="parrilla")
    for k, v in (("dias", "Sábado"), ("daypart_id", "Mañana (06:00–10:00)"), ("reloj_id", "Reloj Rock Uno")):
        run(host, "parrilla.campo", **{k: v})
    assert len(run(host, "parrilla.guardar")) == 1
    assert host.entities.list("parrilla", where={"dia_semana": 5})["total"] == 1
    assert host.entities.list("parrilla", where={"dia_semana": 5})["items"][0]["semana_id"] == 1          # la semana elegida


def test_importar_en_cualquier_orden():
    for modulo in ("leonradio_core.db", "leonradio_core.sdk", "leonradio_core.estaciones.programacion"):
        subprocess.run([sys.executable, "-I", "-c", f"import {modulo}"], check=True, cwd=REPO / "core" / "src",
                       env={"PYTHONPATH": str(REPO / "core" / "src"), "SYSTEMROOT": "C:\\Windows"})


# --- ronda de arreglos ---------------------------------------------------------------------------------------------------------
def test_duracion_mm_ss(host):
    reloj = run(host, "reloj.crear", nombre="R")
    for valor, seg in (("3:30", 210), ("210", 210), (" 0:01 ", 1), ("30:00", 1800), (45, 45)):
        sid = run(host, "slot.crear", reloj_id=reloj, tipo="jingle", duracion_obj_s=valor)
        assert host.entities.get("reloj_slot", sid)["duracion_obj_s"] == seg
    for malo in ("30:01", "0:00", "3:75", "abc", "-5", "1801"):
        assert "la duración va como mm:ss" in err(host, "slot.crear", reloj_id=reloj, tipo="jingle", duracion_obj_s=malo)


def test_tope_de_texto_en_el_formulario(host):
    run(host, "parrilla.ver", entidad="reloj")
    with pytest.raises(ValueError, match="demasiado largo"):
        run(host, "parrilla.campo", notas="x" * 2001)
    assert "notas" not in host.state["parrilla.sel"]["borrador"]
    run(host, "parrilla.campo", notas="x" * 2000)


def test_vista_semanal_muestra_la_semana_elegida(host):
    man, reloj, filas = base(host)             # «Parrilla 2026»: lunes a viernes, desde 2026-12-01
    run(host, "semana.editar", id=1, vigente_hasta="2026-12-31")
    otra = run(host, "semana.crear", nombre="Parrilla 2027", vigente_desde="2027-01-01")
    run(host, "parrilla.crear", dias=[5], daypart_id=man, reloj_id=reloj, semana_id=otra)
    nodo = lambda: next(n for n in _tab(host.draw_editor("programacion.parrilla"), "Semana")  # noqa: E731
                        if n["t"] == "custom")["props"]["bloques"]
    lista = lambda: next(n for n in _tab(host.draw_editor("programacion.parrilla"), "Semana") if n["t"] == "table")  # noqa: E731
    run(host, "parrilla.semana", id=1)
    assert sorted(b["dia"] for b in nodo()) == [0, 1, 2, 3, 4] and len(lista()["rows"]) == 5
    assert "Vigencia" not in lista()["columns"]                                   # la vigencia es de la semana
    run(host, "parrilla.semana", semana="parrilla 2027")                          # el desplegable manda el nombre
    assert [b["dia"] for b in nodo()] == [5] and len(lista()["rows"]) == 1
    textos = [n["text"] for n in _tab(host.draw_editor("programacion.parrilla"), "Semana") if n["t"] == "label"]
    assert any("Vigente desde el 01/01/2027, sin fecha final: hoy no está vigente" in t for t in textos)
    assert err(host, "parrilla.semana", semana="No existe") == "elige una semana de la lista"
    run(host, "semana.archivar", id=otra)                                         # la elegida se archivó: vuelve a una activa
    assert sorted(b["dia"] for b in nodo()) == [0, 1, 2, 3, 4]
    assert "Semana «Parrilla 2027» archivada. Deja de aplicar 1 asignación." in host.state["parrilla.listo"]


def test_precheck_de_archivar_en_el_panel(host):
    man, reloj, filas = base(host)
    cat = run(host, "categoria.crear", nombre="Rock 80")
    s = run(host, "slot.crear", reloj_id=reloj, tipo="musica", categoria_id=cat, duracion_obj_s="3:30")
    textos = lambda pestana: [n.get("text") or n.get("label") for n in _tab(host.draw_editor("programacion.parrilla"), pestana)  # noqa: E731
                              if n["t"] in ("label", "button")]
    run(host, "parrilla.ver", entidad="daypart", id=man, archivar=True)
    t = textos("Franjas")
    assert "No se puede archivar todavía" in t and "Entendido" in t and "Archivar" not in t
    assert "«Mañana» está en 5 asignaciones de la pestaña «Semana». Quítalas primero." in t
    run(host, "parrilla.ver", entidad="categoria", id=cat, archivar=True)
    assert any("«Rock 80» está en 1 espacio de relojes («Reloj Rock Uno»)" in x for x in textos("Categorías"))
    # espacio: confirmación con su lugar, archivar y restaurar desde «Archivados»
    run(host, "parrilla.abrir", id=reloj)
    run(host, "parrilla.ver", entidad="slot", id=s, archivar=True)
    assert "¿Archivar el espacio 7 (Música · Rock 80)?" in textos("Relojes")
    run(host, "slot.archivar", id=s)
    assert host.state["parrilla.listo"] == "Espacio archivado. Puedes restaurarlo desde «Archivados»."
    run(host, "parrilla.archivados", entidad="slot", ver=True)
    tabla = [n for n in _tab(host.draw_editor("programacion.parrilla"), "Relojes") if n["t"] == "table"][1]
    assert [a["label"] for a in tabla["rows"][0][-1]["actions"]] == ["Restaurar"]
    run(host, "slot.restaurar", id=s)
    assert host.entities.get("reloj_slot", s)["archived"] == 0


def test_primera_vez_y_vigente_desde_precargada(host):
    textos = lambda: [n.get("text") for n in _tab(host.draw_editor("programacion.parrilla"), "Semana") if n["t"] == "label"]  # noqa: E731
    botones = lambda: [n["label"] for n in _tab(host.draw_editor("programacion.parrilla"), "Semana") if n["t"] == "button"]  # noqa: E731
    assert any(t.startswith("Aún no hay semanas") for t in textos()) and "Nueva semana" in botones()
    assert "crea primero una semana" in err(host, "parrilla.ver", entidad="parrilla")
    run(host, "parrilla.ver", entidad="semana")                                   # «Vigente desde» arranca con hoy
    form = next(n for n in _tab(host.draw_editor("programacion.parrilla"), "Semana") if n["t"] == "form")
    campos = {f["key"]: f for f in form["fields"]}
    assert campos["vigente_desde"]["label"] == "Vigente desde" and re.fullmatch(r"\d\d/\d\d/\d{4}", campos["vigente_desde"]["value"])
    assert campos["vigente_hasta"]["label"] == "Vigente hasta (opcional)"
    run(host, "parrilla.campo", nombre="Parrilla 2026")
    run(host, "parrilla.campo", vigente_hasta="31/12/2026")
    run(host, "parrilla.guardar")
    assert host.state["parrilla.listo"] == "Semana «Parrilla 2026» creada."
    sem = host.entities.list("semana")["items"][0]
    assert sem["vigente_hasta"] == "2026-12-31" and host.state["parrilla.semana"] == sem["id"]
    assert any(t.startswith("Antes de armar la semana necesitas una franja") for t in textos())
    man = run(host, "daypart.crear", nombre="Mañana", desde="06:00", hasta="10:00")
    assert "Te falta un reloj con espacios: créalo en la pestaña «Relojes»." in textos()
    prog = host.entities.writer("direccion").create("programa", {"nombre": "Programa Prueba"}, who="local")
    host.entities.writer("direccion").archive("programa", prog, who="local")            # archivado: no cuenta
    assert "Nueva asignación" not in botones()
    reloj = run(host, "reloj.crear", nombre="Reloj Rock Uno")
    run(host, "slot.crear", reloj_id=reloj, tipo="tanda", duracion_obj_s=60)
    assert "Nueva asignación" in botones()
    run(host, "parrilla.ver", entidad="parrilla")
    form = next(n for n in _tab(host.draw_editor("programacion.parrilla"), "Semana") if n["t"] == "form")
    assert "vigente_desde" not in {f["key"] for f in form["fields"]}              # la asignación hereda la vigencia de la semana
    assert man


# --- enmienda 2: programas con su horario dentro de una franja -----------------------------------------------------------------
def v8_con_filas(path, monkeypatch, n=46):
    monkeypatch.setattr(db, "MIGRATIONS", db.MIGRATIONS[:8])
    conn = db.connect(path)
    now = "2026-12-01T00:00:00Z"
    std = (now, now, "x", "x")
    conn.execute("INSERT INTO daypart (nombre, nombre_norm, desde, hasta, created_at, updated_at, created_by, updated_by) "
                 "VALUES ('Mañana','mañana','06:00','12:00',?,?,?,?)", std)
    conn.execute("INSERT INTO reloj (nombre, nombre_norm, created_at, updated_at, created_by, updated_by) VALUES ('R','r',?,?,?,?)", std)
    for i in range(n):
        conn.execute("INSERT INTO parrilla (dia_semana, daypart_id, reloj_id, vigente_desde, created_at, updated_at, created_by, "
                     "updated_by) VALUES (?, 1, 1, ?, ?, ?, ?, ?)", (i % 7, f"20{i % 50:02d}-01-01", *std))
    conn.commit()
    return conn


def test_migracion9_conserva_las_filas_base(tmp_path, monkeypatch):
    v8_con_filas(tmp_path / "v8.db", monkeypatch).close()
    viejo = sqlite3.connect(str(tmp_path / "v8.db"))
    antes = viejo.execute("SELECT id, dia_semana, daypart_id, reloj_id, vigente_desde FROM parrilla ORDER BY id").fetchall()
    assert len(antes) == 46 and viejo.execute("PRAGMA user_version").fetchone()[0] == 8
    viejo.close()
    monkeypatch.undo()
    conn = db.connect(tmp_path / "v8.db")
    assert db.version(conn) == len(db.MIGRATIONS) >= 9
    assert [tuple(r) for r in conn.execute("SELECT id, dia_semana, daypart_id, reloj_id, vigente_desde FROM parrilla ORDER BY id")] \
        == [tuple(r) for r in antes]
    assert conn.execute("SELECT COUNT(*) FROM parrilla WHERE hora_desde IS NULL AND hora_hasta IS NULL").fetchone()[0] == 46
    esquema = conn.execute("SELECT sql FROM sqlite_master ORDER BY name").fetchall()
    migraciones.m9_programa_en_franja(conn)            # idempotente
    assert conn.execute("SELECT sql FROM sqlite_master ORDER BY name").fetchall() == esquema
    assert entities.check_declaration(conn, entidades.PARRILLA) == []
    conn.close()


@pytest.fixture
def manana(host):
    """Semana «Parrilla 2026», Mañana 06–12 con reloj base de lunes a viernes y dos programas inventados."""
    run(host, "semana.crear", nombre="Parrilla 2026", vigente_desde="2026-12-01")
    man = run(host, "daypart.crear", nombre="Mañana Semana", desde="06:00", hasta="12:00")
    reloj = run(host, "reloj.crear", nombre="Reloj Rock Uno")
    run(host, "slot.crear", reloj_id=reloj, tipo="musica", duracion_obj_s="3:30")
    base_ = run(host, "parrilla.crear", dias=[0, 1, 2, 3, 4], daypart_id=man, reloj_id=reloj)
    w = host.entities.writer("direccion")
    return man, reloj, base_, w.create("programa", {"nombre": "El Jolgorio"}, who="local"), \
        w.create("programa", {"nombre": "La Escuela del Rock"}, who="local")


def test_programa_anidado_en_la_franja(host, manana):
    man, reloj, base_, jolgorio, escuela = manana
    n = host.entities.list("parrilla")["total"]
    ids = run(host, "parrilla.crear", dias=[0], daypart_id=man, programa_id=jolgorio, hora_desde="10:00", hora_hasta="12:00")                                      # anidar en una franja con base no es solape
    assert len(ids) == 1 and host.entities.list("parrilla")["total"] == n + 1
    fila = host.entities.get("parrilla", ids[0])
    assert (fila["reloj_id"], fila["hora_desde"], fila["hora_hasta"]) == (None, "10:00", "12:00")


def test_programa_validaciones_de_horas(host, manana):
    man, reloj, base_, jolgorio, escuela = manana
    ok = dict(dias=[0], daypart_id=man, programa_id=jolgorio)
    assert "necesita «Desde (hora)» y «Hasta (hora)»" in err(host, "parrilla.crear", **ok)
    assert "necesita" in err(host, "parrilla.crear", hora_desde="10:00", **ok)
    for desde, hasta in (("05:00", "07:00"), ("11:00", "13:00"), ("06:00", "13:00")):
        assert "debe quedar dentro de la franja «Mañana Semana» (06:00–12:00)" in err(
            host, "parrilla.crear", hora_desde=desde, hora_hasta=hasta, **ok)
    for desde, hasta in (("10:00", "10:00"), ("11:00", "09:00")):
        assert "«Hasta (hora)» debe ser después de «Desde (hora)»" in err(host, "parrilla.crear", hora_desde=desde, hora_hasta=hasta, **ok)
    assert err(host, "parrilla.crear", hora_desde="10:30", hora_hasta="11:00", **ok) == "las horas van en punto, por ejemplo 06:00"
    assert run(host, "parrilla.crear", hora_desde="06:00", hora_hasta="12:00", **ok)         # toda la franja sí cabe
    # la fila base no acepta horas
    assert "las horas son solo para programas" in err(host, "parrilla.crear", dias=[5], daypart_id=man, reloj_id=reloj,
                                                       hora_desde="07:00", hora_hasta="08:00")
    assert "elige solo uno" in err(host, "parrilla.crear", dias=[5], daypart_id=man, reloj_id=reloj, programa_id=jolgorio,
                                   hora_desde="07:00", hora_hasta="08:00")


def test_programa_en_franja_que_cruza_la_medianoche(host, manana):
    man, reloj, base_, jolgorio, escuela = manana
    noche = run(host, "daypart.crear", nombre="Noche Semana", desde="19:00", hasta="00:00")
    assert run(host, "parrilla.crear", dias=[0], daypart_id=noche, programa_id=jolgorio, hora_desde="22:00", hora_hasta="00:00")
    mad = run(host, "daypart.crear", nombre="Madrugada Semana", desde="22:00", hasta="02:00")     # cruza de verdad
    assert run(host, "parrilla.crear", dias=[1], daypart_id=mad, programa_id=escuela, hora_desde="00:00", hora_hasta="02:00")
    assert "debe quedar dentro" in err(host, "parrilla.crear", dias=[2], daypart_id=mad, programa_id=escuela,
                                       hora_desde="01:00", hora_hasta="03:00")
    assert celda(host, 2026, 12, 9, 1)["programa_id"] == escuela and celda(host, 2026, 12, 9, 1)["inicio_hora"].hour == 0


def test_solape_programa_con_programa(host, manana):
    man, reloj, base_, jolgorio, escuela = manana
    run(host, "parrilla.crear", dias=[0], daypart_id=man, programa_id=jolgorio, hora_desde="10:00", hora_hasta="12:00")
    nuevo = dict(dias=[0], daypart_id=man, programa_id=escuela)
    assert err(host, "parrilla.crear", hora_desde="11:00", hora_hasta="12:00", **nuevo) == (
        "«El Jolgorio» ya suena el lunes de 10:00 a 12:00 en esa semana: cambia las horas, o archiva la otra asignación")
    assert run(host, "parrilla.crear", hora_desde="08:00", hora_hasta="10:00", **nuevo)                  # contiguo: no choca
    run(host, "semana.editar", id=1, vigente_hasta="2026-12-31")                                          # otra semana: no choca
    otra = run(host, "semana.crear", nombre="Parrilla 2027", vigente_desde="2027-01-01")
    assert run(host, "parrilla.crear", hora_desde="11:00", hora_hasta="12:00", semana_id=otra, **nuevo)
    base_dup = err(host, "parrilla.crear", dias=[0], daypart_id=man, reloj_id=reloj, semana_id=1)
    assert "ya hay «Mañana Semana» el lunes" in base_dup                       # base con base sigue chocando
    prog_id = host.entities.list("parrilla", where={"programa_id": escuela})["items"][0]["id"]
    assert "ya suena" in err(host, "parrilla.editar", id=prog_id, hora_desde="09:00", hora_hasta="11:00")


def test_editar_la_franja_revisa_los_programas(host, manana):
    man, reloj, base_, jolgorio, escuela = manana
    run(host, "parrilla.crear", dias=[0], daypart_id=man, programa_id=jolgorio, hora_desde="10:00", hora_hasta="12:00")
    assert "debe quedar dentro" in err(host, "daypart.editar", id=man, hasta="11:00")
    assert host.entities.get("daypart", man)["hasta"] == "12:00"


def celda(host, y, m, d, h, mi=0):
    return parrilla.celda_en(host, hora(y, m, d, h, mi))


def test_celda_en_con_programas(host, manana):
    man, reloj, base_, jolgorio, escuela = manana
    run(host, "parrilla.crear", dias=[0], daypart_id=man, programa_id=jolgorio, hora_desde="10:00", hora_hasta="12:00")
    sab = run(host, "parrilla.crear", dias=[5], daypart_id=man, reloj_id=reloj)
    c = celda(host, 2026, 12, 7, 10, 30)                                     # lunes: gana el programa
    assert (c["programa_id"], c["reloj_id"]) == (jolgorio, None)
    assert (c["inicio_hora"].strftime("%H:%M"), c["fin_hora"].strftime("%H:%M")) == ("10:00", "12:00")
    c = celda(host, 2026, 12, 7, 9, 30)                                      # lunes antes del programa: reloj base
    assert (c["programa_id"], c["reloj_id"]) == (None, reloj) and c["inicio_hora"].strftime("%H:%M") == "09:00"
    assert celda(host, 2026, 12, 7, 12) is None                              # 12:00 ya no es de la franja
    c = celda(host, 2026, 12, 12, 10, 30)                                    # sábado: base, sin programa
    assert (c["programa_id"], c["reloj_id"], c["parrilla_id"]) == (None, reloj, sab[0])
    run(host, "parrilla.crear", dias=[0], daypart_id=run(host, "daypart.crear", nombre="Tarde Semana", desde="12:00", hasta="19:00"),
        programa_id=escuela, hora_desde="12:00", hora_hasta="14:00")
    assert celda(host, 2026, 12, 7, 12)["programa_id"] == escuela            # sin base en la tarde: solo el programa
    assert celda(host, 2026, 12, 7, 15) is None


def test_panel_celda_mixta_y_formulario_de_programa(host, manana):
    man, reloj, base_, jolgorio, escuela = manana
    run(host, "parrilla.crear", dias=[0], daypart_id=man, programa_id=jolgorio, hora_desde="10:00", hora_hasta="12:00")
    nodo = next(n for n in _tab(host.draw_editor("programacion.parrilla"), "Semana") if n["t"] == "custom")
    lunes = [(b["tipo"], b["titulo"], b["desde_min"], b["hasta_min"]) for b in nodo["props"]["bloques"] if b["dia"] == 0]
    assert lunes == [("reloj", "Reloj Rock Uno", 360, 720), ("programa", "El Jolgorio", 600, 720)]
    lista = next(n for n in _tab(host.draw_editor("programacion.parrilla"), "Semana") if n["t"] == "table")
    assert lista["columns"][3] == "Horas"
    assert {r[3] for r in lista["rows"]} == {"Toda la franja", "10:00–12:00"}
    # formulario nuevo: con reloj no pide horas; al elegir programa aparecen las horas y desaparece el reloj
    campos = lambda: {f["key"]: f for n in _tab(host.draw_editor("programacion.parrilla"), "Semana")  # noqa: E731
                      if n["t"] == "form" for f in n["fields"]}
    run(host, "parrilla.ver", entidad="parrilla")
    assert "hora_desde" not in campos() and "reloj_id" in campos()
    run(host, "parrilla.campo", reloj_id="Reloj Rock Uno")
    run(host, "parrilla.campo", programa_id="La Escuela del Rock")
    c = campos()
    assert c["hora_desde"]["label"] == "Desde (hora)" and c["hora_hasta"]["label"] == "Hasta (hora)" and "reloj_id" not in c
    assert host.state["parrilla.sel"]["borrador"]["reloj_id"] == ""
    for k, v in (("dias", "Martes"), ("daypart_id", "Mañana Semana (06:00–12:00)"), ("hora_desde", "08:00"),
                 ("hora_hasta", "09:00")):
        run(host, "parrilla.campo", **{k: v})
    nuevo = run(host, "parrilla.guardar")
    assert host.entities.get("parrilla", nuevo[0])["programa_id"] == escuela
    run(host, "parrilla.ver", entidad="parrilla", id=nuevo[0])                # edición de un programa: horas, sin reloj
    assert {"hora_desde", "hora_hasta", "programa_id"} <= set(campos()) and "reloj_id" not in campos()
    run(host, "parrilla.campo", hora_hasta="10:00")
    assert host.entities.get("parrilla", nuevo[0])["hora_hasta"] == "10:00"
    assert "debe quedar dentro" in err(host, "parrilla.campo", hora_hasta="13:00")
    assert host.state["parrilla.aviso"].startswith("No se guardó: el programa debe quedar dentro")


# --- vista semanal (bloques) --------------------------------------------------------------------------------------------------
def fila_p(id, dia, dp, **kw):
    return {"id": id, "archived": 0, "dia_semana": dia, "daypart_id": dp, "reloj_id": None, "programa_id": None,
            "hora_desde": None, "hora_hasta": None, "semana_id": 1, **kw}


DPS = {1: {"id": 1, "nombre": "Mañana Semana", "desde": "06:00", "hasta": "12:00"},
       2: {"id": 2, "nombre": "Noche Semana", "desde": "19:00", "hasta": "00:00"},
       3: {"id": 3, "nombre": "Madrugada Cruce", "desde": "22:00", "hasta": "02:00"}}
RELOJES = {7: {"nombre": "Reloj Rock Uno"}}
PROGS = {5: {"nombre": "El Jolgorio", "formato": "Rock de fiesta", "archived": 0},
         6: {"nombre": "La Escuela del Rock", "formato": None, "archived": 0}}


def test_bloques_base_y_programas_anidados():
    filas = [fila_p(1, 0, 1, reloj_id=7), fila_p(2, 0, 1, programa_id=5, hora_desde="10:00", hora_hasta="12:00"),
             ]
    b = parrilla.bloques_semana(filas, DPS, {}, RELOJES, PROGS)
    assert [(x["tipo"], x["dia"], x["desde_min"], x["hasta_min"], x["titulo"], x["detalle"], x["franja"]) for x in b] == [
        ("reloj", 0, 360, 720, "Reloj Rock Uno", "", "Mañana Semana"),
        ("programa", 0, 600, 720, "El Jolgorio", "Rock de fiesta", "Mañana Semana")]
    assert [x["parrilla_id"] for x in b] == [1, 2] and b[1]["color_key"] == 5


def test_bloque_de_franja_hasta_medianoche_llega_a_24h():
    b = parrilla.bloques_semana([fila_p(1, 4, 2, reloj_id=7)], DPS, {}, RELOJES, PROGS)
    assert [(x["dia"], x["desde_min"], x["hasta_min"]) for x in b] == [(4, 1140, 1440)]
    b = parrilla.bloques_semana([fila_p(1, 4, 2, programa_id=5, hora_desde="22:00", hora_hasta="00:00")], DPS, {}, RELOJES, PROGS)
    assert [(x["dia"], x["desde_min"], x["hasta_min"]) for x in b] == [(4, 1320, 1440)]


def test_bloque_que_cruza_la_medianoche_se_parte():
    b = parrilla.bloques_semana([fila_p(1, 6, 3, reloj_id=7)], DPS, {}, RELOJES, PROGS)      # domingo → lunes
    assert sorted((x["dia"], x["desde_min"], x["hasta_min"]) for x in b) == [(0, 0, 120), (6, 1320, 1440)]
    b = parrilla.bloques_semana([fila_p(1, 1, 3, programa_id=6, hora_desde="23:00", hora_hasta="02:00")], DPS, {}, RELOJES, PROGS)
    assert sorted((x["dia"], x["desde_min"], x["hasta_min"]) for x in b) == [(1, 1380, 1440), (2, 0, 120)]
    b = parrilla.bloques_semana([fila_p(1, 1, 3, programa_id=6, hora_desde="00:00", hora_hasta="02:00")], DPS, {}, RELOJES, PROGS)
    assert [(x["dia"], x["desde_min"], x["hasta_min"]) for x in b] == [(2, 0, 120)]       # empieza ya en el día siguiente


def test_bloques_excluyen_archivadas_y_dejan_una_base_por_franja_y_dia():
    filas = [fila_p(1, 0, 1, reloj_id=7), fila_p(3, 2, 1, reloj_id=7, archived=1), fila_p(4, 3, 1, reloj_id=7),
             fila_p(5, 4, 1, reloj_id=7), fila_p(6, 4, 1, reloj_id=7)]
    b = parrilla.bloques_semana(filas, DPS, {}, RELOJES, PROGS)
    assert sorted((x["dia"], x["parrilla_id"]) for x in b) == [(0, 1), (3, 4), (4, 6)]      # la vigencia ya no se mira aquí


def test_bloque_de_programa_archivado():
    progs = {5: {**PROGS[5], "archived": 1}}
    b = parrilla.bloques_semana([fila_p(1, 0, 1, programa_id=5, hora_desde="10:00", hora_hasta="11:00")], DPS, {}, RELOJES, progs)
    assert (b[0]["titulo"], b[0]["detalle"]) == ("Programa archivado", "")


def test_componente_semana_existe_y_es_sintacticamente_valido():
    js = REPO / "ui" / "src" / "js" / "components"
    assert "semana" in (js / "index.js").read_text(encoding="utf-8")
    codigo = (js / "semana.js").read_text(encoding="utf-8")
    assert "innerHTML" not in codigo and "Jonathan" not in codigo


# --- reloj-torta ------------------------------------------------------------------------------------------------------------------
TIPOS_CICLO = ("musica", "jingle", "pisador", "separador", "tanda", "mencion")


def slot_p(id, tipo, dur, orden=None, cat=None, archived=0):
    return {"id": id, "orden": id if orden is None else orden, "tipo": tipo, "duracion_obj_s": dur, "categoria_id": cat,
            "etiqueta": None, "archived": archived}


def test_geometria_de_20_espacios_que_suman_una_hora():
    slots = [slot_p(i + 1, TIPOS_CICLO[i % 6], 180) for i in range(20)]
    g = parrilla.geometria_reloj("Reloj Rock Uno", slots, {})
    assert g["total_s"] == 3600 and g["vacio"] is None and g["sobran_s"] == 0 and g["texto_total"] == "60:00 de 60:00"
    c = g["cunas"]
    assert [x["n"] for x in c] == list(range(1, 21)) and [x["tipo"] for x in c][:7] == [*TIPOS_CICLO, "musica"]
    assert c[0]["ang_desde"] == 0 and abs(c[-1]["ang_hasta"] - 360) < 1e-9
    assert abs(sum(x["ang_hasta"] - x["ang_desde"] for x in c) - 360) < 1e-9
    assert all(a["ang_hasta"] == b["ang_desde"] for a, b in zip(c, c[1:]))            # cuñas contiguas, en orden horario
    assert (c[1]["rango"], c[1]["dur"]) == ("03:00–06:00", "3:00") and abs(c[0]["ang_hasta"] - 18) < 1e-9
    assert len({parrilla.paleta.hex_de(parrilla.COLOR_TIPO[t]) for t in TIPOS_CICLO}) == 6      # un color distinto por tipo
    assert {x["tinta"] for x in c} <= {"claro", "oscuro"}


def test_geometria_con_hueco_sobrante_vacio_y_archivados():
    g = parrilla.geometria_reloj("R", [slot_p(1, "musica", 1800), slot_p(2, "tanda", 1200)], {})        # 3000 s
    assert g["total_s"] == 3000 and g["vacio"]["dur_s"] == 600 and g["vacio"]["texto"] == "Faltan 10:00"
    assert abs(g["vacio"]["ang_desde"] - 300) < 1e-9 and g["vacio"]["ang_hasta"] == 360.0 and g["sobran_s"] == 0
    assert g["texto_total"] == "50:00 de 60:00"
    g = parrilla.geometria_reloj("R", [slot_p(1, "musica", 2400), slot_p(2, "tanda", 1500)], {})        # 3900 s
    assert g["vacio"] is None and g["sobran_s"] == 300 and g["texto_sobran"] == "Sobran 5:00"
    assert abs(g["cunas"][-1]["ang_hasta"] - 360) < 1e-9                                                  # se reparten los 360°
    assert g["cunas"][1]["rango"] == "40:00–65:00"                                                        # el texto conserva los segundos reales
    g = parrilla.geometria_reloj("Vacío", [], {})
    assert g["cunas"] == [] and g["vacio"] is None and g["total_s"] == 0 and g["texto_total"] == "00:00 de 60:00"
    cat = {9: {"nombre": "Rock 80"}}
    g = parrilla.geometria_reloj("R", [slot_p(2, "jingle", 60, orden=2), slot_p(1, "musica", 60, orden=1, cat=9)], cat)
    assert [(x["n"], x["id"], x["categoria"]) for x in g["cunas"]] == [(1, 1, "Rock 80"), (2, 2, "")]


def test_panel_emite_el_reloj_torta(host):
    man, reloj, filas = base(host)                               # 6 espacios: 210+15+200+10+180+20 = 635 s
    cat = run(host, "categoria.crear", nombre="Rock 80")
    s7 = run(host, "slot.crear", reloj_id=reloj, tipo="musica", categoria_id=cat, duracion_obj_s="3:30")
    arch = run(host, "slot.crear", reloj_id=reloj, tipo="jingle", duracion_obj_s=30)
    run(host, "slot.archivar", id=arch)                                                                  # no cuenta
    vacio = run(host, "reloj.crear", nombre="Reloj Vacío")
    run(host, "parrilla.abrir", id=reloj)
    nodo = next(n for n in _tab(host.draw_editor("programacion.parrilla"), "Relojes") if n["t"] == "custom" and n["component"] == "reloj")
    p = nodo["props"]
    assert p["nombre"] == "Reloj Rock Uno" and p["total_s"] == 845 and len(p["cunas"]) == 7 and p["command"] == "parrilla.ver"
    assert p["cunas"][-1]["id"] == s7 and p["cunas"][-1]["categoria"] == "Rock 80" and p["vacio"]["dur_s"] == 3600 - 845
    assert [t["label"] for t in [{"label": x["tipo_nombre"]} for x in p["cunas"]]][:2] == ["Música", "Jingle"]
    assert "Este reloj no tiene espacios" in p["vacio_texto"] and '"path"' not in json.dumps(nodo)
    run(host, "parrilla.abrir", id=vacio)
    nodo = next(n for n in _tab(host.draw_editor("programacion.parrilla"), "Relojes") if n["t"] == "custom" and n["component"] == "reloj")
    assert nodo["props"]["cunas"] == [] and nodo["props"]["total_s"] == 0
    tablas = [n for n in _tab(host.draw_editor("programacion.parrilla"), "Relojes") if n["t"] == "table"]
    assert len(tablas) == 1                                                                              # sin espacios no hay tabla de espacios


def test_componente_reloj_registrado_y_dirección_abre_en_programas():
    js = REPO / "ui" / "src" / "js"
    assert "reloj" in (js / "components" / "index.js").read_text(encoding="utf-8")
    codigo = (js / "components" / "reloj.js").read_text(encoding="utf-8")
    assert "innerHTML" not in codigo and "Jonathan" not in codigo
    assert 'area("direccion.programas")' in (js / "main.js").read_text(encoding="utf-8")


def test_reloj_al_aire_con_minuto(host):
    man, reloj, filas = base(host)                           # lunes a viernes, 06–10, reloj base
    otro = run(host, "reloj.crear", nombre="Reloj Dos")
    run(host, "slot.crear", reloj_id=otro, tipo="tanda", duracion_obj_s=60)
    r = parrilla.reloj_al_aire(host, reloj, datetime(2026, 12, 7, 8, 23, 30))
    assert r == {"minuto": 23, "angulo": 23.5 * 6}
    assert parrilla.reloj_al_aire(host, reloj, datetime(2026, 12, 7, 9, 0, 0)) == {"minuto": 0, "angulo": 0.0}
    assert parrilla.reloj_al_aire(host, reloj, datetime(2026, 12, 7, 9, 59, 59))["minuto"] == 59
    assert parrilla.reloj_al_aire(host, otro, datetime(2026, 12, 7, 8, 23)) is None          # otro reloj: sin aguja
    assert parrilla.reloj_al_aire(host, reloj, datetime(2026, 12, 12, 8, 23)) is None        # sábado: sin celda
    assert parrilla.reloj_al_aire(host, reloj, datetime(2026, 12, 7, 12, 0)) is None         # fuera de la franja
    utc = datetime(2026, 12, 7, 13, 5, tzinfo=timezone.utc)                                  # 08:05 en Bogotá
    assert parrilla.reloj_al_aire(host, reloj, utc)["minuto"] == 5
    prog = host.entities.writer("direccion").create("programa", {"nombre": "Programa Prueba"}, who="local")
    run(host, "parrilla.crear", dias=[0], daypart_id=man, programa_id=prog, hora_desde="08:00", hora_hasta="09:00")
    assert parrilla.reloj_al_aire(host, reloj, datetime(2026, 12, 7, 8, 23)) is None        # cubre un programa: el reloj no suena
    assert parrilla.reloj_al_aire(host, reloj, datetime(2026, 12, 7, 9, 23))["minuto"] == 23


def test_panel_pasa_al_aire_al_componente(host):
    man, reloj, filas = base(host)
    run(host, "parrilla.abrir", id=reloj)
    nodo = next(n for n in _tab(host.draw_editor("programacion.parrilla"), "Relojes") if n["t"] == "custom" and n["component"] == "reloj")
    assert "al_aire" in nodo["props"] and (nodo["props"]["al_aire"] is None or set(nodo["props"]["al_aire"]) == {"minuto", "angulo"})
    codigo = (REPO / "ui" / "src" / "js" / "components" / "reloj.js").read_text(encoding="utf-8")
    assert "setInterval" not in codigo and "requestAnimationFrame" not in codigo and "innerHTML" not in codigo      # estático


def test_panel_pasa_el_espacio_abierto_al_reloj(host):
    man, reloj, filas = base(host)
    otro = run(host, "reloj.crear", nombre="Reloj Dos")
    ajeno = run(host, "slot.crear", reloj_id=otro, tipo="tanda", duracion_obj_s=60)
    nodo = lambda: next(n for n in _tab(host.draw_editor("programacion.parrilla"), "Relojes")  # noqa: E731
                        if n["t"] == "custom" and n["component"] == "reloj")["props"]
    run(host, "parrilla.abrir", id=reloj)
    assert nodo()["abierto"] is None
    s = host.entities.list("reloj_slot", where={"reloj_id": reloj})["items"][2]["id"]
    run(host, "parrilla.ver", entidad="slot", id=s)
    assert nodo()["abierto"] == s and s in [c["id"] for c in nodo()["cunas"]]
    run(host, "parrilla.ver", entidad="slot", id=s, archivar=True)
    assert nodo()["abierto"] is None                                          # confirmar archivar no es «abierto en edición»
    run(host, "parrilla.ver", entidad="slot", id=ajeno)
    assert nodo()["abierto"] is None                                          # un espacio de otro reloj no se marca aquí
    run(host, "parrilla.cerrar")
    assert nodo()["abierto"] is None
