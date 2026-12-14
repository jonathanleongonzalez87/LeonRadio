"""B1d: facturas ya emitidas, ligadas a un contrato (Producción). `:memory:` o carpetas temporales, datos inventados."""

import json
import re
import sqlite3
from datetime import date
from pathlib import Path

import pytest

from leonradio_core import db, entities, estaciones, sdk
from leonradio_core.estaciones.produccion import entidades, facturas, migraciones

REPO = Path(__file__).resolve().parents[2]
PROD = REPO / "core" / "src" / "leonradio_core" / "estaciones" / "produccion"


@pytest.fixture
def host():
    h = sdk.Host(":memory:")
    estaciones.register_all(h)
    return h


def run(host, name, **args):
    return host.run_command(name, args)


def cliente(host, nombre="Eni Colombia"):
    return run(host, "cliente.crear", nombre=nombre)


def contrato(host, cliente_id, codigo="RRC-2026-001", tipo="patrocinio", desde="2026-01-01", hasta="2026-12-31"):
    return run(host, "contrato.crear", codigo=codigo, cliente_id=cliente_id, tipo=tipo, desde=desde, hasta=hasta)


def base(host):
    """Un cliente y un contrato activo: lo mínimo para registrar factura."""
    cid = cliente(host)
    return cid, contrato(host, cid)


def factura(host, contrato_id, numero="FV-2026-001", fecha_emision="2026-12-10", valor_cop="1.500.000", **extra):
    return run(host, "factura.crear", numero=numero, contrato_id=contrato_id, fecha_emision=fecha_emision,
               valor_cop=valor_cop, **extra)


# --- migración --------------------------------------------------------------------------------------------------------
def base_m19(path):
    """Base sintética en la versión anterior a m20 (19 migraciones aplicadas)."""
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    assert len(db.MIGRATIONS) >= 20 and db.MIGRATIONS[19] is migraciones.m20_facturas
    for fn in db.MIGRATIONS[:19]:
        fn(conn)
    conn.execute("PRAGMA user_version = 19")
    conn.commit()
    return conn


def test_migracion20_crea_factura(tmp_path):
    base_m19(tmp_path / "m19.db").close()
    conn = db.connect(tmp_path / "m19.db")
    assert db.version(conn) == len(db.MIGRATIONS) >= 20
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(factura)")}
    assert cols == {"id", "numero", "numero_norm", "contrato_id", "fecha_emision", "fecha_vencimiento", "fecha_pago",
                    "valor_cop", "estado_pago", "notas", "archived", "created_at", "updated_at", "created_by",
                    "updated_by"}
    assert "contrato_id" in {r["from"] for r in conn.execute("PRAGMA foreign_key_list(factura)")}
    indices = {r["name"] for r in conn.execute("PRAGMA index_list(factura)")}
    assert {"idx_factura_contrato", "idx_factura_estado"} <= indices
    conn.close()


def test_factura_checks_de_tabla(tmp_path):
    """Defensa en profundidad: la tabla rechaza valor_cop < 0, estado_pago inválido y numero_norm duplicado."""
    base_m19(tmp_path / "m19.db").close()
    conn = db.connect(tmp_path / "m19.db")
    conn.execute("INSERT INTO cliente (nombre, nombre_norm, archived, created_at, updated_at, created_by, updated_by) "
                 "VALUES ('C', 'c', 0, '', '', 'x', 'x')")
    conn.execute("INSERT INTO contrato (codigo, cliente_id, tipo, desde, hasta, archived, created_at, updated_at, "
                 "created_by, updated_by) VALUES ('K1', 1, 'pauta', '2026-01-01', '2026-12-31', 0, '', '', 'x', 'x')")
    base_sql = ("INSERT INTO factura (numero, numero_norm, contrato_id, fecha_emision, valor_cop, estado_pago, "
                "archived, created_at, updated_at, created_by, updated_by) "
                "VALUES (?, ?, 1, '2026-12-10', ?, ?, 0, '', '', 'x', 'x')")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(base_sql, ("F1", "f1", -1, "pendiente"))          # valor_cop < 0
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(base_sql, ("F2", "f2", 100, "anulada"))           # estado_pago fuera de la lista
    conn.execute(base_sql, ("F3", "f3", 100, "pagada"))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(base_sql, ("F3 otra", "f3", 200, "pendiente"))    # numero_norm duplicado
    conn.close()


def test_migracion20_idempotente(tmp_path):
    conn = base_m19(tmp_path / "x.db")
    fotos = []
    for _ in range(2):
        migraciones.m20_facturas(conn)
        fotos.append(conn.execute("SELECT name, sql FROM sqlite_master WHERE name LIKE 'factura%' "
                                  "ORDER BY name").fetchall())
    assert [tuple(r) for r in fotos[0]] == [tuple(r) for r in fotos[1]]
    conn.close()


def test_migracion_facturas_solo_agrega():
    txt = (PROD / "facturas.py").read_text(encoding="utf-8") + (PROD / "migraciones.py").read_text(encoding="utf-8")
    assert not re.search(r"DROP TABLE|RENAME|DELETE FROM", txt)


def test_migracion20_nombre_y_orden():
    assert db.MIGRATIONS[19].__name__ == "m20_facturas"


def test_check_declaration_factura(host):
    assert entities.check_declaration(host.db, entidades.FACTURA) == []
    assert host.entities.get_entity("factura").owner == "produccion"


# --- dueño y riesgo ---------------------------------------------------------------------------------------------------
def test_solo_produccion_escribe_factura(host):
    cid, con = base(host)
    factura(host, con)
    for station in ("direccion", "programacion", "al_aire"):
        with pytest.raises(sdk.PermissionDenied):
            host.entities.writer(station).create(
                "factura", {"numero": "X", "contrato_id": con, "fecha_emision": "2026-12-10", "valor_cop": 1}, who="local")
        ctx = sdk.Context(host, station, frozenset({"entities.read"}))
        assert ctx.entities.list("factura")["total"] == 1


DATOS = ["factura.crear", "factura.editar", "factura.archivar", "factura.restaurar",
         "produccion.fac_campo", "produccion.fac_guardar"]
NORMAL = ["produccion.fac_ver", "produccion.fac_cerrar", "produccion.fac_archivados", "produccion.fac_pagina"]


def test_riesgo_comandos_facturas(host):
    nuestros = [n for n in host.commands if n.startswith(("factura.", "produccion.fac_"))]
    assert sorted(nuestros) == sorted(DATOS + NORMAL)
    assert all(host.command_risk[n] == "datos" for n in DATOS)
    assert all(host.command_risk[n] == "normal" for n in NORMAL)


# --- validaciones -----------------------------------------------------------------------------------------------------
def test_factura_defaults(host):
    _cid, con = base(host)
    r = host.entities.get("factura", factura(host, con))
    assert r["estado_pago"] == "pendiente"
    assert r["numero"] == "FV-2026-001" and r["valor_cop"] == 1_500_000
    assert r["fecha_vencimiento"] is None and r["fecha_pago"] is None


def test_factura_cliente_no_se_copia(host):
    cid, con = base(host)
    fid = factura(host, con)
    fila = host.db.execute("SELECT * FROM factura WHERE id = ?", (fid,)).fetchone()
    assert not any("Eni" in str(v) for v in tuple(fila))          # el cliente vive en el contrato, no en la factura
    assert host.entities.get("factura", fid)["contrato_id"] == con


def test_factura_editar_combina(host):
    _cid, con = base(host)
    fid = factura(host, con)
    run(host, "factura.editar", id=fid, estado_pago="pagada", fecha_pago="2026-12-20")
    r = host.entities.get("factura", fid)
    assert (r["estado_pago"], r["fecha_pago"], r["numero"]) == ("pagada", "2026-12-20", "FV-2026-001")


@pytest.mark.parametrize("override, mensaje", [
    ({"numero": ""}, "falta «número»"),
    ({"numero": "fv-2026-001"}, "ya existe una factura con ese número"),
    ({"contrato_id": None}, "falta elegir el contrato"),
    ({"contrato_id": 99999}, "elige un contrato de la lista"),
    ({"contrato_id": "archivado"}, "elige un contrato activo"),
    ({"fecha_emision": ""}, "falta «fecha de emisión»"),
    ({"fecha_emision": "ayer"}, "«fecha de emisión» debe ser una fecha, por ejemplo 01/12/2026"),
    ({"fecha_vencimiento": "32/13/2026"}, "«fecha de vencimiento» debe ser una fecha, por ejemplo 01/12/2026"),
    ({"fecha_pago": "2026-02-30"}, "«fecha de pago» debe ser una fecha, por ejemplo 01/12/2026"),
    ({"valor_cop": None}, "falta «valor»"),
    ({"valor_cop": -5}, "el valor debe ser un monto en pesos, por ejemplo 1.500.000"),
    ({"valor_cop": "1500000,50"}, "el valor va en pesos, sin centavos"),
    ({"estado_pago": "anulada"}, "elige un estado de la lista"),
    ({"color": "rojo"}, "«Factura» no tiene el campo «color»"),
])
def test_factura_validaciones(host, override, mensaje):
    cid, con = base(host)
    viejo = contrato(host, cid, codigo="RRC-VIEJO")
    run(host, "contrato.archivar", id=viejo)
    factura(host, con, numero="FV-2026-001")
    valores = {"numero": "OTRA", "contrato_id": con, "fecha_emision": "2026-12-10", "valor_cop": "1.000.000"}
    valores.update(override)
    if valores["contrato_id"] == "archivado":
        valores["contrato_id"] = viejo
    antes = host.db.execute("SELECT COUNT(*) FROM factura").fetchone()[0]
    with pytest.raises(ValueError) as exc:
        run(host, "factura.crear", **valores)
    assert str(exc.value) == mensaje
    assert host.db.execute("SELECT COUNT(*) FROM factura").fetchone()[0] == antes


def test_factura_fechas_locales_y_rango(host):
    _cid, con = base(host)
    fid = factura(host, con, fecha_emision="01/12/2026", fecha_vencimiento="31/12/2026", fecha_pago="05/01/2027")
    r = host.entities.get("factura", fid)
    assert (r["fecha_emision"], r["fecha_vencimiento"], r["fecha_pago"]) == ("2026-12-01", "2026-12-31", "2027-01-05")
    with pytest.raises(ValueError, match="entre 1970 y 2100"):
        run(host, "factura.editar", id=fid, fecha_emision="2101-01-01")


def test_factura_vencimiento_y_pago_no_antes_de_emision(host):
    _cid, con = base(host)
    with pytest.raises(ValueError, match="«fecha de vencimiento» no puede ser anterior a «fecha de emisión»"):
        factura(host, con, numero="OV", fecha_emision="2026-12-10", fecha_vencimiento="2026-12-01")
    with pytest.raises(ValueError, match="«fecha de pago» no puede ser anterior a «fecha de emisión»"):
        factura(host, con, numero="OP", fecha_emision="2026-12-10", fecha_pago="2026-12-01")
    fid = factura(host, con, numero="OK", fecha_emision="2026-12-10", fecha_vencimiento="2026-12-31",
                  fecha_pago="2026-12-15")                                  # >= emisión: sí pasa (pagar tarde es normal)
    assert host.entities.get("factura", fid)["fecha_vencimiento"] == "2026-12-31"


def test_factura_editar_una_fecha_sugiere_cambiar_la_otra(host):
    _cid, con = base(host)
    fid = factura(host, con, fecha_emision="2026-12-10")
    with pytest.raises(ValueError, match="Cambia primero la otra fecha"):
        run(host, "factura.editar", id=fid, fecha_pago="2026-12-01")       # en edición llega una sola fecha


def test_factura_borrador_no_valida_orden_de_fechas(host):
    """parcial=True (borrador del panel): solo el formato; el orden de fechas se exige al «Guardar»."""
    out = facturas.preparar(host.entities, None,
                            {"fecha_emision": "2026-12-10", "fecha_vencimiento": "2026-12-01"}, parcial=True)
    assert out["fecha_vencimiento"] == "2026-12-01"


# --- estado derivado «vencida» ----------------------------------------------------------------------------------------
def test_estado_vencida_derivado_funcion():
    hoy = date(2026, 12, 10)
    assert facturas._estado_fac({"estado_pago": "pendiente", "fecha_vencimiento": "2026-11-30"}, hoy) == "Vencida"
    assert facturas._estado_fac({"estado_pago": "pendiente", "fecha_vencimiento": "2027-01-01"}, hoy) == "Pendiente"
    assert facturas._estado_fac({"estado_pago": "pendiente", "fecha_vencimiento": None}, hoy) == "Pendiente"
    assert facturas._estado_fac({"estado_pago": "pagada", "fecha_vencimiento": "2026-11-30"}, hoy) == "Pagada"


def test_estado_vencida_en_panel(host):
    _cid, con = base(host)
    factura(host, con, numero="V1", fecha_emision="2026-01-01", fecha_vencimiento="2026-01-31")       # pendiente vencida
    factura(host, con, numero="V2", fecha_emision="2026-01-01", fecha_vencimiento="2026-01-31",
            estado_pago="pagada")
    factura(host, con, numero="V3", fecha_emision="2026-12-01")                                        # sin vencimiento
    table = next(n for n in _walk(host.draw_editor("produccion.facturas")) if n["t"] == "table")
    estados = {r[0]: r[5] for r in table["rows"]}
    assert estados["V1"] == "Vencida" and estados["V2"] == "Pagada" and estados["V3"] == "Pendiente"


# --- archivar / restaurar ---------------------------------------------------------------------------------------------
def test_archivar_no_borra(host):
    _cid, con = base(host)
    fid = factura(host, con, numero="A1")
    run(host, "factura.archivar", id=fid)
    assert host.db.execute("SELECT COUNT(*) FROM factura").fetchone()[0] == 1
    assert host.entities.list("factura")["total"] == 0
    assert host.state["produccion.fac_listo"].startswith("Factura A1 archivada")
    with pytest.raises(ValueError, match="la factura está archivada"):
        run(host, "factura.editar", id=fid, estado_pago="pagada")
    run(host, "factura.restaurar", id=fid)
    assert host.entities.list("factura")["total"] == 1
    assert host.state["produccion.fac_listo"].startswith("Factura A1 restaurada")


def test_restaurar_con_contrato_archivado(host):
    """Sin regla cruzada sobre el contrato (deuda anotada): restaurar una factura no depende del contrato."""
    cid, con = base(host)
    fid = factura(host, con, numero="R1")
    run(host, "factura.archivar", id=fid)
    run(host, "contrato.archivar", id=con)                 # el contrato se puede archivar aunque tenga facturas
    run(host, "factura.restaurar", id=fid)
    assert host.entities.list("factura")["total"] == 1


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


def test_panel_facturas_tabla_y_lookup(host):
    cid = cliente(host, "Eni")
    cid2 = cliente(host, "Várzea")
    con1 = contrato(host, cid, codigo="RRC-2026-001")
    con2 = contrato(host, cid2, codigo="RRC-2026-002", tipo="pauta")
    factura(host, con1, numero="FV-001", fecha_emision="2026-12-10", valor_cop="1.500.000")
    factura(host, con2, numero="FV-002", fecha_emision="2026-12-11", valor_cop=200000, estado_pago="pagada")
    assert host.editors["produccion.facturas"][0].station == "produccion"
    assert host.editors["produccion.facturas"][0].icon == "▧"
    tree = host.draw_editor("produccion.facturas")
    table = next(n for n in _walk(tree) if n["t"] == "table")
    assert table["columns"] == ["Número", "Cliente", "Contrato", "Emisión", "Valor", "Estado", "Acciones"]
    assert len(table["rows"]) == 2
    fila = next(r for r in table["rows"] if r[0] == "FV-001")
    assert fila[1] == "Eni" and fila[2] == "RRC-2026-001" and fila[4] == "$ 1.500.000" and fila[5] == "Pendiente"
    assert [a["label"] for a in fila[-1]["actions"]] == ["Editar", "Archivar"]
    assert next(r for r in table["rows"] if r[0] == "FV-002")[5] == "Pagada"


def test_panel_contrato_archivado_se_lee(host):
    cid, con = base(host)
    factura(host, con, numero="FV-ARCH")
    run(host, "contrato.archivar", id=con)
    table = next(n for n in _walk(host.draw_editor("produccion.facturas")) if n["t"] == "table")
    fila = next(r for r in table["rows"] if r[0] == "FV-ARCH")
    assert fila[1] == "Eni Colombia" and fila[2] == "RRC-2026-001 (archivado)"      # lookup por id, tolera archivado


def test_panel_formulario_crear_campo_a_campo(host):
    cid = cliente(host, "Eni")
    con = contrato(host, cid, codigo="RRC-2026-001")
    run(host, "produccion.fac_ver")                                   # nueva factura: borrador
    form = next(n for n in _walk(host.draw_editor("produccion.facturas")) if n["t"] == "form"
                and n["command"] == "produccion.fac_campo")
    assert [f["label"] for f in form["fields"]] == ["Número", "Contrato", "Fecha de emisión", "Fecha de vencimiento",
                                                    "Fecha de pago", "Valor (COP)", "Estado de pago", "Notas"]
    contrato_f = next(f for f in form["fields"] if f["key"] == "contrato_id")
    assert contrato_f["kind"] == "select" and contrato_f["options"] == ["(elige un contrato)", "RRC-2026-001 · Eni"]
    for k, v in (("numero", "fv-2026-050"), ("contrato_id", "RRC-2026-001 · Eni"), ("fecha_emision", "10/12/2026"),
                 ("valor_cop", "$ 800.000"), ("estado_pago", "Pagada")):
        run(host, "produccion.fac_campo", **{k: v})
    nuevo = run(host, "produccion.fac_guardar")
    r = host.entities.get("factura", nuevo)
    assert (r["numero"], r["contrato_id"], r["fecha_emision"], r["valor_cop"], r["estado_pago"]) == (
        "fv-2026-050", con, "2026-12-10", 800000, "pagada")
    assert host.state["produccion.fac_listo"] == "Factura fv-2026-050 creada."


def test_panel_borrador_guarda_el_texto_y_avisa(host):
    cid = cliente(host)
    contrato(host, cid)
    run(host, "produccion.fac_ver")
    with pytest.raises(ValueError):
        run(host, "produccion.fac_campo", fecha_emision="31-12-2026")
    assert host.state["produccion.fac_aviso"] == "No se guardó: «fecha de emisión» debe ser una fecha, por ejemplo 01/12/2026."
    assert host.state["produccion.fac_sel"]["borrador"]["fecha_emision"] == "31-12-2026"   # el texto no se pierde
    antes = host.db.execute("SELECT COUNT(*) FROM factura").fetchone()[0]
    with pytest.raises(ValueError) as exc:
        run(host, "produccion.fac_guardar")
    assert str(exc.value) == "falta «número»"
    assert host.db.execute("SELECT COUNT(*) FROM factura").fetchone()[0] == antes


def test_panel_sin_contrato_pide_crearlo(host):
    cliente(host)
    textos = _textos(host.draw_editor("produccion.facturas"))
    assert "Primero crea un contrato en el panel «Comercial»." in textos and "Nueva factura" not in textos


def test_panel_sin_nombre_del_dueno(host):
    _cid, con = base(host)
    fid = factura(host, con)
    for args in ({}, {"id": fid}):
        run(host, "produccion.fac_ver", **args)
        assert "Jonathan" not in json.dumps(host.draw_editor("produccion.facturas"), ensure_ascii=False)


def test_panel_paginacion(host):
    _cid, con = base(host)
    for i in range(55):
        factura(host, con, numero=f"FV-{i:03d}", fecha_emision="2026-12-10")
    tree = host.draw_editor("produccion.facturas")
    assert len(next(n for n in _walk(tree) if n["t"] == "table")["rows"]) == 50
    assert "1–50 de 55" in _textos(tree) and "Siguientes" in _textos(tree)
    run(host, "produccion.fac_pagina", offset=50)
    tree = host.draw_editor("produccion.facturas")
    assert len(next(n for n in _walk(tree) if n["t"] == "table")["rows"]) == 5 and "51–55 de 55" in _textos(tree)


def test_fac_no_pisa_otros_paneles(host):
    cid, con = base(host)
    run(host, "produccion.ver", entidad="cliente")                 # selección en «Comercial»
    fid = factura(host, con)
    run(host, "produccion.fac_ver", id=fid)                        # selección en «Facturas»
    assert host.state["produccion.sel"]["entidad"] == "cliente"
    assert host.state["produccion.fac_sel"] == {"id": fid}
    assert "Error en el editor" not in json.dumps(host.draw_editor("produccion.comercial"), ensure_ascii=False)
    assert "Error en el editor" not in json.dumps(host.draw_editor("produccion.facturas"), ensure_ascii=False)
