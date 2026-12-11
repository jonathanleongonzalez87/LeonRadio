"""B1c-1: cotizaciones a clientes (Producción). `:memory:` o carpetas temporales, datos inventados."""

import json
import re
import sqlite3
from datetime import date
from pathlib import Path

import pytest

from leonradio_core import db, entities, estaciones, sdk
from leonradio_core.estaciones.produccion import cotizaciones, entidades, migraciones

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


def cot(host, cliente_id, codigo="COT-2026-001", tipo="pauta", fecha="2026-12-10", **extra):
    return run(host, "cotizacion.crear", codigo=codigo, cliente_id=cliente_id, tipo=tipo, fecha=fecha, **extra)


# --- migración --------------------------------------------------------------------------------------------------------
def base_m18(path):
    """Base sintética en la versión anterior a m19 (18 migraciones aplicadas)."""
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    assert len(db.MIGRATIONS) >= 19 and db.MIGRATIONS[18] is migraciones.m19_cotizaciones
    for fn in db.MIGRATIONS[:18]:
        fn(conn)
    conn.execute("PRAGMA user_version = 18")
    conn.commit()
    return conn


def test_migracion19_crea_cotizacion_e_item(tmp_path):
    base_m18(tmp_path / "m18.db").close()
    conn = db.connect(tmp_path / "m18.db")
    assert db.version(conn) == len(db.MIGRATIONS) >= 19
    cot_cols = {r["name"] for r in conn.execute("PRAGMA table_info(cotizacion)")}
    assert cot_cols == {"id", "codigo", "cliente_id", "tipo", "fecha", "valido_hasta", "estado", "iva_pct",
                        "descripcion", "contrato_id", "archived", "created_at", "updated_at", "created_by", "updated_by"}
    item_cols = {r["name"] for r in conn.execute("PRAGMA table_info(cotizacion_item)")}
    assert item_cols == {"id", "cotizacion_id", "concepto", "cantidad", "valor_unitario", "descuento_pct",
                         "archived", "created_at", "updated_at", "created_by", "updated_by"}
    assert {"cliente_id", "contrato_id"} <= {r["from"] for r in conn.execute("PRAGMA foreign_key_list(cotizacion)")}
    assert "cotizacion_id" in {r["from"] for r in conn.execute("PRAGMA foreign_key_list(cotizacion_item)")}
    indices = ({r["name"] for r in conn.execute("PRAGMA index_list(cotizacion)")}
               | {r["name"] for r in conn.execute("PRAGMA index_list(cotizacion_item)")})
    assert {"idx_cotizacion_cliente", "idx_cotizacion_fecha", "idx_cotizacion_item_cot"} <= indices
    conn.close()


def test_item_check_cantidad_y_valor_no_null(tmp_path):
    """Defensa en profundidad: la tabla rechaza cantidad < 1 y valor_unitario NULL aunque el CRUD falle."""
    base_m18(tmp_path / "m18.db").close()
    conn = db.connect(tmp_path / "m18.db")
    conn.execute("INSERT INTO cliente (nombre, nombre_norm, archived, created_at, updated_at, created_by, updated_by) "
                 "VALUES ('C', 'c', 0, '', '', 'x', 'x')")
    conn.execute("INSERT INTO cotizacion (codigo, cliente_id, tipo, fecha, iva_pct, archived, created_at, updated_at, "
                 "created_by, updated_by) VALUES ('C1', 1, 'pauta', '2026-12-10', 19, 0, '', '', 'x', 'x')")
    base = ("INSERT INTO cotizacion_item (cotizacion_id, concepto, cantidad, valor_unitario, archived, created_at, "
            "updated_at, created_by, updated_by) VALUES (1, 'X', ?, ?, 0, '', '', 'x', 'x')")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(base, (0, 1000))            # cantidad < 1
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(base, (1, None))            # valor_unitario NULL
    conn.close()


def test_migracion19_idempotente(tmp_path):
    conn = base_m18(tmp_path / "x.db")
    fotos = []
    for _ in range(2):
        migraciones.m19_cotizaciones(conn)
        fotos.append(conn.execute("SELECT name, sql FROM sqlite_master WHERE name LIKE 'cotizacion%' "
                                  "ORDER BY name").fetchall())
    assert [tuple(r) for r in fotos[0]] == [tuple(r) for r in fotos[1]]
    conn.close()


def test_migracion_cotizaciones_solo_agrega():
    txt = (PROD / "cotizaciones.py").read_text(encoding="utf-8") + (PROD / "migraciones.py").read_text(encoding="utf-8")
    assert not re.search(r"DROP TABLE|RENAME|DELETE FROM", txt)


def test_migracion19_nombre_y_orden():
    assert db.MIGRATIONS[18].__name__ == "m19_cotizaciones"


def test_check_declaration_cotizacion(host):
    assert entities.check_declaration(host.db, entidades.COTIZACION) == []
    assert entities.check_declaration(host.db, entidades.COTIZACION_ITEM) == []
    assert host.entities.get_entity("cotizacion").owner == "produccion"
    assert host.entities.get_entity("cotizacion_item").owner == "produccion"


# --- dueño y riesgo ---------------------------------------------------------------------------------------------------
def test_solo_produccion_escribe_cotizacion(host):
    cid = cliente(host)
    cot(host, cid)
    with pytest.raises(sdk.PermissionDenied):
        host.entities.writer("direccion").create(
            "cotizacion", {"codigo": "X", "cliente_id": cid, "tipo": "pauta", "fecha": "2026-12-10"}, who="local")
    with pytest.raises(sdk.PermissionDenied):
        host.entities.writer("programacion").create(
            "cotizacion_item", {"cotizacion_id": 1, "concepto": "X", "cantidad": 1, "valor_unitario": 1}, who="local")
    for station in ("programacion", "al_aire", "direccion"):
        ctx = sdk.Context(host, station, frozenset({"entities.read"}))
        assert ctx.entities.list("cotizacion")["total"] == 1


DATOS = ["cotizacion.crear", "cotizacion.editar", "cotizacion.archivar", "cotizacion.restaurar",
         "cotizacion_item.crear", "cotizacion_item.editar", "cotizacion_item.archivar", "cotizacion_item.restaurar",
         "produccion.cot_campo", "produccion.cot_guardar", "produccion.coti_campo", "produccion.coti_guardar",
         "produccion.cot_convertir"]
NORMAL = ["produccion.cot_ver", "produccion.cot_cerrar", "produccion.cot_archivados", "produccion.cot_pagina",
          "produccion.coti_ver", "produccion.coti_cerrar",
          "produccion.cot_convertir_ver", "produccion.cot_conv_campo"]


def test_riesgo_comandos_cotizaciones(host):
    nuestros = [n for n in host.commands
                if n.startswith(("cotizacion.", "cotizacion_item.", "produccion.cot_", "produccion.coti_"))]
    assert sorted(nuestros) == sorted(DATOS + NORMAL)
    assert all(host.command_risk[n] == "datos" for n in DATOS)
    assert all(host.command_risk[n] == "normal" for n in NORMAL)


# --- validaciones de cabecera -----------------------------------------------------------------------------------------
def test_cotizacion_defaults(host):
    cid = cliente(host)
    r = host.entities.get("cotizacion", cot(host, cid))
    assert r["estado"] == "borrador" and r["iva_pct"] == 19


def test_cotizacion_editar_combina(host):
    cid = cliente(host)
    c = cot(host, cid, codigo="COT-1", iva_pct=19)
    run(host, "cotizacion.editar", id=c, estado="enviada")
    r = host.entities.get("cotizacion", c)
    assert (r["estado"], r["tipo"], r["codigo"], r["iva_pct"]) == ("enviada", "pauta", "COT-1", 19)
    run(host, "cotizacion.editar", id=c, iva_pct=0)             # 0 = exenta, no se confunde con «vacío»
    assert host.entities.get("cotizacion", c)["iva_pct"] == 0


@pytest.mark.parametrize("override, mensaje", [
    ({"codigo": ""}, "falta «código»"),
    ({"codigo": "cot-2026-001"}, "ya existe una cotización con ese código"),
    ({"cliente_id": None}, "falta elegir el cliente"),
    ({"cliente_id": 99999}, "elige un cliente activo"),
    ({"tipo": "regalo"}, "el tipo debe ser «pauta» o «patrocinio»"),
    ({"fecha": "ayer"}, "«fecha» debe ser una fecha, por ejemplo 01/12/2026"),
    ({"valido_hasta": "32/13/2026"}, "«válido hasta» debe ser una fecha, por ejemplo 01/12/2026"),
    ({"fecha": "2026-12-10", "valido_hasta": "2026-12-01"}, "«válido hasta» no puede ser anterior a «fecha»"),
    ({"estado": "cerrada"}, "elige un estado de la lista"),
    ({"iva_pct": 150}, "el IVA debe ser un número entero de 0 a 100, sin el signo %. Por ejemplo 19"),
    ({"color": "rojo"}, "«Cotización» no tiene el campo «color»"),
])
def test_cotizacion_validaciones(host, override, mensaje):
    cid = cliente(host)
    cot(host, cid, codigo="COT-2026-001")
    base = {"codigo": "OTRA", "cliente_id": cid, "tipo": "pauta", "fecha": "2026-12-10"}
    base.update(override)
    antes = host.db.execute("SELECT COUNT(*) FROM cotizacion").fetchone()[0]
    with pytest.raises(ValueError) as exc:
        run(host, "cotizacion.crear", **base)
    assert str(exc.value) == mensaje
    assert host.db.execute("SELECT COUNT(*) FROM cotizacion").fetchone()[0] == antes


# --- validaciones de ítem ---------------------------------------------------------------------------------------------
@pytest.mark.parametrize("override, mensaje", [
    ({"concepto": ""}, "falta «concepto»"),
    ({"cotizacion_id": None}, "falta «cotización»"),
    ({"cotizacion_id": 99999}, "elige una cotización de la lista"),
    ({"cantidad": 0}, "la cantidad debe ser un número entero, de 1 en adelante"),
    ({"cantidad": -5}, "la cantidad debe ser un número entero, de 1 en adelante"),
    ({"cantidad": 2.5}, "la cantidad debe ser un número entero, de 1 en adelante"),
    ({"valor_unitario": -1}, "«valor unitario» debe ser un monto en pesos, por ejemplo 150.000"),
    ({"valor_unitario": "50.000,50"}, "«valor unitario» va en pesos, sin centavos"),
    ({"descuento_pct": 101}, "el descuento debe ser un número entero de 0 a 100, sin el signo %. Por ejemplo 10"),
    ({"descuento_pct": -1}, "el descuento debe ser un número entero de 0 a 100, sin el signo %. Por ejemplo 10"),
    ({"zzz": 1}, "«Ítem de cotización» no tiene el campo «zzz»"),
])
def test_item_validaciones(host, override, mensaje):
    cid = cliente(host)
    c = cot(host, cid)
    base = {"cotizacion_id": c, "concepto": "Cuña 30s", "cantidad": 60, "valor_unitario": "50.000"}
    base.update(override)
    antes = host.db.execute("SELECT COUNT(*) FROM cotizacion_item").fetchone()[0]
    with pytest.raises(ValueError) as exc:
        run(host, "cotizacion_item.crear", **base)
    assert str(exc.value) == mensaje
    assert host.db.execute("SELECT COUNT(*) FROM cotizacion_item").fetchone()[0] == antes


def test_item_en_cotizacion_archivada(host):
    cid = cliente(host)
    c = cot(host, cid)
    run(host, "cotizacion.archivar", id=c)
    with pytest.raises(ValueError, match="la cotización está archivada"):
        run(host, "cotizacion_item.crear", cotizacion_id=c, concepto="X", cantidad=1, valor_unitario=1000)


# --- totales (neto + IVA, redondeo) -----------------------------------------------------------------------------------
def test_total_con_descuento_e_iva_por_defecto(host):
    cid = cliente(host)
    c = cot(host, cid, codigo="COT-1")
    assert host.entities.get("cotizacion", c)["iva_pct"] == 19
    run(host, "cotizacion_item.crear", cotizacion_id=c, concepto="Cuña 30s", cantidad=60,
        valor_unitario="50.000", descuento_pct=10)
    run(host, "cotizacion_item.crear", cotizacion_id=c, concepto="Mención", cantidad=10, valor_unitario=20000)
    items = host.entities.list("cotizacion_item", where={"cotizacion_id": c})["items"]
    neto, iva, total = cotizaciones.totales(items, 19)
    assert neto == 2_900_000          # 60×50.000 −10% = 2.700.000  +  10×20.000 = 200.000
    assert iva == 551_000             # 2.900.000 × 19%
    assert total == 3_451_000


def test_total_iva_cero_exenta(host):
    cid = cliente(host)
    c = cot(host, cid, codigo="COT-2", iva_pct=0)
    assert host.entities.get("cotizacion", c)["iva_pct"] == 0
    run(host, "cotizacion_item.crear", cotizacion_id=c, concepto="X", cantidad=1, valor_unitario=1_000_000)
    items = host.entities.list("cotizacion_item", where={"cotizacion_id": c})["items"]
    assert cotizaciones.totales(items, 0) == (1_000_000, 0, 1_000_000)


def test_redondeo_medio_hacia_arriba(host):
    # descuento: 1% de 50 = 0,5 → sube a 1 → subtotal 49
    assert cotizaciones.subtotal_item({"cantidad": 1, "valor_unitario": 50, "descuento_pct": 1}) == 49
    # descuento: 1% de 333 = 3,33 → baja a 3 → subtotal 330
    assert cotizaciones.subtotal_item({"cantidad": 1, "valor_unitario": 333, "descuento_pct": 1}) == 330
    # IVA: 1% de 50 = 0,5 → sube a 1 → total 51
    assert cotizaciones.totales([{"cantidad": 1, "valor_unitario": 50, "descuento_pct": None, "archived": 0}], 1) == (
        50, 1, 51)


def test_total_overflow(host):
    gigante = {"cantidad": 10 ** 9, "valor_unitario": 10 ** 18, "descuento_pct": None, "archived": 0}
    with pytest.raises(ValueError, match="el total es demasiado grande"):
        cotizaciones.totales([gigante], 19)


def test_total_ignora_items_archivados(host):
    cid = cliente(host)
    c = cot(host, cid)
    run(host, "cotizacion_item.crear", cotizacion_id=c, concepto="Vale", cantidad=1, valor_unitario=1000)
    it2 = run(host, "cotizacion_item.crear", cotizacion_id=c, concepto="Archivado", cantidad=1, valor_unitario=9999)
    run(host, "cotizacion_item.archivar", id=it2)
    items = host.entities.list("cotizacion_item", where={"cotizacion_id": c}, include_archived=True)["items"]
    assert cotizaciones.totales(items, 0) == (1000, 0, 1000)


# --- estado derivado «vencida» ----------------------------------------------------------------------------------------
def test_estado_vencida_derivado_funcion():
    hoy = date(2026, 12, 3)
    assert cotizaciones._estado_cot({"estado": "borrador", "valido_hasta": "2020-01-01"}, hoy) == "Vencida"
    assert cotizaciones._estado_cot({"estado": "enviada", "valido_hasta": "2020-01-01"}, hoy) == "Vencida"
    assert cotizaciones._estado_cot({"estado": "enviada", "valido_hasta": "2030-01-01"}, hoy) == "Enviada"
    assert cotizaciones._estado_cot({"estado": "aceptada", "valido_hasta": "2020-01-01"}, hoy) == "Aceptada"
    assert cotizaciones._estado_cot({"estado": "borrador", "valido_hasta": None}, hoy) == "Borrador"


def test_estado_vencida_en_panel(host):
    cid = cliente(host)
    cot(host, cid, codigo="V1", fecha="2026-01-01", valido_hasta="2026-01-31")               # borrador vencida
    cot(host, cid, codigo="V2", fecha="2026-01-01", valido_hasta="2026-01-31", estado="aceptada")
    table = next(n for n in _walk(host.draw_editor("produccion.cotizaciones")) if n["t"] == "table")
    estados = {r[0]: r[3] for r in table["rows"]}
    assert estados["V1"] == "Vencida" and estados["V2"] == "Aceptada"


# --- archivar / restaurar ---------------------------------------------------------------------------------------------
def test_archivar_no_borra(host):
    cid = cliente(host)
    c = cot(host, cid, codigo="A1")
    run(host, "cotizacion.archivar", id=c)
    assert host.db.execute("SELECT COUNT(*) FROM cotizacion").fetchone()[0] == 1
    assert host.entities.list("cotizacion")["total"] == 0
    assert host.state["produccion.cot_listo"].startswith("Cotización A1 archivada")
    with pytest.raises(ValueError, match="la cotización está archivada"):
        run(host, "cotizacion.editar", id=c, estado="enviada")
    run(host, "cotizacion.restaurar", id=c)
    assert host.entities.list("cotizacion")["total"] == 1


def test_restaurar_item_con_cotizacion_archivada(host):
    cid = cliente(host)
    c = cot(host, cid, codigo="R1")
    it = run(host, "cotizacion_item.crear", cotizacion_id=c, concepto="X", cantidad=1, valor_unitario=1000)
    run(host, "cotizacion_item.archivar", id=it)
    run(host, "cotizacion.archivar", id=c)
    with pytest.raises(ValueError, match="su cotización está archivada: restáurala primero"):
        run(host, "cotizacion_item.restaurar", id=it)
    run(host, "cotizacion.restaurar", id=c)
    run(host, "cotizacion_item.restaurar", id=it)
    assert host.entities.list("cotizacion_item", where={"cotizacion_id": c})["total"] == 1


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


def test_panel_cotizaciones_lista_items_y_total(host):
    cid = cliente(host, "Eni")
    cid2 = cliente(host, "Várzea")
    c1 = cot(host, cid, codigo="COT-2026-001")
    cot(host, cid2, codigo="COT-2026-002", tipo="patrocinio", fecha="2026-12-11")
    assert host.editors["produccion.cotizaciones"][0].station == "produccion"
    assert host.editors["produccion.cotizaciones"][0].icon == "▦"
    tree = host.draw_editor("produccion.cotizaciones")
    table = next(n for n in _walk(tree) if n["t"] == "table")
    assert table["columns"] == ["Código", "Cliente", "Fecha", "Estado", "Total con IVA", "Acciones"]
    assert len(table["rows"]) == 2
    fila = next(r for r in table["rows"] if r[0] == "COT-2026-001")
    assert fila[1] == "Eni" and fila[3] == "Borrador"
    assert [a["label"] for a in fila[-1]["actions"]] == ["Editar", "Archivar"]

    # abrir la cotización y agregar dos ítems (uno con descuento) campo a campo
    run(host, "produccion.cot_ver", id=c1)
    run(host, "produccion.coti_ver")
    form = next(n for n in _walk(host.draw_editor("produccion.cotizaciones")) if n["t"] == "form"
                and n["command"] == "produccion.coti_campo")
    assert [f["label"] for f in form["fields"]] == ["Concepto", "Cantidad", "Valor unitario (COP)", "Descuento (%)"]
    for k, v in (("concepto", "Cuña 30s"), ("cantidad", "60"), ("valor_unitario", "50.000"), ("descuento_pct", "10")):
        run(host, "produccion.coti_campo", **{k: v})
    run(host, "produccion.coti_guardar")
    run(host, "produccion.coti_ver")
    for k, v in (("concepto", "Mención"), ("cantidad", "10"), ("valor_unitario", "20.000")):
        run(host, "produccion.coti_campo", **{k: v})
    run(host, "produccion.coti_guardar")

    tree = host.draw_editor("produccion.cotizaciones")
    item_table = next(t for t in _walk(tree) if t["t"] == "table"
                      and t["columns"] == ["Concepto", "Cantidad", "Valor unit.", "Desc. %", "Subtotal", "Acciones"])
    assert len(item_table["rows"]) == 2
    cuna = next(r for r in item_table["rows"] if r[0] == "Cuña 30s")
    assert cuna[1] == "60" and cuna[2] == "$ 50.000" and cuna[3] == "10" and cuna[4] == "$ 2.700.000"
    textos = _textos(tree)
    assert "Subtotal (neto): $ 2.900.000" in textos
    assert "IVA (19 %): $ 551.000" in textos
    assert "Total: $ 3.451.000" in textos
    # el total también aparece en la fila de la lista maestra
    fila = next(r for r in next(n for n in _walk(tree) if n["t"] == "table"
                                and n["columns"][0] == "Código")["rows"] if r[0] == "COT-2026-001")
    assert fila[4] == "$ 3.451.000"


def test_panel_cotizaciones_sin_nombre_del_dueno(host):
    cid = cliente(host)
    c1 = cot(host, cid, codigo="COT-1")
    run(host, "cotizacion_item.crear", cotizacion_id=c1, concepto="X", cantidad=1, valor_unitario=1000)
    for args in ({}, {"id": c1}):
        run(host, "produccion.cot_ver", **args)
        assert "Jonathan" not in json.dumps(host.draw_editor("produccion.cotizaciones"), ensure_ascii=False)


def test_panel_paginacion(host):
    cid = cliente(host)
    for i in range(55):
        cot(host, cid, codigo=f"COT-{i:03d}", fecha="2026-12-10")
    tree = host.draw_editor("produccion.cotizaciones")
    assert len(next(n for n in _walk(tree) if n["t"] == "table")["rows"]) == 50
    assert "1–50 de 55" in _textos(tree) and "Siguientes" in _textos(tree)
    run(host, "produccion.cot_pagina", offset=50)
    tree = host.draw_editor("produccion.cotizaciones")
    assert len(next(n for n in _walk(tree) if n["t"] == "table")["rows"]) == 5 and "51–55 de 55" in _textos(tree)


def test_cot_no_pisa_comercial(host):
    cid = cliente(host)
    run(host, "produccion.ver", entidad="cliente")                 # selección en «Comercial»
    c1 = cot(host, cid, codigo="COT-1")
    run(host, "produccion.cot_ver", id=c1)                         # selección en «Cotizaciones»
    run(host, "produccion.coti_ver")                               # borrador de ítem
    assert host.state["produccion.sel"]["entidad"] == "cliente"
    assert host.state["produccion.cot_sel"] == {"id": c1}
    assert host.state["produccion.coti_sel"] == {"borrador": {}, "id": None}
    assert "Error en el editor" not in json.dumps(host.draw_editor("produccion.comercial"), ensure_ascii=False)
    assert "Error en el editor" not in json.dumps(host.draw_editor("produccion.cotizaciones"), ensure_ascii=False)


# --- B1c-2: convertir una cotización aceptada en contrato -------------------------------------------------------------
def test_convertir_crea_contrato(host):
    cid = cliente(host, "Eni")
    c = cot(host, cid, codigo="COT-9", tipo="patrocinio", estado="aceptada", descripcion="Patrocinio mañanas")
    run(host, "cotizacion_item.crear", cotizacion_id=c, concepto="Cuña", cantidad=60,
        valor_unitario="50.000", descuento_pct=10)
    run(host, "cotizacion_item.crear", cotizacion_id=c, concepto="Mención", cantidad=10, valor_unitario=20000)
    nuevo = run(host, "produccion.cot_convertir", id=c, codigo="rrc-2026-9", desde="01/01/2026", hasta="31/12/2026")
    contrato = host.entities.get("contrato", nuevo)
    assert contrato["codigo"] == "RRC-2026-9"                      # A6a normaliza a mayúsculas
    assert contrato["cliente_id"] == cid and contrato["tipo"] == "patrocinio"
    assert contrato["valor_cop"] == 3_451_000                      # neto 2.900.000 + IVA 19% 551.000 (snapshot)
    assert contrato["desde"] == "2026-01-01" and contrato["hasta"] == "2026-12-31"
    assert contrato["descripcion"] == "Patrocinio mañanas"
    assert host.entities.get("cotizacion", c)["contrato_id"] == nuevo
    assert host.state["produccion.cot_listo"].startswith("Cotización COT-9 convertida en el contrato RRC-2026-9")


def test_convertir_exige_aceptada(host):
    cid = cliente(host)
    c = cot(host, cid, codigo="COT-B")                             # borrador por defecto
    with pytest.raises(ValueError, match="solo se puede convertir una cotización aceptada"):
        run(host, "produccion.cot_convertir", id=c, codigo="RRC-1", desde="01/01/2026", hasta="31/12/2026")
    assert host.db.execute("SELECT COUNT(*) FROM contrato").fetchone()[0] == 0
    assert host.entities.get("cotizacion", c)["contrato_id"] is None


def test_convertir_no_dos_veces(host):
    cid = cliente(host)
    c = cot(host, cid, codigo="COT-C", estado="aceptada")
    run(host, "cotizacion_item.crear", cotizacion_id=c, concepto="X", cantidad=1, valor_unitario=1000)
    run(host, "produccion.cot_convertir", id=c, codigo="RRC-A", desde="01/01/2026", hasta="31/12/2026")
    with pytest.raises(ValueError, match="ya se convirtió en el contrato RRC-A"):
        run(host, "produccion.cot_convertir", id=c, codigo="RRC-B", desde="01/01/2026", hasta="31/12/2026")
    assert host.db.execute("SELECT COUNT(*) FROM contrato").fetchone()[0] == 1


def test_convertir_atomico_si_falla_codigo(host):
    cid = cliente(host)
    run(host, "contrato.crear", codigo="DUP", cliente_id=cid, tipo="pauta", desde="2026-01-01", hasta="2026-12-31")
    c = cot(host, cid, codigo="COT-D", estado="aceptada")
    run(host, "cotizacion_item.crear", cotizacion_id=c, concepto="X", cantidad=1, valor_unitario=1000)
    with pytest.raises(ValueError, match="ya existe un contrato con ese código"):
        run(host, "produccion.cot_convertir", id=c, codigo="dup", desde="01/01/2026", hasta="31/12/2026")
    assert host.db.execute("SELECT COUNT(*) FROM contrato").fetchone()[0] == 1   # solo el contrato «DUP» previo
    assert host.entities.get("cotizacion", c)["contrato_id"] is None             # la cotización NO quedó marcada


def test_convertir_total_overflow_no_crea(host):
    cid = cliente(host)
    c = cot(host, cid, codigo="COT-OV", estado="aceptada")
    run(host, "cotizacion_item.crear", cotizacion_id=c, concepto="Gigante", cantidad=10 ** 9,
        valor_unitario="999999999999999999")
    with pytest.raises(ValueError, match="el total es demasiado grande"):
        run(host, "produccion.cot_convertir", id=c, codigo="RRC-OV", desde="01/01/2026", hasta="31/12/2026")
    assert host.db.execute("SELECT COUNT(*) FROM contrato").fetchone()[0] == 0
    assert host.entities.get("cotizacion", c)["contrato_id"] is None


def test_convertir_no_archivada(host):
    """Una cotización archivada «aceptada» no se puede convertir por API, aunque el panel oculte el botón."""
    cid = cliente(host)
    c = cot(host, cid, codigo="COT-AR", estado="aceptada")
    run(host, "cotizacion_item.crear", cotizacion_id=c, concepto="X", cantidad=1, valor_unitario=1000)
    run(host, "cotizacion.archivar", id=c)
    with pytest.raises(ValueError, match="no se puede convertir una cotización archivada"):
        run(host, "produccion.cot_convertir", id=c, codigo="RRC-AR", desde="01/01/2026", hasta="31/12/2026")
    assert host.db.execute("SELECT COUNT(*) FROM contrato").fetchone()[0] == 0
    assert host.entities.get("cotizacion", c)["contrato_id"] is None


def test_convertir_rollback_al_fallar_la_marca(host, monkeypatch):
    """Rollback real: el contrato ya está creado y falla el update de contrato_id → no queda el contrato ni la marca."""
    cid = cliente(host)
    c = cot(host, cid, codigo="COT-RB", estado="aceptada")
    run(host, "cotizacion_item.crear", cotizacion_id=c, concepto="X", cantidad=1, valor_unitario=1000)
    original = entities.Writer.update

    def update_que_falla(self, name, id, values, who):      # falla solo al marcar la cotización, después de crear el contrato
        if name == "cotizacion":
            raise sqlite3.OperationalError("falla simulada al marcar contrato_id")
        return original(self, name, id, values, who)

    monkeypatch.setattr(entities.Writer, "update", update_que_falla)
    with pytest.raises(ValueError):
        run(host, "produccion.cot_convertir", id=c, codigo="RRC-RB", desde="01/01/2026", hasta="31/12/2026")
    assert host.db.execute("SELECT COUNT(*) FROM contrato").fetchone()[0] == 0   # el contrato creado se revirtió
    assert host.entities.get("cotizacion", c)["contrato_id"] is None             # la cotización sigue sin marca


def test_panel_boton_convertir_solo_si_aceptada(host):
    cid = cliente(host)
    c = cot(host, cid, codigo="COT-P")                             # borrador: sin botón
    run(host, "produccion.cot_ver", id=c)
    assert "Convertir en contrato" not in _textos(host.draw_editor("produccion.cotizaciones"))
    run(host, "cotizacion.editar", id=c, estado="aceptada")
    assert "Convertir en contrato" in _textos(host.draw_editor("produccion.cotizaciones"))
    run(host, "produccion.cot_convertir_ver", id=c)               # abre el sub-formulario
    form = next(n for n in _walk(host.draw_editor("produccion.cotizaciones")) if n["t"] == "form"
                and n["command"] == "produccion.cot_conv_campo")
    assert [f["label"] for f in form["fields"]] == ["Código", "Desde", "Hasta"]


def test_panel_convertir_flujo_completo(host):
    cid = cliente(host, "Eni")
    c = cot(host, cid, codigo="COT-UI", estado="aceptada")
    run(host, "cotizacion_item.crear", cotizacion_id=c, concepto="X", cantidad=1, valor_unitario=1_000_000)
    run(host, "produccion.cot_ver", id=c)
    run(host, "produccion.cot_convertir_ver", id=c)
    for k, v in (("codigo", "RRC-UI"), ("desde", "01/01/2026"), ("hasta", "31/12/2026")):
        run(host, "produccion.cot_conv_campo", **{k: v})
    nuevo = run(host, "produccion.cot_convertir", id=c)            # el panel manda solo el id; el resto, del borrador
    contrato = host.entities.get("contrato", nuevo)
    assert contrato["codigo"] == "RRC-UI" and contrato["valor_cop"] == 1_190_000   # 1.000.000 + IVA 19%
    assert "Convertida en el contrato RRC-UI" in " ".join(t or "" for t in _textos(host.draw_editor("produccion.cotizaciones")))
