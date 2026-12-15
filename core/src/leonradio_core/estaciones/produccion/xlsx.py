"""Builder OOXML genérico de N hojas (común de Producción), sin dependencia nueva: `.xlsx` a mano con `zipfile`.

Copia la escritura de celda y el saneo de XML ya probados en `reporte_musical` (B2b): el texto va como `inlineStr` (nunca
como fórmula, aunque empiece por «=»), los enteros como número (`<v>`), y se quitan los caracteres de control que XML 1.0
no admite —incluidos ￾/￿— que generaban un «.xlsx dañado». Las partes (content-types, workbook, rels) se arman según el
número de hojas. B2b sigue con su propio builder de 2 hojas fijas (ya mergeado y probado); migrarlo aquí es deuda, no este PR.
"""

from __future__ import annotations

import io
import re
import zipfile
from typing import NamedTuple


class Sheet(NamedTuple):
    nombre: str                 # nombre visible de la pestaña
    columnas: list[str]         # cabecera (fila 1)
    filas: list[list]           # datos (una lista por fila; enteros van como número, lo demás como texto)


# Caracteres de control inválidos en XML 1.0 incluso escapados (ver B2b): se quitan solo al exportar, la base no cambia.
_XML_INVALIDO = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]")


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


def _content_types(n: int) -> str:
    overrides = "".join(
        f'<Override PartName="/xl/worksheets/sheet{i}.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        for i in range(1, n + 1))
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            + overrides +
            '<Override PartName="/xl/styles.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
            '</Types>')


_RELS = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
         '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
         '<Relationship Id="rId1" '
         'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
         'Target="xl/workbook.xml"/></Relationships>')


def _workbook(nombres: list[str]) -> str:
    sheets = "".join(f'<sheet name="{_esc(nom)}" sheetId="{i}" r:id="rId{i}"/>'
                     for i, nom in enumerate(nombres, start=1))
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>'
            + sheets + '</sheets></workbook>')


def _workbook_rels(n: int) -> str:
    hojas = "".join(
        f'<Relationship Id="rId{i}" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
        f'Target="worksheets/sheet{i}.xml"/>' for i in range(1, n + 1))
    estilos = (f'<Relationship Id="rId{n + 1}" '
               'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" '
               'Target="styles.xml"/>')
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            + hojas + estilos + '</Relationships>')


_STYLES = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
           '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
           '<fonts count="1"><font><sz val="11"/><name val="Calibri"/></font></fonts>'
           '<fills count="1"><fill><patternFill patternType="none"/></fill></fills>'
           '<borders count="1"><border/></borders>'
           '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
           '<cellXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/></cellXfs>'
           '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>'
           '</styleSheet>')


def build(sheets: list[Sheet]) -> bytes:
    """Paquete `.xlsx` en memoria con una pestaña por `Sheet` (al menos una). Filas sin la cabecera (sale de `columnas`)."""
    if not sheets:
        raise ValueError("un .xlsx necesita al menos una hoja")
    n = len(sheets)
    partes = {
        "[Content_Types].xml": _content_types(n),
        "_rels/.rels": _RELS,
        "xl/workbook.xml": _workbook([s.nombre for s in sheets]),
        "xl/_rels/workbook.xml.rels": _workbook_rels(n),
        "xl/styles.xml": _STYLES,
    }
    for i, s in enumerate(sheets, start=1):
        partes[f"xl/worksheets/sheet{i}.xml"] = _hoja(s.columnas, s.filas)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for nombre, contenido in partes.items():
            z.writestr(nombre, contenido)
    return buf.getvalue()
