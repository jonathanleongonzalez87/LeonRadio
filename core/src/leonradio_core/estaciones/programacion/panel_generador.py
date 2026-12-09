"""Panel «Generar cola» (A4b): elegir día, hora y cantidad de horas, ver la propuesta y agregarla al final de la Emisión.

Solo selects y botones (sin campos de texto: el panel se redibuja seguido). Lee solo de `ctx.state`: el resumen que deja
`generador.proponer`, que no trae rutas ni claves de archivo.
"""

from __future__ import annotations

from ... import sdk
from ...uischema import UI
from . import generador

HORAS = [f"{h:02d}:00" for h in range(24)]
UMBRAL = generador.UMBRAL
MAX_AVISOS = 8                                       # los avisos de más se resumen: la lista debe quedar a la vista


def _mmss(s: float) -> str:
    s = int(round(abs(s)))
    return f"{s // 60}:{s % 60:02d}"


def _select(clave: str, etiqueta: str, valor: str, opciones: list) -> dict:
    return {"key": clave, "label": etiqueta, "kind": "select", "value": valor, "options": opciones}


class GeneradorPanel(sdk.Editor):
    id, label, icon = "programacion.generador", "Generar cola", "≡"
    station = "programacion"

    def draw(self, ui: UI, ctx: sdk.Context) -> None:
        host = ctx._host
        ui.label("GENERAR COLA", "accent")
        ui.label("Solo propone: no suena nada hasta que la agregues, y se suma al final de lo que ya está en la lista.", "muted")
        try:
            dias = generador.dias(host)
            b = generador.borrador_de(host)
        except Exception:  # noqa: BLE001 - un fallo de lectura no tumba el panel ni muestra texto técnico
            sdk.log.exception("el panel «Generar cola» no pudo leer sus datos")
            ui.label("No se pudo leer la parrilla. Vuelve a abrir el panel; si sigue igual, avisa a quien administra.", "warn")
            return
        ui.form("generador.campo", [
            _select("dia", "Día", b["dia"], [{"label": etiqueta, "value": iso} for iso, etiqueta in dias]),
            _select("hora", "Hora", b["hora"], HORAS),
            _select("horas", "Horas", str(b["horas"]), [{"label": str(n), "value": str(n)} for n in range(1, generador.MAX_HORAS + 1)])])
        prop = ctx.state.get("generador.propuesta")
        with ui.row():
            ui.button("Otra propuesta" if prop else "Proponer", "generador.proponer")
            if prop:
                ui.button("Descartar", "generador.descartar", size="sm")
                if prop["ficheros"]:
                    ui.button("Agregar al final de Emisión", "generador.cargar", selected=True)
        if not prop:
            ui.label("Elige el día y la hora y pulsa «Proponer»; verás la lista antes de agregar nada.", "muted")
            return
        for aviso in prop["avisos"][:MAX_AVISOS]:
            ui.label(aviso, "warn")
        if len(prop["avisos"]) > MAX_AVISOS:
            ui.label(f"…y {len(prop['avisos']) - MAX_AVISOS} avisos más", "muted")
        for h in prop["horas"]:
            titulo = h["inicio"][11:16]
            nombres = [x for x in (h["celda"].get("programa"), h["celda"].get("reloj")) if x]
            ui.label(f"{titulo} · {' · '.join(nombres)}" if nombres else titulo, "title")
            if h["filas"]:
                ui.table(["Hora/Espacio", "Tipo", "Título", "Artista", "Duración"],
                         [[f"{f['hora']} · {f['espacio']}", f["tipo"],
                           f["titulo"] if f["en_cola"] else f"{f['titulo']} (no entra en la cola)", f["artista"],
                           _mmss(f["duracion_s"]) if f["duracion_s"] else "—"] for f in h["filas"]], narrow_hide=[3])
            if h["planeado_s"]:
                dif = h["real_s"] - h["planeado_s"]
                signo = "−" if dif < 0 else "+"
                ui.label(f"Propuesto {_mmss(h['real_s'])} de {_mmss(h['planeado_s'])} ({signo}{_mmss(dif)})",
                         "warn" if abs(dif) > UMBRAL * h["planeado_s"] else "muted")
        ui.label(f"Total propuesto {_mmss(prop['real_s'])} de {_mmss(prop['planeado_s'])} · {prop['ficheros']} ficheros", "title")
