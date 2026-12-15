"""B2b: reporte interno mensual de ejecución musical. `:memory:`, datos INVENTADOS, sin claves ni datos personales.

Zona de la emisora: America/Bogota (UTC-5, sin horario de verano). Local 23:30 del 31/01 = 04:30Z del 01/02 (mes siguiente
en UTC, pero sigue siendo enero para la emisora). ISRC de la forma `QZXX126000NN` (país `QZ`, inexistente).
"""

import io
import json
import xml.etree.ElementTree as ET
import zipfile

import pytest

from leonradio_core import estaciones, sdk
from leonradio_core.estaciones.produccion import reporte_musical as RM
from leonradio_core.estaciones.programacion import derechos as D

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


def pieza(host, titulo, kind="music", **cols):
    """Inserta una Pieza con los campos que se pasen (artist, album, isrc, label, composer, publisher)."""
    extra = "".join(", " + c for c in cols)
    marcas = ",".join("?" * len(cols))
    cur = host.db.execute(
        f"INSERT INTO assets (path, kind, title{extra}) VALUES (?,?,?{(',' + marcas) if cols else ''})",
        (f"x/{titulo}.mp3", kind, titulo, *cols.values()))
    host.db.commit()
    return cur.lastrowid


def sonar(host, asset_id=None, cuando=None, **kw):
    return host.record_play(asset_id=asset_id, started_at=cuando, **kw)


def rango(host, mes):
    _m, ini, fin = RM._rango_mes(host.config, mes)
    return ini, fin


def directo(host, mes):
    """Conteo de «sonadas» con una consulta directa al historial (la verdad contra la que se reconcilia)."""
    ini, fin = rango(host, mes)
    return host.db.execute(
        f"SELECT COUNT(*) FROM playlog WHERE {RM.SONADA} AND started_at >= ? AND started_at < ?",
        (ini, fin)).fetchone()[0]


def leer_hoja(data: bytes, parte: str) -> list[list[str]]:
    """Lee las filas de una hoja del .xlsx (celdas como texto; los números vienen en <v>)."""
    z = zipfile.ZipFile(io.BytesIO(data))
    root = ET.fromstring(z.read(parte))
    filas = []
    for row in root.iter(f"{NS}row"):
        celdas = []
        for c in row.iter(f"{NS}c"):
            t = c.find(f"{NS}is/{NS}t")
            if t is not None:
                celdas.append(t.text or "")
            else:
                v = c.find(f"{NS}v")
                celdas.append(v.text if v is not None else "")
        filas.append(celdas)
    return filas


# ---- 1. conteo vs consulta directa ---------------------------------------------------------------------------------------
def test_sonadas_coinciden_con_consulta_directa_y_excluye_no_musica(host):
    h, _lib = host
    cancion = pieza(h, "Tema A", artist="Artista A", album="Álbum A", isrc="QZXX12600001",
                    label="Sello A", composer="Autora A", publisher="Editorial A")
    jingle = pieza(h, "Cortina", kind="jingle")
    sonar(h, cancion, "2026-01-05T15:00:00.000000Z")
    sonar(h, cancion, "2026-01-20T16:00:00.000000Z")
    sonar(h, jingle, "2026-01-06T15:00:00.000000Z")                       # no es música: fuera
    sonar(h, cancion, "2026-01-07T15:00:00.000000Z", status="interrupted")  # no completada: fuera
    sonar(h, None, "2026-01-10T15:00:00.000000Z", kind="music", title="Manual", artist="Dúo X")  # emisión sin pieza
    sonar(h, cancion, "2026-02-02T15:00:00.000000Z")                      # otro mes: fuera

    d = RM.datos(h, "2026-01")
    assert d["sonadas"] == directo(h, "2026-01") == 3
    assert sum(g["sonadas"] for g in d["obras"]) == d["sonadas"]
    assert len(d["obras"]) == 2
    top = d["obras"][0]
    assert top["tema"] == "Tema A" and top["sonadas"] == 2
    assert top["productor"] == "Sello A" and top["album"] == "Álbum A"
    manual = next(g for g in d["obras"] if g["tema"] == "Manual")
    assert manual["sonadas"] == 1 and manual["interprete"] == "Dúo X" and manual["album"] == ""


# ---- 2. borde de mes en hora de Bogotá -----------------------------------------------------------------------------------
def test_mes_en_hora_de_bogota_23_30_del_31(host):
    h, _lib = host
    a = pieza(h, "Nocturna", artist="Trío N")
    sonar(h, a, "2026-02-01T04:30:00.000000Z")   # 31/01 23:30 Bogotá -> cuenta en ENERO
    sonar(h, a, "2026-02-01T05:30:00.000000Z")   # 01/02 00:30 Bogotá -> cuenta en FEBRERO

    ene = RM.datos(h, "2026-01")
    feb = RM.datos(h, "2026-02")
    assert ene["sonadas"] == directo(h, "2026-01") == 1
    assert feb["sonadas"] == directo(h, "2026-02") == 1
    assert ene["crono"][0][0] == "31/01/2026" and ene["crono"][0][1] == "23:30:00"
    assert feb["crono"][0][0] == "01/02/2026" and feb["crono"][0][1] == "00:30:00"


# ---- 3. avisos de campos vacíos por campo --------------------------------------------------------------------------------
def test_vacios_por_campo_cuenta_obras(host):
    h, _lib = host
    completa = pieza(h, "Completa", artist="A1", album="Al1", isrc="QZXX12600002",
                     label="S1", composer="C1", publisher="E1")
    sin_todo = pieza(h, "Pelada", artist="A2")                       # sin sello/compositor/editorial/isrc/álbum
    sin_isrc = pieza(h, "Casi", artist="A3", album="Al3", label="S3", composer="C3", publisher="E3")
    for a in (completa, sin_todo, sin_isrc):
        sonar(h, a, "2026-03-10T15:00:00.000000Z")

    v = RM.datos(h, "2026-03")["vacios"]
    assert v == {"interprete": 0, "productor": 1, "compositor": 1, "editorial": 1, "isrc": 2, "album": 1}


def test_primer_valor_no_vacio_no_cuenta_como_faltante(host):
    h, _lib = host
    a = pieza(h, "Tardía", artist="A")                              # la Pieza no trae sello
    sonar(h, a, "2026-04-01T15:00:00.000000Z")                      # suena sin sello
    sonar(h, a, "2026-04-02T15:00:00.000000Z", label="Sello Nuevo")  # luego suena con sello (copiado al historial)
    d = RM.datos(h, "2026-04")
    assert d["obras"][0]["productor"] == "Sello Nuevo"
    assert d["vacios"]["productor"] == 0                            # sonó con sello alguna vez: no falta


def test_corregir_metadatos_no_cambia_lo_ya_emitido_solo_lo_futuro(host):
    """I2: «Editar Metadatos» (A3) escribe en `assets`; el reporte lee la copia que `record_play` dejó en `playlog` al
    emitir. Corregir una pieza NO cambia las emisiones ya registradas del mes; solo las próximas copian el dato nuevo."""
    h, _lib = host
    a = pieza(h, "Sin sello", artist="Artista")                    # la pieza no trae sello
    sonar(h, a, "2026-08-10T15:00:00.000000Z")                     # suena sin sello -> copia vacía en el historial
    assert RM.datos(h, "2026-08")["vacios"]["productor"] == 1

    D.guardar(ctx(h), a, {"label": "Sello Tardío"})                # corrección en «Editar Metadatos» (UPDATE assets)
    reabierto = RM.datos(h, "2026-08")
    assert reabierto["vacios"]["productor"] == 1                    # la emisión ya registrada no cambió
    assert reabierto["obras"][0]["productor"] == ""

    sonar(h, a, "2026-08-20T15:00:00.000000Z")                     # una emisión NUEVA sí copia el sello corregido
    final = RM.datos(h, "2026-08")
    assert final["obras"][0]["productor"] == "Sello Tardío"
    assert final["vacios"]["productor"] == 0


# ---- 4. el .xlsx abre, tiene dos hojas y las columnas del §5 --------------------------------------------------------------
def test_xlsx_dos_hojas_columnas_y_celdas(host):
    h, _lib = host
    a = pieza(h, "=SUMA(1)", artist="Artista", album="Disco", isrc="QZXX12600003",
              label="Sello", composer="Autor", publisher="Editorial")
    sonar(h, a, "2026-05-10T15:00:00.000000Z", played_ms=185000)

    d = RM.datos(h, "2026-05")
    data = RM.construir_xlsx(RM._filas_resumen(d["obras"]), d["crono"])

    z = zipfile.ZipFile(io.BytesIO(data))
    assert z.testzip() is None                                     # zip válido
    assert {"[Content_Types].xml", "xl/workbook.xml", "xl/worksheets/sheet1.xml",
            "xl/worksheets/sheet2.xml", "xl/styles.xml"} <= set(z.namelist())
    wb = z.read("xl/workbook.xml").decode("utf-8")
    assert 'name="Resumen por obra"' in wb and 'name="Registro cronológico"' in wb

    resumen = leer_hoja(data, "xl/worksheets/sheet1.xml")
    crono = leer_hoja(data, "xl/worksheets/sheet2.xml")
    assert resumen[0] == RM.RESUMEN_COLUMNS
    assert crono[0] == RM.CRONO_COLUMNS
    assert resumen[1] == ["=SUMA(1)", "Artista", "Sello", "Autor", "Editorial", "QZXX12600003", "Disco", "1"]
    assert crono[1] == ["10/05/2026", "10:00:00", "=SUMA(1)", "Artista", "Autor", "03:05", "QZXX12600003"]
    # el título empieza por «=» pero va como texto (inlineStr), nunca como fórmula
    assert b"<f>" not in z.read("xl/worksheets/sheet1.xml")
    assert b'<is><t xml:space="preserve">=SUMA(1)' in z.read("xl/worksheets/sheet1.xml")


# ---- 5. exportar a disco: ruta validada ----------------------------------------------------------------------------------
def ctx(host):
    return sdk.Context(host, "produccion", frozenset(sdk.PERMISSIONS))


def test_exportar_traduce_etiqueta_a_ruta_y_escribe(host):
    h, lib = host                                        # «Biblioteca» es la única carpeta permitida del fixture
    a = pieza(h, "Tema", artist="Artista")
    sonar(h, a, "2026-06-10T15:00:00.000000Z")
    res = RM.exportar(ctx(h), "2026-06", "Biblioteca")   # etiqueta visible, no una ruta
    ruta = lib / "reporte-musical-2026-06.xlsx"
    assert res["ruta"] == str(ruta) and res["sonadas"] == 1 and res["obras"] == 1
    assert ruta.exists()
    assert leer_hoja(ruta.read_bytes(), "xl/worksheets/sheet1.xml")[0] == RM.RESUMEN_COLUMNS


def test_exportar_etiqueta_invalida_falla_sin_comando_de_terminal(host, tmp_path):
    h, _lib = host
    sonar(h, pieza(h, "T"), "2026-06-10T15:00:00.000000Z")
    for carpeta in ("Escritorio", str(tmp_path / "fuera")):   # ni una etiqueta ausente ni una ruta cruda valen
        with pytest.raises(ValueError) as e:
            RM.exportar(ctx(h), "2026-06", carpeta)
        msg = str(e.value)
        assert "leonradio" not in msg.lower() and "--agregar" not in msg   # nunca un comando de terminal


def test_exportar_sin_carpetas_permitidas_avisa_sin_comando(host, tmp_path):
    h, _lib = host
    h.library_dir = None                                 # sin Biblioteca ni Música/Descargas/Escritorio: cero carpetas
    h.home = tmp_path / "vacio"
    h.home.mkdir()
    h.extra_roots = []
    sonar(h, pieza(h, "T"), "2026-06-10T15:00:00.000000Z")
    assert h.places() == []
    with pytest.raises(ValueError) as e:
        RM.exportar(ctx(h), "2026-06", "Descargas")
    msg = str(e.value)
    assert "administra la plataforma" in msg and "leonradio" not in msg.lower()


def test_mes_invalido_avisa(host):
    h, _lib = host
    with pytest.raises(ValueError):
        RM.datos(h, "2026-13")


# ---- 6. el panel no escribe y no muestra al dueño ------------------------------------------------------------------------
def _walk(node):
    yield node
    for hijo in node.get("children", []):
        yield from _walk(hijo)
    for t in node.get("tabs", []):
        for hijo in t.get("children", []):
            yield from _walk(hijo)


def test_panel_no_escribe_ni_muestra_duenio(host):
    h, _lib = host
    sonar(h, pieza(h, "Tema", artist="Artista"), "2026-07-10T15:00:00.000000Z")
    h.run_command("produccion.rep_campo", {"mes": "2026-07"})
    antes = h.db.total_changes
    tree = h.draw_editor("produccion.reporte_musical")
    assert h.db.total_changes == antes                              # el panel no escribe nada
    texto = json.dumps(tree, ensure_ascii=False)
    assert "Error en el editor" not in texto
    assert "Jonathan" not in texto
    nodos = list(_walk(tree))
    assert any(n["t"] == "kv" and n["key"] == "Sonadas" for n in nodos)
    assert any(n["t"] == "button" and n.get("command") == "produccion.rep_exportar" for n in nodos)
