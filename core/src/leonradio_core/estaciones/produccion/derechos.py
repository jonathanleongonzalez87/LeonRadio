"""Asistente «Derechos musicales» (B2a): entidad `tramite_derechos`, dueña Producción (la leen las demás).

Calca la forma de `facturas.py`/`inventario.py`: reutiliza validadores de `comercial.py` (`_vacio`, `hoy`, `zona`,
`fecha_corta`) y el patrón de avisos del panel, con estado propio (`produccion.der_*`) para no pisar los otros paneles.
Guía de producto, no asesoría legal: los pasos se siembran editables; el usuario anota el contacto en la nota (sin claves
ni enlaces fijos). El panel responde «¿en qué parte vamos?», «¿qué sigue?» y «¿qué está vencido o por vencer?».
Al marcar «hecho» el paso mensual se crea el del mes siguiente (idempotente, sin tareas de fondo). Los mensajes van con la
etiqueta del formulario, nunca con nombres de columna ni SQL. No toca `paneles.py` ni `comercial.py`.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from ... import entities, sdk
from ...uischema import UI
from . import comercial as C

SOCIEDADES = ("General", "ACINPRO", "SAYCO")
ESTADOS = {"pendiente": "Pendiente", "en_curso": "En curso", "hecho": "Hecho", "no_aplica": "No aplica"}
EST_POR_LABEL = {v: k for k, v in ESTADOS.items()}
POR_VENCER_DIAS = 7                                   # «por vencer»: fecha límite dentro de esta ventana

DER_CLAVES = ("sociedad", "clave", "titulo", "estado", "fecha_limite", "fecha_cumplimiento", "responsable", "nota",
              "evidencia")
DER_OBLIG = ("sociedad", "clave", "titulo")
DER_FECHAS = ("fecha_limite", "fecha_cumplimiento")
DER_ETIQUETA = {"sociedad": "sociedad", "clave": "clave", "titulo": "paso", "estado": "estado",
                "fecha_limite": "fecha límite", "fecha_cumplimiento": "fecha de cumplimiento",
                "responsable": "responsable", "nota": "nota", "evidencia": "evidencia"}
SIN_REGISTRO = "No se guardó: abre primero un paso con «Editar» o con «Nuevo paso»."

CLAVE_MENSUAL = "general_repetir_mensual"             # paso 11: al marcarlo «hecho» se crea el del mes siguiente

# Pasos de partida (§3 del plan): sembrados e idempotentes por su `clave`. OSA y los pasos que abarcan dos sociedades
# van como sociedad «General» (el enum solo tiene SAYCO/ACINPRO/General); el detalle va en el título.
PASOS_SEMILLA = (
    ("General", "general_ficha_legal",
     "Reunir la ficha legal de la emisora: razón social, NIT, licencia o concesión, distintivo, frecuencia o sitio web, "
     "ciudad, departamento y representante legal con C.C."),
    ("General", "general_emisiones_anteriores",
     "Inventariar las emisiones anteriores y decidir con asesoría cómo se regulariza el pasado (años sin licencia)."),
    ("ACINPRO", "acinpro_contacto_licencia",
     "Contactar el área de licenciamiento digital de ACINPRO: pedir la licencia de comunicación pública para emisora en "
     "línea, la planilla vigente y las tarifas."),
    ("SAYCO", "sayco_contacto_licencia",
     "Contactar a Derechos Digitales de SAYCO: pedir la licencia de uso digital y su formato de reporte."),
    ("General", "osa_autodeclaracion",
     "OSA: confirmar si aplica la autodeclaración para una emisora web."),
    ("General", "general_portales_usuario",
     "Registrar la emisora en los portales de planillas de ACINPRO y SAYCO y guardar el usuario (nunca la clave en el "
     "sistema)."),
    ("General", "general_catalogo",
     "Completar el catálogo de obras: intérprete, productor fonográfico, compositor e ISRC."),
    ("ACINPRO", "acinpro_primera_planilla",
     "Generar la primera planilla mensual de ACINPRO, revisarla, firmarla y enviarla; anotar el radicado."),
    ("SAYCO", "sayco_primera_planilla",
     "Generar el primer reporte de SAYCO con su formato y enviarlo; anotar el radicado."),
    ("General", "general_pago",
     "Pagar la tarifa liquidada y registrar el comprobante."),
    ("General", CLAVE_MENSUAL,
     "Repetir cada mes el reporte y el pago (al marcarlo «hecho», el sistema crea el recordatorio del mes siguiente)."),
)


def _fecha_der(v, etiqueta: str) -> date:
    """Como `inventario._fecha_adq` pero con la etiqueta que toque: acepta DD/MM/AAAA o AAAA-MM-DD, de 1970 a 2100."""
    if isinstance(v, str):
        m = C.FECHA_LOCAL.match(v.strip())
        iso = f"{m.group(3)}-{int(m.group(2)):02d}-{int(m.group(1)):02d}" if m else v.strip()
        if C.FECHA.match(iso):
            try:
                d = date.fromisoformat(iso)
            except ValueError:
                d = None
            if d is not None:
                if 1970 <= d.year <= 2100:
                    return d
                raise ValueError(f"«{etiqueta}» debe ser una fecha entre 1970 y 2100, por ejemplo 01/12/2026")
    raise ValueError(f"«{etiqueta}» debe ser una fecha, por ejemplo 01/12/2026")


def _primero_mes_siguiente(d: date) -> date:
    return date(d.year + 1, 1, 1) if d.month == 12 else date(d.year, d.month + 1, 1)


# -- preparar: valores de la API → columnas validadas ------------------------------------------------------------------
def preparar(actual: dict | None, valores: dict, parcial: bool = False) -> dict:
    """Valores de la API → columnas validadas. `actual` = fila guardada al editar.
    `parcial=True` (borrador del panel): solo el formato de lo que llega, sin obligatorios ni defaults."""
    for k in valores:
        if k not in DER_CLAVES:
            raise ValueError(f"«Trámite de derechos» no tiene el campo «{k}»")
    v = {k: (None if C._vacio(x) else x) for k, x in valores.items()}
    if not parcial:
        for k in DER_OBLIG:
            if (actual is None and v.get(k) is None) or (k in v and v[k] is None):
                raise ValueError(f"falta «{DER_ETIQUETA[k]}»")
    out = dict(v)
    if v.get("sociedad") is not None:
        soc = v["sociedad"].strip() if isinstance(v["sociedad"], str) else None
        if soc not in SOCIEDADES:
            raise ValueError("elige una sociedad de la lista")
        out["sociedad"] = soc
    if v.get("estado") is not None:
        est = v["estado"].strip().lower() if isinstance(v["estado"], str) else None
        if est not in ESTADOS:
            raise ValueError("elige un estado de la lista")
        out["estado"] = est
    for k in DER_FECHAS:
        if v.get(k) is not None:
            out[k] = _fecha_der(v[k], DER_ETIQUETA[k]).isoformat()
    if actual is None and not parcial:
        out.setdefault("estado", "pendiente")
    return out


# -- escritura -------------------------------------------------------------------------------------------------------
def _mensaje(exc: ValueError) -> ValueError:
    text = str(exc)
    if text.startswith("«Trámite de derechos» no tiene el campo"):
        return ValueError(text)
    for col, etiqueta in sorted(DER_ETIQUETA.items(), key=lambda kv: -len(kv[0])):
        text = text.replace(f"«{col}»", f"«{etiqueta}»")
    return ValueError(text)


def _seguro(fn):
    try:
        return fn()
    except ValueError as exc:
        raise _mensaje(exc) from None
    except (sqlite3.Error, OverflowError) as exc:
        sdk.log.warning("Producción: no se pudo guardar el trámite de derechos (%s)", type(exc).__name__)
        raise ValueError(C.INESPERADO) from None


def crear(host, valores: dict, who: str) -> int:
    return _seguro(lambda: host.entities.writer("produccion").create("tramite_derechos", preparar(None, valores),
                                                                     who=who))


def editar(host, id, valores: dict, who: str) -> None:
    def run() -> None:
        actual = host.entities.get("tramite_derechos", entities.check_id(id))
        if actual["archived"]:
            raise ValueError("el paso está archivado: restáuralo primero")
        limpio = preparar(actual, valores)
        if limpio:
            host.entities.writer("produccion").update("tramite_derechos", id, limpio, who=who)
        _recurrencia_mensual(host, id, who)
    _seguro(run)


def _recurrencia_mensual(host, id, who: str) -> None:
    """Al quedar «hecho» el paso mensual, crea el del mes siguiente. Idempotente: no duplica si ya existe el de ese mes."""
    fila = host.entities.get("tramite_derechos", id)
    if fila["clave"] != CLAVE_MENSUAL or fila["estado"] != "hecho":
        return
    ancla = date.fromisoformat(fila["fecha_limite"]) if fila["fecha_limite"] else C.hoy(C.zona(host.config))
    proximo = _primero_mes_siguiente(ancla).isoformat()
    ya = C.todas(host.entities, "tramite_derechos", where={"clave": CLAVE_MENSUAL}, include_archived=True)
    if any(r["fecha_limite"] == proximo for r in ya):
        return
    host.entities.writer("produccion").create(
        "tramite_derechos", {"sociedad": fila["sociedad"], "clave": CLAVE_MENSUAL, "titulo": fila["titulo"],
                             "estado": "pendiente", "fecha_limite": proximo}, who=who)


def archivar(host, id, who: str) -> None:
    _seguro(lambda: host.entities.writer("produccion").archive("tramite_derechos", entities.check_id(id), who=who))


def restaurar(host, id, who: str) -> None:
    _seguro(lambda: host.entities.writer("produccion").restore("tramite_derechos", entities.check_id(id), who=who))


def sembrar(host) -> None:
    """Siembra los pasos de partida (§3), idempotente por `clave`: correrla dos veces no duplica."""
    reg = host.entities
    with reg.transaction():
        w = reg.writer("produccion")
        for sociedad, clave, titulo in PASOS_SEMILLA:
            if reg.list("tramite_derechos", where={"clave": clave}, include_archived=True, limit=1)["total"]:
                continue
            w.create("tramite_derechos", {"sociedad": sociedad, "clave": clave, "titulo": titulo, "estado": "pendiente"},
                     who="sistema")


# -- estado del panel --------------------------------------------------------------------------------------------------
def avisar(ctx, aviso: str | None = None, listo: str | None = None) -> None:
    ctx.set_state("produccion.der_aviso", aviso)
    ctx.set_state("produccion.der_listo", listo)


def del_formulario(clave: str, raw):
    """Texto de un campo del panel → valor de la API (los select muestran etiquetas; las fechas van en DD/MM/AAAA)."""
    if not isinstance(raw, str):
        return raw
    if clave in ("sociedad", "estado") and raw.startswith("(elige"):
        return None
    texto = raw.strip()
    if not texto:
        return None
    if clave == "estado":
        return EST_POR_LABEL.get(texto, texto)
    if clave in DER_FECHAS:
        m = C.FECHA_LOCAL.match(texto)
        if m:
            try:
                return date(int(m.group(3)), int(m.group(2)), int(m.group(1))).isoformat()
            except ValueError:
                raise ValueError(f"«{DER_ETIQUETA[clave]}» debe ser una fecha, por ejemplo 01/12/2026") from None
    return texto


def _texto_del_campo(clave: str, raw) -> str:
    """Lo que se anota en el borrador es siempre texto (el panel lo dibuja tal cual)."""
    if isinstance(raw, str):
        return raw
    if raw is None:
        return ""
    raise ValueError(f"«{DER_ETIQUETA[clave]}» no es un valor válido")


def register(host: sdk.Host) -> None:
    reg = host.entities

    host.register_command("tramite_derechos.crear",
                          lambda ctx, **valores: crear(host, valores, ctx.principal), risk="datos")
    host.register_command("tramite_derechos.editar",
                          lambda ctx, id, **valores: editar(host, id, valores, ctx.principal), risk="datos")

    def archivar_cmd(ctx, id) -> None:
        try:
            archivar(host, id, ctx.principal)
        except ValueError as exc:
            avisar(ctx, aviso=f"No se pudo archivar: {exc}.")
            raise
        avisar(ctx, listo="Paso archivado. Puedes restaurarlo desde «Archivados».")
        ctx.set_state("produccion.der_sel", None)

    def restaurar_cmd(ctx, id) -> None:
        try:
            restaurar(host, id, ctx.principal)
        except ValueError as exc:
            avisar(ctx, aviso=f"No se pudo restaurar: {exc}.")
            raise
        avisar(ctx, listo="Paso restaurado. Vuelve a estar en «Activos».")
        ctx.set_state("produccion.der_sel", None)

    host.register_command("tramite_derechos.archivar", archivar_cmd, risk="datos")
    host.register_command("tramite_derechos.restaurar", restaurar_cmd, risk="datos")

    def ver(ctx, id=None, archivar=False) -> None:
        if id is not None:
            reg.get("tramite_derechos", entities.check_id(id))
        elif archivar:
            raise ValueError("elige qué archivar")
        sel = {"id": id}
        if id is None:
            sel["borrador"] = {}
        if archivar:
            sel["archivar"] = True
        ctx.set_state("produccion.der_sel", sel)
        avisar(ctx)

    def cerrar(ctx) -> None:
        ctx.set_state("produccion.der_sel", None)
        avisar(ctx)

    def campo(ctx, **valores) -> None:
        sel = ctx.state.get("produccion.der_sel")
        if not sel or sel.get("archivar"):
            avisar(ctx, aviso=SIN_REGISTRO)
            raise ValueError("elige primero qué editar")
        try:
            if sel["id"] is None:                       # borrador: se anota lo escrito (no se pierde) y se valida el formato
                preparar(None, {k: None for k in valores}, parcial=True)        # solo claves conocidas
                valores = {k: _texto_del_campo(k, raw) for k, raw in valores.items()}
                sel = {**sel, "borrador": {**sel["borrador"], **valores}}
                ctx.set_state("produccion.der_sel", sel)
                api = {k: del_formulario(k, raw) for k, raw in valores.items()}
                _seguro(lambda: preparar(None, api, parcial=True))
            else:
                api = {k: del_formulario(k, raw) for k, raw in valores.items()}
                editar(host, sel["id"], api, ctx.principal)
        except ValueError as exc:
            avisar(ctx, aviso=f"No se guardó: {_mensaje(exc)}.")
            raise
        avisar(ctx)

    def guardar(ctx) -> int:
        sel = ctx.state.get("produccion.der_sel")
        if not sel or sel.get("id") is not None or sel.get("archivar"):
            avisar(ctx, aviso=SIN_REGISTRO)
            raise ValueError("no hay nada nuevo que guardar")
        try:
            api = {k: del_formulario(k, raw) for k, raw in sel["borrador"].items()}
            nuevo = crear(host, api, ctx.principal)
        except ValueError as exc:
            avisar(ctx, aviso=f"No se guardó: {_mensaje(exc)}.")
            raise
        ctx.set_state("produccion.der_sel", {"id": nuevo})
        avisar(ctx, listo="Paso creado.")
        return nuevo

    def archivados(ctx, ver=None) -> None:
        avisar(ctx)
        actual = bool(ctx.state.get("produccion.der_archivados"))
        ctx.set_state("produccion.der_archivados", (not actual) if ver is None else bool(ver))
        ctx.set_state("produccion.der_sel", None)
        ctx.set_state("produccion.der_offset", 0)

    def pagina(ctx, offset) -> None:
        avisar(ctx)
        if isinstance(offset, bool) or not isinstance(offset, int):
            raise ValueError("la página no es válida")
        ctx.set_state("produccion.der_offset", max(0, min(offset, 2 ** 62)))

    for name, fn, risk in (("produccion.der_ver", ver, "normal"), ("produccion.der_cerrar", cerrar, "normal"),
                           ("produccion.der_campo", campo, "datos"), ("produccion.der_guardar", guardar, "datos"),
                           ("produccion.der_archivados", archivados, "normal"),
                           ("produccion.der_pagina", pagina, "normal")):
        host.register_command(name, fn, risk=risk)

    sembrar(host)                                          # pasos de partida (§3), idempotente


# -- panel -------------------------------------------------------------------------------------------------------------
POR_PAGINA = 50


def _texto(v) -> str:
    return "—" if v is None or v == "" else str(v)


def avance(pasos: list[dict]) -> tuple[int, int]:
    """(hechos, aplicables): «aplicables» excluye los «no aplica»; la base del % de regularización."""
    aplicables = [p for p in pasos if p["estado"] != "no_aplica"]
    hechos = [p for p in aplicables if p["estado"] == "hecho"]
    return len(hechos), len(aplicables)


def paso_siguiente(pasos: list[dict]) -> dict | None:
    """El primer paso por orden (id) que sigue pendiente o en curso."""
    return next((p for p in sorted(pasos, key=lambda r: r["id"]) if p["estado"] in ("pendiente", "en_curso")), None)


def vencimientos(pasos: list[dict], hoy: date) -> tuple[list[dict], list[dict]]:
    """(vencidos, por_vencer): pasos con fecha límite, no «hecho» ni «no aplica», vencidos o dentro de la ventana."""
    vencidos, por_vencer = [], []
    for p in sorted(pasos, key=lambda r: (r["fecha_limite"] or "", r["id"])):
        if p["estado"] in ("hecho", "no_aplica") or not p["fecha_limite"]:
            continue
        limite = date.fromisoformat(p["fecha_limite"])
        if limite < hoy:
            vencidos.append(p)
        elif (limite - hoy).days <= POR_VENCER_DIAS:
            por_vencer.append(p)
    return vencidos, por_vencer


class DerechosPanel(sdk.Editor):
    id, label, icon = "produccion.derechos", "Derechos musicales", "⬡"
    station = "produccion"

    def draw(self, ui: UI, ctx: sdk.Context) -> None:
        ui.label("Derechos musicales", "title")
        ui.label("La regularización de derechos ante SAYCO y ACINPRO, paso a paso: en qué parte vas, qué sigue y qué está "
                 "por vencer. Es una guía, no asesoría legal. Archivar no borra: el paso se puede restaurar.", "muted")
        try:
            pasos = C.todas(ctx.entities, "tramite_derechos", include_archived=True)
        except Exception:  # noqa: BLE001 - nunca el texto técnico en pantalla
            sdk.log.exception("Producción: no se pudo leer los derechos musicales")
            ui.label("No se pudo cargar los derechos musicales. Vuelve a intentarlo; si sigue igual, avisa a quien "
                     "administra la plataforma.", "warn")
            ui.button("Reintentar", "produccion.der_cerrar")
            return
        hoy = C.hoy(C.zona(ctx.config))
        st = ctx.state
        activos = [p for p in pasos if not p["archived"]]
        self._resumen(ui, activos, hoy)
        if st.get("produccion.der_aviso"):
            ui.label(st["produccion.der_aviso"], "warn")
        if st.get("produccion.der_listo"):
            ui.label(st["produccion.der_listo"], "ok")
        archivados = bool(st.get("produccion.der_archivados"))
        with ui.row():
            if not archivados:
                ui.button("Nuevo paso", "produccion.der_ver")
            ui.button("Activos", "produccion.der_archivados", {"ver": False}, size="sm", selected=not archivados)
            ui.button("Archivados", "produccion.der_archivados", {"ver": True}, size="sm", selected=archivados)
        sel = st.get("produccion.der_sel")
        if sel:
            self._seleccion(ui, pasos, sel)
        filas = [p for p in pasos if bool(p["archived"]) == archivados]
        if not filas:
            if archivados:
                ui.label("No hay pasos archivados.", "muted")
            else:
                ui.label("Aún no hay pasos.")
                ui.label("Crea el primero con «Nuevo paso».", "muted")
            return
        filas.sort(key=lambda p: p["id"])
        total = len(filas)
        offset = int(st.get("produccion.der_offset") or 0)
        if offset >= total:
            offset = max(0, (total - 1) // POR_PAGINA * POR_PAGINA)
        pagina = filas[offset:offset + POR_PAGINA]
        self._tabla(ui, pagina, hoy, archivados)
        if total > POR_PAGINA:
            ui.label(f"{offset + 1}–{offset + len(pagina)} de {total}", "muted")
            with ui.row():
                if offset > 0:
                    ui.button("Anteriores", "produccion.der_pagina", {"offset": max(0, offset - POR_PAGINA)}, size="sm")
                if offset + POR_PAGINA < total:
                    ui.button("Siguientes", "produccion.der_pagina", {"offset": offset + POR_PAGINA}, size="sm")
        else:
            ui.label(f"{total} paso{'s' if total != 1 else ''}", "muted")

    # -- resumen: % de avance, paso siguiente y vencimientos -----------------------------------------------------------
    def _resumen(self, ui: UI, activos: list[dict], hoy: date) -> None:
        hechos, aplicables = avance(activos)
        pct = (hechos / aplicables) if aplicables else 0.0
        ui.progress(pct, f"{round(pct * 100)}% · {hechos} de {aplicables} pasos" if aplicables
                    else "Aún no hay pasos aplicables")
        siguiente = paso_siguiente(activos)
        if siguiente is not None:
            ui.label(f"Sigue: {siguiente['sociedad']} · {siguiente['titulo']}", "accent")
        elif aplicables:
            ui.label("¡Todos los pasos aplicables están hechos!", "ok")
        vencidos, por_vencer = vencimientos(activos, hoy)
        for p in vencidos:
            ui.label(f"Vencido ({C.fecha_corta(p['fecha_limite'])}): {p['sociedad']} · {p['titulo']}", "warn")
        for p in por_vencer:
            ui.label(f"Por vencer ({C.fecha_corta(p['fecha_limite'])}): {p['sociedad']} · {p['titulo']}", "warn")
        ui.separator()

    @staticmethod
    def _acciones(p: dict, archivados: bool):
        if archivados:
            return UI.actions(("Restaurar", "tramite_derechos.restaurar", {"id": p["id"]}))
        return UI.actions(("Editar", "produccion.der_ver", {"id": p["id"]}),
                          ("Archivar", "produccion.der_ver", {"id": p["id"], "archivar": True}))

    def _tabla(self, ui: UI, filas: list[dict], hoy: date, archivados: bool) -> None:
        rows = []
        for p in filas:
            vencido = (p["estado"] not in ("hecho", "no_aplica") and p["fecha_limite"]
                       and date.fromisoformat(p["fecha_limite"]) < hoy)
            estado = "Vencido" if vencido else ESTADOS.get(p["estado"], "—")
            rows.append([p["titulo"], p["sociedad"], estado,
                         C.fecha_corta(p["fecha_limite"]) if p["fecha_limite"] else "—", _texto(p["responsable"]),
                         self._acciones(p, archivados)])
        ui.table(["Paso", "Sociedad", "Estado", "Fecha límite", "Responsable", "Acciones"], rows, narrow_hide=[1, 4])

    # -- bloque superior: edición, borrador o confirmación de archivar -------------------------------------------------
    def _seleccion(self, ui: UI, pasos: list[dict], sel: dict) -> None:
        fila = None
        if sel.get("id") is not None:
            fila = next((p for p in pasos if p["id"] == sel["id"]), None)
            if fila is None:
                return
        if sel.get("archivar"):
            self._confirmar(ui, fila)
            return
        borrador = sel.get("borrador") if fila is None else None
        ui.label("Nuevo paso" if fila is None else fila["titulo"], "title")
        valores = ({k: x if isinstance(x, str) else "" for k, x in borrador.items()} if borrador is not None
                   else self._valores(fila))
        ui.form("produccion.der_campo", self._campos(valores))
        ui.label("Rellena los campos y pulsa «Guardar»." if borrador is not None
                 else "Los cambios se guardan al salir de cada campo. Cambiar el estado registra quién y cuándo.", "muted")
        with ui.row():
            if borrador is not None:
                ui.button("Guardar", "produccion.der_guardar")
                ui.button("Cancelar", "produccion.der_cerrar")
            else:
                ui.button("Cerrar", "produccion.der_cerrar")

    def _confirmar(self, ui: UI, fila: dict) -> None:
        ui.label("¿Archivar este paso?", "title")
        ui.label(fila["titulo"])
        ui.label("Dejará de aparecer en la lista. No se borra nada: puedes restaurarlo desde «Archivados».")
        with ui.row():
            ui.button("Archivar", "tramite_derechos.archivar", {"id": fila["id"]})
            ui.button("Cancelar", "produccion.der_cerrar")

    @staticmethod
    def _valores(fila: dict) -> dict:
        return {"sociedad": fila["sociedad"], "clave": fila["clave"], "titulo": fila["titulo"],
                "estado": ESTADOS.get(fila["estado"], ""),
                "fecha_limite": C.fecha_corta(fila["fecha_limite"]) if fila["fecha_limite"] else "",
                "fecha_cumplimiento": C.fecha_corta(fila["fecha_cumplimiento"]) if fila["fecha_cumplimiento"] else "",
                "responsable": fila["responsable"] or "", "nota": fila["nota"] or "",
                "evidencia": fila["evidencia"] or ""}

    def _campos(self, v: dict) -> list[dict]:
        return [{"key": "sociedad", "label": "Sociedad", "kind": "select",
                 "value": v.get("sociedad") or "(elige una sociedad)", "options": ["(elige una sociedad)", *SOCIEDADES]},
                {"key": "clave", "label": "Clave", "kind": "text", "value": v.get("clave", ""),
                 "placeholder": "Corta, por ejemplo acinpro_primera_planilla"},
                {"key": "titulo", "label": "Paso", "kind": "text", "value": v.get("titulo", ""),
                 "placeholder": "Qué hay que hacer"},
                {"key": "estado", "label": "Estado", "kind": "select", "value": v.get("estado") or "Pendiente",
                 "options": [*ESTADOS.values()]},
                {"key": "fecha_limite", "label": "Fecha límite", "kind": "date", "value": v.get("fecha_limite", ""),
                 "placeholder": "Opcional, DD/MM/AAAA"},
                {"key": "fecha_cumplimiento", "label": "Fecha de cumplimiento", "kind": "date",
                 "value": v.get("fecha_cumplimiento", ""), "placeholder": "Opcional, DD/MM/AAAA"},
                {"key": "responsable", "label": "Responsable", "kind": "text", "value": v.get("responsable", ""),
                 "placeholder": "Opcional. Área o rol, sin datos personales"},
                {"key": "evidencia", "label": "Evidencia", "kind": "text", "value": v.get("evidencia", ""),
                 "placeholder": "Opcional. Número de radicado, factura o enlace"},
                {"key": "nota", "label": "Nota", "kind": "text", "value": v.get("nota", ""),
                 "placeholder": "Opcional. Contacto del trámite; nunca una clave de portal"}]
