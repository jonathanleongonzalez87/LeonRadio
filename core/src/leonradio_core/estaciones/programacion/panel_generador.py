"""Panel «Generar cola» (A4b): elegir día, hora y cantidad de horas, ver la propuesta y agregarla al final de la Emisión.

Selects y botones, más dos campos de minutos (texto: así un campo vacío no se guarda como 0) de «Reglas de repetición» (el redibujado espera mientras se escribe en un campo). Lee solo de `ctx.state`: el resumen que deja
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


def _desglose(real: float, reservado: float, planeado: float) -> str:
    """«Música y piezas 48:10 + tanda reservada 12:00 = 60:10 de 60:00» (sin la parte reservada si no hay)."""
    if not reservado:
        return f"{_mmss(real)} de {_mmss(planeado)} planeados"
    return f"Música y piezas {_mmss(real)} + tiempo reservado {_mmss(reservado)} = {_mmss(real + reservado)} de {_mmss(planeado)}"


def _select(clave: str, etiqueta: str, valor: str, opciones: list) -> dict:
    return {"key": clave, "label": etiqueta, "kind": "select", "value": valor, "options": opciones}


class GeneradorPanel(sdk.Editor):
    id, label, icon = "programacion.generador", "Generar cola", "≡"
    station = "programacion"

    def draw(self, ui: UI, ctx: sdk.Context) -> None:
        host = ctx._host
        ui.label("GENERAR COLA", "accent")
        prop = ctx.state.get("generador.propuesta")
        ui.label("Vista previa: todavía no se agregó nada. Al pulsar «Agregar al final de Emisión» se suma después de lo que ya espera en la lista."
                 if prop else "Solo propone: no suena nada hasta que la agregues, y se suma al final de lo que ya está en la lista.", "muted")
        try:
            dias = generador.dias(host)
            b = generador.borrador_de(host)
        except Exception:  # noqa: BLE001 - un fallo de lectura no tumba el panel ni muestra texto técnico
            sdk.log.exception("el panel «Generar cola» no pudo leer sus datos")
            ui.label("No se pudo leer la parrilla. Vuelve a abrir el panel; si sigue igual, avisa a quien administra.", "warn")
            return
        ui.form("generador.campo", [
            _select("dia", "Día", b["dia"], [{"label": etiqueta, "value": iso} for iso, etiqueta in dias]),
            _select("hora", "Desde las", b["hora"], HORAS),
            _select("horas", "Cuántas horas", str(b["horas"]), [{"label": str(n), "value": str(n)} for n in range(1, generador.MAX_HORAS + 1)])])
        ui.label("Reglas de repetición", "title")
        r = generador.reglas_de(host)
        ui.form("generador.reglas", [
            {"key": "cancion_min", "label": "Canción: minutos sin repetir", "kind": "text", "value": r["cancion_min"]},
            {"key": "artista_min", "label": "Artista: minutos sin repetir", "kind": "text", "value": r["artista_min"]}])
        ui.label(f"Una canción no vuelve a sonar hasta pasados {r['cancion_min']} min y un artista, hasta pasados {r['artista_min']} min. "
                 "Con 0 no hay restricción. Se guarda al salir del campo y rige desde la próxima propuesta.", "muted")
        if not prop and ctx.state.get("generador.ultimo"):
            ui.label(ctx.state["generador.ultimo"], "muted")
        with ui.row():
            ui.button("Proponer de nuevo" if prop else "Proponer", "generador.proponer")
            if prop:
                ui.button("Descartar", "generador.descartar", size="sm")
                if prop["ficheros"]:
                    ui.button("Agregar al final de Emisión", "generador.cargar", selected=True)
        if not prop:
            ui.label("Elige el día y la hora y pulsa «Proponer»; verás la lista antes de agregar nada.", "muted")
            return
        ahora = generador._ts()
        minutos = max(0, int((ahora - prop["generado"]) // 60))
        dia = next((et for iso, et in dias if iso == prop["inicio"][:10]), prop["inicio"][:10])
        ui.label(f"Propuesta para {dia}, de {prop['inicio'][11:16]} a {prop['fin'][11:16]} · generada hace {minutos} min", "normal")
        ui.label("Si cambias el día o la hora, pulsa «Proponer de nuevo» para actualizarla.", "muted")
        ui.label(f"Total propuesto {_desglose(prop['real_s'], prop['reservado_s'], prop['planeado_s'])} · {prop['ficheros']} elementos", "normal")
        n = len(prop["avisos"])
        for aviso in prop["avisos"][:MAX_AVISOS]:
            ui.label(f"Aviso: {aviso}", "warn")
        if n > MAX_AVISOS:
            ui.label(f"…y {n - MAX_AVISOS} {'aviso' if n - MAX_AVISOS == 1 else 'avisos'} más", "muted")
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
                dif = h["real_s"] + h["reservado_s"] - h["planeado_s"]
                falta = f"faltan {_mmss(dif)}" if dif < 0 else f"sobran {_mmss(dif)}"
                ui.label(f"Propuesto {_desglose(h['real_s'], h['reservado_s'], h['planeado_s'])} · {falta}" if dif else
                         f"Propuesto {_desglose(h['real_s'], h['reservado_s'], h['planeado_s'])}",
                         "warn" if abs(dif) > UMBRAL * h["planeado_s"] else "muted")
