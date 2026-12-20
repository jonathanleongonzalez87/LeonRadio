"""B2a: asistente «Derechos musicales» (Producción). `:memory:` o carpetas temporales, datos inventados, sin claves."""

import json
import re
import sqlite3
from datetime import date, timedelta
from pathlib import Path

import pytest

from leonradio_core import db, entities, estaciones, sdk
from leonradio_core.estaciones.produccion import derechos, entidades, migraciones

REPO = Path(__file__).resolve().parents[2]
PROD = REPO / "core" / "src" / "leonradio_core" / "estaciones" / "produccion"


@pytest.fixture
def host():
    h = sdk.Host(":memory:")
    estaciones.register_all(h)
    return h


def run(host, name, **args):
    return host.run_command(name, args)


def pasos(host, **kw):
    return derechos.C.todas(host.entities, "tramite_derechos", include_archived=True, **kw)


def mensual(host):
    return next(p for p in pasos(host) if p["clave"] == derechos.CLAVE_MENSUAL)


# --- migración --------------------------------------------------------------------------------------------------------
def base_m21(path):
    """Base sintética en la versión anterior a m22 (21 migraciones aplicadas)."""
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    assert len(db.MIGRATIONS) >= 22 and db.MIGRATIONS[21] is migraciones.m22_derechos_tramite
    for fn in db.MIGRATIONS[:21]:
        fn(conn)
    conn.execute("PRAGMA user_version = 21")
    conn.commit()
    return conn


def test_migracion22_crea_tramite_derechos(tmp_path):
    base_m21(tmp_path / "m21.db").close()
    conn = db.connect(tmp_path / "m21.db")
    assert db.version(conn) == len(db.MIGRATIONS) >= 22
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(tramite_derechos)")}
    assert cols == {"id", "sociedad", "clave", "titulo", "estado", "fecha_limite", "fecha_cumplimiento", "responsable",
                    "nota", "evidencia", "archived", "created_at", "updated_at", "created_by", "updated_by"}
    indices = {r["name"] for r in conn.execute("PRAGMA index_list(tramite_derechos)")}
    assert {"idx_tramite_derechos_sociedad", "idx_tramite_derechos_estado", "idx_tramite_derechos_clave"} <= indices
    conn.close()


def test_tramite_checks_de_tabla(tmp_path):
    """Defensa en profundidad: la tabla rechaza sociedad y estado fuera de la lista."""
    base_m21(tmp_path / "m21.db").close()
    conn = db.connect(tmp_path / "m21.db")
    base_sql = ("INSERT INTO tramite_derechos (sociedad, clave, titulo, estado, archived, created_at, updated_at, "
                "created_by, updated_by) VALUES (?, 'k', 't', ?, 0, '', '', 'x', 'x')")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(base_sql, ("OSA", "pendiente"))                   # sociedad fuera de la lista
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(base_sql, ("SAYCO", "cancelado"))                 # estado fuera de la lista
    conn.execute(base_sql, ("SAYCO", "hecho"))                         # válidos: pasa
    conn.close()


def test_migracion22_idempotente(tmp_path):
    conn = base_m21(tmp_path / "x.db")
    fotos = []
    for _ in range(2):
        migraciones.m22_derechos_tramite(conn)
        fotos.append(conn.execute("SELECT name, sql FROM sqlite_master WHERE name LIKE 'tramite_derechos%' "
                                  "ORDER BY name").fetchall())
    assert [tuple(r) for r in fotos[0]] == [tuple(r) for r in fotos[1]]
    conn.close()


def test_migracion_derechos_solo_agrega():
    txt = (PROD / "derechos.py").read_text(encoding="utf-8") + (PROD / "migraciones.py").read_text(encoding="utf-8")
    assert not re.search(r"DROP TABLE|RENAME|DELETE FROM", txt)


def test_migracion22_nombre_y_orden():
    assert db.MIGRATIONS[21].__name__ == "m22_derechos_tramite"


def test_check_declaration_tramite_derechos(host):
    assert entities.check_declaration(host.db, entidades.TRAMITE_DERECHOS) == []
    assert host.entities.get_entity("tramite_derechos").owner == "produccion"


# --- siembra ----------------------------------------------------------------------------------------------------------
def test_siembra_once_sembrados(host):
    filas = pasos(host)
    assert len(filas) == len(derechos.PASOS_SEMILLA) == 11
    assert {p["clave"] for p in filas} == {c for _s, c, _t in derechos.PASOS_SEMILLA}
    assert {p["sociedad"] for p in filas} <= set(derechos.SOCIEDADES)
    assert all(p["estado"] == "pendiente" for p in filas)


def test_siembra_idempotente(host):
    derechos.sembrar(host)                                             # correrla de nuevo no duplica
    derechos.sembrar(host)
    assert len(pasos(host)) == 11
    # editar un paso sembrado y resembrar: no se pisa lo editado ni se duplica
    p = pasos(host)[0]
    run(host, "tramite_derechos.editar", id=p["id"], estado="hecho")
    derechos.sembrar(host)
    assert len(pasos(host)) == 11
    assert host.entities.get("tramite_derechos", p["id"])["estado"] == "hecho"


# --- dueño y riesgo ---------------------------------------------------------------------------------------------------
def test_solo_produccion_escribe(host):
    for station in ("direccion", "programacion", "al_aire"):
        with pytest.raises(sdk.PermissionDenied):
            host.entities.writer(station).create(
                "tramite_derechos", {"sociedad": "SAYCO", "clave": "k", "titulo": "t"}, who="local")
        ctx = sdk.Context(host, station, frozenset({"entities.read"}))
        assert ctx.entities.list("tramite_derechos")["total"] == 11


DATOS = ["tramite_derechos.crear", "tramite_derechos.editar", "tramite_derechos.archivar",
         "tramite_derechos.restaurar", "produccion.der_campo", "produccion.der_guardar"]
NORMAL = ["produccion.der_ver", "produccion.der_cerrar", "produccion.der_archivados", "produccion.der_pagina"]


def test_riesgo_comandos_derechos(host):
    nuestros = [n for n in host.commands if n.startswith(("tramite_derechos.", "produccion.der_"))]
    assert sorted(nuestros) == sorted(DATOS + NORMAL)
    assert all(host.command_risk[n] == "datos" for n in DATOS)
    assert all(host.command_risk[n] == "normal" for n in NORMAL)


# --- cambiar estado registra quién y cuándo ---------------------------------------------------------------------------
def test_cambiar_estado_registra_quien_y_cuando(host):
    p = next(x for x in pasos(host) if x["clave"] == "general_ficha_legal")
    antes = host.entities.get("tramite_derechos", p["id"])
    assert antes["created_by"] == "sistema"
    run(host, "tramite_derechos.editar", id=p["id"], estado="hecho")
    luego = host.entities.get("tramite_derechos", p["id"])
    assert luego["estado"] == "hecho"
    assert luego["updated_by"] == "local" and luego["updated_at"] >= antes["updated_at"]


# --- clave autogenerada, no editable ----------------------------------------------------------------------------------
def test_clave_no_editable(host):
    p = next(x for x in pasos(host) if x["clave"] == "general_ficha_legal")
    with pytest.raises(ValueError, match="la clave no se puede cambiar"):
        run(host, "tramite_derechos.editar", id=p["id"], clave="otra_clave")
    assert host.entities.get("tramite_derechos", p["id"])["clave"] == "general_ficha_legal"


def test_siembra_no_duplica_tras_editar_un_paso(host):
    """Al no poder tocarse la clave, resembrar tras editar un paso nunca lo re-siembra ni rompe la recurrencia."""
    p = next(x for x in pasos(host) if x["clave"] == "general_pago")
    run(host, "tramite_derechos.editar", id=p["id"], estado="hecho", titulo="Pagar y guardar comprobante")
    derechos.sembrar(host)
    iguales = [x for x in pasos(host) if x["clave"] == "general_pago"]
    assert len(iguales) == 1 and iguales[0]["estado"] == "hecho"       # no se duplicó ni se pisó lo editado


def test_cumplimiento_se_rellena_al_pasar_a_hecho(host):
    hoy = derechos.C.hoy(derechos.C.zona(host.config))
    p = next(x for x in pasos(host) if x["clave"] == "general_catalogo")
    assert p["fecha_cumplimiento"] is None
    run(host, "tramite_derechos.editar", id=p["id"], estado="hecho")
    r = host.entities.get("tramite_derechos", p["id"])
    assert r["fecha_cumplimiento"] == hoy.isoformat()                 # se registró la fecha de cumplimiento sola
    # si el usuario ya puso una, no se pisa
    otro = next(x for x in pasos(host) if x["clave"] == "general_portales_usuario")
    run(host, "tramite_derechos.editar", id=otro["id"], estado="hecho", fecha_cumplimiento="10/12/2026")
    assert host.entities.get("tramite_derechos", otro["id"])["fecha_cumplimiento"] == "2026-12-10"


def test_ultima_actualizacion_visible(host):
    p = pasos(host)[0]
    run(host, "tramite_derechos.editar", id=p["id"], estado="en_curso")
    run(host, "produccion.der_ver", id=p["id"])
    textos = _textos(host.draw_editor("produccion.derechos"))
    assert any(t and t.startswith("Última actualización:") and "por local" in t for t in textos)


# --- validaciones -----------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("override, mensaje", [
    ({"sociedad": ""}, "falta «sociedad»"),
    ({"sociedad": "OSA"}, "elige una sociedad de la lista"),
    ({"titulo": ""}, "falta «paso»"),
    ({"estado": "cancelado"}, "elige un estado de la lista"),
    ({"fecha_limite": "ayer"}, "«fecha límite» debe ser una fecha, por ejemplo 01/12/2026"),
    ({"fecha_cumplimiento": "2026-02-30"}, "«fecha de cumplimiento» debe ser una fecha, por ejemplo 01/12/2026"),
    ({"color": "rojo"}, "«Trámite de derechos» no tiene el campo «color»"),
])
def test_derechos_validaciones(host, override, mensaje):
    valores = {"sociedad": "SAYCO", "clave": "nuevo", "titulo": "Un paso"}
    valores.update(override)
    antes = host.db.execute("SELECT COUNT(*) FROM tramite_derechos").fetchone()[0]
    with pytest.raises(ValueError) as exc:
        run(host, "tramite_derechos.crear", **valores)
    assert str(exc.value) == mensaje
    assert host.db.execute("SELECT COUNT(*) FROM tramite_derechos").fetchone()[0] == antes


def test_crear_default_pendiente_y_fechas_locales(host):
    pid = run(host, "tramite_derechos.crear", sociedad="ACINPRO", clave="k1", titulo="Paso nuevo",
              fecha_limite="31/12/2026")
    r = host.entities.get("tramite_derechos", pid)
    assert r["estado"] == "pendiente" and r["fecha_limite"] == "2026-12-31"


# --- % de avance, paso siguiente, vencidos ----------------------------------------------------------------------------
def test_avance_excluye_no_aplica():
    datos = [{"estado": "hecho"}, {"estado": "hecho"}, {"estado": "pendiente"}, {"estado": "no_aplica"}]
    assert derechos.avance(datos) == (2, 3)                            # 2 hechos sobre 3 aplicables (no_aplica fuera)
    assert derechos.avance([{"estado": "no_aplica"}]) == (0, 0)


def test_avance_ignora_el_mensual():
    """El paso mensual (y sus recurrencias) no cuenta: marcarlo «hecho» no infla ni baja el % de regularización."""
    arranque = [{"clave": "general_pago", "estado": "hecho"}, {"clave": "general_catalogo", "estado": "pendiente"}]
    mensual = [{"clave": derechos.CLAVE_MENSUAL, "estado": "hecho"},
               {"clave": derechos.CLAVE_MENSUAL, "estado": "pendiente"}]
    assert derechos.avance(arranque + mensual) == (1, 2)               # solo los 2 de arranque; el mensual queda fuera


def test_paso_siguiente_prioriza_en_curso():
    datos = [{"id": 1, "estado": "hecho"}, {"id": 2, "estado": "no_aplica"}, {"id": 3, "estado": "pendiente"},
             {"id": 4, "estado": "en_curso"}]
    assert derechos.paso_siguiente(datos)["id"] == 4                   # «en curso» antes que «pendiente», aunque su id sea mayor
    datos2 = [{"id": 5, "estado": "pendiente"}, {"id": 6, "estado": "pendiente"}]
    assert derechos.paso_siguiente(datos2)["id"] == 5                  # sin «en curso», el primero por id
    assert derechos.paso_siguiente([{"id": 1, "estado": "hecho"}]) is None


def test_vencidos_y_por_vencer():
    hoy = date(2026, 12, 15)
    datos = [{"id": 1, "estado": "pendiente", "fecha_limite": "2026-12-01"},   # vencido
             {"id": 2, "estado": "en_curso", "fecha_limite": "2026-12-18"},    # por vencer (dentro de 7 días)
             {"id": 3, "estado": "pendiente", "fecha_limite": "2027-01-30"},   # lejos: ni uno ni otro
             {"id": 4, "estado": "hecho", "fecha_limite": "2026-12-01"},       # hecho: no cuenta
             {"id": 5, "estado": "no_aplica", "fecha_limite": "2026-12-01"},   # no aplica: no cuenta
             {"id": 6, "estado": "pendiente", "fecha_limite": None}]           # sin fecha: no cuenta
    vencidos, por_vencer = derechos.vencimientos(datos, hoy)
    assert [p["id"] for p in vencidos] == [1] and [p["id"] for p in por_vencer] == [2]


def test_resumen_en_el_panel(host):
    no_mensual = [p for p in pasos(host) if p["clave"] != derechos.CLAVE_MENSUAL]
    assert len(no_mensual) == 10
    for p in no_mensual[:3]:
        run(host, "tramite_derechos.editar", id=p["id"], estado="hecho")
    run(host, "tramite_derechos.editar", id=no_mensual[3]["id"], estado="no_aplica")
    tree = host.draw_editor("produccion.derechos")
    prog = next(n for n in _walk(tree) if n["t"] == "progress")
    # 10 de arranque - 1 no_aplica = 9 aplicables, 3 hechos; el mensual no entra
    assert prog["text"] == "33% de la regularización · 3 de 9 pasos hechos · 1 no aplica"
    assert abs(prog["value"] - 3 / 9) < 1e-9
    assert "Paso siguiente" in _textos(tree)


# --- recurrencia mensual ----------------------------------------------------------------------------------------------
def test_recurrencia_crea_el_mes_siguiente(host):
    m = mensual(host)
    run(host, "tramite_derechos.editar", id=m["id"], fecha_limite="2099-01-15", estado="hecho")   # futuro: no depende del reloj
    mensuales = pasos(host, where={"clave": derechos.CLAVE_MENSUAL})
    assert len(mensuales) == 2
    nuevo = next(p for p in mensuales if p["id"] != m["id"])
    assert nuevo["fecha_limite"] == "2099-02-01" and nuevo["estado"] == "pendiente"
    assert nuevo["titulo"] == m["titulo"] and nuevo["sociedad"] == m["sociedad"]


def test_recurrencia_no_nace_vencida(host):
    """Con fecha límite ya pasada, el del mes siguiente se ancla a hoy, no al pasado: nunca nace vencido."""
    m = mensual(host)
    run(host, "tramite_derechos.editar", id=m["id"], fecha_limite="2000-01-01", estado="hecho")
    nuevo = next(p for p in pasos(host, where={"clave": derechos.CLAVE_MENSUAL}) if p["id"] != m["id"])
    hoy = derechos.C.hoy(derechos.C.zona(host.config))
    assert nuevo["fecha_limite"] > hoy.isoformat()                    # primero del mes siguiente a hoy, no 2000-02-01


def test_recurrencia_es_transaccional(host, monkeypatch):
    """Si la creación del mes siguiente falla, el «hecho» también se revierte: nada de «hecho» sin recordatorio."""
    m = mensual(host)
    real_create = host.entities.writer

    class Explota:
        def __init__(self, w):
            self._w = w

        def update(self, *a, **k):
            return self._w.update(*a, **k)

        def create(self, *a, **k):
            raise sqlite3.OperationalError("boom")

    monkeypatch.setattr(host.entities, "writer", lambda station: Explota(real_create(station)))
    with pytest.raises(ValueError):
        run(host, "tramite_derechos.editar", id=m["id"], fecha_limite="2099-01-15", estado="hecho")
    monkeypatch.undo()
    recargado = host.entities.get("tramite_derechos", m["id"])
    assert recargado["estado"] == "pendiente"                         # el update se revirtió con el fallo de la creación
    assert len(pasos(host, where={"clave": derechos.CLAVE_MENSUAL})) == 1


def test_recurrencia_idempotente(host):
    m = mensual(host)
    run(host, "tramite_derechos.editar", id=m["id"], fecha_limite="2026-12-01", estado="hecho")
    run(host, "tramite_derechos.editar", id=m["id"], nota="Contacto del trámite")   # sigue hecho: no duplica
    run(host, "tramite_derechos.editar", id=m["id"], estado="hecho")
    assert len(pasos(host, where={"clave": derechos.CLAVE_MENSUAL})) == 2


def test_recurrencia_solo_el_paso_mensual(host):
    otro = next(p for p in pasos(host) if p["clave"] != derechos.CLAVE_MENSUAL)
    run(host, "tramite_derechos.editar", id=otro["id"], estado="hecho")
    assert len(pasos(host)) == 11                                      # ningún paso nuevo


# --- archivar / restaurar ---------------------------------------------------------------------------------------------
def test_archivar_no_borra(host):
    p = pasos(host)[0]
    run(host, "tramite_derechos.archivar", id=p["id"])
    assert host.db.execute("SELECT COUNT(*) FROM tramite_derechos").fetchone()[0] == 11
    assert host.entities.list("tramite_derechos")["total"] == 10
    assert host.state["produccion.der_listo"].startswith("Paso archivado")
    with pytest.raises(ValueError, match="el paso está archivado"):
        run(host, "tramite_derechos.editar", id=p["id"], estado="hecho")
    run(host, "tramite_derechos.restaurar", id=p["id"])
    assert host.entities.list("tramite_derechos")["total"] == 11
    assert host.state["produccion.der_listo"].startswith("Paso restaurado")


# --- panel ------------------------------------------------------------------------------------------------------------
def _walk(node):
    yield node
    for ch in node.get("children", []):
        yield from _walk(ch)
    for tab in node.get("tabs", []):
        for ch in tab.get("children", []):
            yield from _walk(ch)


def _textos(tree):
    return [n.get("text") or n.get("label") for n in _walk(tree) if n["t"] in ("label", "button")]


def test_panel_tabla_y_icono(host):
    assert host.editors["produccion.derechos"][0].station == "produccion"
    assert host.editors["produccion.derechos"][0].icon == "⬡"
    tree = host.draw_editor("produccion.derechos")
    table = next(n for n in _walk(tree) if n["t"] == "table")
    assert table["columns"] == ["Paso", "Sociedad", "Estado", "Fecha límite", "Responsable", "Acciones"]
    assert len(table["rows"]) == 11
    assert all([a["label"] for a in r[-1]["actions"]] == ["Editar", "Archivar"] for r in table["rows"])


def test_panel_estado_vencido_derivado(host):
    p = pasos(host)[0]
    run(host, "tramite_derechos.editar", id=p["id"], fecha_limite="2000-01-01")   # pendiente con límite pasado
    table = next(n for n in _walk(host.draw_editor("produccion.derechos")) if n["t"] == "table")
    fila = next(r for r in table["rows"] if r[0] == f"{p['sociedad']} · {p['titulo']}")   # la celda antepone la sociedad
    assert fila[2] == "Vencido"


def test_panel_estado_por_vencer_en_tabla(host):
    p = pasos(host)[0]
    hoy = derechos.C.hoy(derechos.C.zona(host.config))
    limite = (hoy + timedelta(days=3)).isoformat()
    run(host, "tramite_derechos.editar", id=p["id"], fecha_limite=limite)          # dentro de la ventana de 7 días
    table = next(n for n in _walk(host.draw_editor("produccion.derechos")) if n["t"] == "table")
    fila = next(r for r in table["rows"] if r[0] == f"{p['sociedad']} · {p['titulo']}")
    assert fila[2] == "Por vencer"


def test_panel_formulario_crear_campo_a_campo(host):
    run(host, "produccion.der_ver")                                   # nuevo paso: borrador
    form = next(n for n in _walk(host.draw_editor("produccion.derechos")) if n["t"] == "form"
                and n["command"] == "produccion.der_campo")
    assert [f["label"] for f in form["fields"]] == ["Sociedad", "Paso", "Estado", "Fecha límite",
                                                    "Fecha de cumplimiento", "Responsable", "Evidencia", "Nota"]
    assert "Clave" not in [f["label"] for f in form["fields"]]         # la clave no la escribe el usuario
    soc = next(f for f in form["fields"] if f["key"] == "sociedad")
    assert soc["kind"] == "select" and soc["options"] == ["(elige una sociedad)", "General", "ACINPRO", "SAYCO"]
    for k, v in (("sociedad", "ACINPRO"), ("titulo", "Pedir tarifas"),
                 ("estado", "En curso"), ("fecha_limite", "20/12/2026")):
        run(host, "produccion.der_campo", **{k: v})
    nuevo = run(host, "produccion.der_guardar")
    r = host.entities.get("tramite_derechos", nuevo)
    assert (r["sociedad"], r["titulo"], r["estado"], r["fecha_limite"]) == (
        "ACINPRO", "Pedir tarifas", "en_curso", "2026-12-20")
    assert r["clave"].startswith("paso_") and r["clave"] != derechos.CLAVE_MENSUAL   # autogenerada, única por timestamp
    assert host.state["produccion.der_listo"] == "Paso creado."


def test_panel_borrador_guarda_el_texto_y_avisa(host):
    run(host, "produccion.der_ver")
    with pytest.raises(ValueError):
        run(host, "produccion.der_campo", fecha_limite="31-12-2026")
    assert host.state["produccion.der_aviso"] == ("No se guardó: «fecha límite» debe ser una fecha, "
                                                  "por ejemplo 01/12/2026.")
    assert host.state["produccion.der_sel"]["borrador"]["fecha_limite"] == "31-12-2026"   # el texto no se pierde
    with pytest.raises(ValueError) as exc:
        run(host, "produccion.der_guardar")
    assert str(exc.value) == "falta «sociedad»"


def test_panel_sin_nombre_del_dueno(host):
    p = pasos(host)[0]
    for args in ({}, {"id": p["id"]}):
        run(host, "produccion.der_ver", **args)
        assert "Jonathan" not in json.dumps(host.draw_editor("produccion.derechos"), ensure_ascii=False)


def test_der_no_pisa_otros_paneles(host):
    run(host, "produccion.ver", entidad="cliente")                    # selección en «Comercial»
    run(host, "produccion.der_ver", id=pasos(host)[0]["id"])          # selección en «Derechos»
    assert host.state["produccion.sel"]["entidad"] == "cliente"
    assert host.state["produccion.der_sel"]["id"] == pasos(host)[0]["id"]
    assert "Error en el editor" not in json.dumps(host.draw_editor("produccion.comercial"), ensure_ascii=False)
    assert "Error en el editor" not in json.dumps(host.draw_editor("produccion.derechos"), ensure_ascii=False)
