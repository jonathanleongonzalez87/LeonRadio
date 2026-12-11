"""Facturas ya emitidas, ligadas a un contrato (B1d): entidad Factura, dueña Producción.

Calca la forma de `inventario.py`/`cotizaciones.py`: reutiliza los validadores de `comercial.py` (`_valor`, `_vacio`, `_fila`,
`hoy`, `zona`, `fecha_corta`) y el patrón de avisos del panel, con estado propio (`produccion.fac_*`) para no pisar
«Comercial», «Inventario» ni «Cotizaciones». Registra facturas que RRC ya emitió en su contable externo: sin emitir, sin
DIAN, sin PDF. El cliente se deriva del contrato (por id, nunca se copia). «Vencida» se deriva al dibujar, no se guarda.
Los mensajes van con la etiqueta del formulario, nunca con nombres de columna ni SQL. No toca `paneles.py` ni `comercial.py`.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from ... import entities, sdk
from ...uischema import UI
from . import comercial as C

ESTADOS_PAGO = {"pendiente": "Pendiente", "pagada": "Pagada"}
EST_POR_LABEL = {v: k for k, v in ESTADOS_PAGO.items()}

FAC_CLAVES = ("numero", "contrato_id", "fecha_emision", "fecha_vencimiento", "fecha_pago", "valor_cop",
              "estado_pago", "notas")
FAC_OBLIG = ("numero", "contrato_id", "fecha_emision", "valor_cop")
FAC_ETIQUETA = {"numero": "número", "numero_norm": "número", "contrato_id": "contrato",
                "fecha_emision": "fecha de emisión", "fecha_vencimiento": "fecha de vencimiento",
                "fecha_pago": "fecha de pago", "valor_cop": "valor", "estado_pago": "estado de pago", "notas": "notas"}
FAC_FALTA = {"contrato_id": "falta elegir el contrato"}
FAC_FECHAS = ("fecha_emision", "fecha_vencimiento", "fecha_pago")
SIN_REGISTRO = "No se guardó: abre primero una factura con «Editar» o con «Nueva factura»."


def _fecha_fac(v, etiqueta: str) -> date:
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


# -- preparar: valores de la API → columnas validadas ------------------------------------------------------------------
def preparar(reg, actual: dict | None, valores: dict, parcial: bool = False) -> dict:
    """Valores de la API → columnas validadas. `actual` = fila guardada al editar.
    `parcial=True` (borrador del panel): solo el formato de lo que llega, sin obligatorios ni defaults."""
    for k in valores:
        if k not in FAC_CLAVES:
            raise ValueError(f"«Factura» no tiene el campo «{k}»")
    v = {k: (None if C._vacio(x) else x) for k, x in valores.items()}
    if not parcial:
        for k in FAC_OBLIG:
            if (actual is None and v.get(k) is None) or (k in v and v[k] is None):
                raise ValueError(FAC_FALTA.get(k, f"falta «{FAC_ETIQUETA[k]}»"))
    out = dict(v)
    numero = v.get("numero")
    if isinstance(numero, str):
        otros = reg.list("factura", where={"numero_norm": entities.norm(numero)}, include_archived=True,
                         limit=1)["items"]
        if otros and (actual is None or otros[0]["id"] != actual["id"]):
            raise ValueError("ya existe una factura con ese número")
    if v.get("contrato_id") is not None:
        contrato = C._fila(reg, "contrato", v["contrato_id"], "elige un contrato de la lista")
        if contrato["archived"]:
            raise ValueError("elige un contrato activo")
        out["contrato_id"] = contrato["id"]
    for k in FAC_FECHAS:
        if v.get(k) is not None:
            out[k] = _fecha_fac(v[k], FAC_ETIQUETA[k]).isoformat()
    if not parcial and set(FAC_FECHAS) & set(v):   # vencimiento y pago nunca antes de la emisión (como A6a/B1c)
        em = out.get("fecha_emision") if "fecha_emision" in v else (actual or {}).get("fecha_emision")
        for k in ("fecha_vencimiento", "fecha_pago"):
            x = out.get(k) if k in v else (actual or {}).get(k)
            if em and x and date.fromisoformat(x) < date.fromisoformat(em):
                texto = f"«{FAC_ETIQUETA[k]}» no puede ser anterior a «{FAC_ETIQUETA['fecha_emision']}»"
                if actual is not None and not {"fecha_emision", k} <= set(v):   # en edición llega una sola fecha
                    texto += ". Cambia primero la otra fecha"
                raise ValueError(texto)
    if v.get("valor_cop") is not None:
        out["valor_cop"] = C._valor(v["valor_cop"])
    if v.get("estado_pago") is not None:
        est = v["estado_pago"].strip().lower() if isinstance(v["estado_pago"], str) else None
        if est not in ESTADOS_PAGO:
            raise ValueError("elige un estado de la lista")
        out["estado_pago"] = est
    if actual is None and not parcial:
        out.setdefault("estado_pago", "pendiente")
    return out


# -- escritura -------------------------------------------------------------------------------------------------------
def _mensaje(exc: ValueError) -> ValueError:
    text = str(exc)
    if text.startswith("«Factura» no tiene el campo"):
        return ValueError(text)
    if text == "ya existe un registro igual":
        return ValueError("ya existe una factura con ese número")
    for col, etiqueta in sorted(FAC_ETIQUETA.items(), key=lambda kv: -len(kv[0])):
        text = text.replace(f"«{col}»", f"«{etiqueta}»")
    return ValueError(text)


def _seguro(fn):
    try:
        return fn()
    except ValueError as exc:
        raise _mensaje(exc) from None
    except (sqlite3.Error, OverflowError) as exc:
        sdk.log.warning("Producción: no se pudo guardar la factura (%s)", type(exc).__name__)
        raise ValueError(C.INESPERADO) from None


def crear(host, valores: dict, who: str) -> int:
    return _seguro(lambda: host.entities.writer("produccion").create("factura", preparar(host.entities, None, valores),
                                                                     who=who))


def editar(host, id, valores: dict, who: str) -> None:
    def run() -> None:
        actual = host.entities.get("factura", entities.check_id(id))
        if actual["archived"]:
            raise ValueError("la factura está archivada: restáurala primero")
        limpio = preparar(host.entities, actual, valores)
        if limpio:
            host.entities.writer("produccion").update("factura", id, limpio, who=who)
    _seguro(run)


def archivar(host, id, who: str) -> None:
    _seguro(lambda: host.entities.writer("produccion").archive("factura", entities.check_id(id), who=who))


def restaurar(host, id, who: str) -> None:
    _seguro(lambda: host.entities.writer("produccion").restore("factura", entities.check_id(id), who=who))


# -- estado del panel --------------------------------------------------------------------------------------------------
def avisar(ctx, aviso: str | None = None, listo: str | None = None) -> None:
    ctx.set_state("produccion.fac_aviso", aviso)
    ctx.set_state("produccion.fac_listo", listo)


def del_formulario(reg, clave: str, raw):
    """Texto de un campo del panel → valor de la API (el select de contrato da «código · cliente»; las fechas en DD/MM/AAAA)."""
    if not isinstance(raw, str):
        return raw
    if clave in ("contrato_id", "estado_pago") and raw.startswith("(elige"):
        return None
    texto = raw.strip()
    if not texto:
        return None
    if clave == "contrato_id":
        if texto.endswith(" (archivado)"):
            raise ValueError("ese contrato está archivado: elige uno activo")
        codigo = texto.split(" · ")[0].strip().upper()
        hallado = reg.list("contrato", where={"codigo": codigo}, limit=1)["items"]   # solo activos
        if not hallado:
            raise ValueError("elige un contrato de la lista")
        return hallado[0]["id"]
    if clave == "estado_pago":
        return EST_POR_LABEL.get(texto, texto)
    if clave in FAC_FECHAS:
        m = C.FECHA_LOCAL.match(texto)
        if m:
            try:
                return date(int(m.group(3)), int(m.group(2)), int(m.group(1))).isoformat()
            except ValueError:
                raise ValueError(f"«{FAC_ETIQUETA[clave]}» debe ser una fecha, por ejemplo 01/12/2026") from None
    return texto


def _texto_del_campo(clave: str, raw) -> str:
    """Lo que se anota en el borrador es siempre texto (el panel lo dibuja tal cual)."""
    if isinstance(raw, str):
        return raw
    if raw is None:
        return ""
    raise ValueError(f"«{FAC_ETIQUETA[clave]}» no es un valor válido")


def register(host: sdk.Host) -> None:
    reg = host.entities

    host.register_command("factura.crear", lambda ctx, **valores: crear(host, valores, ctx.principal), risk="datos")
    host.register_command("factura.editar",
                          lambda ctx, id, **valores: editar(host, id, valores, ctx.principal), risk="datos")

    def archivar_cmd(ctx, id) -> None:
        try:
            archivar(host, id, ctx.principal)
        except ValueError as exc:
            avisar(ctx, aviso=f"No se pudo archivar: {exc}.")
            raise
        avisar(ctx, listo=f"Factura {reg.get('factura', id)['numero']} archivada. "
                          "Puedes restaurarla desde «Archivados».")
        ctx.set_state("produccion.fac_sel", None)

    def restaurar_cmd(ctx, id) -> None:
        try:
            restaurar(host, id, ctx.principal)
        except ValueError as exc:
            avisar(ctx, aviso=f"No se pudo restaurar: {exc}.")
            raise
        avisar(ctx, listo=f"Factura {reg.get('factura', id)['numero']} restaurada. Vuelve a estar en «Activos».")
        ctx.set_state("produccion.fac_sel", None)

    host.register_command("factura.archivar", archivar_cmd, risk="datos")
    host.register_command("factura.restaurar", restaurar_cmd, risk="datos")

    def ver(ctx, id=None, archivar=False) -> None:
        if id is not None:
            reg.get("factura", entities.check_id(id))
        elif archivar:
            raise ValueError("elige qué archivar")
        sel = {"id": id}
        if id is None:
            sel["borrador"] = {}
        if archivar:
            sel["archivar"] = True
        ctx.set_state("produccion.fac_sel", sel)
        avisar(ctx)

    def cerrar(ctx) -> None:
        ctx.set_state("produccion.fac_sel", None)
        avisar(ctx)

    def campo(ctx, **valores) -> None:
        sel = ctx.state.get("produccion.fac_sel")
        if not sel or sel.get("archivar"):
            avisar(ctx, aviso=SIN_REGISTRO)
            raise ValueError("elige primero qué editar")
        try:
            if sel["id"] is None:                       # borrador: se anota lo escrito (no se pierde) y se valida el formato
                preparar(reg, None, {k: None for k in valores}, parcial=True)   # solo claves conocidas
                valores = {k: _texto_del_campo(k, raw) for k, raw in valores.items()}
                sel = {**sel, "borrador": {**sel["borrador"], **valores}}
                ctx.set_state("produccion.fac_sel", sel)
                api = {k: del_formulario(reg, k, raw) for k, raw in valores.items()}
                _seguro(lambda: preparar(reg, None, api, parcial=True))
            else:
                api = {k: del_formulario(reg, k, raw) for k, raw in valores.items()}
                editar(host, sel["id"], api, ctx.principal)
        except ValueError as exc:
            avisar(ctx, aviso=f"No se guardó: {_mensaje(exc)}.")
            raise
        avisar(ctx)

    def guardar(ctx) -> int:
        sel = ctx.state.get("produccion.fac_sel")
        if not sel or sel.get("id") is not None or sel.get("archivar"):
            avisar(ctx, aviso=SIN_REGISTRO)
            raise ValueError("no hay nada nuevo que guardar")
        try:
            api = {k: del_formulario(reg, k, raw) for k, raw in sel["borrador"].items()}
            nuevo = crear(host, api, ctx.principal)
        except ValueError as exc:
            avisar(ctx, aviso=f"No se guardó: {_mensaje(exc)}.")
            raise
        ctx.set_state("produccion.fac_sel", {"id": nuevo})
        avisar(ctx, listo=f"Factura {reg.get('factura', nuevo)['numero']} creada.")
        return nuevo

    def archivados(ctx, ver=None) -> None:
        avisar(ctx)
        actual = bool(ctx.state.get("produccion.fac_archivados"))
        ctx.set_state("produccion.fac_archivados", (not actual) if ver is None else bool(ver))
        ctx.set_state("produccion.fac_sel", None)
        ctx.set_state("produccion.fac_offset", 0)

    def pagina(ctx, offset) -> None:
        avisar(ctx)
        if isinstance(offset, bool) or not isinstance(offset, int):
            raise ValueError("la página no es válida")
        ctx.set_state("produccion.fac_offset", max(0, min(offset, 2 ** 62)))

    for name, fn, risk in (("produccion.fac_ver", ver, "normal"), ("produccion.fac_cerrar", cerrar, "normal"),
                           ("produccion.fac_campo", campo, "datos"), ("produccion.fac_guardar", guardar, "datos"),
                           ("produccion.fac_archivados", archivados, "normal"),
                           ("produccion.fac_pagina", pagina, "normal")):
        host.register_command(name, fn, risk=risk)


# -- panel -------------------------------------------------------------------------------------------------------------
POR_PAGINA = 50


def _pesos(v) -> str:
    return "—" if v is None else "$ " + f"{v:,}".replace(",", ".")


def _texto(v) -> str:
    return "—" if v is None or v == "" else str(v)


def _estado_fac(f: dict, hoy: date) -> str:
    """«Vencida» se deriva al dibujar: pendiente con «fecha de vencimiento» pasada. No se guarda ni hay tarea automática."""
    if f["estado_pago"] == "pendiente" and f["fecha_vencimiento"] and date.fromisoformat(f["fecha_vencimiento"]) < hoy:
        return "Vencida"
    return ESTADOS_PAGO.get(f["estado_pago"], "—")


def _con_valor(opciones: list[str], valor, sufijo: str) -> list[str]:
    """Si lo guardado ya no está entre las opciones (archivado), se agrega al final para no mostrar un select vacío."""
    if not isinstance(valor, str):
        return opciones
    if valor and valor not in opciones:
        opciones.append(valor if valor.endswith(")") else f"{valor} ({sufijo})")
    return opciones


def _codigo_cliente(con: dict, cli_por_id: dict) -> str:
    cli = cli_por_id.get(con["cliente_id"])
    return f"{con['codigo']} · {cli['nombre'] if cli else '—'}"


class FacturasPanel(sdk.Editor):
    id, label, icon = "produccion.facturas", "Facturas", "▧"
    station = "produccion"

    def draw(self, ui: UI, ctx: sdk.Context) -> None:
        ui.label("Facturas", "title")
        ui.label("Facturas que ya emitiste en tu programa contable, ligadas a un contrato: número, valor y estado "
                 "de pago. "
                 "Archivar no borra: la factura se puede restaurar.", "muted")
        try:
            facturas = C.todas(ctx.entities, "factura", include_archived=True)
            contratos = C.todas(ctx.entities, "contrato", include_archived=True)
            clientes = C.todas(ctx.entities, "cliente", include_archived=True)
        except Exception:  # noqa: BLE001 - nunca el texto técnico en pantalla
            sdk.log.exception("Producción: no se pudo leer las facturas")
            ui.label("No se pudo cargar las facturas. Vuelve a intentarlo; si sigue igual, avisa a quien administra "
                     "la plataforma.", "warn")
            ui.button("Reintentar", "produccion.fac_cerrar")
            return
        con_por_id = {r["id"]: r for r in contratos}
        cli_por_id = {r["id"]: r for r in clientes}
        hoy = C.hoy(C.zona(ctx.config))
        st = ctx.state
        if st.get("produccion.fac_aviso"):
            ui.label(st["produccion.fac_aviso"], "warn")
        if st.get("produccion.fac_listo"):
            ui.label(st["produccion.fac_listo"], "ok")
        archivados = bool(st.get("produccion.fac_archivados"))
        falta = None if any(not r["archived"] for r in contratos) else (
            "Primero crea un contrato en el panel «Comercial».", "normal")
        with ui.row():
            if not archivados and not falta:
                ui.button("Nueva factura", "produccion.fac_ver")
            ui.button("Activos", "produccion.fac_archivados", {"ver": False}, size="sm", selected=not archivados)
            ui.button("Archivados", "produccion.fac_archivados", {"ver": True}, size="sm", selected=archivados)
        if falta and not archivados:                    # sin «Nueva factura»: siempre explicar por qué
            ui.label(*falta)
        sel = st.get("produccion.fac_sel")
        if sel:
            self._seleccion(ui, facturas, contratos, con_por_id, cli_por_id, sel, hoy)
        filas = [r for r in facturas if bool(r["archived"]) == archivados]
        if not filas:
            if archivados:
                ui.label("No hay facturas archivadas.", "muted")
            elif not falta:
                ui.label("Aún no hay facturas.")
                ui.label("Registra la primera con «Nueva factura».", "muted")
                n = len(facturas)
                if n:
                    ui.label(f"Hay {n} archivada{'s' if n != 1 else ''}; míral{'as' if n != 1 else 'a'} en «Archivados».",
                             "muted")
            return
        filas.sort(key=lambda r: (r["fecha_emision"], r["id"]), reverse=True)
        total = len(filas)
        offset = int(st.get("produccion.fac_offset") or 0)
        if offset >= total:
            offset = max(0, (total - 1) // POR_PAGINA * POR_PAGINA)
        pagina = filas[offset:offset + POR_PAGINA]
        self._tabla(ui, pagina, con_por_id, cli_por_id, hoy, archivados)
        if total > POR_PAGINA:
            ui.label(f"{offset + 1}–{offset + len(pagina)} de {total}", "muted")
            with ui.row():
                if offset > 0:
                    ui.button("Anteriores", "produccion.fac_pagina", {"offset": max(0, offset - POR_PAGINA)}, size="sm")
                if offset + POR_PAGINA < total:
                    ui.button("Siguientes", "produccion.fac_pagina", {"offset": offset + POR_PAGINA}, size="sm")
        else:
            ui.label(f"{total} factura{'s' if total != 1 else ''}", "muted")

    @staticmethod
    def _acciones(r: dict, archivados: bool):
        if archivados:
            return UI.actions(("Restaurar", "factura.restaurar", {"id": r["id"]}))
        return UI.actions(("Editar", "produccion.fac_ver", {"id": r["id"]}),
                          ("Archivar", "produccion.fac_ver", {"id": r["id"], "archivar": True}))

    def _tabla(self, ui: UI, filas: list[dict], con_por_id: dict, cli_por_id: dict, hoy: date,
               archivados: bool) -> None:
        rows = []
        for r in filas:
            con = con_por_id.get(r["contrato_id"])
            cli = cli_por_id.get(con["cliente_id"]) if con else None
            codigo = (f"{con['codigo']} (archivado)" if con["archived"] else con["codigo"]) if con else "—"
            rows.append([r["numero"], cli["nombre"] if cli else "—", codigo, C.fecha_corta(r["fecha_emision"]),
                         _pesos(r["valor_cop"]), "archivada" if r["archived"] else _estado_fac(r, hoy),
                         self._acciones(r, archivados)])
        ui.table(["Número", "Cliente", "Contrato", "Emisión", "Valor", "Estado", "Acciones"], rows, narrow_hide=[1, 3])

    # -- bloque superior: edición, borrador o confirmación de archivar -------------------------------------------------
    def _seleccion(self, ui: UI, facturas: list[dict], contratos: list[dict], con_por_id: dict, cli_por_id: dict,
                   sel: dict, hoy: date) -> None:
        fila = None
        if sel.get("id") is not None:
            fila = next((r for r in facturas if r["id"] == sel["id"]), None)
            if fila is None:
                return
        if sel.get("archivar"):
            self._confirmar(ui, fila)
            return
        borrador = sel.get("borrador") if fila is None else None
        ui.label("Nueva factura" if fila is None else f"Factura {fila['numero']}", "title")
        if fila is not None and _estado_fac(fila, hoy) == "Vencida":
            ui.label(f"Vencida: el plazo de pago terminó el {C.fecha_corta(fila['fecha_vencimiento'])} y sigue "
                     "pendiente. Cuando la paguen, cambia el estado a «Pagada» y anota la fecha de pago.", "warn")
        if fila is not None and fila["estado_pago"] == "pagada" and not fila["fecha_pago"]:
            ui.label("Está marcada como «Pagada», pero falta la fecha de pago. Anótala para que el registro quede "
                     "completo.", "warn")
        elif fila is not None and fila["estado_pago"] == "pendiente" and fila["fecha_pago"]:
            ui.label("Tiene fecha de pago pero sigue como «Pendiente». Si ya la pagaron, cambia el estado a "
                     "«Pagada».", "warn")
        valores = ({k: x if isinstance(x, str) else "" for k, x in borrador.items()} if borrador is not None
                   else self._valores(con_por_id, cli_por_id, fila))
        ui.form("produccion.fac_campo", self._campos(contratos, cli_por_id, valores))
        ui.label("Rellena los campos y pulsa «Guardar»." if borrador is not None
                 else "Los cambios se guardan al salir de cada campo.", "muted")
        with ui.row():
            if borrador is not None:
                ui.button("Guardar", "produccion.fac_guardar")
                ui.button("Cancelar", "produccion.fac_cerrar")
            else:
                ui.button("Cerrar", "produccion.fac_cerrar")

    def _confirmar(self, ui: UI, fila: dict) -> None:
        ui.label(f"¿Archivar la factura {fila['numero']}?", "title")
        ui.label("Dejará de aparecer en la lista. No se borra nada: puedes restaurarla desde «Archivados».")
        with ui.row():
            ui.button("Archivar", "factura.archivar", {"id": fila["id"]})
            ui.button("Cancelar", "produccion.fac_cerrar")

    @staticmethod
    def _valores(con_por_id: dict, cli_por_id: dict, fila: dict) -> dict:
        con = con_por_id.get(fila["contrato_id"])
        return {"numero": fila["numero"],
                "contrato_id": _codigo_cliente(con, cli_por_id) if con else "",
                "fecha_emision": C.fecha_corta(fila["fecha_emision"]),
                "fecha_vencimiento": C.fecha_corta(fila["fecha_vencimiento"]) if fila["fecha_vencimiento"] else "",
                "fecha_pago": C.fecha_corta(fila["fecha_pago"]) if fila["fecha_pago"] else "",
                "valor_cop": "" if fila["valor_cop"] is None else f"{fila['valor_cop']:,}".replace(",", "."),
                "estado_pago": ESTADOS_PAGO.get(fila["estado_pago"], ""),
                "notas": fila["notas"] or ""}

    def _campos(self, contratos: list[dict], cli_por_id: dict, v: dict) -> list[dict]:
        activos = sorted((_codigo_cliente(c, cli_por_id) for c in contratos if not c["archived"]), key=entities.norm)
        contrato = v.get("contrato_id") if isinstance(v.get("contrato_id"), str) else ""
        op_con = _con_valor(["(elige un contrato)", *activos], contrato, "archivado")
        if contrato and contrato not in op_con:
            contrato = op_con[-1]
        return [{"key": "numero", "label": "Número", "kind": "text", "value": v.get("numero", ""),
                 "placeholder": "Por ejemplo FV-2026-001"},
                {"key": "contrato_id", "label": "Contrato", "kind": "select", "value": contrato or "(elige un contrato)",
                 "options": op_con},
                {"key": "fecha_emision", "label": "Fecha de emisión", "kind": "date",
                 "value": v.get("fecha_emision", ""), "placeholder": "Obligatoria, DD/MM/AAAA"},
                {"key": "fecha_vencimiento", "label": "Fecha de vencimiento", "kind": "date",
                 "value": v.get("fecha_vencimiento", ""), "placeholder": "Opcional, DD/MM/AAAA"},
                {"key": "fecha_pago", "label": "Fecha de pago", "kind": "date", "value": v.get("fecha_pago", ""),
                 "placeholder": "Opcional, DD/MM/AAAA"},
                {"key": "valor_cop", "label": "Valor (COP)", "kind": "text", "value": v.get("valor_cop", ""),
                 "placeholder": "Por ejemplo 1.500.000"},
                {"key": "estado_pago", "label": "Estado de pago", "kind": "select",
                 "value": v.get("estado_pago") or "Pendiente", "options": [*ESTADOS_PAGO.values()]},
                {"key": "notas", "label": "Notas", "kind": "text", "value": v.get("notas", ""),
                 "placeholder": "Opcional. Sin datos personales."}]
