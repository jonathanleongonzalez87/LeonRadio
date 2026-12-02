"""Inventario de equipos de estudio (B1a): entidad Equipo, dueña Producción.

Calca la forma de `comercial.py`, pero para una sola entidad: reutiliza sus validadores (`_valor`, `_vacio`, `_fecha`) y
el patrón de avisos del panel, con estado propio (`produccion.inv_*`) para no pisar «Comercial». Los mensajes van con la
etiqueta del formulario, nunca con nombres de columna ni SQL. No toca `paneles.py` (convivencia con A6b).
"""

from __future__ import annotations

import sqlite3
from datetime import date

from ... import entities, sdk
from ...uischema import UI
from . import comercial as C

CLAVES = ("nombre", "categoria", "ubicacion", "estado", "marca", "modelo", "serie", "fecha_adquisicion",
          "valor_cop", "notas")
ETIQUETA = {"nombre": "nombre", "nombre_norm": "nombre", "categoria": "categoría", "ubicacion": "ubicación",
            "estado": "estado", "marca": "marca", "modelo": "modelo", "serie": "serie",
            "fecha_adquisicion": "fecha de adquisición", "valor_cop": "valor", "notas": "notas"}
CATEGORIAS = {"microfono": "Micrófono", "consola": "Consola", "computador": "Computador", "audifonos": "Audífonos",
              "reproduccion": "Reproducción", "cableado": "Cableado", "transmision": "Transmisión",
              "mobiliario": "Mobiliario", "otro": "Otro"}
ESTADOS = {"operativo": "Operativo", "en_mantenimiento": "En mantenimiento", "averiado": "Averiado",
           "de_baja": "De baja"}
CAT_POR_LABEL = {v: k for k, v in CATEGORIAS.items()}
EST_POR_LABEL = {v: k for k, v in ESTADOS.items()}
SIN_REGISTRO = "No se guardó: abre primero un equipo con «Editar» o con «Nuevo equipo»."


def _fecha_adq(v) -> date:
    """Como `comercial._fecha` pero para equipos viejos: acepta desde 1970 (DD/MM/AAAA o AAAA-MM-DD)."""
    etiqueta = "fecha de adquisición"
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


# -- preparar: valores de la API → columnas validadas ------------------------------------------------------------------
def preparar(reg, actual: dict | None, valores: dict, parcial: bool = False) -> dict:
    """Valores de la API → columnas validadas. `actual` = fila guardada al editar.
    `parcial=True` (borrador del panel): solo el formato de lo que llega, sin el obligatorio."""
    for k in valores:
        if k not in CLAVES:
            raise ValueError(f"«Equipo» no tiene el campo «{k}»")
    v = {k: (None if C._vacio(x) else x) for k, x in valores.items()}
    if not parcial and ((actual is None and v.get("nombre") is None) or ("nombre" in v and v["nombre"] is None)):
        raise ValueError("falta «nombre»")
    out = dict(v)
    nombre = v.get("nombre")
    if isinstance(nombre, str):
        otros = reg.list("equipo", where={"nombre_norm": entities.norm(nombre)}, include_archived=True, limit=1)["items"]
        if otros and (actual is None or otros[0]["id"] != actual["id"]):
            raise ValueError("ya existe un equipo con ese nombre (revisa también «Archivados»)")
    if v.get("categoria") is not None:
        cat = v["categoria"].strip().lower() if isinstance(v["categoria"], str) else None
        if cat not in CATEGORIAS:
            raise ValueError("elige una categoría de la lista")
        out["categoria"] = cat
    if v.get("estado") is not None:
        est = v["estado"].strip().lower() if isinstance(v["estado"], str) else None
        if est not in ESTADOS:
            raise ValueError("elige un estado de la lista")
        out["estado"] = est
    if v.get("fecha_adquisicion") is not None:
        out["fecha_adquisicion"] = _fecha_adq(v["fecha_adquisicion"]).isoformat()
    if v.get("valor_cop") is not None:
        out["valor_cop"] = C._valor(v["valor_cop"])
    return out


# -- escritura -------------------------------------------------------------------------------------------------------
def _mensaje(exc: ValueError) -> ValueError:
    text = str(exc)
    if text.startswith("«Equipo» no tiene el campo"):
        return ValueError(text)
    if text == "ya existe un registro igual":
        return ValueError("ya existe un equipo con ese nombre (revisa también «Archivados»)")
    for col, etiqueta in sorted(ETIQUETA.items(), key=lambda kv: -len(kv[0])):
        text = text.replace(f"«{col}»", f"«{etiqueta}»")
    return ValueError(text)


def _seguro(fn):
    try:
        return fn()
    except ValueError as exc:
        raise _mensaje(exc) from None
    except (sqlite3.Error, OverflowError) as exc:
        sdk.log.warning("Producción: no se pudo guardar el equipo (%s)", type(exc).__name__)
        raise ValueError(C.INESPERADO) from None


def crear(host, valores: dict, who: str) -> int:
    return _seguro(lambda: host.entities.writer("produccion").create("equipo", preparar(host.entities, None, valores),
                                                                     who=who))


def editar(host, id, valores: dict, who: str) -> None:
    def run() -> None:
        actual = host.entities.get("equipo", entities.check_id(id))
        if actual["archived"]:
            raise ValueError("el equipo está archivado: restáuralo primero")
        limpio = preparar(host.entities, actual, valores)
        if limpio:
            host.entities.writer("produccion").update("equipo", id, limpio, who=who)
    _seguro(run)


def archivar(host, id, who: str) -> None:
    _seguro(lambda: host.entities.writer("produccion").archive("equipo", entities.check_id(id), who=who))


def restaurar(host, id, who: str) -> None:
    _seguro(lambda: host.entities.writer("produccion").restore("equipo", entities.check_id(id), who=who))


# -- estado del panel --------------------------------------------------------------------------------------------------
def avisar(ctx, aviso: str | None = None, listo: str | None = None) -> None:
    ctx.set_state("produccion.inv_aviso", aviso)
    ctx.set_state("produccion.inv_listo", listo)


def del_formulario(clave: str, raw):
    """Texto de un campo del panel → valor de la API (los select muestran nombres; las fechas van en DD/MM/AAAA)."""
    if not isinstance(raw, str):
        return raw
    if raw.startswith("(elige"):
        return None
    texto = raw.strip()
    if not texto:
        return None
    if clave == "categoria":
        return CAT_POR_LABEL.get(texto, texto)
    if clave == "estado":
        return EST_POR_LABEL.get(texto, texto)
    if clave == "fecha_adquisicion":
        m = C.FECHA_LOCAL.match(texto)
        if m:
            try:
                return date(int(m.group(3)), int(m.group(2)), int(m.group(1))).isoformat()
            except ValueError:
                raise ValueError("«fecha de adquisición» debe ser una fecha, por ejemplo 01/12/2026") from None
    return texto


def register(host: sdk.Host) -> None:
    reg = host.entities

    host.register_command("equipo.crear", lambda ctx, **valores: crear(host, valores, ctx.principal), risk="datos")
    host.register_command("equipo.editar", lambda ctx, id, **valores: editar(host, id, valores, ctx.principal),
                          risk="datos")

    def archivar_cmd(ctx, id) -> None:
        try:
            archivar(host, id, ctx.principal)
        except ValueError as exc:
            avisar(ctx, aviso=f"No se pudo archivar: {exc}.")
            raise
        avisar(ctx, listo=f"«{reg.get('equipo', id)['nombre']}» archivado. Puedes restaurarlo desde «Archivados».")
        ctx.set_state("produccion.inv_sel", None)

    def restaurar_cmd(ctx, id) -> None:
        try:
            restaurar(host, id, ctx.principal)
        except ValueError as exc:
            avisar(ctx, aviso=f"No se pudo restaurar: {exc}.")
            raise
        avisar(ctx, listo=f"«{reg.get('equipo', id)['nombre']}» restaurado. Vuelve a estar en «Activos».")
        ctx.set_state("produccion.inv_sel", None)

    host.register_command("equipo.archivar", archivar_cmd, risk="datos")
    host.register_command("equipo.restaurar", restaurar_cmd, risk="datos")

    def ver(ctx, id=None, archivar=False) -> None:
        if id is not None:
            reg.get("equipo", entities.check_id(id))
        elif archivar:
            raise ValueError("elige qué archivar")
        sel = {"id": id}
        if id is None:
            sel["borrador"] = {}
        if archivar:
            sel["archivar"] = True
        ctx.set_state("produccion.inv_sel", sel)
        avisar(ctx)

    def cerrar(ctx) -> None:
        ctx.set_state("produccion.inv_sel", None)
        avisar(ctx)

    def campo(ctx, **valores) -> None:
        sel = ctx.state.get("produccion.inv_sel")
        if not sel or sel.get("archivar"):
            avisar(ctx, aviso=SIN_REGISTRO)
            raise ValueError("elige primero qué editar")
        try:
            if sel["id"] is None:                       # borrador: se anota lo escrito (no se pierde) y se valida el formato
                preparar(reg, None, {k: None for k in valores}, parcial=True)   # solo claves conocidas
                valores = {k: _texto_del_campo(k, raw) for k, raw in valores.items()}
                sel = {**sel, "borrador": {**sel["borrador"], **valores}}
                ctx.set_state("produccion.inv_sel", sel)
                api = {k: del_formulario(k, raw) for k, raw in valores.items()}
                _seguro(lambda: preparar(reg, None, api, parcial=True))
            else:
                api = {k: del_formulario(k, raw) for k, raw in valores.items()}
                editar(host, sel["id"], api, ctx.principal)
        except ValueError as exc:
            avisar(ctx, aviso=f"No se guardó: {_mensaje(exc)}.")
            raise
        avisar(ctx)

    def guardar(ctx) -> int:
        sel = ctx.state.get("produccion.inv_sel")
        if not sel or sel.get("id") is not None or sel.get("archivar"):
            avisar(ctx, aviso=SIN_REGISTRO)
            raise ValueError("no hay nada nuevo que guardar")
        try:
            api = {k: del_formulario(k, raw) for k, raw in sel["borrador"].items()}
            nuevo = crear(host, api, ctx.principal)
        except ValueError as exc:
            avisar(ctx, aviso=f"No se guardó: {_mensaje(exc)}.")
            raise
        ctx.set_state("produccion.inv_sel", {"id": nuevo})
        avisar(ctx, listo=f"«{reg.get('equipo', nuevo)['nombre']}» creado.")
        return nuevo

    def archivados(ctx, ver=None) -> None:
        avisar(ctx)
        actual = bool(ctx.state.get("produccion.inv_archivados"))
        ctx.set_state("produccion.inv_archivados", (not actual) if ver is None else bool(ver))
        ctx.set_state("produccion.inv_sel", None)
        ctx.set_state("produccion.inv_offset", 0)

    def pagina(ctx, offset) -> None:
        avisar(ctx)
        if isinstance(offset, bool) or not isinstance(offset, int):
            raise ValueError("la página no es válida")
        ctx.set_state("produccion.inv_offset", max(0, min(offset, 2 ** 62)))

    for name, fn, risk in (("produccion.inv_ver", ver, "normal"), ("produccion.inv_cerrar", cerrar, "normal"),
                           ("produccion.inv_campo", campo, "datos"), ("produccion.inv_guardar", guardar, "datos"),
                           ("produccion.inv_archivados", archivados, "normal"), ("produccion.inv_pagina", pagina, "normal")):
        host.register_command(name, fn, risk=risk)


def _texto_del_campo(clave: str, raw) -> str:
    """Lo que se anota en el borrador es siempre texto (el panel lo dibuja tal cual)."""
    if isinstance(raw, str):
        return raw
    if raw is None:
        return ""
    raise ValueError(f"«{ETIQUETA[clave]}» no es un valor válido")


# -- panel -------------------------------------------------------------------------------------------------------------
POR_PAGINA = 50


def _pesos(v) -> str:
    return "—" if v is None else "$ " + f"{v:,}".replace(",", ".")


def _texto(v) -> str:
    return "—" if v is None or v == "" else str(v)


class InventarioPanel(sdk.Editor):
    id, label, icon = "produccion.inventario", "Inventario", "▤"
    station = "produccion"

    def draw(self, ui: UI, ctx: sdk.Context) -> None:
        ui.label("Inventario", "title")
        ui.label("Los equipos de la emisora: qué hay, de qué tipo, dónde están y en qué estado. "
                 "Archivar no borra: el equipo se puede restaurar.", "muted")
        try:
            equipos = C.todas(ctx.entities, "equipo", include_archived=True)
        except Exception:  # noqa: BLE001 - nunca el texto técnico en pantalla
            sdk.log.exception("Producción: no se pudo leer el inventario")
            ui.label("No se pudo cargar el inventario. Vuelve a intentarlo; si sigue igual, avisa a quien administra la "
                     "plataforma.", "warn")
            ui.button("Reintentar", "produccion.inv_cerrar")
            return
        with ui.tabs("produccion.inventario") as t:
            with t.tab("Equipos"):
                self._equipos(ui, ctx, equipos)

    def _equipos(self, ui: UI, ctx: sdk.Context, equipos: list[dict]) -> None:
        st = ctx.state
        if st.get("produccion.inv_aviso"):
            ui.label(st["produccion.inv_aviso"], "warn")
        if st.get("produccion.inv_listo"):
            ui.label(st["produccion.inv_listo"], "ok")
        archivados = bool(st.get("produccion.inv_archivados"))
        with ui.row():
            if not archivados:
                ui.button("Nuevo equipo", "produccion.inv_ver")
            ui.button("Activos", "produccion.inv_archivados", {"ver": False}, size="sm", selected=not archivados)
            ui.button("Archivados", "produccion.inv_archivados", {"ver": True}, size="sm", selected=archivados)
        sel = st.get("produccion.inv_sel")
        if sel:
            self._seleccion(ui, equipos, sel)
        filas = [r for r in equipos if bool(r["archived"]) == archivados]
        if not filas:
            if archivados:
                ui.label("No hay equipos archivados.", "muted")
            else:
                ui.label("Aún no hay equipos.")
                ui.label("Crea el primero con «Nuevo equipo».", "muted")
                n = len(equipos)
                if n:
                    ui.label(f"Hay {n} archivado{'s' if n != 1 else ''}; míral{'os' if n != 1 else 'o'} en «Archivados».",
                             "muted")
            return
        filas.sort(key=lambda r: (entities.norm(r["nombre"]), r["id"]))
        total = len(filas)
        offset = int(st.get("produccion.inv_offset") or 0)
        if offset >= total:
            offset = max(0, (total - 1) // POR_PAGINA * POR_PAGINA)
        pagina = filas[offset:offset + POR_PAGINA]
        self._tabla(ui, pagina, archivados)
        if total > POR_PAGINA:
            ui.label(f"{offset + 1}–{offset + len(pagina)} de {total}", "muted")
            with ui.row():
                if offset > 0:
                    ui.button("Anteriores", "produccion.inv_pagina", {"offset": max(0, offset - POR_PAGINA)}, size="sm")
                if offset + POR_PAGINA < total:
                    ui.button("Siguientes", "produccion.inv_pagina", {"offset": offset + POR_PAGINA}, size="sm")
        else:
            ui.label(f"{total} equipo{'s' if total != 1 else ''}", "muted")

    @staticmethod
    def _acciones(r: dict, archivados: bool):
        if archivados:
            return UI.actions(("Restaurar", "equipo.restaurar", {"id": r["id"]}))
        return UI.actions(("Editar", "produccion.inv_ver", {"id": r["id"]}),
                          ("Archivar", "produccion.inv_ver", {"id": r["id"], "archivar": True}))

    def _tabla(self, ui: UI, filas: list[dict], archivados: bool) -> None:
        rows = [[r["nombre"], CATEGORIAS.get(r["categoria"], "—"), _texto(r["ubicacion"]),
                 ESTADOS.get(r["estado"], "—"), _pesos(r["valor_cop"]), self._acciones(r, archivados)] for r in filas]
        ui.table(["Nombre", "Categoría", "Ubicación", "Estado", "Valor (COP)", "Acciones"], rows, narrow_hide=[2, 4])

    # -- bloque superior: edición, borrador o confirmación de archivar --------------------------------------------------
    def _seleccion(self, ui: UI, equipos: list[dict], sel: dict) -> None:
        fila = None
        if sel.get("id") is not None:
            fila = next((r for r in equipos if r["id"] == sel["id"]), None)
            if fila is None:
                return
        if sel.get("archivar"):
            self._confirmar(ui, fila)
            return
        borrador = sel.get("borrador") if fila is None else None
        ui.label("Nuevo equipo" if fila is None else fila["nombre"], "title")
        valores = ({k: x if isinstance(x, str) else "" for k, x in borrador.items()} if borrador is not None
                   else self._valores(fila))
        ui.form("produccion.inv_campo", self._campos(valores))
        ui.label("Rellena los campos y pulsa «Guardar»." if borrador is not None
                 else "Los cambios se guardan al salir de cada campo.", "muted")
        with ui.row():
            if borrador is not None:
                ui.button("Guardar", "produccion.inv_guardar")
                ui.button("Cancelar", "produccion.inv_cerrar")
            else:
                ui.button("Cerrar", "produccion.inv_cerrar")

    def _confirmar(self, ui: UI, fila: dict) -> None:
        ui.label(f"¿Archivar «{fila['nombre']}»?", "title")
        ui.label("Dejará de aparecer en la lista de equipos. No se borra nada: puedes restaurarlo "
                 "desde «Archivados».")
        with ui.row():
            ui.button("Archivar", "equipo.archivar", {"id": fila["id"]})
            ui.button("Cancelar", "produccion.inv_cerrar")

    @staticmethod
    def _valores(fila: dict) -> dict:
        return {"nombre": fila["nombre"],
                "categoria": CATEGORIAS.get(fila["categoria"], ""), "ubicacion": fila["ubicacion"] or "",
                "estado": ESTADOS.get(fila["estado"], ""), "marca": fila["marca"] or "", "modelo": fila["modelo"] or "",
                "serie": fila["serie"] or "",
                "fecha_adquisicion": C.fecha_corta(fila["fecha_adquisicion"]) if fila["fecha_adquisicion"] else "",
                "valor_cop": "" if fila["valor_cop"] is None else f"{fila['valor_cop']:,}".replace(",", "."),
                "notas": fila["notas"] or ""}

    def _campos(self, v: dict) -> list[dict]:
        return [{"key": "nombre", "label": "Nombre", "kind": "text", "value": v.get("nombre", ""),
                 "placeholder": "Por ejemplo Micrófono Estudio A"},
                {"key": "categoria", "label": "Categoría", "kind": "select",
                 "value": v.get("categoria") or "(elige una categoría)",
                 "options": ["(elige una categoría)", *CATEGORIAS.values()]},
                {"key": "ubicacion", "label": "Ubicación", "kind": "text", "value": v.get("ubicacion", ""),
                 "placeholder": "Opcional, por ejemplo Estudio A"},
                {"key": "estado", "label": "Estado", "kind": "select", "value": v.get("estado") or "(elige un estado)",
                 "options": ["(elige un estado)", *ESTADOS.values()]},
                {"key": "marca", "label": "Marca", "kind": "text", "value": v.get("marca", ""), "placeholder": "Opcional"},
                {"key": "modelo", "label": "Modelo", "kind": "text", "value": v.get("modelo", ""), "placeholder": "Opcional"},
                {"key": "serie", "label": "N.º de serie", "kind": "text", "value": v.get("serie", ""),
                 "placeholder": "Opcional"},
                {"key": "fecha_adquisicion", "label": "Fecha de adquisición", "kind": "text",
                 "value": v.get("fecha_adquisicion", ""), "placeholder": "Opcional, DD/MM/AAAA"},
                {"key": "valor_cop", "label": "Valor (COP)", "kind": "text", "value": v.get("valor_cop", ""),
                 "placeholder": "Opcional, por ejemplo 1.500.000"},
                {"key": "notas", "label": "Notas", "kind": "text", "value": v.get("notas", ""),
                 "placeholder": "Opcional. Sin datos personales"}]
