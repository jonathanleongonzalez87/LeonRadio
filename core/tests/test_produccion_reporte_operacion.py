"""B2d-2: reporte de operación del mes (auditoría de todo lo emitido). `:memory:`, datos INVENTADOS, sin datos personales.

Zona de la emisora: America/Bogota (UTC-5, sin verano). Local 23:30 del 31 = 04:30Z del día 1 del mes siguiente en UTC,
pero sigue siendo del mes anterior para la emisora. Cuenta TODO el `playlog` del mes: todos los `kind` y todos los `status`.
"""

import io
import json
import xml.etree.ElementTree as ET
import zipfile

import pytest

from leonradio_core import estaciones, sdk
from leonradio_core.estaciones.produccion import reporte_musical as RM
from leonradio_core.estaciones.produccion import reporte_operacion as RO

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


def log(h, started_at, kind="music", title="Tema", artist=None, played_ms=None, status="completed",
        source="auto", output="all", asset_id=None, commitment_id=None):
    h.db.execute("INSERT INTO playlog (station, started_at, played_ms, kind, title, artist, source, output, "
                 "asset_id, commitment_id, status) VALUES ('RRC',?,?,?,?,?,?,?,?,?,?)",
                 (started_at, played_ms, kind, title, artist, source, output, asset_id, commitment_id, status))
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


def _directo(h, ini, fin, extra="", params=()):
    return h.db.execute(f"SELECT COUNT(*) FROM playlog WHERE started_at >= ? AND started_at < ? {extra}",
                        (ini, fin, *params)).fetchone()[0]


# --- 1. cuenta todo: reconciliación de totales por estado, por tipo y Σ played_ms -------------------------------------
def test_totales_reconcilian_con_consulta_directa(host):
    h, _lib = host
    log(h, "2026-12-02T15:00:00Z", kind="music", played_ms=180000)                 # completada
    log(h, "2026-12-03T15:00:00Z", kind="music", played_ms=200000)                 # completada
    log(h, "2026-12-04T15:00:00Z", kind="spot", played_ms=30000)                   # completada
    log(h, "2026-12-05T15:00:00Z", kind="spot", status="skipped")                  # saltada
    log(h, "2026-12-06T15:00:00Z", kind="jingle", status="interrupted", played_ms=5000)  # interrumpida
    log(h, "2026-12-07T15:00:00Z", kind="music", status="failed")                  # fallida
    log(h, "2026-11-30T15:00:00Z", kind="music", played_ms=99999)                  # fuera del mes
    log(h, "2027-01-01T15:00:00Z", kind="music", played_ms=99999)                  # fuera del mes

    d = RO.datos(h, "2026-12")
    _m, ini, fin = RM._rango_mes(h.config, "2026-12")
    assert d["total"] == _directo(h, ini, fin) == 6
    assert d["por_estado"] == {"completed": 3, "skipped": 1, "interrupted": 1, "failed": 1}
    for estado, n in d["por_estado"].items():
        assert n == _directo(h, ini, fin, "AND status = ?", (estado,))
    assert dict(d["por_tipo"]) == {"music": 3, "spot": 2, "jingle": 1}
    assert d["por_tipo"][0] == ("music", 3)                                         # más frecuente primero
    assert d["pct"] == 50                                                           # 3 de 6
    # Σ played_ms de SOLO las completadas (180000 + 200000 + 30000 = 410000 ms = 6:50:00)
    suma = h.db.execute("SELECT COALESCE(SUM(played_ms),0) FROM playlog WHERE status='completed' AND "
                        "started_at >= ? AND started_at < ?", (ini, fin)).fetchone()[0]
    assert d["ms_aire"] == suma == 410000
    assert RO._horas(d["ms_aire"]) == "0:06:50"      # 410 s = 6 min 50 s


def test_estado_emitida_misma_palabra_que_pauta(host):
    h, _lib = host
    log(h, "2026-03-02T15:00:00Z", kind="spot", played_ms=30000)         # completada
    log(h, "2026-03-03T15:00:00Z", kind="spot", status="skipped")        # saltada
    d = RO.datos(h, "2026-03")
    # lo que salió completo es «Emitida» (como en reporte_pauta), nunca «Completada»
    assert RO.ESTADO_TEXTO["completed"] == "Emitida"
    estados = {ev[6] for ev in d["eventos"]}                             # columna «Estado» del cronológico
    assert "Emitida" in estados and "Completada" not in estados


def test_agregados_coincide_con_datos_y_con_el_detalle(host):
    """El panel usa `agregados` (COUNT/GROUP BY); el export usa `datos` (agregados + detalle). Deben reconciliar."""
    h, _lib = host
    log(h, "2026-04-02T15:00:00Z", kind="music", played_ms=180000)
    log(h, "2026-04-03T15:00:00Z", kind="spot", status="skipped")
    log(h, "2026-04-04T15:00:00Z", kind="jingle", status="interrupted", played_ms=5000)
    ag, d = RO.agregados(h, "2026-04"), RO.datos(h, "2026-04")
    for k in ("total", "por_estado", "pct", "por_tipo", "ms_aire"):
        assert ag[k] == d[k]
    assert len(d["eventos"]) == ag["total"] == 3        # una fila de detalle por emisión agregada


def test_pct_nunca_100_si_algo_no_emitido(host):
    h, _lib = host
    for i in range(199):                                # 199 emitidas (15:00:00 → 15:03:18 Bogotá, todas de agosto)
        log(h, f"2026-08-01T15:{i // 60:02d}:{i % 60:02d}Z", kind="music", played_ms=1000)
    log(h, "2026-08-10T15:00:00Z", kind="music", status="failed")        # 1 sin emitir
    d = RO.datos(h, "2026-08")
    assert d["total"] == 200 and d["por_estado"]["completed"] == 199
    assert d["pct"] == 99        # 199/200 = 99.5 → trunca a 99; nunca 100 con algo sin emitir


# --- 2. borde de mes en hora de Bogotá --------------------------------------------------------------------------------
def test_borde_de_mes_bogota(host):
    h, _lib = host
    log(h, "2026-02-01T04:30:00Z", kind="spot", title="Nocturna")   # 31/01 23:30 Bogotá -> ENERO
    log(h, "2026-02-01T05:30:00Z", kind="spot", title="Madrugada")  # 01/02 00:30 Bogotá -> FEBRERO

    ene, feb = RO.datos(h, "2026-01"), RO.datos(h, "2026-02")
    assert ene["total"] == 1 and feb["total"] == 1
    assert ene["eventos"][0][:2] == ["31/01/2026", "23:30:00"]
    assert feb["eventos"][0][:2] == ["01/02/2026", "00:30:00"]


# --- 3. cliente/contrato solo cuando la fila trae commitment_id -------------------------------------------------------
def test_cliente_contrato_solo_si_etiquetada(host):
    h, _lib = host
    cli = run(h, "cliente.crear", nombre="Cliente Op S.A.S.")
    con = run(h, "contrato.crear", codigo="RRC-OP", cliente_id=cli, tipo="pauta", desde="2026-12-01", hasta="2026-12-31")
    aid = cuna(h, "CuñaOp")
    pid = run(h, "compromiso.crear", contrato_id=con, asset_id=aid, cantidad=5, desde="2026-12-01", hasta="2026-12-31")
    log(h, "2026-12-10T15:00:00Z", kind="spot", title="CuñaOp etiquetada", asset_id=aid, commitment_id=pid)
    log(h, "2026-12-11T15:00:00Z", kind="spot", title="CuñaOp suelta", asset_id=aid)   # sin commitment_id
    log(h, "2026-12-12T15:00:00Z", kind="music", title="Una canción")                   # música, sin pauta

    d = RO.datos(h, "2026-12")
    porfila = {ev[3]: ev for ev in d["eventos"]}        # por título (los tres son distintos)
    assert porfila["CuñaOp etiquetada"][-1] == "Cliente Op S.A.S. · RRC-OP"    # fila etiquetada: cliente · contrato
    # la cuña sin etiquetar y la música no traen cliente/contrato (aunque coincida la cuña)
    assert porfila["CuñaOp suelta"][-1] == "" and porfila["Una canción"][-1] == ""


# --- 4. el .xlsx abre con las dos hojas y las columnas; texto, nunca fórmula ------------------------------------------
def test_xlsx_dos_hojas_columnas_y_texto_no_formula(host):
    h, _lib = host
    log(h, "2026-05-10T15:00:00Z", kind="spot", title="=SUMA(1)", played_ms=30000)   # título con «=»: va como texto
    log(h, "2026-05-11T15:00:00Z", kind="music", title="Tema", artist="Artista X", played_ms=200000)

    d = RO.datos(h, "2026-05")
    data = RO.construir_xlsx(d)
    z = zipfile.ZipFile(io.BytesIO(data))
    assert z.testzip() is None
    assert {"[Content_Types].xml", "xl/workbook.xml", "xl/worksheets/sheet1.xml",
            "xl/worksheets/sheet2.xml", "xl/styles.xml"} <= set(z.namelist())
    wb = z.read("xl/workbook.xml").decode("utf-8")
    assert 'name="Resumen de operación"' in wb and 'name="Registro cronológico"' in wb
    resumen = leer_hoja(data, "xl/worksheets/sheet1.xml")
    crono = leer_hoja(data, "xl/worksheets/sheet2.xml")
    assert resumen[0] == RO.RESUMEN_COLUMNS and crono[0] == RO.CRONO_COLUMNS
    assert ["Total de emisiones", "2"] in resumen
    assert ["Emitida", "2"] in resumen and ["Porcentaje emitido (%)", "100"] in resumen
    # el título con «=» va como texto, nunca como fórmula
    assert b"<f>" not in z.read("xl/worksheets/sheet2.xml")
    assert any(fila[3] == "=SUMA(1)" for fila in crono[1:])


def test_resumen_horas_al_aire_y_por_tipo_en_la_hoja(host):
    h, _lib = host
    log(h, "2026-05-10T15:00:00Z", kind="music", played_ms=3600000)          # 1 hora exacta
    log(h, "2026-05-11T15:00:00Z", kind="music", played_ms=1800000)          # media hora
    log(h, "2026-05-12T15:00:00Z", kind="spot", status="failed")             # no suma horas
    resumen = leer_hoja(RO.construir_xlsx(RO.datos(h, "2026-05")), "xl/worksheets/sheet1.xml")
    assert ["Horas al aire (emitidas, h:mm:ss)", "1:30:00"] in resumen
    assert ["Música", "2"] in resumen and ["Cuñas", "1"] in resumen       # resumen por tipo: plural (como la Botonera)


# --- 5. mes vacío ----------------------------------------------------------------------------------------------------
def test_mes_sin_eventos(host):
    h, _lib = host
    d = RO.datos(h, "2026-09")
    assert d["total"] == 0 and d["pct"] == 0 and d["ms_aire"] == 0
    assert d["por_estado"] == {"completed": 0, "skipped": 0, "interrupted": 0, "failed": 0}
    assert d["por_tipo"] == [] and d["eventos"] == []


def test_mes_invalido_avisa(host):
    h, _lib = host
    with pytest.raises(ValueError):
        RO.datos(h, "2026-13")


# --- 6. exportar a disco: ruta validada, nombre fijo ------------------------------------------------------------------
def test_exportar_nombre_fijo_en_carpeta_permitida(host):
    h, lib = host
    log(h, "2026-06-10T15:00:00Z", kind="spot", title="Exp", played_ms=30000)
    log(h, "2026-06-11T15:00:00Z", kind="music", status="skipped")
    res = RO.exportar(ctx(h), "2026-06", "Biblioteca")
    ruta = lib / "operacion-2026-06.xlsx"
    assert res["ruta"] == str(ruta) and res["total"] == 2 and res["completadas"] == 1
    assert ruta.exists()
    assert leer_hoja(ruta.read_bytes(), "xl/worksheets/sheet2.xml")[0] == RO.CRONO_COLUMNS


def test_exportar_etiqueta_invalida_sin_comando_de_terminal(host, tmp_path):
    h, _lib = host
    for carpeta in ("Escritorio", str(tmp_path / "fuera")):
        with pytest.raises(ValueError) as e:
            RO.exportar(ctx(h), "2026-06", carpeta)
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
        RO.exportar(ctx(h), "2026-06", "Descargas")
    assert "administra la plataforma" in str(e.value) and "leonradio" not in str(e.value).lower()


def test_permiso_denegado_mensaje_accionable(host, monkeypatch):
    h, _lib = host
    log(h, "2026-06-10T15:00:00Z", kind="spot", title="Perm")

    def boom(self, _data):
        raise PermissionError("abierto en Excel")
    monkeypatch.setattr("pathlib.Path.write_bytes", boom)
    with pytest.raises(RM._Aviso) as e:
        RO.exportar(ctx(h), "2026-06", "Biblioteca")
    msg = str(e.value)
    assert "operacion-2026-06.xlsx" in msg and "ciérralo" in msg and "leonradio" not in msg.lower()


# --- 7. el panel no escribe en la base, no muestra al dueño, y distingue de pauta/A6b --------------------------------
def _walk(node):
    yield node
    for hijo in node.get("children", []):
        yield from _walk(hijo)
    for t in node.get("tabs", []):
        for hijo in t.get("children", []):
            yield from _walk(hijo)


def test_panel_no_escribe_ni_muestra_duenio(host):
    h, _lib = host
    log(h, "2026-07-10T15:00:00Z", kind="spot", title="PanelCuña", played_ms=30000)
    log(h, "2026-07-11T15:00:00Z", kind="music", status="failed")
    h.run_command("produccion.roper_campo", {"mes": "2026-07"})
    antes = h.db.total_changes
    tree = h.draw_editor("produccion.reporte_operacion")
    assert h.db.total_changes == antes
    texto = json.dumps(tree, ensure_ascii=False)
    assert "Error en el editor" not in texto and "Jonathan" not in texto
    # el copy distingue este reporte del de pauta y del panel vivo
    assert "Cumplimiento de pauta" in texto and "auditoría" in texto
    nodos = list(_walk(tree))
    assert any(n["t"] == "kv" and n["key"] == "Emisiones registradas" for n in nodos)
    assert any(n["t"] == "button" and n.get("command") == "produccion.roper_exportar" for n in nodos)


def test_panel_mes_vacio_sin_boton(host):
    h, _lib = host
    h.run_command("produccion.roper_campo", {"mes": "2026-09"})
    tree = h.draw_editor("produccion.reporte_operacion")
    nodos = list(_walk(tree))
    assert any(n["t"] == "label" and "No hay emisiones registradas" in (n.get("text") or "") for n in nodos)
    assert not any(n["t"] == "button" and n.get("command") == "produccion.roper_exportar" for n in nodos)
