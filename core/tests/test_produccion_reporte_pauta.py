"""B2d-1: reporte de pauta por cliente del mes (contratado vs emitido). `:memory:`, datos INVENTADOS, sin datos personales.

Zona de la emisora: America/Bogota (UTC-5, sin verano). Local 23:30 del 31 = 04:30Z del día 1 del mes siguiente en UTC,
pero sigue siendo del mes anterior para la emisora. Incluye la no-regresión del extract de A6b (`emitido_en_rango`).
"""

import io
import json
import xml.etree.ElementTree as ET
import zipfile

import pytest

from leonradio_core import estaciones, sdk
from leonradio_core.estaciones.produccion import cumplimiento as CU
from leonradio_core.estaciones.produccion import reporte_musical as RM
from leonradio_core.estaciones.produccion import reporte_pauta as RP
from leonradio_core.estaciones.produccion import xlsx

NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


@pytest.fixture
def host(tmp_path):
    h = sdk.Host(":memory:")
    lib = tmp_path / "Biblioteca"
    lib.mkdir()
    h.library_dir = str(lib)
    h.home = tmp_path / "home"
    estaciones.register_all(h)
    return h, lib


def run(h, name, **args):
    return h.run_command(name, args)


def cuna(h, title="Cuña Prueba") -> int:
    cur = h.db.execute("INSERT INTO assets (path, kind, title, status) VALUES (?,?,?,?)",
                       (f"x/{title}.wav", "spot", title, "active"))
    h.db.commit()
    return cur.lastrowid


def log(h, started_at, asset_id=None, commitment_id=None, status="completed", kind="spot", title="Cuña"):
    h.db.execute("INSERT INTO playlog (station, started_at, kind, title, asset_id, commitment_id, status) "
                 "VALUES ('RRC',?,?,?,?,?,?)", (started_at, kind, title, asset_id, commitment_id, status))
    h.db.commit()


def ctx(h):
    return sdk.Context(h, "produccion", frozenset(sdk.PERMISSIONS))


def leer_hoja(data: bytes, parte: str) -> list[list[str]]:
    z = zipfile.ZipFile(io.BytesIO(data))
    root = ET.fromstring(z.read(parte))
    filas = []
    for row in root.iter(f"{NS}row"):
        celdas = []
        for c in row.iter(f"{NS}c"):
            t = c.find(f"{NS}is/{NS}t")
            celdas.append((t.text or "") if t is not None else (c.find(f"{NS}v").text if c.find(f"{NS}v") is not None else ""))
        filas.append(celdas)
    return filas


def pauta_de(d, contrato):
    return next(p for p in d["pautas"] if p["contrato"] == contrato)


# --- 1. no-regresión del extract de A6b -------------------------------------------------------------------------------
def test_emitido_en_rango_sobre_toda_la_vigencia_igual_que_a6b(host):
    """`emitido_en_rango` con [min ventana, max ventana] da exactamente el `emitido` que devuelve `calcular` (A6b)."""
    h, _lib = host
    cli = run(h, "cliente.crear", nombre="Cliente Uno S.A.S.")
    con = run(h, "contrato.crear", codigo="RRC-001", cliente_id=cli, tipo="pauta", desde="2026-12-01", hasta="2026-12-31")
    aid = cuna(h)
    pid = run(h, "compromiso.crear", contrato_id=con, asset_id=aid, cantidad=10, desde="2026-12-01", hasta="2026-12-10",
              franja_desde="06:00", franja_hasta="10:00")
    log(h, "2026-12-02T11:00:00Z", asset_id=aid)         # local 06:00 -> cuenta
    log(h, "2026-12-03T12:00:00Z", asset_id=aid)         # local 07:00 -> cuenta
    log(h, "2026-12-06T15:00:00Z", asset_id=aid)         # local 10:00 -> fuera de franja
    log(h, "2026-12-04T12:00:00Z", asset_id=aid, status="interrupted")  # no completada

    coms = [c for c in h.entities.list("compromiso", limit=200)["items"]]
    lo = min(c["window_start"] for c in coms)
    hi = max(c["window_end"] for c in coms)
    directo = CU.emitido_en_rango(h, coms, lo, hi, CU.C.zona(h.config))
    porcalc = {r["compromiso_id"]: r["emitido"] for r in CU.calcular(h, solo_vigentes=False)}
    assert directo[pid] == porcalc[pid] == 2


# --- 2. reconciliación «emitido en el mes» vs «acumulado» -------------------------------------------------------------
def test_emitido_en_el_mes_vs_acumulado_y_consulta_directa(host):
    h, _lib = host
    cli = run(h, "cliente.crear", nombre="Cliente Dos S.A.S.")
    con = run(h, "contrato.crear", codigo="RRC-002", cliente_id=cli, tipo="pauta", desde="2026-11-01", hasta="2026-12-31")
    aid = cuna(h)
    pid = run(h, "compromiso.crear", contrato_id=con, asset_id=aid, cantidad=20, desde="2026-11-01", hasta="2026-12-31")
    log(h, "2026-11-15T15:00:00Z", asset_id=aid)         # noviembre: acumulado sí, mes de diciembre no
    log(h, "2026-11-20T15:00:00Z", asset_id=aid)
    log(h, "2026-12-10T15:00:00Z", asset_id=aid)         # diciembre: cuenta en el mes
    log(h, "2026-12-11T15:00:00Z", asset_id=aid)
    log(h, "2026-12-12T15:00:00Z", asset_id=aid)
    log(h, "2026-12-13T15:00:00Z", asset_id=aid, commitment_id=pid)      # etiquetada en diciembre: cuenta
    log(h, "2026-12-14T15:00:00Z", asset_id=aid, status="interrupted")  # no completada: no cuenta
    log(h, "2027-01-05T15:00:00Z", asset_id=aid)         # fuera de vigencia y del mes

    d = RP.datos(h, "2026-12")
    p = pauta_de(d, "RRC-002")
    assert p["emitido_mes"] == 4 and p["emitido_acum"] == 6
    assert p["contratado"] == 20 and p["faltan"] == 14 and p["pct"] == 30

    # conteo directo al playlog acotado al mes (diciembre), misma atribución para este caso simple (sin franja)
    _m, ini, fin = RM._rango_mes(h.config, "2026-12")
    directo = h.db.execute(
        "SELECT COUNT(*) FROM playlog WHERE status='completed' AND started_at >= ? AND started_at < ? "
        "AND (commitment_id = ? OR (commitment_id IS NULL AND asset_id = ?))", (ini, fin, pid, aid)).fetchone()[0]
    assert p["emitido_mes"] == directo == 4


# --- 3. borde de mes en hora de Bogotá --------------------------------------------------------------------------------
def test_borde_de_mes_bogota(host):
    h, _lib = host
    cli = run(h, "cliente.crear", nombre="Cliente Tres")
    con = run(h, "contrato.crear", codigo="RRC-003", cliente_id=cli, tipo="pauta", desde="2026-01-01", hasta="2026-02-28")
    aid = cuna(h, "Nocturna")
    run(h, "compromiso.crear", contrato_id=con, asset_id=aid, cantidad=5, desde="2026-01-01", hasta="2026-02-28")
    log(h, "2026-02-01T04:30:00Z", asset_id=aid)         # 31/01 23:30 Bogotá -> ENERO
    log(h, "2026-02-01T05:30:00Z", asset_id=aid)         # 01/02 00:30 Bogotá -> FEBRERO

    ene, feb = RP.datos(h, "2026-01"), RP.datos(h, "2026-02")
    assert pauta_de(ene, "RRC-003")["emitido_mes"] == 1
    assert pauta_de(feb, "RRC-003")["emitido_mes"] == 1
    assert ene["emisiones"][0][0] == "31/01/2026" and ene["emisiones"][0][1] == "23:30:00"
    assert feb["emisiones"][0][0] == "01/02/2026" and feb["emisiones"][0][1] == "00:30:00"


# --- 4. % y faltan con contratado 0 no rompe --------------------------------------------------------------------------
def test_contratado_cero_no_rompe(host):
    h, _lib = host
    cli = run(h, "cliente.crear", nombre="Cliente Cuatro")
    con = run(h, "contrato.crear", codigo="RRC-004", cliente_id=cli, tipo="pauta", desde="2026-12-01", hasta="2026-12-31")
    aid = cuna(h, "Cero")
    # plays_required=0 no es posible por la API (cantidad >= 1); se inserta una fila directa para el borde
    h.db.execute("INSERT INTO commitments (contrato_id, client, campaign, asset_id, plays_required, window_start, "
                 "window_end, archived, created_at, updated_at, created_by, updated_by) VALUES "
                 "(?, '(ver contrato)', NULL, ?, 0, '2026-12-01T05:00:00+00:00', '2027-01-01T05:00:00+00:00', 0, "
                 "'x','x','s','s')", (con, aid))
    h.db.commit()
    d = RP.datos(h, "2026-12")
    p = pauta_de(d, "RRC-004")
    assert p["contratado"] == 0 and p["pct"] == 0 and p["faltan"] == 0


# --- 5. agrupado por cliente, orden estable, y filas v1 sin contrato --------------------------------------------------
def test_agrupado_por_cliente_y_fila_v1_sin_contrato(host):
    h, _lib = host
    cli_b = run(h, "cliente.crear", nombre="Beta S.A.S.")
    cli_a = run(h, "cliente.crear", nombre="Alfa S.A.S.")
    con_b = run(h, "contrato.crear", codigo="RRC-B", cliente_id=cli_b, tipo="pauta", desde="2026-12-01", hasta="2026-12-31")
    con_a = run(h, "contrato.crear", codigo="RRC-A", cliente_id=cli_a, tipo="pauta", desde="2026-12-01", hasta="2026-12-31")
    run(h, "compromiso.crear", contrato_id=con_b, asset_id=cuna(h, "CuñaB"), cantidad=5, desde="2026-12-01", hasta="2026-12-31")
    run(h, "compromiso.crear", contrato_id=con_a, asset_id=cuna(h, "CuñaA"), cantidad=5, desde="2026-12-01", hasta="2026-12-31")
    aid = cuna(h, "CuñaVieja")
    h.db.execute("INSERT INTO commitments (client, campaign, asset_id, plays_required, window_start, window_end, "
                 "archived, created_at, updated_at, created_by, updated_by) VALUES "
                 "('Cliente Viejo', 'Campaña A', ?, 3, '2026-12-01T05:00:00+00:00', '2026-12-31T05:00:00+00:00', 0, "
                 "'x','x','s','s')", (aid,))
    h.db.commit()

    d = RP.datos(h, "2026-12")
    assert [p["cliente"] for p in d["pautas"]] == ["Alfa S.A.S.", "Beta S.A.S.", "Cliente Viejo"]
    viejo = pauta_de(d, "(sin contrato)")
    assert viejo["cliente"] == "Cliente Viejo" and viejo["contratado"] == 3


def test_vigencia_fuera_del_mes_se_excluye(host):
    h, _lib = host
    cli = run(h, "cliente.crear", nombre="Cliente Nov")
    con = run(h, "contrato.crear", codigo="RRC-NOV", cliente_id=cli, tipo="pauta", desde="2026-11-01", hasta="2026-11-30")
    run(h, "compromiso.crear", contrato_id=con, asset_id=cuna(h, "SoloNov"), cantidad=5, desde="2026-11-01", hasta="2026-11-30")
    assert RP.datos(h, "2026-12")["pautas"] == []


# --- 6. el .xlsx abre con las dos hojas y las columnas ----------------------------------------------------------------
def test_xlsx_dos_hojas_columnas_y_texto_no_formula(host):
    h, _lib = host
    cli = run(h, "cliente.crear", nombre="Cliente Excel")
    con = run(h, "contrato.crear", codigo="RRC-XL", cliente_id=cli, tipo="pauta", desde="2026-05-01", hasta="2026-05-31")
    aid = cuna(h, "=SUMA(1)")                            # título con «=»: debe ir como texto, nunca como fórmula
    run(h, "compromiso.crear", contrato_id=con, asset_id=aid, cantidad=3, desde="2026-05-01", hasta="2026-05-31")
    log(h, "2026-05-10T15:00:00Z", asset_id=aid)

    d = RP.datos(h, "2026-05")
    data = RP.construir_xlsx(d)
    z = zipfile.ZipFile(io.BytesIO(data))
    assert z.testzip() is None
    assert {"[Content_Types].xml", "xl/workbook.xml", "xl/worksheets/sheet1.xml",
            "xl/worksheets/sheet2.xml", "xl/styles.xml"} <= set(z.namelist())
    wb = z.read("xl/workbook.xml").decode("utf-8")
    assert 'name="Pauta por cliente"' in wb and 'name="Emisiones del mes"' in wb
    pauta = leer_hoja(data, "xl/worksheets/sheet1.xml")
    emis = leer_hoja(data, "xl/worksheets/sheet2.xml")
    assert pauta[0] == RP.PAUTA_COLUMNS and emis[0] == RP.EMISIONES_COLUMNS
    assert pauta[1][:3] == ["Cliente Excel", "RRC-XL", "=SUMA(1)"]
    # «% cumplimiento» va como número entero (33), no «33%»: así Excel ordena bien la columna.
    assert pauta[1][5] == "3" and pauta[1][6] == "1" and pauta[1][9] == "33"
    assert b'<c r="J2"><v>33</v></c>' in z.read("xl/worksheets/sheet1.xml")
    assert b"<f>" not in z.read("xl/worksheets/sheet1.xml")
    assert b'<is><t xml:space="preserve">=SUMA(1)' in z.read("xl/worksheets/sheet1.xml")


def test_xlsx_builder_n_hojas_y_saneo_control(host):
    data = xlsx.build([xlsx.Sheet("A", ["x"], [["li\x07nea", 5]]),
                       xlsx.Sheet("B", ["y"], []),
                       xlsx.Sheet("C", ["z"], [["ok"]])])
    z = zipfile.ZipFile(io.BytesIO(data))
    assert z.testzip() is None
    assert {f"xl/worksheets/sheet{i}.xml" for i in (1, 2, 3)} <= set(z.namelist())
    wb = z.read("xl/workbook.xml").decode("utf-8")
    assert 'name="A"' in wb and 'name="B"' in wb and 'name="C"' in wb
    a = leer_hoja(data, "xl/worksheets/sheet1.xml")
    assert a[0] == ["x"] and a[1] == ["linea", "5"]      # el \x07 (control) se quita al exportar
    with pytest.raises(ValueError):
        xlsx.build([])


# --- 7. exportar a disco: ruta validada, nombre fijo ------------------------------------------------------------------
def test_exportar_nombre_fijo_en_carpeta_permitida(host):
    h, lib = host
    cli = run(h, "cliente.crear", nombre="Cliente Exp")
    con = run(h, "contrato.crear", codigo="RRC-EXP", cliente_id=cli, tipo="pauta", desde="2026-06-01", hasta="2026-06-30")
    aid = cuna(h, "ExpCuña")
    run(h, "compromiso.crear", contrato_id=con, asset_id=aid, cantidad=2, desde="2026-06-01", hasta="2026-06-30")
    log(h, "2026-06-10T15:00:00Z", asset_id=aid)
    res = RP.exportar(ctx(h), "2026-06", "Biblioteca")
    ruta = lib / "pauta-2026-06.xlsx"
    assert res["ruta"] == str(ruta) and res["pautas"] == 1 and res["emitido_mes"] == 1
    assert ruta.exists()
    assert leer_hoja(ruta.read_bytes(), "xl/worksheets/sheet1.xml")[0] == RP.PAUTA_COLUMNS


def test_exportar_etiqueta_invalida_sin_comando_de_terminal(host, tmp_path):
    h, _lib = host
    for carpeta in ("Escritorio", str(tmp_path / "fuera")):
        with pytest.raises(ValueError) as e:
            RP.exportar(ctx(h), "2026-06", carpeta)
        msg = str(e.value)
        assert "leonradio" not in msg.lower() and "--agregar" not in msg


def test_exportar_sin_carpetas_avisa_sin_comando(host, tmp_path):
    h, _lib = host
    h.library_dir = None
    h.home = tmp_path / "vacio"
    h.home.mkdir()
    h.extra_roots = []
    assert h.places() == []
    with pytest.raises(ValueError) as e:
        RP.exportar(ctx(h), "2026-06", "Descargas")
    assert "administra la plataforma" in str(e.value) and "leonradio" not in str(e.value).lower()


def test_mes_invalido_avisa(host):
    h, _lib = host
    with pytest.raises(ValueError):
        RP.datos(h, "2026-13")


# --- 8. el panel no escribe ni muestra al dueño -----------------------------------------------------------------------
def _walk(node):
    yield node
    for hijo in node.get("children", []):
        yield from _walk(hijo)
    for t in node.get("tabs", []):
        for hijo in t.get("children", []):
            yield from _walk(hijo)


def test_panel_no_escribe_ni_muestra_duenio(host):
    h, _lib = host
    cli = run(h, "cliente.crear", nombre="Cliente Panel")
    con = run(h, "contrato.crear", codigo="RRC-PAN", cliente_id=cli, tipo="pauta", desde="2026-07-01", hasta="2026-07-31")
    aid = cuna(h, "PanelCuña")
    run(h, "compromiso.crear", contrato_id=con, asset_id=aid, cantidad=5, desde="2026-07-01", hasta="2026-07-31")
    log(h, "2026-07-10T15:00:00Z", asset_id=aid)
    h.run_command("produccion.rpauta_campo", {"mes": "2026-07"})
    antes = h.db.total_changes
    tree = h.draw_editor("produccion.reporte_pauta")
    assert h.db.total_changes == antes
    texto = json.dumps(tree, ensure_ascii=False)
    assert "Error en el editor" not in texto and "Jonathan" not in texto
    nodos = list(_walk(tree))
    assert any(n["t"] == "kv" and n["key"] == "Emitidas en el mes" for n in nodos)
    assert any(n["t"] == "button" and n.get("command") == "produccion.rpauta_exportar" for n in nodos)


# --- 9. cuña compartida: se marca en el reporte y lleva nota ---------------------------------------------------------
def test_cuna_compartida_se_marca_en_xlsx_y_nota(host):
    """Dos compromisos con la misma cuña y vigencias que se cruzan: ambos quedan marcados «· cuña compartida»."""
    h, _lib = host
    cli = run(h, "cliente.crear", nombre="Cliente Compartido")
    c1 = run(h, "contrato.crear", codigo="RRC-C1", cliente_id=cli, tipo="pauta", desde="2026-12-01", hasta="2026-12-31")
    c2 = run(h, "contrato.crear", codigo="RRC-C2", cliente_id=cli, tipo="pauta", desde="2026-12-01", hasta="2026-12-31")
    aid = cuna(h, "Compartida")
    run(h, "compromiso.crear", contrato_id=c1, asset_id=aid, cantidad=5, desde="2026-12-01", hasta="2026-12-31")
    run(h, "compromiso.crear", contrato_id=c2, asset_id=aid, cantidad=5, desde="2026-12-01", hasta="2026-12-31")
    d = RP.datos(h, "2026-12")
    assert all(p["compartida"] for p in d["pautas"]) and len(d["pautas"]) == 2

    pauta = leer_hoja(RP.construir_xlsx(d), "xl/worksheets/sheet1.xml")
    assert all("· cuña compartida" in fila[2] for fila in (pauta[1], pauta[2]))    # columna «Cuña» de ambas filas
    assert any("se resuelve al etiquetar" in c for fila in pauta for c in fila)    # la nota al pie de la hoja


# --- 10. desglose registradas vs emitidas y suma de la hoja 2 == emitido_mes -----------------------------------------
def test_registradas_vs_emitidas_y_hoja2_cuadra(host):
    h, _lib = host
    cli = run(h, "cliente.crear", nombre="Cliente Desglose")
    con = run(h, "contrato.crear", codigo="RRC-DG", cliente_id=cli, tipo="pauta", desde="2026-12-01", hasta="2026-12-31")
    aid = cuna(h, "Desglose")
    pid = run(h, "compromiso.crear", contrato_id=con, asset_id=aid, cantidad=10, desde="2026-12-01", hasta="2026-12-31")
    for day in ("05", "06", "07"):                        # 3 emitidas
        log(h, f"2026-12-{day}T15:00:00Z", asset_id=aid)
    log(h, "2026-12-08T15:00:00Z", asset_id=aid, status="skipped")        # 2 no completadas
    log(h, "2026-12-09T15:00:00Z", asset_id=aid, status="failed")

    d = RP.datos(h, "2026-12")
    assert d["totales"]["emitido_mes"] == 3 and d["totales"]["registradas"] == 5

    # seguridad (MENOR): la suma de filas «Emitida» de la hoja 2 == «emitido en el mes» de la hoja 1.
    emis = leer_hoja(RP.construir_xlsx(d), "xl/worksheets/sheet2.xml")
    completadas = sum(1 for fila in emis[1:] if fila and fila[-1] == "Emitida")
    assert completadas == d["totales"]["emitido_mes"] == pauta_de(d, "RRC-DG")["emitido_mes"] == 3
    assert pid  # la pauta existe


# --- 11. los dos estados vacíos distintos ----------------------------------------------------------------------------
def test_dos_estados_vacios(host):
    h, _lib = host
    assert RP.datos(h, "2026-12")["hay_compromisos"] is False       # sin ningún compromiso en la base
    cli = run(h, "cliente.crear", nombre="Cliente Nov2")
    con = run(h, "contrato.crear", codigo="RRC-N2", cliente_id=cli, tipo="pauta", desde="2026-11-01", hasta="2026-11-30")
    run(h, "compromiso.crear", contrato_id=con, asset_id=cuna(h, "SoloNov2"), cantidad=5, desde="2026-11-01", hasta="2026-11-30")
    d = RP.datos(h, "2026-12")
    assert d["pautas"] == [] and d["hay_compromisos"] is True        # hay pautas, pero no en diciembre


# --- 12. error al guardar con el Excel abierto (PermissionError) -----------------------------------------------------
def test_permiso_denegado_mensaje_accionable(host, monkeypatch):
    h, _lib = host
    cli = run(h, "cliente.crear", nombre="Cliente Perm")
    con = run(h, "contrato.crear", codigo="RRC-PM", cliente_id=cli, tipo="pauta", desde="2026-06-01", hasta="2026-06-30")
    run(h, "compromiso.crear", contrato_id=con, asset_id=cuna(h, "PermCuña"), cantidad=2, desde="2026-06-01", hasta="2026-06-30")

    def boom(self, _data):
        raise PermissionError("abierto en Excel")
    monkeypatch.setattr("pathlib.Path.write_bytes", boom)
    with pytest.raises(RM._Aviso) as e:
        RP.exportar(ctx(h), "2026-06", "Biblioteca")
    msg = str(e.value)
    assert "pauta-2026-06.xlsx" in msg and "ciérralo" in msg and "leonradio" not in msg.lower()
