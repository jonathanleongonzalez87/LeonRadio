"""B1a: inventario de equipos de estudio (Producción). `:memory:` o carpetas temporales, datos inventados."""

import json
import re
import sqlite3
from pathlib import Path

import pytest

from leonradio_core import db, entities, estaciones, sdk
from leonradio_core.estaciones.produccion import entidades, inventario, migraciones

REPO = Path(__file__).resolve().parents[2]
PROD = REPO / "core" / "src" / "leonradio_core" / "estaciones" / "produccion"


@pytest.fixture
def host():
    h = sdk.Host(":memory:")
    estaciones.register_all(h)
    return h


def run(host, name, **args):
    return host.run_command(name, args)


def crear(host, nombre="Micrófono Estudio A", **extra):
    return run(host, "equipo.crear", nombre=nombre, **extra)


# --- migración --------------------------------------------------------------------------------------------------------
def base_m16(path):
    """Base sintética en la versión anterior a m17 (16 migraciones aplicadas)."""
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    assert len(db.MIGRATIONS) >= 17 and db.MIGRATIONS[16] is migraciones.m17_inventario
    for fn in db.MIGRATIONS[:16]:
        fn(conn)
    conn.execute("PRAGMA user_version = 16")
    conn.commit()
    return conn


def test_migracion17_crea_equipo(tmp_path):
    base_m16(tmp_path / "m16.db").close()
    conn = db.connect(tmp_path / "m16.db")
    assert db.version(conn) == len(db.MIGRATIONS) >= 17
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(equipo)")}
    assert cols == {"id", "nombre", "nombre_norm", "categoria", "ubicacion", "estado", "marca", "modelo", "serie",
                    "fecha_adquisicion", "valor_cop", "notas",
                    "archived", "created_at", "updated_at", "created_by", "updated_by"}
    indices = {r["name"] for r in conn.execute("PRAGMA index_list(equipo)")}
    assert {"idx_equipo_nombre", "idx_equipo_categoria", "idx_equipo_estado"} <= indices
    conn.close()


def test_migracion17_idempotente(tmp_path):
    conn = base_m16(tmp_path / "x.db")
    fotos = []
    for _ in range(2):
        migraciones.m17_inventario(conn)
        conn.execute("INSERT OR IGNORE INTO equipo (nombre, nombre_norm, created_at, updated_at, created_by, updated_by) "
                     "VALUES ('Consola Principal', 'consola principal', 'a', 'a', 'sistema', 'sistema')")
        fotos.append((conn.execute("SELECT * FROM equipo").fetchall(),
                      conn.execute("SELECT sql FROM sqlite_master ORDER BY name").fetchall()))
    assert [tuple(r) for r in fotos[0][0]] == [tuple(r) for r in fotos[1][0]]
    assert fotos[0][1] == fotos[1][1]
    conn.close()


def test_migracion_inventario_solo_agrega():
    txt = (PROD / "inventario.py").read_text(encoding="utf-8") + (PROD / "migraciones.py").read_text(encoding="utf-8")
    assert not re.search(r"DROP TABLE|RENAME|DELETE FROM", txt)


def test_check_declaration_equipo(host):
    assert entities.check_declaration(host.db, entidades.EQUIPO) == []
    assert host.entities.get_entity("equipo").owner == "produccion"


def test_migraciones_nombre_y_orden():
    assert db.MIGRATIONS[16].__name__ == "m17_inventario"


# --- dueño y riesgo ---------------------------------------------------------------------------------------------------
def test_solo_produccion_escribe_equipo(host):
    crear(host)
    with pytest.raises(sdk.PermissionDenied):
        host.entities.writer("direccion").create("equipo", {"nombre": "X"}, who="local")
    with pytest.raises(sdk.PermissionDenied):
        host.entities.writer("programacion").create("equipo", {"nombre": "Y"}, who="local")
    for station in ("programacion", "al_aire", "direccion"):
        ctx = sdk.Context(host, station, frozenset({"entities.read"}))
        assert ctx.entities.list("equipo")["total"] == 1


DATOS = ["equipo.crear", "equipo.editar", "equipo.archivar", "equipo.restaurar",
         "produccion.inv_campo", "produccion.inv_guardar"]
NORMAL = ["produccion.inv_ver", "produccion.inv_cerrar", "produccion.inv_archivados", "produccion.inv_pagina"]


def test_riesgo_comandos_inventario(host):
    nuestros = [n for n in host.commands if n.startswith("equipo.") or n.startswith("produccion.inv_")]
    assert sorted(nuestros) == sorted(DATOS + NORMAL)
    assert all(host.command_risk[n] == "datos" for n in DATOS)
    assert all(host.command_risk[n] == "normal" for n in NORMAL)


# --- validaciones -----------------------------------------------------------------------------------------------------
def test_equipo_crear_y_normaliza(host):
    eid = crear(host, nombre="Micrófono Estudio A", categoria="microfono", estado="operativo", ubicacion="Estudio A",
                valor_cop="1.500.000", fecha_adquisicion="2026-01-15")
    r = host.entities.get("equipo", eid)
    assert (r["nombre"], r["categoria"], r["estado"], r["ubicacion"]) == ("Micrófono Estudio A", "microfono",
                                                                          "operativo", "Estudio A")
    assert r["valor_cop"] == 1500000 and r["fecha_adquisicion"] == "2026-01-15" and r["nombre_norm"]


@pytest.mark.parametrize("valores, mensaje", [
    ({"nombre": ""}, "falta «nombre»"),
    ({"nombre": "  consola principal "}, "ya existe un equipo con ese nombre (revisa también «Archivados»)"),
    ({"nombre": "Otro", "categoria": "guitarra"}, "elige una categoría de la lista"),
    ({"nombre": "Otro", "estado": "roto"}, "elige un estado de la lista"),
    ({"nombre": "Otro", "valor_cop": -5}, "el valor debe ser un monto en pesos, por ejemplo 1.500.000"),
    ({"nombre": "Otro", "valor_cop": "1500000,50"}, "el valor va en pesos, sin centavos"),
    ({"nombre": "Otro", "fecha_adquisicion": "15/13/2026"},
     "«fecha de adquisición» debe ser una fecha, por ejemplo 01/12/2026"),
    ({"nombre": "Otro", "fecha_adquisicion": "ayer"},
     "«fecha de adquisición» debe ser una fecha, por ejemplo 01/12/2026"),
    ({"nombre": "Otro", "color": "negro"}, "«Equipo» no tiene el campo «color»"),
])
def test_equipo_validaciones(host, valores, mensaje):
    crear(host, nombre="Consola Principal")
    antes = host.db.execute("SELECT COUNT(*) FROM equipo").fetchone()[0]
    with pytest.raises(ValueError) as exc:
        run(host, "equipo.crear", **valores)
    assert str(exc.value) == mensaje
    assert host.db.execute("SELECT COUNT(*) FROM equipo").fetchone()[0] == antes


def test_equipo_fecha_anterior_a_2000(host):
    """Un equipo viejo se registra con su fecha real (desde 1970), no solo desde 2000 como los contratos."""
    eid = crear(host, nombre="Consola Vieja", fecha_adquisicion="1995-05-10")
    assert host.entities.get("equipo", eid)["fecha_adquisicion"] == "1995-05-10"
    with pytest.raises(ValueError, match="debe ser una fecha entre 1970 y 2100"):
        run(host, "equipo.crear", nombre="Más Vieja", fecha_adquisicion="1969-12-31")


def test_equipo_editar_combina(host):
    eid = crear(host, nombre="Consola Principal", estado="operativo", valor_cop=1000000)
    run(host, "equipo.editar", id=eid, estado="en_mantenimiento")
    r = host.entities.get("equipo", eid)
    assert (r["estado"], r["valor_cop"], r["nombre"]) == ("en_mantenimiento", 1000000, "Consola Principal")
    run(host, "equipo.editar", id=eid, nombre="Consola Principal")          # el mismo equipo puede renombrarse


def test_archivar_no_borra(host):
    eid = crear(host, nombre="Audífonos Cabina")
    run(host, "equipo.archivar", id=eid)
    assert host.db.execute("SELECT COUNT(*) FROM equipo").fetchone()[0] == 1
    assert host.entities.list("equipo")["total"] == 0
    assert host.state["produccion.inv_listo"] == "«Audífonos Cabina» archivado. Puedes restaurarlo desde «Archivados»."
    with pytest.raises(ValueError, match="el equipo está archivado: restáuralo primero"):
        run(host, "equipo.editar", id=eid, estado="operativo")
    run(host, "equipo.restaurar", id=eid)
    assert host.entities.list("equipo")["total"] == 1
    assert host.state["produccion.inv_listo"] == "«Audífonos Cabina» restaurado. Vuelve a estar en «Activos»."


def test_sin_datos_personales_en_equipo(host):
    cols = {r["name"] for r in host.db.execute("PRAGMA table_info(equipo)")}
    assert not any(re.search(r"tel|correo|mail|documento|responsable|persona", c) for c in cols), cols


# --- REST -------------------------------------------------------------------------------------------------------------
def test_rest_equipo_error_400_sin_sql(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from leonradio_core.server import create_app
    monkeypatch.setenv("LEONRADIO_CONFIG", str(tmp_path / "ajustes" / "config.json"))
    monkeypatch.setenv("LEONRADIO_DB", str(tmp_path / "ajustes" / "leonradio.db"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "localappdata"))
    app = create_app(tick=False, ui_dir=Path("/nonexistent"), addon_dirs=[])
    with TestClient(app) as c:
        ok = c.post("/api/commands/equipo.crear", json={"args": {"nombre": "Micrófono Estudio A"}})
        assert ok.status_code == 200
        dup = c.post("/api/commands/equipo.crear", json={"args": {"nombre": "micrófono estudio a"}})
        assert dup.status_code == 400 and dup.json()["detail"] == "ya existe un equipo con ese nombre (revisa también «Archivados»)"
        for col in ("sqlite", "select", "integrityerror"):
            assert col not in dup.text.lower()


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


def poblar(host):
    e1 = crear(host, nombre="Micrófono Estudio A", categoria="microfono", estado="operativo", ubicacion="Estudio A",
               valor_cop=1500000)
    e2 = crear(host, nombre="Consola Principal", categoria="consola", estado="en_mantenimiento", ubicacion="Cabina")
    return e1, e2


def test_panel_inventario_tabla_y_formulario(host):
    e1, _e2 = poblar(host)
    assert host.editors["produccion.inventario"][0].station == "produccion"
    assert host.editors["produccion.inventario"][0].icon == "▤"
    tree = host.draw_editor("produccion.inventario")
    tabs = next(n for n in _walk(tree) if n["t"] == "tabs")
    assert [t["label"] for t in tabs["tabs"]] == ["Equipos", "Mantenimientos"]
    table = next(n for n in _walk(tree) if n["t"] == "table")
    assert table["columns"] == ["Nombre", "Categoría", "Ubicación", "Estado", "Valor (COP)", "Acciones"]
    assert len(table["rows"]) == 2
    fila = next(r for r in table["rows"] if r[0] == "Micrófono Estudio A")
    assert fila[1] == "Micrófono" and fila[2] == "Estudio A" and fila[3] == "Operativo" and fila[4] == "$ 1.500.000"
    assert [a["label"] for a in fila[-1]["actions"]] == ["Editar", "Archivar"]
    assert next(r for r in table["rows"] if r[0] == "Consola Principal")[3] == "En mantenimiento"

    # nuevo equipo: borrador campo a campo y «Guardar»
    run(host, "produccion.inv_ver")
    tree = host.draw_editor("produccion.inventario")
    form = next(n for n in _walk(tree) if n["t"] == "form")
    assert form["command"] == "produccion.inv_campo"
    assert [f["label"] for f in form["fields"]] == ["Nombre", "Categoría", "Ubicación", "Estado", "Marca", "Modelo",
                                                     "N.º de serie", "Fecha de adquisición", "Valor (COP)", "Notas"]
    cat = next(f for f in form["fields"] if f["key"] == "categoria")
    assert cat["kind"] == "select" and cat["options"][0] == "(elige una categoría)" and "Transmisión" in cat["options"]
    assert {"Guardar", "Cancelar", "Nuevo equipo"} <= set(_textos(tree))
    for k, v in (("nombre", "Reproductor Cabina"), ("categoria", "Reproducción"), ("estado", "Operativo"),
                 ("ubicacion", "Cabina"), ("fecha_adquisicion", "15/01/2026"), ("valor_cop", "$ 800.000")):
        run(host, "produccion.inv_campo", **{k: v})
    nuevo = run(host, "produccion.inv_guardar")
    r = host.entities.get("equipo", nuevo)
    assert (r["nombre"], r["categoria"], r["estado"], r["fecha_adquisicion"], r["valor_cop"]) == (
        "Reproductor Cabina", "reproduccion", "operativo", "2026-01-15", 800000)
    assert host.state["produccion.inv_sel"] == {"id": nuevo}
    assert host.state["produccion.inv_listo"] == "«Reproductor Cabina» creado."

    # edición de una fila existente: cada campo se guarda solo
    run(host, "produccion.inv_ver", id=e1)
    form = next(n for n in _walk(host.draw_editor("produccion.inventario")) if n["t"] == "form")
    campos = {f["key"]: f["value"] for f in form["fields"]}
    assert campos["categoria"] == "Micrófono" and campos["estado"] == "Operativo" and campos["valor_cop"] == "1.500.000"
    run(host, "produccion.inv_campo", estado="Averiado")
    assert host.entities.get("equipo", e1)["estado"] == "averiado"
    assert host.state["produccion.inv_aviso"] is None


def test_panel_borrador_conserva_lo_escrito_y_avisa(host):
    run(host, "produccion.inv_ver")
    run(host, "produccion.inv_campo", nombre="Cableado XLR")
    with pytest.raises(ValueError):
        run(host, "produccion.inv_campo", fecha_adquisicion="31-12-2026")
    assert host.state["produccion.inv_aviso"].startswith("No se guardó: «fecha de adquisición» debe ser una fecha")
    assert host.state["produccion.inv_sel"]["borrador"]["fecha_adquisicion"] == "31-12-2026"   # el texto no se pierde
    tree = host.draw_editor("produccion.inventario")
    assert any(n["t"] == "label" and n["tone"] == "warn" for n in _walk(tree))
    run(host, "produccion.inv_campo", fecha_adquisicion="")
    assert host.state["produccion.inv_aviso"] is None
    nuevo = run(host, "produccion.inv_guardar")
    assert host.entities.get("equipo", nuevo)["nombre"] == "Cableado XLR"


def test_panel_confirmar_archivar_y_estado_vacio(host):
    tree = host.draw_editor("produccion.inventario")
    assert "Aún no hay equipos." in _textos(tree)
    e1, _e2 = poblar(host)
    run(host, "produccion.inv_ver", id=e1, archivar=True)
    textos = _textos(host.draw_editor("produccion.inventario"))
    assert "¿Archivar «Micrófono Estudio A»?" in textos and "Archivar" in textos
    run(host, "equipo.archivar", id=e1)
    assert host.state["produccion.inv_sel"] is None
    run(host, "produccion.inv_archivados", ver=True)
    table = next(n for n in _walk(host.draw_editor("produccion.inventario")) if n["t"] == "table")
    assert [r[0] for r in table["rows"]] == ["Micrófono Estudio A"]
    assert [a["label"] for a in table["rows"][0][-1]["actions"]] == ["Restaurar"]
    assert "Nuevo equipo" not in _textos(host.draw_editor("produccion.inventario"))


def test_panel_paginacion(host):
    for i in range(55):
        crear(host, nombre=f"Equipo {i:03d}")
    tree = host.draw_editor("produccion.inventario")
    assert len(next(n for n in _walk(tree) if n["t"] == "table")["rows"]) == 50
    assert "1–50 de 55" in _textos(tree) and "Siguientes" in _textos(tree) and "Anteriores" not in _textos(tree)
    run(host, "produccion.inv_pagina", offset=50)
    tree = host.draw_editor("produccion.inventario")
    assert len(next(n for n in _walk(tree) if n["t"] == "table")["rows"]) == 5 and "51–55 de 55" in _textos(tree)


def test_panel_inventario_sin_nombre_del_dueno(host):
    poblar(host)
    for args in ({}, {"id": None}):
        run(host, "produccion.inv_ver", **args) if args else run(host, "produccion.inv_ver")
        assert "Jonathan" not in json.dumps(host.draw_editor("produccion.inventario"), ensure_ascii=False)


def test_inventario_no_pisa_comercial(host):
    """El panel de inventario y el comercial conviven: sus estados no se cruzan."""
    run(host, "produccion.ver", entidad="cliente")                 # abre selección en Comercial
    run(host, "produccion.inv_ver")                                # abre borrador en Inventario
    assert host.state["produccion.sel"]["entidad"] == "cliente"
    assert host.state["produccion.inv_sel"] == {"borrador": {}, "id": None}
    assert "Error en el editor" not in json.dumps(host.draw_editor("produccion.comercial"), ensure_ascii=False)
