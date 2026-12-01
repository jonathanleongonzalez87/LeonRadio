"""A4c-1: la semana como plantilla con nombre y vigencia (migración 11). `tmp_path` o `:memory:`, datos inventados."""

import json
import sqlite3
from datetime import date
from pathlib import Path

import pytest

import v10_sintetica as v10
from leonradio_core import backup, db, entities, estaciones, sdk
from leonradio_core.estaciones.programacion import entidades, migraciones, parrilla

DATOS = Path(__file__).parent / "data" / "celdas_v10.json"
TABLAS = ("parrilla", "daypart", "reloj", "reloj_slot", "assets", "commitments", "programa")


@pytest.fixture
def host():
    h = sdk.Host(":memory:")
    estaciones.register_all(h)
    return h


def run(host, name, **args):
    return host.run_command(name, args)


def err(host, name, **args) -> str:
    with pytest.raises(ValueError) as exc:
        run(host, name, **args)
    return str(exc.value)


def conteos(conn) -> dict:
    return {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in TABLAS}


@pytest.fixture
def v10_db(tmp_path):
    ruta = tmp_path / "v10.db"
    v10.crear(ruta)
    return ruta


# --- migración m11 -----------------------------------------------------------------------------------------------------
def test_base_sintetica_es_v10_con_58_filas(v10_db):
    viejo = sqlite3.connect(str(v10_db))
    assert viejo.execute("PRAGMA user_version").fetchone()[0] == 10
    assert viejo.execute("SELECT COUNT(*) FROM parrilla").fetchone()[0] == 58
    assert viejo.execute("SELECT COUNT(*) FROM daypart").fetchone()[0] == 16
    assert "semana" not in {r[0] for r in viejo.execute("SELECT name FROM sqlite_master")}
    viejo.close()


def test_migracion11_desde_v10_conserva_todo_y_es_idempotente(v10_db, monkeypatch):
    monkeypatch.setattr(db, "MIGRATIONS", db.MIGRATIONS[:11])        # solo hasta m11: m12 (A4c-2) reapunta las franjas y se prueba aparte
    viejo = sqlite3.connect(str(v10_db))
    viejo.row_factory = sqlite3.Row
    antes = conteos(viejo)
    filas_antes = [tuple(r) for r in viejo.execute(
        "SELECT id, dia_semana, daypart_id, reloj_id, programa_id, hora_desde, hora_hasta, vigente_desde, vigente_hasta, "
        "archived FROM parrilla ORDER BY id")]
    viejo.close()
    conn = db.connect(v10_db)
    assert db.version(conn) == len(db.MIGRATIONS) == 11
    assert conteos(conn) == antes and antes["parrilla"] == 58
    assert [tuple(r) for r in conn.execute(
        "SELECT id, dia_semana, daypart_id, reloj_id, programa_id, hora_desde, hora_hasta, vigente_desde, vigente_hasta, "
        "archived FROM parrilla ORDER BY id")] == filas_antes                       # ni una fila cambió salvo semana_id
    assert conn.execute("SELECT COUNT(*) FROM parrilla WHERE semana_id IS NULL").fetchone()[0] == 0     # activas y archivadas
    semanas = [tuple(r) for r in conn.execute("SELECT nombre, vigente_desde, vigente_hasta, created_by FROM semana ORDER BY id")]
    assert semanas == [("Parrilla 2026", "2026-01-01", None, "sistema"),
                       ("Parrilla 2026 (2)", "2026-01-01", "2026-06-30", "sistema"),
                       ("Parrilla 2026 (3)", "2026-12-10", None, "sistema"),
                       ("Parrilla 2027", "2027-01-01", None, "sistema")]
    por_semana = [r[0] for r in conn.execute("SELECT COUNT(*) FROM parrilla GROUP BY semana_id ORDER BY semana_id")]
    assert por_semana == [50, 3, 1, 4]
    assert entities.check_declaration(conn, entidades.SEMANA) == []      # PARRILLA suma `daypart_legado_id` en m12
    esquema = conn.execute("SELECT sql FROM sqlite_master ORDER BY name").fetchall()
    datos = [tuple(r) for r in conn.execute("SELECT * FROM semana ORDER BY id")]
    migraciones.m11_semana(conn)                                                      # idempotente
    assert conn.execute("SELECT sql FROM sqlite_master ORDER BY name").fetchall() == esquema
    assert [tuple(r) for r in conn.execute("SELECT * FROM semana ORDER BY id")] == datos
    assert conteos(conn) == antes
    conn.close()


def test_migracion11_que_falla_deja_v10(v10_db, monkeypatch):
    def m11_rota(conn):
        migraciones.m11_semana(conn)
        raise RuntimeError("falla a medias")
    monkeypatch.setattr(db, "MIGRATIONS", [*db.MIGRATIONS[:10], m11_rota])
    with pytest.raises(RuntimeError):
        db.connect(v10_db)
    viejo = sqlite3.connect(str(v10_db))
    assert viejo.execute("PRAGMA user_version").fetchone()[0] == 10
    assert "semana" not in {r[0] for r in viejo.execute("SELECT name FROM sqlite_master")}
    assert "semana_id" not in {r[1] for r in viejo.execute("PRAGMA table_info(parrilla)")}
    assert viejo.execute("SELECT COUNT(*) FROM parrilla").fetchone()[0] == 58
    viejo.close()


def test_copia_previa_a_la_migracion(v10_db):
    copia = backup.make_backup(v10_db)                       # lo que hace el servidor antes de abrir y migrar
    assert copia is not None and copia.parent == v10_db.parent / "copias"
    guardada = sqlite3.connect(str(copia))
    assert guardada.execute("PRAGMA user_version").fetchone()[0] == 10
    assert guardada.execute("SELECT COUNT(*) FROM parrilla").fetchone()[0] == 58
    guardada.close()


def test_migracion11_sin_filas_no_crea_semanas(tmp_path):
    conn = db.connect(tmp_path / "nueva.db")
    assert conn.execute("SELECT COUNT(*) FROM semana").fetchone()[0] == 0
    conn.close()


def test_celdas_identicas_antes_y_despues_de_migrar(v10_db):
    base = json.loads(DATOS.read_text(encoding="utf-8"))          # generado con `celda_en` de main sobre la base v10
    assert len(base) == 336 and all(r is not None for _, r in base)
    h = sdk.Host(str(v10_db))                                     # abre y migra a v11
    estaciones.register_all(h)
    assert db.version(h.db) >= 11
    despues = v10.celdas(h)
    diferencias = [(a, b) for a, b in zip(base, despues) if a != b]
    assert diferencias == [] and len(despues) == 336
    palabras = {r[4] for _, r in despues}
    assert palabras == {"Madrugada", "Mañana", "Tarde", "Noche"}
    assert {r[1] for _, r in despues if r[1]} == {1, 2, 3, 4, 5, 6}            # los seis programas suenan en la ventana
    assert any(r[0] == 2 for _, r in despues)                                  # la fila de «desde 10/12» gana al reloj base


# --- entidad y permisos -----------------------------------------------------------------------------------------------------
def test_entidad_semana_y_dueno(host):
    assert entities.check_declaration(host.db, entidades.SEMANA) == []
    with pytest.raises(sdk.PermissionDenied):
        host.entities.writer("direccion").create("semana", {"nombre": "X", "vigente_desde": "2026-12-01"}, who="local")
    ident = run(host, "semana.crear", nombre="  Parrilla 2026 ", vigente_desde="2026-12-01", notas="Plantilla de prueba")
    fila = host.entities.get("semana", ident)
    assert (fila["nombre"], fila["nombre_norm"], fila["vigente_hasta"], fila["created_by"]) == (
        "Parrilla 2026", "parrilla 2026", None, "local")


# --- reglas de la semana --------------------------------------------------------------------------------------------------
def test_semana_validaciones(host):
    assert err(host, "semana.crear", vigente_desde="2026-12-01") == "falta «nombre»"
    assert err(host, "semana.crear", nombre="  ", vigente_desde="2026-12-01") == "falta «nombre»"
    assert err(host, "semana.crear", nombre="A") == "falta «Vigente desde»"
    for malo in ("2026-13-01", "01/12/2026", "1999-12-31", "2101-01-01", "hoy", 5):
        assert "debe ser una fecha" in err(host, "semana.crear", nombre="A", vigente_desde=malo)
    assert "debe ser una fecha" in err(host, "semana.crear", nombre="A", vigente_desde="2026-12-01", vigente_hasta="31/12/2026")
    assert err(host, "semana.crear", nombre="A", vigente_desde="2026-12-01", vigente_hasta="2026-11-30") == \
        "«Vigente hasta» no puede ser anterior a «Vigente desde»"
    run(host, "semana.crear", nombre="Parrilla 2026", vigente_desde="2026-01-01", vigente_hasta="2026-12-31")
    assert err(host, "semana.crear", nombre=" parrilla 2026", vigente_desde="2027-01-01") == "ya existe un registro igual"
    assert err(host, "semana.crear", nombre="Otra", vigente_desde="2026-12-31") == \
        "ya hay la semana «Parrilla 2026» en esas fechas: cambia las fechas o archiva la otra semana"
    assert host.entities.list("semana")["total"] == 1                       # nada a medias
    with pytest.raises(ValueError, match="no tiene el campo"):
        run(host, "semana.crear", nombre="Otra", vigente_desde="2027-01-01", vigente_xx="2027-01-01")


def test_semana_vigencias_contiguas_y_cruce_al_editar_y_restaurar(host):
    a = run(host, "semana.crear", nombre="Parrilla 2026", vigente_desde="2026-01-01", vigente_hasta="2026-12-31")
    b = run(host, "semana.crear", nombre="Parrilla 2027", vigente_desde="2027-01-01")               # contigua: se acepta
    assert err(host, "semana.editar", id=b, vigente_desde="2026-12-31") == \
        "ya hay la semana «Parrilla 2026» en esas fechas: cambia las fechas o archiva la otra semana"
    assert err(host, "semana.editar", id=a, vigente_hasta=None) == \
        "ya hay la semana «Parrilla 2027» en esas fechas: cambia las fechas o archiva la otra semana"
    run(host, "semana.editar", id=a, nombre="Parrilla 2026 base", notas="solo texto")                # sin tocar fechas: libre
    run(host, "semana.archivar", id=b)
    run(host, "semana.editar", id=a, vigente_hasta=None)                                              # ahora sí cabe
    assert err(host, "semana.restaurar", id=b) == \
        "ya hay la semana «Parrilla 2026 base» en esas fechas: cambia las fechas o archiva la otra semana"
    assert host.entities.get("semana", b)["archived"] == 1
    run(host, "semana.editar", id=a, vigente_hasta="2026-12-31")
    run(host, "semana.restaurar", id=b)
    assert host.entities.get("semana", b)["archived"] == 0
    run(host, "semana.archivar", id=b)
    assert err(host, "semana.editar", id=b, notas="x") == "la semana está archivada: restáurala primero"


def test_archivar_semana_no_borra_y_avisa_cuantas_asignaciones_deja(host):
    run(host, "semana.crear", nombre="Parrilla 2026", vigente_desde="2026-12-01")
    man = run(host, "daypart.crear", nombre="Mañana", desde="06:00", hasta="10:00")
    reloj = run(host, "reloj.crear", nombre="Reloj Rock Uno")
    run(host, "slot.crear", reloj_id=reloj, tipo="musica", duracion_obj_s=210)
    run(host, "parrilla.crear", dias=[0, 1, 2], daypart_id=man, reloj_id=reloj)
    total = host.db.execute("SELECT COUNT(*) FROM parrilla").fetchone()[0]
    run(host, "semana.archivar", id=1)
    assert host.db.execute("SELECT COUNT(*) FROM parrilla").fetchone()[0] == total == 3
    assert host.db.execute("SELECT COUNT(*) FROM semana").fetchone()[0] == 1
    assert host.state["parrilla.listo"] == ("Semana «Parrilla 2026» archivada. Deja de aplicar 3 asignaciones. "
                                            "Puedes restaurarla desde «Archivados».")
    assert parrilla.semana_para(host, date(2026, 12, 7)) is None
    assert err(host, "parrilla.crear", dias=[3], daypart_id=man, reloj_id=reloj, semana_id=1) == "elige una semana activa"
    run(host, "semana.restaurar", id=1)
    assert parrilla.semana_para(host, "2026-12-07")["id"] == 1


# --- asignaciones: semana_id y solapes dentro de la semana --------------------------------------------------------------------
def prepara(host):
    man = run(host, "daypart.crear", nombre="Mañana", desde="06:00", hasta="10:00")
    reloj = run(host, "reloj.crear", nombre="Reloj Rock Uno")
    run(host, "slot.crear", reloj_id=reloj, tipo="musica", duracion_obj_s=210)
    return man, reloj


def test_parrilla_crear_pide_semana(host):
    man, reloj = prepara(host)
    assert err(host, "parrilla.crear", dias=[0], daypart_id=man, reloj_id=reloj) == "elige la semana"      # ninguna
    a = run(host, "semana.crear", nombre="Parrilla 2026", vigente_desde="2026-01-01", vigente_hasta="2026-12-31")
    unica = run(host, "parrilla.crear", dias=[0], daypart_id=man, reloj_id=reloj)                  # una sola: la usa
    fila = host.entities.get("parrilla", unica[0])
    assert fila["semana_id"] == a and (fila["vigente_desde"], fila["vigente_hasta"]) == ("2026-01-01", "2026-12-31")
    b = run(host, "semana.crear", nombre="Parrilla 2027", vigente_desde="2027-01-01")
    assert err(host, "parrilla.crear", dias=[1], daypart_id=man, reloj_id=reloj) == "elige la semana"      # varias sin elegir
    assert err(host, "parrilla.crear", dias=[1], daypart_id=man, reloj_id=reloj, semana_id=999) == "elige una semana activa"
    assert run(host, "parrilla.crear", dias=[0], daypart_id=man, reloj_id=reloj, semana_id=b)         # mismo lugar, otra semana
    assert "ya hay «Mañana» el lunes en esa semana" in err(host, "parrilla.crear", dias=[0], daypart_id=man, reloj_id=reloj,
                                                            semana_id=a)
    for k in ("vigente_desde", "vigente_hasta"):
        assert err(host, "parrilla.crear", dias=[3], daypart_id=man, reloj_id=reloj, semana_id=a, **{k: "2026-12-01"}) == \
            f"«Asignación» no tiene el campo «{k}»"
    assert host.db.execute("SELECT COUNT(*) FROM parrilla").fetchone()[0] == 2


def test_resolucion_usa_la_vigencia_de_la_semana_no_la_de_la_fila(host):
    man, reloj = prepara(host)
    s = run(host, "semana.crear", nombre="Parrilla 2026", vigente_desde="2026-12-01", vigente_hasta="2026-12-31")
    run(host, "parrilla.crear", dias=[0], daypart_id=man, reloj_id=reloj)
    host.db.execute("UPDATE parrilla SET vigente_desde = '2000-01-01', vigente_hasta = NULL")       # columnas legadas: no se leen
    host.db.commit()
    from datetime import datetime
    assert parrilla.celda_en(host, datetime(2026, 12, 7, 8))["semana_id"] == s
    assert parrilla.celda_en(host, datetime(2027, 1, 4, 8)) is None                 # lunes fuera de la semana
    assert parrilla.celda_en(host, datetime(2026, 11, 30, 8)) is None


def test_semana_para_y_semana_elegida(host):
    assert parrilla.semana_para(host, date(2026, 12, 7)) is None
    a = run(host, "semana.crear", nombre="Parrilla 2026", vigente_desde="2026-01-01", vigente_hasta="2026-12-31")
    b = run(host, "semana.crear", nombre="Parrilla 2027", vigente_desde="2027-01-01")
    assert parrilla.semana_para(host, date(2026, 12, 31))["id"] == a
    assert parrilla.semana_para(host, "2027-01-01")["id"] == b                      # contiguas: cada día tiene una
    assert parrilla.semana_para(host, date(2025, 12, 31)) is None
    run(host, "semana.archivar", id=b)
    assert parrilla.semana_para(host, date(2027, 6, 1)) is None
    tz = parrilla.zona(host.config)
    assert parrilla.semana_elegida(host.entities, {}, tz)["id"] == a                # ninguna vigente hoy: la de vigencia más reciente
    assert parrilla.semana_elegida(host.entities, {"parrilla.semana": 999}, tz)["id"] == a


def test_semana_heredada_cruzada_gana_la_mas_reciente(host):
    """Datos heredados con vigencias cruzadas (la migración no las rechaza): gana la de `vigente_desde` más reciente."""
    man, reloj = prepara(host)
    otro = run(host, "reloj.crear", nombre="Reloj Dos")
    run(host, "slot.crear", reloj_id=otro, tipo="tanda", duracion_obj_s=60)
    a = run(host, "semana.crear", nombre="Parrilla 2026", vigente_desde="2026-01-01", vigente_hasta="2026-06-30")
    b = run(host, "semana.crear", nombre="Parrilla nueva", vigente_desde="2026-12-10")
    run(host, "parrilla.crear", dias=[2], daypart_id=man, reloj_id=reloj, semana_id=a)
    run(host, "parrilla.crear", dias=[2], daypart_id=man, reloj_id=otro, semana_id=b)
    host.db.execute("UPDATE semana SET vigente_hasta = NULL WHERE id = ?", (a,))               # ahora se cruzan, como heredado
    host.db.commit()
    from datetime import datetime
    assert parrilla.celda_en(host, datetime(2026, 12, 9, 8))["reloj_id"] == reloj             # miércoles 9: solo la primera
    assert parrilla.celda_en(host, datetime(2026, 12, 16, 8))["reloj_id"] == otro             # miércoles 16: gana la más reciente
