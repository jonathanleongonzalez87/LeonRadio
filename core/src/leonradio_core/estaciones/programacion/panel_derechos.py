"""Panel «Derechos» (A3b): qué tan completos están sello, compositor, editorial e ISRC, y qué piezas conviene corregir primero.

Solo lectura salvo «Editar» (abre los derechos de UNA pieza dentro del mismo panel) y el relleno desde las etiquetas. Se dibuja en
cada sondeo del área, así que las cifras salen de `derechos.completitud_cacheada` (una por mes y versión de los datos) y el avance
del relleno se lee del estado (memoria). Nunca muestra rutas ni hashes.
"""

from __future__ import annotations

from ... import sdk
from ...uischema import UI
from . import derechos
from .derechos import COMPLETABLES

MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre")
ETIQUETAS = {"label": "Sello discográfico", "composer": "Compositor o autor", "publisher": "Editorial", "isrc": "ISRC"}
CORTAS = {"label": "sello", "composer": "compositor", "publisher": "editorial", "isrc": "ISRC"}
MSG_OFF = "Aún no hay música en la biblioteca. Agrega una carpeta de música y vuelve aquí."


def _n(n: int) -> str:
    return f"{int(n):,}".replace(",", ".")


def _plural(n: int, uno: str, varios: str) -> str:
    return f"{_n(n)} {uno if n == 1 else varios}"


def _pct(n: int, total: int) -> int:
    """Entero para mostrar: nunca «0 %» si hay algo ni «100 %» si falta algo."""
    if not total:
        return 0
    p = round(100 * n / total)
    if n > 0 and p == 0:
        return 1
    if n < total and p == 100:
        return 99
    return p


def _mes_texto(mes: str) -> str:
    return f"{MESES[int(mes[5:7]) - 1]} de {mes[:4]}"


def _opciones_mes(actual: str, elegido: str) -> list[dict]:
    """Los últimos 12 meses (el mes en curso primero); si el elegido es más viejo, se agrega para no mostrar el selector en blanco."""
    y, m = int(actual[:4]), int(actual[5:7])
    meses = []
    for i in range(12):
        yy, mm = divmod(y * 12 + (m - 1) - i, 12)
        meses.append(f"{yy:04d}-{mm + 1:02d}")
    if elegido not in meses:
        meses.append(elegido)
    return [{"label": _mes_texto(v), "value": v} for v in meses]


def _barras(ui: UI, bloque: dict, total: int) -> None:
    with ui.column("der-barras"):                      # el estilo de «cifra pegada a su barra» es solo de este panel
        for c in COMPLETABLES:
            n = bloque["campos"][c]
            p = _pct(n, total)
            ui.progress(p / 100, f"{ETIQUETAS[c]}: {_n(n)} de {_n(total)} · {p} %")


def _relleno(ui: UI, est) -> None:
    ui.separator()
    ui.label("RELLENAR DESDE LAS ETIQUETAS DE LOS ARCHIVOS", "accent")
    ui.label("Lee las etiquetas de tus archivos y completa solo los datos que están vacíos. No cambia lo que ya escribiste.", "muted")
    if est and est.get("corriendo"):
        hechas, total = int(est.get("hechas") or 0), int(est.get("total") or 0)
        ui.label("Vista previa: no se cambia nada." if est.get("dry_run") else "Rellenando…", "muted")
        if total:
            ui.progress(hechas / total, f"Revisando las etiquetas… {_n(hechas)} de {_n(total)}")
        else:
            ui.progress(0, "Preparando…")
        ui.button("Cancelar", "derechos.cancelar_relleno", size="sm")
        return
    if est and est.get("error"):
        ui.label("No se pudo completar el relleno. Vuelve a intentarlo.", "warn")
        ui.button("Volver a intentar", "derechos.rellenar_desde_etiquetas", {"dry_run": True})
        return
    if est:
        _relleno_resultado(ui, est)
        return
    ui.label("Aviso: si tu música está en OneDrive, los archivos que están solo en la nube se van a descargar. "
             "Puede tardar y usar espacio en este equipo.", "muted")
    ui.button("Ver qué se rellenaría", "derechos.rellenar_desde_etiquetas", {"dry_run": True})


def _relleno_resultado(ui: UI, est: dict) -> None:
    real, n = not est.get("dry_run"), int(est.get("rellenadas") or 0)
    omitidas = int(est.get("omitidas") or 0)
    if est.get("cancelado"):
        ui.label(f"Cancelado. Se revisaron {_plural(int(est.get('revisadas') or 0), 'pieza', 'piezas')}.", "normal")
        if real:
            ui.label("Lo rellenado hasta ahora se conserva.", "muted")
    elif real:
        ui.label(f"Listo: se {'rellenó' if n == 1 else 'rellenaron'} {_plural(n, 'pieza', 'piezas')}.", "ok")
    elif n:
        campos = [f"{CORTAS[c]} {_n(est['campos'][c])}" for c in COMPLETABLES if est.get("campos", {}).get(c)]
        ui.label(f"Se {'rellenaría' if n == 1 else 'rellenarían'} {_plural(n, 'pieza', 'piezas')}: {', '.join(campos)}.", "normal")
    else:
        ui.label("Las etiquetas no traen datos nuevos. No hay nada que rellenar.", "normal")
    if omitidas:
        ui.label(f"Omitidas: {_plural(omitidas, 'archivo', 'archivos')} que no se pudieron leer.", "muted")
    with ui.row():
        if not real and n and not est.get("cancelado"):
            ui.button(f"Rellenar {_plural(n, 'pieza', 'piezas')}", "derechos.rellenar_desde_etiquetas", {"dry_run": False}, selected=True)
        ui.button("Volver", "derechos.descartar_relleno", size="sm")


class DerechosPanel(sdk.Editor):
    id, label, icon, station = "programacion.derechos", "Derechos", "◈", "programacion"

    def draw(self, ui: UI, ctx: sdk.Context) -> None:
        host = ctx._host
        sel = ctx.state.get("programacion.derechos_sel")
        if sel is not None:
            return self._pieza(ui, host, ctx, sel)
        ui.label("DERECHOS", "accent")
        with ui.row():
            ui.label("Qué tan completos están los datos que piden ACINPRO y SAYCO.", "muted")
            ui.button("Actualizar cifras", "derechos.actualizar", size="sm")
        try:
            actual = derechos._rango_mes(host, None)[0]
            elegido = ctx.state.get("programacion.derechos_mes") or actual
            ui.form("derechos.elegir_mes", [{"key": "mes", "label": "Mes", "kind": "select", "value": elegido,
                                             "options": _opciones_mes(actual, elegido)}])
            datos = derechos.completitud_cacheada(host, elegido)
        except ValueError:
            ui.label("Ese mes no es válido. Elige otro de la lista.", "warn")
            return
        except Exception:  # noqa: BLE001 - un fallo de lectura no tumba el panel ni muestra texto técnico
            sdk.log.exception("el panel «Derechos» no pudo calcular las cifras")
            ui.label("No se pudieron calcular las cifras. Inténtalo de nuevo.", "warn")
            return
        total = datos["biblioteca"]["total"]
        if not total:
            ui.label(MSG_OFF, "muted")
            return
        mes = datos["mes"]
        ui.separator()
        ui.label(f"BIBLIOTECA · {_plural(total, 'pieza', 'piezas')} de música", "accent")
        _barras(ui, datos["biblioteca"], total)
        ui.separator()
        if not mes["sonadas"]:
            ui.label(f"Aún no hay emisiones en {_mes_texto(mes['periodo'])}.", "muted")
        else:
            ui.label(f"LO EMITIDO EN {_mes_texto(mes['periodo']).upper()} · {_plural(mes['sonadas'], 'emisión', 'emisiones')} "
                     f"de {_plural(mes['obras'], 'pieza distinta', 'piezas distintas')}", "accent")
            ui.label("Cuenta cada vez que sonó una pieza, con los datos que tenía en ese momento.", "muted")
            _barras(ui, mes, mes["sonadas"])
            ui.separator()
            ui.label("MÁS SONADAS CON DATOS FALTANTES", "accent")
            if datos["faltantes"]:
                filas = [[f"{f['titulo']} — {f['artista']}" if f["artista"] else f["titulo"], f["sonadas"],
                          "Falta: " + ", ".join(CORTAS[c] for c in f["faltan"]),
                          UI.actions(("Editar", "derechos.elegir", {"asset_id": f["id"]}))] for f in datos["faltantes"]]
                ui.table(["Pieza", "Sonó", "Falta", ""], filas, wrap=[0, 2])
            else:
                ui.label("No hay piezas sonadas con datos faltantes en este mes.", "ok")
            ui.label("Al corregir una pieza sube el porcentaje de la biblioteca. Las emisiones ya registradas conservan lo que tenían "
                     "cuando sonaron.", "muted")
        _relleno(ui, ctx.state.get("programacion.derechos_relleno"))

    def _pieza(self, ui: UI, host: sdk.Host, ctx: sdk.Context, sel) -> None:
        volver = ("← Volver al resumen", "derechos.elegir", {"asset_id": None})
        p = derechos.leer(host, sel)
        if p is None:
            ui.label("Esta pieza ya no está disponible.", "warn")
            ui.button(*volver, size="sm")
            return
        ui.button(*volver, size="sm")
        ui.custom("meta-editor", asset_id=sel, version=int(ctx.state.get("programacion.derechos_ver") or 0), solo_derechos=True,
                  pieza=f"{p['titulo']} — {p['artista']}" if p["artista"] else p["titulo"],
                  derechos={c: p[c] for c in derechos.CAMPOS})
