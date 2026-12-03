"""B1b: mantenimiento de equipos (Producción). `:memory:` o carpetas temporales, datos inventados."""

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


def equipo(host, nombre="Consola Principal"):
    return run(host, "equipo.crear", nombre=nombre)


def nuevo_mnt(host, equipo_id, fecha="2026-11-20", **extra):
    return run(host, "mantenimiento.crear", equipo_id=equipo_id, fecha=fecha, **extra)


# --- migración --------------------------------------------------------------------------------------------------------
def base_m17(path):
    """Base sintética en la versión anterior a m18 (17 migraciones aplicadas)."""
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    assert len(db.MIGRATIONS) >= 18 and db.MIGRATIONS[17] is migraciones.m18_mantenimiento
    for fn in db.MIGRATIONS[:17]:
        fn(conn)
    conn.execute("PRAGMA user_version = 17")
    conn.commit()
    return conn


def test_migracion18_crea_mantenimiento(tmp_path):
    base_m17(tmp_path / "m17.db").close()
    conn = db.connect(tmp_path / "m17.db")
    assert db.version(conn) == len(db.MIGRATIONS) >= 18
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(mantenimiento)")}
    assert cols == {"id", "equipo_id", "fecha", "tipo", "estado", "descripcion", "costo_cop", "proxima_revision",
                    "responsable_id", "proveedor", "notas",
                    "archived", "created_at", "updated_at", "created_by", "updated_by"}
    indices = {r["name"] for r in conn.execute("PRAGMA index_list(mantenimiento)")}
    assert "idx_mantenimiento_equipo" in indices
    fks = {r["table"] for r in conn.execute("PRAGMA foreign_key_list(mantenimiento)")}
    assert fks == {"equipo", "persona"}
    conn.close()


def test_migracion18_idempotente(tmp_path):
    conn = base_m17(tmp_path / "x.db")
    conn.execute("INSERT INTO equipo (nombre, nombre_norm, created_at, updated_at, created_by, updated_by) "
                 "VALUES ('Equipo', 'equipo', 'a', 'a', 'sistema', 'sistema')")
    eid = conn.execute("SELECT id FROM equipo").fetchone()["id"]
    migraciones.m18_mantenimiento(conn)                     # crea la tabla una vez
    conn.execute("INSERT INTO mantenimiento (equipo_id, fecha, created_at, updated_at, created_by, updated_by) "
                 "VALUES (?, '2026-11-20', 'a', 'a', 'sistema', 'sistema')", (eid,))
    fotos = []
    for _ in range(2):
        migraciones.m18_mantenimiento(conn)                 # volver a correrla no cambia nada
        fotos.append((conn.execute("SELECT * FROM mantenimiento").fetchall(),
                      conn.execute("SELECT sql FROM sqlite_master ORDER BY name").fetchall()))
    assert [tuple(r) for r in fotos[0][0]] == [tuple(r) for r in fotos[1][0]]
    assert fotos[0][1] == fotos[1][1]
    conn.close()


def test_migracion_mantenimiento_solo_agrega():
    txt = (PROD / "inventario.py").read_text(encoding="utf-8") + (PROD / "migraciones.py").read_text(encoding="utf-8")
    assert not re.search(r"DROP TABLE|RENAME|DELETE FROM", txt)


def test_check_declaration_mantenimiento(host):
    assert entities.check_declaration(host.db, entidades.MANTENIMIENTO) == []
    assert host.entities.get_entity("mantenimiento").owner == "produccion"


def test_migracion18_nombre_y_orden():
    assert db.MIGRATIONS[17].__name__ == "m18_mantenimiento"


# --- dueño y riesgo ---------------------------------------------------------------------------------------------------
def test_solo_produccion_escribe_mantenimiento(host):
    eid = equipo(host)
    nuevo_mnt(host, eid)
    for station in ("direccion", "programacion", "al_aire"):
        with pytest.raises(sdk.PermissionDenied):
            host.entities.writer(station).create("mantenimiento", {"equipo_id": eid, "fecha": "2026-11-20"}, who="local")
        ctx = sdk.Context(host, station, frozenset({"entities.read"}))
        assert ctx.entities.list("mantenimiento")["total"] == 1


DATOS = ["mantenimiento.crear", "mantenimiento.editar", "mantenimiento.archivar", "mantenimiento.restaurar",
         "produccion.mnt_campo", "produccion.mnt_guardar"]
NORMAL = ["produccion.mnt_ver", "produccion.mnt_cerrar", "produccion.mnt_archivados", "produccion.mnt_pagina"]


def test_riesgo_comandos_mantenimiento(host):
    nuestros = [n for n in host.commands if n.startswith("mantenimiento.") or n.startswith("produccion.mnt_")]
    assert sorted(nuestros) == sorted(DATOS + NORMAL)
    assert all(host.command_risk[n] == "datos" for n in DATOS)
    assert all(host.command_risk[n] == "normal" for n in NORMAL)


# --- validaciones -----------------------------------------------------------------------------------------------------
def test_mnt_crear_y_normaliza(host):
    eid = equipo(host)
    mid = nuevo_mnt(host, eid, fecha="20/11/2026", tipo="preventivo", estado="hecho", costo_cop="150.000",
                    proxima_revision="2027-05-01", proveedor="Audio Pro SAS")
    r = host.entities.get("mantenimiento", mid)
    assert (r["equipo_id"], r["fecha"], r["tipo"], r["estado"]) == (eid, "2026-11-20", "preventivo", "hecho")
    assert r["costo_cop"] == 150000 and r["proxima_revision"] == "2027-05-01" and r["proveedor"] == "Audio Pro SAS"


@pytest.mark.parametrize("valores, mensaje", [
    ({"fecha": "2026-11-20"}, "falta «equipo»"),
    ({"equipo_id": 999999, "fecha": "2026-11-20"}, "elige un equipo de la lista"),
    ({"equipo_id": None, "fecha": None}, "falta «equipo»"),
    ({"equipo_id": "_EQ_", "fecha": "32/13/2026"}, "«fecha» debe ser una fecha, por ejemplo 01/12/2026"),
    ({"equipo_id": "_EQ_", "fecha": "ayer"}, "«fecha» debe ser una fecha, por ejemplo 01/12/2026"),
    ({"equipo_id": "_EQ_", "fecha": "2026-11-20", "tipo": "urgente"}, "elige un tipo de la lista"),
    ({"equipo_id": "_EQ_", "fecha": "2026-11-20", "estado": "pendiente"}, "elige un estado de la lista"),
    ({"equipo_id": "_EQ_", "fecha": "2026-11-20", "costo_cop": -5},
     "«costo» debe ser un monto en pesos, por ejemplo 150.000"),
    ({"equipo_id": "_EQ_", "fecha": "2026-11-20", "costo_cop": "150000,50"}, "«costo» va en pesos, sin centavos"),
    ({"equipo_id": "_EQ_", "fecha": "2026-11-20", "proxima_revision": "40/01/2027"},
     "«próxima revisión» debe ser una fecha, por ejemplo 01/12/2026"),
    ({"equipo_id": "_EQ_", "fecha": "2026-11-20", "color": "rojo"}, "«Mantenimiento» no tiene el campo «color»"),
])
def test_mnt_validaciones(host, valores, mensaje):
    eid = equipo(host)
    valores = {k: (eid if v == "_EQ_" else v) for k, v in valores.items()}
    antes = host.db.execute("SELECT COUNT(*) FROM mantenimiento").fetchone()[0]
    with pytest.raises(ValueError) as exc:
        run(host, "mantenimiento.crear", **valores)
    assert str(exc.value) == mensaje
    assert host.db.execute("SELECT COUNT(*) FROM mantenimiento").fetchone()[0] == antes


def test_mnt_responsable_por_id(host):
    eid = equipo(host, "Consola Y")
    pid = host.entities.writer("direccion").create("persona", {"nombre": "Técnico Uno"}, who="local")
    mid = nuevo_mnt(host, eid, responsable_id=pid)
    assert host.entities.get("mantenimiento", mid)["responsable_id"] == pid
    with pytest.raises(ValueError, match="elige una persona de la lista"):
        nuevo_mnt(host, eid, responsable_id=999999)


def test_mnt_editar_combina(host):
    eid = equipo(host)
    mid = nuevo_mnt(host, eid, tipo="preventivo", estado="programado", costo_cop=100000)
    run(host, "mantenimiento.editar", id=mid, estado="hecho")
    r = host.entities.get("mantenimiento", mid)
    assert (r["estado"], r["tipo"], r["costo_cop"]) == ("hecho", "preventivo", 100000)


# --- archivar / restaurar ---------------------------------------------------------------------------------------------
def test_mnt_archivar_no_borra(host):
    eid = equipo(host, "Micro A")
    mid = nuevo_mnt(host, eid)
    run(host, "mantenimiento.archivar", id=mid)
    assert host.db.execute("SELECT COUNT(*) FROM mantenimiento").fetchone()[0] == 1
    assert host.entities.list("mantenimiento")["total"] == 0
    assert host.state["produccion.mnt_listo"].startswith("Mantenimiento de «Micro A»")
    with pytest.raises(ValueError, match="el mantenimiento está archivado: restáuralo primero"):
        run(host, "mantenimiento.editar", id=mid, estado="hecho")
    run(host, "mantenimiento.restaurar", id=mid)
    assert host.entities.list("mantenimiento")["total"] == 1


# --- regla cruzada equipo ↔ mantenimiento -----------------------------------------------------------------------------
def test_regla_cruzada_archivar_equipo(host):
    eid = equipo(host, "Consola X")
    mid = nuevo_mnt(host, eid, tipo="preventivo", estado="hecho")
    with pytest.raises(ValueError, match="mantenimientos? activos?"):
        run(host, "equipo.archivar", id=eid)
    assert host.entities.list("equipo")["total"] == 1                 # no se archivó
    run(host, "mantenimiento.archivar", id=mid)                       # sin mantenimientos activos
    run(host, "equipo.archivar", id=eid)                              # ahora sí se puede
    assert host.entities.list("equipo")["total"] == 0


def test_mnt_restaurar_con_equipo_archivado(host):
    eid = equipo(host, "Consola W")
    mid = nuevo_mnt(host, eid)
    run(host, "mantenimiento.archivar", id=mid)
    run(host, "equipo.archivar", id=eid)                              # sin mnt activos, el equipo se archiva
    with pytest.raises(ValueError, match="el equipo «Consola W» está archivado"):
        run(host, "mantenimiento.restaurar", id=mid)
    assert host.entities.list("mantenimiento")["total"] == 0          # sigue archivado


def test_mnt_responsable_homonimos(host):
    equipo(host, "Consola H")
    w = host.entities.writer("direccion")
    p1 = w.create("persona", {"nombre": "Juan Pérez"}, who="local")   # noqa: F841 - fuerza el homónimo
    p2 = w.create("persona", {"nombre": "Juan Pérez"}, who="local")
    run(host, "produccion.mnt_ver")
    form = next(n for n in _walk(host.draw_editor("produccion.inventario"))
                if n["t"] == "form" and n["command"] == "produccion.mnt_campo")
    resp = next(f for f in form["fields"] if f["key"] == "responsable_id")
    assert f"Juan Pérez (n.º {p2})" in resp["options"]                # el segundo se puede distinguir y elegir
    for k, v in (("equipo_id", "Consola H"), ("fecha", "20/11/2026"),
                 ("responsable_id", f"Juan Pérez (n.º {p2})")):
        run(host, "produccion.mnt_campo", **{k: v})
    nuevo = run(host, "produccion.mnt_guardar")
    assert host.entities.get("mantenimiento", nuevo)["responsable_id"] == p2


def test_sin_datos_personales_en_mantenimiento(host):
    cols = {r["name"] for r in host.db.execute("PRAGMA table_info(mantenimiento)")}
    assert not any(re.search(r"tel|correo|mail|documento", c) for c in cols), cols
    assert "responsable_id" in cols and "responsable" not in cols   # el técnico va por id, nunca como texto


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


def test_panel_mantenimientos_tabla_y_formulario(host):
    eid = equipo(host, "Consola Principal")
    nuevo_mnt(host, eid, fecha="2026-11-20", tipo="preventivo", estado="hecho", costo_cop=150000)
    tree = host.draw_editor("produccion.inventario")
    tabs = next(n for n in _walk(tree) if n["t"] == "tabs")
    assert [t["label"] for t in tabs["tabs"]] == ["Equipos", "Mantenimientos"]
    tabla = next(n for n in _walk(tree) if n["t"] == "table" and n["columns"][0] == "Equipo")
    assert tabla["columns"] == ["Equipo", "Fecha", "Tipo", "Estado", "Costo (COP)", "Acciones"]
    fila = tabla["rows"][0]
    assert fila[:5] == ["Consola Principal", "20/11/2026", "Preventivo", "Hecho", "$ 150.000"]
    assert [a["label"] for a in fila[-1]["actions"]] == ["Editar", "Archivar"]

    run(host, "produccion.mnt_ver")                                   # nuevo mantenimiento: borrador con select Equipo
    form = next(n for n in _walk(host.draw_editor("produccion.inventario"))
                if n["t"] == "form" and n["command"] == "produccion.mnt_campo")
    assert [f["label"] for f in form["fields"]] == ["Equipo", "Fecha", "Tipo", "Estado", "Descripción", "Costo (COP)",
                                                    "Próxima revisión", "Responsable", "Proveedor", "Notas"]
    eqf = next(f for f in form["fields"] if f["key"] == "equipo_id")
    assert eqf["kind"] == "select" and "Consola Principal" in eqf["options"]
    prov = next(f for f in form["fields"] if f["key"] == "proveedor")
    assert prov["placeholder"] == "Opcional. Nombre de la empresa, sin datos personales"
    assert {"Guardar", "Cancelar", "Nuevo mantenimiento"} <= set(_textos(tree) + _textos(host.draw_editor("produccion.inventario")))


def test_panel_mnt_crear_por_seleccion(host):
    equipo(host, "Micrófono A")
    run(host, "produccion.mnt_ver")
    for k, v in (("equipo_id", "Micrófono A"), ("fecha", "20/11/2026"), ("tipo", "Correctivo"),
                 ("estado", "Programado"), ("costo_cop", "$ 150.000")):
        run(host, "produccion.mnt_campo", **{k: v})
    nuevo = run(host, "produccion.mnt_guardar")
    r = host.entities.get("mantenimiento", nuevo)
    assert (r["tipo"], r["estado"], r["fecha"], r["costo_cop"]) == ("correctivo", "programado", "2026-11-20", 150000)
    assert host.state["produccion.mnt_sel"] == {"id": nuevo}
    assert host.state["produccion.mnt_listo"].startswith("Mantenimiento de «Micrófono A»")


def test_panel_mnt_estado_vacio_sin_equipos(host):
    tree = host.draw_editor("produccion.inventario")
    assert "Primero crea un equipo en la pestaña «Equipos»." in _textos(tree)
    assert "Nuevo mantenimiento" not in _textos(tree)


def test_mnt_no_pisa_equipos(host):
    eid = equipo(host, "Consola Z")
    run(host, "produccion.inv_ver", id=eid)                           # selección en Equipos
    run(host, "produccion.mnt_ver")                                   # borrador en Mantenimientos
    assert host.state["produccion.inv_sel"] == {"id": eid}
    assert host.state["produccion.mnt_sel"] == {"borrador": {}, "id": None}


def test_panel_mnt_sin_nombre_del_dueno(host):
    eid = equipo(host, "Consola Q")
    nuevo_mnt(host, eid)
    run(host, "produccion.mnt_ver")
    assert "Jonathan" not in json.dumps(host.draw_editor("produccion.inventario"), ensure_ascii=False)
