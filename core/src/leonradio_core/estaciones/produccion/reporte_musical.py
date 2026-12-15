"""Reporte interno mensual de ejecución musical (B2b): lee el historial de un mes y arma un `.xlsx` propio.

Solo lectura: no escribe en la base ni crea entidades (la prueba `test_panel_reporte_no_escribe` lo comprueba). La salida es
un `.xlsx` generado a mano con `zipfile` de la stdlib (sin dependencia nueva, como el CSV de `playlog.py`): un paquete OOXML
mínimo de dos hojas con celdas de texto (`inlineStr`) y números.

Qué cuenta como «sonada» lo decide `programacion.derechos.SONADA` (música, audio, completada): se importa esa constante en
vez de redefinirla, para que B2b y el indicador de completitud de A3 cuenten exactamente lo mismo. El mes es el de la hora de
la emisora (`America/Bogota`): una emisión a las 23:30 del día 31 cuenta en ese mes aunque en UTC sea del día siguiente.

Suposición a confirmar con las sociedades (SAYCO/ACINPRO): «sonada» = `file_type='audio'` + `kind='music'` + `status='completed'`
(no cuentan jingles, pisadores, separadores, cuñas ni voces). El `álbum` y la `duración` del catálogo NO se copian al historial
(A3a solo copió sello, compositor, editorial e ISRC): el álbum se trae de la Pieza actual (`assets.album`, mejor esfuerzo, en
blanco si la pieza ya no está) y la duración es lo que realmente sonó (`playlog.played_ms`).
"""

from __future__ import annotations

import io
import re
import zipfile
from datetime import datetime, timedelta, timezone

from ... import sdk
from ...uischema import UI
from ..programacion.derechos import SONADA   # «sonada» para los reportes de derechos: una sola definición para A3 y B2b
from . import comercial as C

# Columnas de cada hoja (§5 del plan).
RESUMEN_COLUMNS = ["Tema", "Intérprete", "Productor fonográfico", "Compositor", "Editorial", "ISRC", "Álbum", "Sonadas"]
CRONO_COLUMNS = ["Fecha", "Hora", "Tema", "Intérprete", "Compositor", "Duración", "ISRC"]

# Campos de la obra sobre los que se avisa cuántas obras los tienen vacíos (Tema nunca es nulo: no se incluye).
VACIOS = (("interprete", "Intérprete"), ("productor", "Productor fonográfico"), ("compositor", "Compositor"),
          ("editorial", "Editorial"), ("isrc", "ISRC"), ("album", "Álbum"))

_MES = re.compile(r"^(\d{4})-(0[1-9]|1[0-2])$")
MSG_MES = "Escribe el mes como AAAA-MM (por ejemplo 2026-01)."
# Caracteres de control que XML 1.0 no admite ni siquiera escapados (los datos ya vienen limpios de A3, pero el historial
# puede traer filas viejas): se quitan solo al exportar, la base no cambia. ￾ y ￿ tampoco son válidos en XML 1.0
# (una etiqueta de audio con ellos generaba un .xlsx que Excel marca como dañado).
_XML_INVALIDO = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]")

MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
         "noviembre", "diciembre")
# Etiqueta corta de cada campo para la columna «Faltan» de la tabla (las largas no caben).
CORTO = {"interprete": "Intérprete", "productor": "Productor", "compositor": "Compositor", "editorial": "Editorial",
         "isrc": "ISRC", "album": "Álbum"}
SIN_CARPETAS = "No hay carpetas disponibles para guardar. Pide a quien administra la plataforma que agregue una."
SIN_ETIQUETA = "Elige una carpeta de la lista de «Guardar en»."
GENERICO = ("No se pudo exportar el reporte. Vuelve a intentarlo; si sigue igual, avisa a quien administra la "
            "plataforma.")


class _Aviso(ValueError):
    """Mensaje pensado para el usuario (se muestra tal cual). Los demás `ValueError` (p. ej. una marca de tiempo inválida
    en una fila vieja del historial) van al mensaje genérico, para no filtrar texto técnico al panel."""


def _tz(config):
    return C.zona(config) or timezone(timedelta(hours=-5))


def _mes_valido(s) -> bool:
    m = _MES.match(s) if isinstance(s, str) else None
    return bool(m) and 2000 <= int(m[1]) <= 2100


def _mes_nombre(periodo: str, config) -> str:
    """«AAAA-MM» → «noviembre de 2026» (y «(en curso)» si es el mes de la emisora ahora)."""
    y, mm = int(periodo[:4]), int(periodo[5:7])
    nombre = f"{MESES[mm - 1]} de {y}"
    ahora = datetime.now(_tz(config))
    return nombre + (" (en curso)" if (y, mm) == (ahora.year, ahora.month) else "")


def _mes_menos(y: int, mm: int, n: int) -> tuple[int, int]:
    total = (y * 12 + (mm - 1)) - n
    return total // 12, total % 12 + 1


def _meses_recientes(config) -> list[dict]:
    """Los últimos 12 meses (el actual primero) como opciones del select."""
    ahora = datetime.now(_tz(config))
    out = []
    for n in range(12):
        y, mm = _mes_menos(ahora.year, ahora.month, n)
        periodo = f"{y:04d}-{mm:02d}"
        out.append({"value": periodo, "label": _mes_nombre(periodo, config)})
    return out


def _mes_default(config) -> str:
    """El mes pasado (el reporte es de un mes cerrado; el actual está incompleto)."""
    ahora = datetime.now(_tz(config))
    y, mm = _mes_menos(ahora.year, ahora.month, 1)
    return f"{y:04d}-{mm:02d}"


def _mes_efectivo(config, raw) -> str:
    return raw if _mes_valido(raw) else _mes_default(config)


def _carpeta_efectiva(places: list, raw) -> str:
    labels = [lab for lab, _ in places]
    if raw in labels:
        return raw
    if "Descargas" in labels:
        return "Descargas"
    return labels[0] if labels else ""


def _faltan(g: dict) -> str:
    """Campos vacíos de una obra, en texto corto para la columna «Faltan» (p. ej. «Productor, ISRC»)."""
    return ", ".join(CORTO[clave] for clave, _ in VACIOS if not g[clave])


# -- rango del mes en hora de la emisora -------------------------------------------------------------------------------
def _rango_mes(config, mes: str | None) -> tuple[str, str, str]:
    """(mes 'AAAA-MM', inicio UTC, fin UTC exclusivo) del mes en hora de la emisora. Calca `derechos._rango_mes` de A3
    para que los conteos reconcilien; usa el helper de zona de Producción (`C.zona`) con Bogotá fija (UTC-5, sin verano)."""
    tz = C.zona(config) or timezone(timedelta(hours=-5))
    if mes is None or (isinstance(mes, str) and not mes.strip()):
        ahora = datetime.now(tz)
        mes = f"{ahora.year:04d}-{ahora.month:02d}"
    m = _MES.match(mes.strip()) if isinstance(mes, str) else None
    if not m or not 2000 <= int(m[1]) <= 2100:
        raise ValueError(MSG_MES)
    y, mm = int(m[1]), int(m[2])
    inicio = datetime(y, mm, 1, tzinfo=tz)
    fin = datetime(y + (mm == 12), mm % 12 + 1, 1, tzinfo=tz)
    f = "%Y-%m-%dT%H:%M:%S"      # sin sufijo: ordena bien contra «…:05Z» y «…:05.123456Z» del historial
    return mes, inicio.astimezone(timezone.utc).strftime(f), fin.astimezone(timezone.utc).strftime(f)


# -- lectura del historial y agrupación --------------------------------------------------------------------------------
def _albums(db, ids: set[int]) -> dict[int, str]:
    """Álbum actual de cada pieza (mejor esfuerzo): el historial no lo copia. Por lotes para no pasar el límite de parámetros."""
    out: dict[int, str] = {}
    pendientes = [i for i in ids if i is not None]
    for i in range(0, len(pendientes), 500):
        lote = pendientes[i:i + 500]
        marcas = ",".join("?" * len(lote))
        for row in db.execute(f"SELECT id, album FROM assets WHERE id IN ({marcas})", lote):
            out[row["id"]] = (row["album"] or "")
    return out


def _dur(ms) -> str:
    if ms is None:
        return ""
    s = int(ms) // 1000
    return f"{s // 60:02d}:{s % 60:02d}"


def _crono_fila(r, tz) -> list:
    dt = C.local(r["started_at"], tz)
    return [dt.strftime("%d/%m/%Y"), dt.strftime("%H:%M:%S"), r["title"] or "", r["artist"] or "",
            r["composer"] or "", _dur(r["played_ms"]), r["isrc"] or ""]


def _agrupar(rows, albums: dict[int, str]) -> list[dict]:
    """Una obra por fila: por `asset_id` (coincide con las «obras» de A3); las emisiones manuales sin pieza, por su contenido.
    De cada campo copiado se toma el primer valor no vacío en orden de emisión; así la obra muestra el dato si sonó con él
    alguna vez, y queda vacía solo si todas sus emisiones lo tenían vacío. El álbum sale de la pieza actual."""
    grupos: dict = {}
    orden: list = []
    for r in rows:
        aid = r["asset_id"]
        key = aid if aid is not None else ("m", r["title"], r["artist"], r["isrc"], r["label"], r["composer"], r["publisher"])
        g = grupos.get(key)
        if g is None:
            g = {"tema": "", "interprete": "", "productor": "", "compositor": "", "editorial": "", "isrc": "",
                 "album": albums.get(aid, "") if aid is not None else "", "sonadas": 0}
            grupos[key] = g
            orden.append(key)
        g["sonadas"] += 1
        for campo, col in (("tema", "title"), ("interprete", "artist"), ("productor", "label"),
                           ("compositor", "composer"), ("editorial", "publisher"), ("isrc", "isrc")):
            if not g[campo]:
                v = (r[col] or "").strip()
                if v:
                    g[campo] = v
    obras = [grupos[k] for k in orden]
    obras.sort(key=lambda g: (-g["sonadas"], g["tema"].lower()))
    return obras


def datos(host, mes: str | None = None) -> dict:
    """Todo lo que necesita el panel y el export de un mes: {periodo, sonadas, obras, crono, vacios}.

    `obras`: resumen por obra ordenado por sonadas desc. `crono`: una fila por emisión, en orden, con la hora de la emisora.
    `vacios`: {clave: nº de obras con ese campo vacío}. Una sola consulta indexada por mes (`idx_playlog_started`)."""
    periodo, ini, fin = _rango_mes(host.config, mes)
    with host.db_lock:
        rows = host.db.execute(
            f"SELECT started_at, played_ms, asset_id, title, artist, isrc, label, composer, publisher "
            f"FROM playlog WHERE {SONADA} AND started_at >= ? AND started_at < ? ORDER BY started_at, id",
            (ini, fin)).fetchall()
        albums = _albums(host.db, {r["asset_id"] for r in rows if r["asset_id"] is not None})
    tz = C.zona(host.config) or timezone(timedelta(hours=-5))
    obras = _agrupar(rows, albums)
    vacios = {clave: sum(1 for g in obras if not g[clave]) for clave, _ in VACIOS}
    return {"periodo": periodo, "sonadas": len(rows), "obras": obras,
            "crono": [_crono_fila(r, tz) for r in rows], "vacios": vacios}


# -- generación del .xlsx (OOXML mínimo, sin dependencia) --------------------------------------------------------------
_CONTENT_TYPES = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="xml" ContentType="application/xml"/>'
    '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
    '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
    '<Override PartName="/xl/worksheets/sheet2.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
    '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
    '</Types>')
_RELS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
    '</Relationships>')
_WORKBOOK = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
    'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>'
    '<sheet name="Resumen por obra" sheetId="1" r:id="rId1"/>'
    '<sheet name="Registro cronológico" sheetId="2" r:id="rId2"/>'
    '</sheets></workbook>')
_WORKBOOK_RELS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
    '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet2.xml"/>'
    '<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
    '</Relationships>')
_STYLES = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
    '<fonts count="1"><font><sz val="11"/><name val="Calibri"/></font></fonts>'
    '<fills count="1"><fill><patternFill patternType="none"/></fill></fills>'
    '<borders count="1"><border/></borders>'
    '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
    '<cellXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/></cellXfs>'
    '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>'
    '</styleSheet>')


def _esc(s: str) -> str:
    return _XML_INVALIDO.sub("", s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _col(i: int) -> str:
    """Índice de columna (0-based) a letra de Excel (0→A, 26→AA)."""
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def _celda(col: int, fila: int, valor) -> str:
    ref = f"{_col(col)}{fila}"
    if isinstance(valor, int) and not isinstance(valor, bool):
        return f'<c r="{ref}"><v>{valor}</v></c>'
    return f'<c r="{ref}" t="inlineStr"><is><t xml:space="preserve">{_esc(str(valor))}</t></is></c>'


def _hoja(columnas: list[str], filas: list[list]) -> str:
    out = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
           '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>']
    out.append('<row r="1">' + "".join(_celda(c, 1, h) for c, h in enumerate(columnas)) + '</row>')
    for n, fila in enumerate(filas, start=2):
        out.append(f'<row r="{n}">' + "".join(_celda(c, n, v) for c, v in enumerate(fila)) + '</row>')
    out.append('</sheetData></worksheet>')
    return "".join(out)


def construir_xlsx(resumen: list[list], crono: list[list]) -> bytes:
    """Paquete `.xlsx` de dos hojas en memoria. `resumen`/`crono`: filas (sin la cabecera, que sale de *_COLUMNS)."""
    partes = {
        "[Content_Types].xml": _CONTENT_TYPES,
        "_rels/.rels": _RELS,
        "xl/workbook.xml": _WORKBOOK,
        "xl/_rels/workbook.xml.rels": _WORKBOOK_RELS,
        "xl/styles.xml": _STYLES,
        "xl/worksheets/sheet1.xml": _hoja(RESUMEN_COLUMNS, resumen),
        "xl/worksheets/sheet2.xml": _hoja(CRONO_COLUMNS, crono),
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for nombre, contenido in partes.items():
            z.writestr(nombre, contenido)
    return buf.getvalue()


def _filas_resumen(obras: list[dict]) -> list[list]:
    return [[g["tema"], g["interprete"], g["productor"], g["compositor"], g["editorial"], g["isrc"], g["album"],
             g["sonadas"]] for g in obras]


def exportar(ctx: sdk.Context, mes: str | None, carpeta: str) -> dict:
    """Genera el `.xlsx` del mes en la carpeta elegida. `carpeta` es la ETIQUETA de una carpeta permitida (Música,
    Descargas, Escritorio o una agregada), que se traduce a su ruta real antes de validar. Devuelve {ruta, periodo, sonadas, obras}."""
    places = ctx._host.places()
    if not places:
        raise _Aviso(SIN_CARPETAS)
    etiqueta = carpeta.strip() if isinstance(carpeta, str) else ""
    ruta = next((p for label, p in places if label == etiqueta), None)
    if ruta is None:
        raise _Aviso(SIN_ETIQUETA)
    d = datos(ctx._host, mes)
    data = construir_xlsx(_filas_resumen(d["obras"]), d["crono"])
    p = ctx.safe_path(str(ruta), "dir")                   # defensa: la carpeta debe caer dentro de las permitidas
    dest = p / f"reporte-musical-{d['periodo']}.xlsx"     # nombre fijo y validado; sin texto del usuario en el nombre
    dest.write_bytes(data)
    return {"ruta": str(dest), "periodo": d["periodo"], "sonadas": d["sonadas"], "obras": len(d["obras"])}


# -- comandos ----------------------------------------------------------------------------------------------------------
def _aviso(ctx, aviso: str | None = None, listo: str | None = None, periodo: str | None = None) -> None:
    """Guarda el aviso o el «listo» del export, atado al mes al que se refiere (`periodo`): el panel solo lo muestra
    mientras ese mes sigue elegido, así un mensaje viejo no reaparece al volver al panel con otro mes."""
    ctx.set_state("produccion.rep_aviso", aviso)
    ctx.set_state("produccion.rep_listo", listo)
    ctx.set_state("produccion.rep_msg_mes", periodo)


def register(host: sdk.Host) -> None:
    def campo(ctx, **valores) -> None:
        """Recuerda el mes y la carpeta elegidos (el panel redibuja la vista previa del mes)."""
        if "mes" in valores:
            mes = valores["mes"]
            ctx.set_state("produccion.rep_mes", mes.strip() if isinstance(mes, str) else "")
        if "carpeta" in valores:
            car = valores["carpeta"]
            ctx.set_state("produccion.rep_carpeta", car if isinstance(car, str) else "")
        _aviso(ctx)

    def exportar_cmd(ctx) -> dict | None:
        cfg = ctx._host.config
        mes = _mes_efectivo(cfg, ctx.state.get("produccion.rep_mes"))
        carpeta = _carpeta_efectiva(ctx._host.places(), ctx.state.get("produccion.rep_carpeta"))
        try:
            res = exportar(ctx, mes, carpeta)
        except _Aviso as exc:                              # mensaje pensado para el usuario
            _aviso(ctx, aviso=str(exc), periodo=mes)
            raise ValueError(str(exc)) from None
        except Exception:  # noqa: BLE001 - nunca el texto técnico en pantalla
            sdk.log.exception("Producción: no se pudo exportar el reporte musical")
            _aviso(ctx, aviso=GENERICO, periodo=mes)
            raise ValueError(GENERICO) from None
        nombre = _mes_nombre(res["periodo"], cfg)
        _aviso(ctx, periodo=res["periodo"], listo=(
            f"Listo: reporte de {nombre} guardado. Es el reporte interno, no el formato oficial.\n"
            f"Archivo: {res['ruta']} ({res['obras']} obras, {res['sonadas']} sonadas)"))
        return res

    host.register_command("produccion.rep_campo", campo, risk="normal")
    host.register_command("produccion.rep_exportar", exportar_cmd, risk="archivos")


# -- panel -------------------------------------------------------------------------------------------------------------
class ReporteMusicalPanel(sdk.Editor):
    id, label, icon = "produccion.reporte_musical", "Reporte musical", "⬡"
    station = "produccion"

    def draw(self, ui: UI, ctx: sdk.Context) -> None:
        ui.label("Reporte musical del mes", "title")
        ui.label("Resumen mensual de la música que sonó, para tu control interno: un Excel con una hoja por obra y otra "
                 "cronológica. No es el formato oficial de ACINPRO ni de SAYCO; sirve de base para llenarlos. Antes de "
                 "exportar verás qué datos faltan.", "muted")
        cfg = ctx._host.config
        st = ctx.state
        places = ctx._host.places()
        mes_val = _mes_efectivo(cfg, st.get("produccion.rep_mes"))
        meses = _meses_recientes(cfg)
        if mes_val not in [o["value"] for o in meses]:                 # un mes elegido fuera de los últimos 12: se sigue viendo
            meses.insert(0, {"value": mes_val, "label": _mes_nombre(mes_val, cfg)})
        fields = [{"key": "mes", "label": "Mes", "kind": "select", "value": mes_val, "options": meses}]
        if places:
            fields.append({"key": "carpeta", "label": "Guardar en", "kind": "select",
                           "value": _carpeta_efectiva(places, st.get("produccion.rep_carpeta")),
                           "options": [lab for lab, _ in places]})
        ui.form("produccion.rep_campo", fields)
        if not places:
            ui.label(SIN_CARPETAS, "warn")
        try:
            d = datos(ctx._host, mes_val)
        except ValueError as exc:
            ui.label(str(exc), "warn")
            return
        except Exception:  # noqa: BLE001
            sdk.log.exception("Producción: no se pudo leer el reporte musical")
            ui.label("No se pudo leer el historial del mes. Vuelve a intentarlo; si sigue igual, avisa a quien "
                     "administra la plataforma.", "warn")
            return
        ui.separator()
        self._resumen(ui, d, _mes_nombre(mes_val, cfg), bool(places), st if st.get("produccion.rep_msg_mes") == mes_val else {})

    def _resumen(self, ui: UI, d: dict, nombre: str, hay_carpetas: bool, msg: dict) -> None:
        obras = d["obras"]
        ui.kv("Mes", nombre)
        ui.kv("Obras distintas", len(obras))
        ui.kv("Sonadas", d["sonadas"])
        ui.label("Sonada: cada vez que una canción terminó de sonar al aire.", "muted")
        if not obras:
            ui.label(f"No hay música registrada en {nombre}. Elige otro mes. Solo cuenta la música que ya sonó al aire.",
                     "muted")
            return
        self._completitud(ui, d["vacios"], len(obras))
        filas = sorted(                                                # las incompletas primero (orden estable: mantiene sonadas desc)
            [[g["tema"] or "—", g["interprete"] or "—", g["productor"] or "—", g["isrc"] or "—", _faltan(g), g["sonadas"]]
             for g in obras[:20]], key=lambda f: 0 if f[4] else 1)
        ui.table(["Tema", "Intérprete", "Productor fonográfico", "ISRC", "Faltan", "Sonadas"], filas, narrow_hide=[2, 3])
        if len(obras) > 20:
            ui.label(f"Se muestran las 20 más sonadas de {len(obras)}; el Excel las trae todas.", "muted")
        for linea in (msg.get("produccion.rep_aviso") or "").split("\n"):   # éxito/error justo encima del botón
            if linea:
                ui.label(linea, "warn")
        for linea in (msg.get("produccion.rep_listo") or "").split("\n"):
            if linea:
                ui.label(linea, "ok")
        if hay_carpetas:
            with ui.row():
                ui.button("Exportar a Excel", "produccion.rep_exportar")

    def _completitud(self, ui: UI, vacios: dict, total: int) -> None:
        faltos = [(etiqueta, vacios[clave]) for clave, etiqueta in VACIOS if vacios[clave]]
        if not faltos:
            ui.label(f"Las {total} obras tienen todos los campos completos.", "ok")
            return
        ui.label("Faltan datos en algunas obras. Puedes exportar igual; el Excel saldrá con esas celdas en blanco.", "warn")
        ui.table(["Campo", "Obras sin dato"], [[etiqueta, str(n)] for etiqueta, n in faltos])
        ui.label("Para completarlos, abre Programación › «Editar Metadatos» y corrige cada pieza.", "muted")
        ui.label("Lo que corrijas se verá en las próximas emisiones; este mes ya sonó con los datos de entonces.", "muted")
