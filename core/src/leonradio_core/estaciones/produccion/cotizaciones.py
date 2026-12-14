"""Cotizaciones comerciales a clientes (B1c-1): entidades Cotización + Cotización-ítem, dueña Producción.

Calca la forma de `comercial.py`/`inventario.py`: reutiliza sus validadores (`_valor`, `_cantidad`, `_fecha`, `_vacio`,
`_fila`) y el patrón de avisos del panel, con estado propio (`produccion.cot_*` para la cabecera y la lista,
`produccion.coti_*` para los ítems de la cotización abierta) para no pisar «Comercial» ni «Inventario». Los mensajes van
con la etiqueta del formulario, nunca con nombres de columna ni SQL. Totales calculados, no guardados. No toca
`paneles.py` (convivencia con A6b).
"""

from __future__ import annotations

import math
import re
import sqlite3
from datetime import date

from ... import entities, sdk
from ...uischema import UI
from . import comercial as C

TIPOS = {"pauta": "Pauta", "patrocinio": "Patrocinio"}
COT_ESTADOS = {"borrador": "Borrador", "enviada": "Enviada", "aceptada": "Aceptada", "rechazada": "Rechazada"}
TIPO_POR_LABEL = {v: k for k, v in TIPOS.items()}
EST_POR_LABEL = {v: k for k, v in COT_ESTADOS.items()}
IVA_DEFAULTO = 19

COT_CLAVES = ("codigo", "cliente_id", "tipo", "fecha", "valido_hasta", "estado", "iva_pct", "descripcion")
COT_OBLIG = ("codigo", "cliente_id", "tipo", "fecha")
COT_ETIQUETA = {"codigo": "código", "cliente_id": "cliente", "tipo": "tipo", "fecha": "fecha",
                "valido_hasta": "válido hasta", "estado": "estado", "iva_pct": "IVA", "descripcion": "descripción"}
COT_FALTA = {"cliente_id": "falta elegir el cliente", "tipo": "falta elegir el tipo"}
COT_SIN_REGISTRO = "No se guardó: abre primero una cotización con «Editar» o con «Nueva cotización»."

ITEM_CLAVES = ("cotizacion_id", "concepto", "cantidad", "valor_unitario", "descuento_pct")
ITEM_OBLIG = ("cotizacion_id", "concepto", "cantidad", "valor_unitario")
ITEM_ETIQUETA = {"cotizacion_id": "cotización", "concepto": "concepto", "cantidad": "cantidad",
                 "valor_unitario": "valor unitario", "descuento_pct": "descuento"}
ITEM_SIN_REGISTRO = "No se guardó: abre primero un ítem con «Editar» o con «Nuevo ítem»."


# -- validadores propios -----------------------------------------------------------------------------------------------
def _porcentaje(v, malo: str) -> int:
    err = ValueError(malo)
    if isinstance(v, bool):
        raise err
    if isinstance(v, float) and math.isfinite(v) and v == int(v):
        v = int(v)
    if isinstance(v, str) and re.fullmatch(r"\s*\d{1,3}\s*", v):
        v = int(v)
    if not isinstance(v, int) or not 0 <= v <= 100:
        raise err
    return v


def _descuento(v) -> int:
    return _porcentaje(v, "el descuento debe ser un número entero de 0 a 100, sin el signo %. Por ejemplo 10")


def _iva(v) -> int:
    return _porcentaje(v, "el IVA debe ser un número entero de 0 a 100, sin el signo %. Por ejemplo 19")


# -- preparar: valores de la API → columnas validadas ------------------------------------------------------------------
def preparar(reg, actual: dict | None, valores: dict, parcial: bool = False) -> dict:
    """Valores de la API → columnas validadas. `actual` = fila guardada al editar.
    `parcial=True` (borrador del panel): solo el formato de lo que llega, sin obligatorios ni defaults."""
    for k in valores:
        if k not in COT_CLAVES:
            raise ValueError(f"«Cotización» no tiene el campo «{k}»")
    v = {k: (None if C._vacio(x) else x) for k, x in valores.items()}
    if not parcial:
        for k in COT_OBLIG:
            if (actual is None and v.get(k) is None) or (k in v and v[k] is None):
                raise ValueError(COT_FALTA.get(k, f"falta «{COT_ETIQUETA[k]}»"))
    out = dict(v)
    if isinstance(v.get("codigo"), str):
        out["codigo"] = v["codigo"].strip().upper()
        otros = reg.list("cotizacion", where={"codigo": out["codigo"]}, include_archived=True, limit=1)["items"]
        if otros and (actual is None or otros[0]["id"] != actual["id"]):
            raise ValueError("ya existe una cotización con ese código")
    if v.get("cliente_id") is not None:
        if C._fila(reg, "cliente", v["cliente_id"], "elige un cliente activo")["archived"]:
            raise ValueError("elige un cliente activo")
    if v.get("tipo") is not None:
        tipo = v["tipo"].strip().lower() if isinstance(v["tipo"], str) else None
        if tipo not in TIPOS:
            raise ValueError("el tipo debe ser «pauta» o «patrocinio»")
        out["tipo"] = tipo
    if v.get("estado") is not None:
        est = v["estado"].strip().lower() if isinstance(v["estado"], str) else None
        if est not in COT_ESTADOS:
            raise ValueError("elige un estado de la lista")
        out["estado"] = est
    for k in ("fecha", "valido_hasta"):
        if v.get(k) is not None:
            out[k] = C._fecha(v[k], COT_ETIQUETA[k]).isoformat()
    if not parcial and {"fecha", "valido_hasta"} & set(v):      # «válido hasta» nunca antes de «fecha» (como A6a)
        f = out.get("fecha") if "fecha" in v else (actual or {}).get("fecha")
        h = out.get("valido_hasta") if "valido_hasta" in v else (actual or {}).get("valido_hasta")
        if f and h and date.fromisoformat(h) < date.fromisoformat(f):
            raise ValueError("«válido hasta» no puede ser anterior a «fecha»")
    if "iva_pct" in v:                              # nunca NULL (la columna es NOT NULL): vacío = el 19% por defecto
        out["iva_pct"] = IVA_DEFAULTO if v["iva_pct"] is None else _iva(v["iva_pct"])
    if actual is None and not parcial:
        out.setdefault("estado", "borrador")
        out.setdefault("iva_pct", IVA_DEFAULTO)
    return out


def preparar_item(reg, actual: dict | None, valores: dict, parcial: bool = False) -> dict:
    for k in valores:
        if k not in ITEM_CLAVES:
            raise ValueError(f"«Ítem de cotización» no tiene el campo «{k}»")
    v = {k: (None if C._vacio(x) else x) for k, x in valores.items()}
    if not parcial:
        for k in ITEM_OBLIG:
            if (actual is None and v.get(k) is None) or (k in v and v[k] is None):
                raise ValueError(f"falta «{ITEM_ETIQUETA[k]}»")
    out = dict(v)
    if v.get("cotizacion_id") is not None:
        cot = C._fila(reg, "cotizacion", v["cotizacion_id"], "elige una cotización de la lista")
        if cot["archived"]:
            raise ValueError("la cotización está archivada: restáurala primero")
        out["cotizacion_id"] = cot["id"]
    if v.get("cantidad") is not None:
        out["cantidad"] = C._cantidad(v["cantidad"])
    if v.get("valor_unitario") is not None:
        try:
            out["valor_unitario"] = C._valor(v["valor_unitario"])
        except ValueError as exc:
            raise ValueError("«valor unitario» va en pesos, sin centavos" if "centavos" in str(exc)
                             else "«valor unitario» debe ser un monto en pesos, por ejemplo 150.000") from None
    if v.get("descuento_pct") is not None:
        out["descuento_pct"] = _descuento(v["descuento_pct"])
    return out


# -- escritura ---------------------------------------------------------------------------------------------------------
def _mensaje(exc: ValueError) -> ValueError:
    text = str(exc)
    if text.startswith("«Cotización» no tiene el campo"):
        return ValueError(text)
    if text == "ya existe un registro igual":
        return ValueError("ya existe una cotización con ese código")
    for col, etiqueta in sorted(COT_ETIQUETA.items(), key=lambda kv: -len(kv[0])):
        text = text.replace(f"«{col}»", f"«{etiqueta}»")
    return ValueError(text)


def _item_mensaje(exc: ValueError) -> ValueError:
    text = str(exc)
    if text.startswith("«Ítem de cotización» no tiene el campo"):
        return ValueError(text)
    for col, etiqueta in sorted(ITEM_ETIQUETA.items(), key=lambda kv: -len(kv[0])):
        text = text.replace(f"«{col}»", f"«{etiqueta}»")
    return ValueError(text)


def _seguro(fn):
    try:
        return fn()
    except ValueError as exc:
        raise _mensaje(exc) from None
    except (sqlite3.Error, OverflowError) as exc:
        sdk.log.warning("Producción: no se pudo guardar la cotización (%s)", type(exc).__name__)
        raise ValueError(C.INESPERADO) from None


def _item_seguro(fn):
    try:
        return fn()
    except ValueError as exc:
        raise _item_mensaje(exc) from None
    except (sqlite3.Error, OverflowError) as exc:
        sdk.log.warning("Producción: no se pudo guardar el ítem de cotización (%s)", type(exc).__name__)
        raise ValueError(C.INESPERADO) from None


def crear(host, valores: dict, who: str) -> int:
    return _seguro(lambda: host.entities.writer("produccion").create("cotizacion", preparar(host.entities, None, valores),
                                                                     who=who))


def editar(host, id, valores: dict, who: str) -> None:
    def run() -> None:
        actual = host.entities.get("cotizacion", entities.check_id(id))
        if actual["archived"]:
            raise ValueError("la cotización está archivada: restáurala primero")
        limpio = preparar(host.entities, actual, valores)
        if limpio:
            host.entities.writer("produccion").update("cotizacion", id, limpio, who=who)
    _seguro(run)


def archivar(host, id, who: str) -> None:
    _seguro(lambda: host.entities.writer("produccion").archive("cotizacion", entities.check_id(id), who=who))


def restaurar(host, id, who: str) -> None:
    _seguro(lambda: host.entities.writer("produccion").restore("cotizacion", entities.check_id(id), who=who))


def crear_item(host, valores: dict, who: str) -> int:
    return _item_seguro(lambda: host.entities.writer("produccion").create(
        "cotizacion_item", preparar_item(host.entities, None, valores), who=who))


def editar_item(host, id, valores: dict, who: str) -> None:
    def run() -> None:
        actual = host.entities.get("cotizacion_item", entities.check_id(id))
        if actual["archived"]:
            raise ValueError("el ítem está archivado: restáuralo primero")
        limpio = preparar_item(host.entities, actual, valores)
        if limpio:
            host.entities.writer("produccion").update("cotizacion_item", id, limpio, who=who)
    _item_seguro(run)


def archivar_item(host, id, who: str) -> None:
    _item_seguro(lambda: host.entities.writer("produccion").archive("cotizacion_item", entities.check_id(id), who=who))


def restaurar_item(host, id, who: str) -> None:
    def run() -> None:
        actual = host.entities.get("cotizacion_item", entities.check_id(id))
        cot = host.entities.get("cotizacion", actual["cotizacion_id"])
        if cot["archived"]:
            raise ValueError("su cotización está archivada: restáurala primero")
        host.entities.writer("produccion").restore("cotizacion_item", id, who=who)
    _item_seguro(run)


# -- totales (calculados, no guardados) --------------------------------------------------------------------------------
INT64 = (-(2 ** 63), 2 ** 63 - 1)


def subtotal_item(it: dict) -> int:
    """Subtotal de una línea: cantidad × valor unitario menos el descuento, redondeado al peso (medio hacia arriba)."""
    base = (it["cantidad"] or 0) * (it["valor_unitario"] or 0)
    pct = it["descuento_pct"] or 0
    return base - (base * pct + 50) // 100


def subtotal_neto(items) -> int:
    return sum(subtotal_item(i) for i in items if not i["archived"])


def _iva_cop(neto: int, iva_pct) -> int:
    return (neto * (iva_pct or 0) + 50) // 100


def totales(items, iva_pct) -> tuple[int, int, int]:
    """(subtotal neto, IVA en pesos, total = neto + IVA). Valida que el total quepa en 64 bits antes de tocar SQLite."""
    neto = subtotal_neto(items)
    iva = _iva_cop(neto, iva_pct)
    total = neto + iva
    if not INT64[0] <= total <= INT64[1]:
        raise ValueError("el total es demasiado grande")
    return neto, iva, total


# -- conversión a contrato de A6a (B1c-2) ------------------------------------------------------------------------------
def convertir(host, id, codigo, desde, hasta, who: str) -> int:
    """Crea un contrato de A6a desde una cotización aceptada y la marca con su `contrato_id`, todo en una transacción.
    Copia cliente, tipo, valor (= total con IVA, snapshot) y descripción; el usuario completa código y vigencia.
    Reutiliza `comercial.crear` (misma validación y mensajes de A6a). No agrega migración: usa `cotizacion.contrato_id`."""
    reg = host.entities
    cid = entities.check_id(id)
    try:
        desde_iso = C.del_formulario(reg, "contrato", "desde", desde)   # parseo del formulario: no necesita el lock
        hasta_iso = C.del_formulario(reg, "contrato", "hasta", hasta)
        with reg.transaction():                          # todo bajo db_lock: relectura, guardas, total y las dos escrituras
            cot = reg.get("cotizacion", cid)             # relectura dentro de la transacción: dos operadores no crean dos contratos
            if cot["archived"]:
                raise ValueError("no se puede convertir una cotización archivada")
            if cot["estado"] != "aceptada":
                raise ValueError("solo se puede convertir una cotización aceptada")
            if cot["contrato_id"]:
                ya = reg.get("contrato", cot["contrato_id"])
                raise ValueError(f"esta cotización ya se convirtió en el contrato {ya['codigo']}")
            items = C.todas(reg, "cotizacion_item", where={"cotizacion_id": cot["id"]}, include_archived=True)
            total = totales(items, cot["iva_pct"])[2]    # valida el tope de 64 bits ANTES de copiar el valor al contrato
            datos = {"codigo": codigo, "cliente_id": cot["cliente_id"], "tipo": cot["tipo"],
                     "desde": desde_iso, "hasta": hasta_iso,
                     "valor_cop": total, "descripcion": cot["descripcion"]}
            nuevo = C.crear(host, "contrato", datos, who=who)   # contrato + marca de la cotización: o quedan los dos o ninguno
            reg.writer("produccion").update("cotizacion", cot["id"], {"contrato_id": nuevo}, who=who)
        return nuevo
    except (sqlite3.Error, OverflowError) as exc:        # ValueError sube con su mensaje ya listo (propio o de A6a)
        sdk.log.warning("Producción: no se pudo convertir la cotización (%s)", type(exc).__name__)
        raise ValueError(C.INESPERADO) from None


# -- estado del panel --------------------------------------------------------------------------------------------------
def avisar(ctx, aviso: str | None = None, listo: str | None = None) -> None:
    ctx.set_state("produccion.cot_aviso", aviso)
    ctx.set_state("produccion.cot_listo", listo)


def avisar_item(ctx, aviso: str | None = None, listo: str | None = None) -> None:
    ctx.set_state("produccion.coti_aviso", aviso)
    ctx.set_state("produccion.coti_listo", listo)


def avisar_conv(ctx, aviso: str | None = None) -> None:
    ctx.set_state("produccion.cot_conv_aviso", aviso)


def _coti_reset(ctx) -> None:
    ctx.set_state("produccion.coti_sel", None)
    ctx.set_state("produccion.cot_conv", None)       # al cambiar de cotización se cierra el sub-formulario de conversión
    avisar_item(ctx)
    avisar_conv(ctx)


def del_formulario(reg, clave: str, raw):
    """Texto de un campo del panel → valor de la API (el select de cliente da nombres; las fechas van en DD/MM/AAAA)."""
    if not isinstance(raw, str):
        return raw
    if raw.startswith("(elige"):
        return None
    texto = raw.strip()
    if not texto:
        return None
    if clave == "cliente_id":
        hallado = reg.list("cliente", where={"nombre_norm": entities.norm(texto)}, limit=1)["items"]
        if not hallado:
            raise ValueError("elige un cliente activo")
        return hallado[0]["id"]
    if clave == "tipo":
        return TIPO_POR_LABEL.get(texto, texto)
    if clave == "estado":
        return EST_POR_LABEL.get(texto, texto)
    if clave in ("fecha", "valido_hasta"):
        m = C.FECHA_LOCAL.match(texto)
        if m:
            try:
                return date(int(m.group(3)), int(m.group(2)), int(m.group(1))).isoformat()
            except ValueError:
                raise ValueError(f"«{COT_ETIQUETA[clave]}» debe ser una fecha, por ejemplo 01/12/2026") from None
    return texto


def _texto_del_campo(etiqueta: dict, clave: str, raw) -> str:
    """Lo que se anota en el borrador es siempre texto (el panel lo dibuja tal cual)."""
    if isinstance(raw, str):
        return raw
    if raw is None:
        return ""
    raise ValueError(f"«{etiqueta[clave]}» no es un valor válido")


def _api_item(raw):
    """Campo de ítem del panel → API: todos son texto; vacío = None, el resto lo parsean los validadores."""
    if not isinstance(raw, str):
        return raw
    return raw.strip() or None


def register(host: sdk.Host) -> None:
    reg = host.entities

    # -- cabecera / lista de cotizaciones ------------------------------------------------------------------------------
    host.register_command("cotizacion.crear", lambda ctx, **valores: crear(host, valores, ctx.principal), risk="datos")
    host.register_command("cotizacion.editar",
                          lambda ctx, id, **valores: editar(host, id, valores, ctx.principal), risk="datos")

    def archivar_cmd(ctx, id) -> None:
        try:
            archivar(host, id, ctx.principal)
        except ValueError as exc:
            avisar(ctx, aviso=f"No se pudo archivar: {exc}.")
            raise
        avisar(ctx, listo=f"Cotización {reg.get('cotizacion', id)['codigo']} archivada. "
                          "Puedes restaurarla desde «Archivados».")
        ctx.set_state("produccion.cot_sel", None)
        _coti_reset(ctx)

    def restaurar_cmd(ctx, id) -> None:
        try:
            restaurar(host, id, ctx.principal)
        except ValueError as exc:
            avisar(ctx, aviso=f"No se pudo restaurar: {exc}.")
            raise
        avisar(ctx, listo=f"Cotización {reg.get('cotizacion', id)['codigo']} restaurada. Vuelve a estar en «Activos».")
        ctx.set_state("produccion.cot_sel", None)

    host.register_command("cotizacion.archivar", archivar_cmd, risk="datos")
    host.register_command("cotizacion.restaurar", restaurar_cmd, risk="datos")

    def ver(ctx, id=None, archivar=False) -> None:
        if id is not None:
            reg.get("cotizacion", entities.check_id(id))
        elif archivar:
            raise ValueError("elige qué archivar")
        sel = {"id": id}
        if id is None:
            sel["borrador"] = {}
        if archivar:
            sel["archivar"] = True
        ctx.set_state("produccion.cot_sel", sel)
        _coti_reset(ctx)
        avisar(ctx)

    def cerrar(ctx) -> None:
        ctx.set_state("produccion.cot_sel", None)
        _coti_reset(ctx)
        avisar(ctx)

    def campo(ctx, **valores) -> None:
        sel = ctx.state.get("produccion.cot_sel")
        if not sel or sel.get("archivar"):
            avisar(ctx, aviso=COT_SIN_REGISTRO)
            raise ValueError("elige primero qué editar")
        try:
            if sel["id"] is None:                       # borrador: se anota lo escrito (no se pierde) y se valida el formato
                preparar(reg, None, {k: None for k in valores}, parcial=True)   # solo claves conocidas
                valores = {k: _texto_del_campo(COT_ETIQUETA, k, raw) for k, raw in valores.items()}
                sel = {**sel, "borrador": {**sel["borrador"], **valores}}
                ctx.set_state("produccion.cot_sel", sel)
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
        sel = ctx.state.get("produccion.cot_sel")
        if not sel or sel.get("id") is not None or sel.get("archivar"):
            avisar(ctx, aviso=COT_SIN_REGISTRO)
            raise ValueError("no hay nada nuevo que guardar")
        try:
            api = {k: del_formulario(reg, k, raw) for k, raw in sel["borrador"].items()}
            nuevo = crear(host, api, ctx.principal)
        except ValueError as exc:
            avisar(ctx, aviso=f"No se guardó: {_mensaje(exc)}.")
            raise
        ctx.set_state("produccion.cot_sel", {"id": nuevo})
        _coti_reset(ctx)
        avisar(ctx, listo=f"Cotización {reg.get('cotizacion', nuevo)['codigo']} creada. "
                          "Ahora agrega sus ítems más abajo.")
        return nuevo

    def archivados(ctx, ver=None) -> None:
        avisar(ctx)
        actual = bool(ctx.state.get("produccion.cot_archivados"))
        ctx.set_state("produccion.cot_archivados", (not actual) if ver is None else bool(ver))
        ctx.set_state("produccion.cot_sel", None)
        ctx.set_state("produccion.cot_offset", 0)
        _coti_reset(ctx)

    def pagina(ctx, offset) -> None:
        avisar(ctx)
        if isinstance(offset, bool) or not isinstance(offset, int):
            raise ValueError("la página no es válida")
        ctx.set_state("produccion.cot_offset", max(0, min(offset, 2 ** 62)))

    for name, fn, risk in (("produccion.cot_ver", ver, "normal"), ("produccion.cot_cerrar", cerrar, "normal"),
                           ("produccion.cot_campo", campo, "datos"), ("produccion.cot_guardar", guardar, "datos"),
                           ("produccion.cot_archivados", archivados, "normal"),
                           ("produccion.cot_pagina", pagina, "normal")):
        host.register_command(name, fn, risk=risk)

    # -- ítems de la cotización abierta --------------------------------------------------------------------------------
    host.register_command("cotizacion_item.crear",
                          lambda ctx, **valores: crear_item(host, valores, ctx.principal), risk="datos")
    host.register_command("cotizacion_item.editar",
                          lambda ctx, id, **valores: editar_item(host, id, valores, ctx.principal), risk="datos")

    def item_archivar_cmd(ctx, id) -> None:
        try:
            archivar_item(host, id, ctx.principal)
        except ValueError as exc:
            avisar_item(ctx, aviso=f"No se pudo archivar: {exc}.")
            raise
        avisar_item(ctx, listo=f"Ítem «{reg.get('cotizacion_item', id)['concepto']}» archivado. Ya no suma al total.")
        ctx.set_state("produccion.coti_sel", None)

    def item_restaurar_cmd(ctx, id) -> None:
        try:
            restaurar_item(host, id, ctx.principal)
        except ValueError as exc:
            avisar_item(ctx, aviso=f"No se pudo restaurar: {exc}.")
            raise
        avisar_item(ctx, listo=f"Ítem «{reg.get('cotizacion_item', id)['concepto']}» restaurado.")
        ctx.set_state("produccion.coti_sel", None)

    host.register_command("cotizacion_item.archivar", item_archivar_cmd, risk="datos")
    host.register_command("cotizacion_item.restaurar", item_restaurar_cmd, risk="datos")

    def item_ver(ctx, id=None, archivar=False) -> None:
        cot = ctx.state.get("produccion.cot_sel")
        if not cot or cot.get("id") is None:
            avisar_item(ctx, aviso="Abre primero una cotización para trabajar sus ítems.")
            raise ValueError("elige primero una cotización")
        if id is not None:
            reg.get("cotizacion_item", entities.check_id(id))
        elif archivar:
            raise ValueError("elige qué archivar")
        sel = {"id": id}
        if id is None:
            sel["borrador"] = {}
        if archivar:
            sel["archivar"] = True
        ctx.set_state("produccion.coti_sel", sel)
        avisar_item(ctx)

    def item_cerrar(ctx) -> None:
        ctx.set_state("produccion.coti_sel", None)
        avisar_item(ctx)

    def item_campo(ctx, **valores) -> None:
        sel = ctx.state.get("produccion.coti_sel")
        if not sel or sel.get("archivar"):
            avisar_item(ctx, aviso=ITEM_SIN_REGISTRO)
            raise ValueError("elige primero qué editar")
        try:
            if sel["id"] is None:
                preparar_item(reg, None, {k: None for k in valores}, parcial=True)   # solo claves conocidas
                valores = {k: _texto_del_campo(ITEM_ETIQUETA, k, raw) for k, raw in valores.items()}
                sel = {**sel, "borrador": {**sel["borrador"], **valores}}
                ctx.set_state("produccion.coti_sel", sel)
                api = {k: _api_item(raw) for k, raw in valores.items()}
                _item_seguro(lambda: preparar_item(reg, None, api, parcial=True))
            else:
                api = {k: _api_item(raw) for k, raw in valores.items()}
                editar_item(host, sel["id"], api, ctx.principal)
        except ValueError as exc:
            avisar_item(ctx, aviso=f"No se guardó: {_item_mensaje(exc)}.")
            raise
        avisar_item(ctx)

    def item_guardar(ctx) -> int:
        cot = ctx.state.get("produccion.cot_sel")
        sel = ctx.state.get("produccion.coti_sel")
        if (not cot or cot.get("id") is None or not sel or sel.get("id") is not None or sel.get("archivar")):
            avisar_item(ctx, aviso=ITEM_SIN_REGISTRO)
            raise ValueError("no hay nada nuevo que guardar")
        try:
            api = {k: _api_item(raw) for k, raw in sel["borrador"].items()}
            api["cotizacion_id"] = cot["id"]
            nuevo = crear_item(host, api, ctx.principal)
        except ValueError as exc:
            avisar_item(ctx, aviso=f"No se guardó: {_item_mensaje(exc)}.")
            raise
        ctx.set_state("produccion.coti_sel", {"id": nuevo})
        avisar_item(ctx, listo=f"Ítem «{reg.get('cotizacion_item', nuevo)['concepto']}» agregado.")
        return nuevo

    for name, fn, risk in (("produccion.coti_ver", item_ver, "normal"), ("produccion.coti_cerrar", item_cerrar, "normal"),
                           ("produccion.coti_campo", item_campo, "datos"),
                           ("produccion.coti_guardar", item_guardar, "datos")):
        host.register_command(name, fn, risk=risk)

    # -- conversión a contrato de A6a (B1c-2) --------------------------------------------------------------------------
    def convertir_ver(ctx, id=None) -> None:
        if id is None:                                  # sin id = cerrar el sub-formulario de conversión
            ctx.set_state("produccion.cot_conv", None)
            avisar_conv(ctx)
            return
        cot = reg.get("cotizacion", entities.check_id(id))
        if cot["archived"]:
            avisar_conv(ctx, "No se puede convertir una cotización archivada: restáurala primero.")
            raise ValueError("no se puede convertir una cotización archivada")
        if cot["estado"] != "aceptada":
            avisar_conv(ctx, "Solo se puede convertir una cotización aceptada.")
            raise ValueError("solo se puede convertir una cotización aceptada")
        if cot["contrato_id"]:
            avisar_conv(ctx, "Esta cotización ya se convirtió en un contrato.")
            raise ValueError("esta cotización ya tiene contrato")
        ctx.set_state("produccion.cot_conv", {"id": cot["id"], "borrador": {}})
        avisar_conv(ctx)

    def convertir_campo(ctx, **valores) -> None:
        conv = ctx.state.get("produccion.cot_conv")
        if not conv:
            avisar_conv(ctx, "Abre primero «Convertir en contrato».")
            raise ValueError("no hay una conversión abierta")
        for k in valores:
            if k not in ("codigo", "desde", "hasta"):
                raise ValueError(f"«Conversión» no tiene el campo «{k}»")
        textos = {k: (raw if isinstance(raw, str) else ("" if raw is None else str(raw))) for k, raw in valores.items()}
        ctx.set_state("produccion.cot_conv", {**conv, "borrador": {**(conv.get("borrador") or {}), **textos}})
        avisar_conv(ctx)

    def convertir_cmd(ctx, id, codigo=None, desde=None, hasta=None) -> int:
        conv = ctx.state.get("produccion.cot_conv")
        if codigo is None and desde is None and hasta is None and conv and conv.get("id") == id:
            b = conv.get("borrador") or {}              # desde el panel llega solo el id: el resto, del borrador
            codigo, desde, hasta = b.get("codigo"), b.get("desde"), b.get("hasta")
        try:
            nuevo = convertir(host, id, codigo, desde, hasta, ctx.principal)
        except ValueError as exc:
            avisar_conv(ctx, f"No se convirtió: {exc}.")
            raise
        ctx.set_state("produccion.cot_conv", None)
        avisar_conv(ctx)
        cot = reg.get("cotizacion", id)
        con = reg.get("contrato", nuevo)
        avisar(ctx, listo=f"Cotización {cot['codigo']} convertida en el contrato {con['codigo']}. "
                          "Ya está en «Comercial»: ahí puedes ajustar sus detalles.")
        return nuevo

    for name, fn, risk in (("produccion.cot_convertir_ver", convertir_ver, "normal"),
                           ("produccion.cot_conv_campo", convertir_campo, "normal"),
                           ("produccion.cot_convertir", convertir_cmd, "datos")):
        host.register_command(name, fn, risk=risk)


# -- panel -------------------------------------------------------------------------------------------------------------
POR_PAGINA = 50


def _pesos(v) -> str:
    return "—" if v is None else "$ " + f"{v:,}".replace(",", ".")


def _texto(v) -> str:
    return "—" if v is None or v == "" else str(v)


def _estado_cot(c: dict, hoy: date) -> str:
    """«Vencida» se deriva al dibujar: borrador/enviada con «válido hasta» pasado. No se guarda ni hay tarea automática."""
    if c["estado"] in ("borrador", "enviada") and c["valido_hasta"] and date.fromisoformat(c["valido_hasta"]) < hoy:
        return "Vencida"
    return COT_ESTADOS.get(c["estado"], "—")


def _total_tabla(items, iva_pct) -> str:
    try:
        return _pesos(totales(items, iva_pct)[2])
    except ValueError:
        return "—"


def _con_valor(opciones: list[str], valor, sufijo: str) -> list[str]:
    """Si lo guardado ya no está entre las opciones (archivado), se agrega al final para no mostrar un select vacío."""
    if not isinstance(valor, str):
        return opciones
    if valor and valor not in opciones:
        opciones.append(valor if valor.endswith(")") else f"{valor} ({sufijo})")
    return opciones


class CotizacionesPanel(sdk.Editor):
    id, label, icon = "produccion.cotizaciones", "Cotizaciones", "▦"
    station = "produccion"

    def draw(self, ui: UI, ctx: sdk.Context) -> None:
        ui.label("Cotizaciones", "title")
        ui.label("Propuestas comerciales a un cliente: ítems, descuentos, IVA y vigencia de la oferta, antes del "
                 "contrato. Archivar no borra: la cotización se puede restaurar.", "muted")
        try:
            cotizaciones = C.todas(ctx.entities, "cotizacion", include_archived=True)
            clientes = C.todas(ctx.entities, "cliente", include_archived=True)
            items = C.todas(ctx.entities, "cotizacion_item", include_archived=True)
        except Exception:  # noqa: BLE001 - nunca el texto técnico en pantalla
            sdk.log.exception("Producción: no se pudo leer las cotizaciones")
            ui.label("No se pudo cargar las cotizaciones. Vuelve a intentarlo; si sigue igual, avisa a quien administra "
                     "la plataforma.", "warn")
            ui.button("Reintentar", "produccion.cot_cerrar")
            return
        cli_por_id = {r["id"]: r for r in clientes}
        por_cot: dict[int, list[dict]] = {}
        for it in items:
            por_cot.setdefault(it["cotizacion_id"], []).append(it)
        hoy = C.hoy(C.zona(ctx.config))
        st = ctx.state
        if st.get("produccion.cot_aviso"):
            ui.label(st["produccion.cot_aviso"], "warn")
        if st.get("produccion.cot_listo"):
            ui.label(st["produccion.cot_listo"], "ok")
        archivados = bool(st.get("produccion.cot_archivados"))
        falta = None if any(not r["archived"] for r in clientes) else (
            "Primero crea un cliente en el panel «Comercial».", "normal")
        with ui.row():
            if not archivados and not falta:
                ui.button("Nueva cotización", "produccion.cot_ver")
            ui.button("Activos", "produccion.cot_archivados", {"ver": False}, size="sm", selected=not archivados)
            ui.button("Archivados", "produccion.cot_archivados", {"ver": True}, size="sm", selected=archivados)
        if falta and not archivados:                    # sin «Nueva cotización»: siempre explicar por qué
            ui.label(*falta)
        sel = st.get("produccion.cot_sel")
        if sel:
            self._seleccion(ui, ctx, cotizaciones, cli_por_id, por_cot, sel, hoy)
        filas = [r for r in cotizaciones if bool(r["archived"]) == archivados]
        if not filas:
            if archivados:
                ui.label("No hay cotizaciones archivadas.", "muted")
            elif not falta:
                ui.label("Aún no hay cotizaciones.")
                ui.label("Crea la primera con «Nueva cotización».", "muted")
                n = len(cotizaciones)
                if n:
                    ui.label(f"Hay {n} archivada{'s' if n != 1 else ''}; míral{'as' if n != 1 else 'a'} en «Archivados».",
                             "muted")
            return
        filas.sort(key=lambda r: (r["fecha"], r["id"]), reverse=True)
        total = len(filas)
        offset = int(st.get("produccion.cot_offset") or 0)
        if offset >= total:
            offset = max(0, (total - 1) // POR_PAGINA * POR_PAGINA)
        pagina = filas[offset:offset + POR_PAGINA]
        self._tabla(ui, pagina, cli_por_id, por_cot, hoy, archivados)
        if total > POR_PAGINA:
            ui.label(f"{offset + 1}–{offset + len(pagina)} de {total}", "muted")
            with ui.row():
                if offset > 0:
                    ui.button("Anteriores", "produccion.cot_pagina", {"offset": max(0, offset - POR_PAGINA)}, size="sm")
                if offset + POR_PAGINA < total:
                    ui.button("Siguientes", "produccion.cot_pagina", {"offset": offset + POR_PAGINA}, size="sm")
        else:
            ui.label(f"{total} cotización{'es' if total != 1 else ''}", "muted")

    @staticmethod
    def _acciones(r: dict, archivados: bool):
        if archivados:
            return UI.actions(("Restaurar", "cotizacion.restaurar", {"id": r["id"]}))
        return UI.actions(("Editar", "produccion.cot_ver", {"id": r["id"]}),
                          ("Archivar", "produccion.cot_ver", {"id": r["id"], "archivar": True}))

    def _tabla(self, ui: UI, filas: list[dict], cli_por_id: dict, por_cot: dict, hoy: date, archivados: bool) -> None:
        rows = []
        for r in filas:
            cli = cli_por_id.get(r["cliente_id"])
            rows.append([r["codigo"], cli["nombre"] if cli else "—", C.fecha_corta(r["fecha"]),
                         "archivada" if r["archived"] else _estado_cot(r, hoy),
                         _total_tabla(por_cot.get(r["id"], []), r["iva_pct"]), self._acciones(r, archivados)])
        ui.table(["Código", "Cliente", "Fecha", "Estado", "Total con IVA", "Acciones"], rows, narrow_hide=[2])

    # -- bloque superior: edición, borrador o confirmación de archivar -------------------------------------------------
    def _seleccion(self, ui: UI, ctx: sdk.Context, cotizaciones: list[dict], cli_por_id: dict, por_cot: dict,
                   sel: dict, hoy: date) -> None:
        fila = None
        if sel.get("id") is not None:
            fila = next((r for r in cotizaciones if r["id"] == sel["id"]), None)
            if fila is None:
                return
        if sel.get("archivar"):
            self._confirmar(ui, fila)
            return
        borrador = sel.get("borrador") if fila is None else None
        ui.label("Nueva cotización" if fila is None else f"Cotización {fila['codigo']}", "title")
        if fila is not None and _estado_cot(fila, hoy) == "Vencida":
            ui.label(f"Vencida: la oferta caducó el {C.fecha_corta(fila['valido_hasta'])}. Sigue como "
                     f"«{COT_ESTADOS[fila['estado']]}» hasta que cambies el estado o la fecha de «Válido hasta».", "warn")
        valores = ({k: x if isinstance(x, str) else "" for k, x in borrador.items()} if borrador is not None
                   else self._valores(cli_por_id, fila))
        ui.form("produccion.cot_campo", self._campos(cli_por_id, valores))
        ui.label("Rellena los campos y pulsa «Guardar». Después podrás agregar los ítems de esta cotización."
                 if borrador is not None
                 else "Los cambios se guardan al salir de cada campo. El IVA se puede cambiar por cotización.", "muted")
        with ui.row():
            if borrador is not None:
                ui.button("Guardar", "produccion.cot_guardar")
                ui.button("Cancelar", "produccion.cot_cerrar")
            else:
                ui.button("Cerrar cotización", "produccion.cot_cerrar")
        if fila is not None:
            self._convertir(ui, ctx, fila, cli_por_id, por_cot.get(fila["id"], []))
            self._items(ui, ctx, fila, por_cot.get(fila["id"], []))

    # -- convertir una cotización aceptada en contrato de A6a (B1c-2) --------------------------------------------------
    def _convertir(self, ui: UI, ctx: sdk.Context, fila: dict, cli_por_id: dict, items: list[dict]) -> None:
        st = ctx.state
        if fila["contrato_id"]:
            ui.separator()
            try:
                codigo = ctx.entities.get("contrato", fila["contrato_id"])["codigo"]
            except Exception:  # noqa: BLE001 - nunca el texto técnico en pantalla
                codigo = "—"
            ui.label(f"Convertida en el contrato {codigo}. Se creó con el valor de la cotización de ese momento; "
                     "si cambias esta cotización, el contrato no se actualiza. Para ajustarlo, abre «Comercial».", "ok")
            return
        if fila["estado"] != "aceptada":                 # el botón solo aparece cuando el cliente ya la aceptó
            return
        ui.separator()
        conv = st.get("produccion.cot_conv")
        if not conv or conv.get("id") != fila["id"]:
            ui.label("El cliente aceptó esta cotización: puedes crear su contrato.", "muted")
            ui.button("Convertir en contrato", "produccion.cot_convertir_ver", {"id": fila["id"]})
            return
        ui.label("Convertir en contrato", "title")
        ui.label(f"Se creará un contrato en «Comercial» con estos datos de la cotización {fila['codigo']}.", "muted")
        cli = cli_por_id.get(fila["cliente_id"])
        ui.kv("Cliente", cli["nombre"] if cli else "—")
        ui.kv("Tipo", TIPOS.get(fila["tipo"], "—"))
        ui.kv("Valor (total con IVA de la cotización)", _total_tabla(items, fila["iva_pct"]))
        if not items:
            ui.label("Esta cotización no tiene ítems: el contrato quedará con valor $ 0.", "warn")
        ui.label("El valor queda fijo: es el total con IVA de hoy. Después el contrato es independiente de la "
                 "cotización.", "muted")
        if st.get("produccion.cot_conv_aviso"):
            ui.label(st["produccion.cot_conv_aviso"], "warn")
        b = conv.get("borrador") or {}
        ui.label("Vigencia del contrato: complétala aquí (la cotización no la trae). El resto se ajusta en «Comercial».",
                 "muted")
        ui.form("produccion.cot_conv_campo", [
            {"key": "codigo", "label": "Código", "kind": "text", "value": b.get("codigo", ""),
             "placeholder": "Por ejemplo RRC-2026-001"},
            {"key": "desde", "label": "Desde", "kind": "date", "value": b.get("desde", ""),
             "placeholder": "DD/MM/AAAA"},
            {"key": "hasta", "label": "Hasta", "kind": "date", "value": b.get("hasta", ""),
             "placeholder": "DD/MM/AAAA"}])
        with ui.row():
            ui.button("Crear contrato", "produccion.cot_convertir", {"id": fila["id"]})
            ui.button("Cancelar", "produccion.cot_convertir_ver")

    def _confirmar(self, ui: UI, fila: dict) -> None:
        ui.label(f"¿Archivar la cotización {fila['codigo']}?", "title")
        ui.label("Dejará de aparecer en la lista. No se borra nada: puedes restaurarla desde «Archivados».")
        with ui.row():
            ui.button("Archivar", "cotizacion.archivar", {"id": fila["id"]})
            ui.button("Cancelar", "produccion.cot_cerrar")

    @staticmethod
    def _valores(cli_por_id: dict, fila: dict) -> dict:
        cli = cli_por_id.get(fila["cliente_id"])
        return {"codigo": fila["codigo"], "cliente_id": cli["nombre"] if cli else "",
                "tipo": TIPOS.get(fila["tipo"], ""), "fecha": C.fecha_corta(fila["fecha"]),
                "valido_hasta": C.fecha_corta(fila["valido_hasta"]) if fila["valido_hasta"] else "",
                "estado": COT_ESTADOS.get(fila["estado"], ""),
                "iva_pct": "" if fila["iva_pct"] is None else str(fila["iva_pct"]),
                "descripcion": fila["descripcion"] or ""}

    def _campos(self, cli_por_id: dict, v: dict) -> list[dict]:
        activos = sorted((r["nombre"] for r in cli_por_id.values() if not r["archived"]), key=entities.norm)
        cliente = v.get("cliente_id") if isinstance(v.get("cliente_id"), str) else ""
        op_cli = _con_valor(["(elige un cliente)", *activos], cliente, "archivado")
        if cliente and cliente not in op_cli:
            cliente = op_cli[-1]
        return [{"key": "codigo", "label": "Código", "kind": "text", "value": v.get("codigo", ""),
                 "placeholder": "Por ejemplo COT-2026-001"},
                {"key": "cliente_id", "label": "Cliente", "kind": "select", "value": cliente or "(elige un cliente)",
                 "options": op_cli},
                {"key": "tipo", "label": "Tipo", "kind": "select", "value": v.get("tipo") or "(elige el tipo)",
                 "options": ["(elige el tipo)", "Pauta", "Patrocinio"]},
                {"key": "fecha", "label": "Fecha", "kind": "date", "value": v.get("fecha", ""),
                 "placeholder": "DD/MM/AAAA"},
                {"key": "valido_hasta", "label": "Válido hasta", "kind": "date", "value": v.get("valido_hasta", ""),
                 "placeholder": "Opcional, DD/MM/AAAA"},
                {"key": "estado", "label": "Estado", "kind": "select", "value": v.get("estado") or "Borrador",
                 "options": [*COT_ESTADOS.values()]},
                {"key": "iva_pct", "label": "IVA (%) — 0 si es exenta", "kind": "text", "value": v.get("iva_pct", ""),
                 "placeholder": "Por defecto 19"},
                {"key": "descripcion", "label": "Descripción", "kind": "text", "value": v.get("descripcion", ""),
                 "placeholder": "Opcional. Sin datos personales"}]

    # -- sub-tabla de ítems + pie con subtotal, IVA y total ------------------------------------------------------------
    def _items(self, ui: UI, ctx: sdk.Context, cot: dict, items: list[dict]) -> None:
        st = ctx.state
        ui.separator()
        ui.label(f"Ítems de {cot['codigo']}", "title")
        coti_sel = st.get("produccion.coti_sel")
        if not coti_sel or coti_sel.get("id") is not None or coti_sel.get("archivar"):
            ui.button("Nuevo ítem", "produccion.coti_ver")
        if st.get("produccion.coti_aviso"):
            ui.label(st["produccion.coti_aviso"], "warn")
        if st.get("produccion.coti_listo"):
            ui.label(st["produccion.coti_listo"], "ok")
        if coti_sel:
            self._seleccion_item(ui, items, coti_sel)
        activos = [i for i in items if not i["archived"]]
        if activos:
            self._tabla_items(ui, activos)
            try:
                neto, iva, total = totales(items, cot["iva_pct"])
            except ValueError:
                ui.label("El total es demasiado grande para mostrarlo. Revisa las cantidades y los valores.", "warn")
            else:
                ui.label(f"Subtotal (neto): {_pesos(neto)}", "normal")
                ui.label(f"IVA ({cot['iva_pct']} %{', exenta' if not cot['iva_pct'] else ''}): {_pesos(iva)}", "normal")
                ui.label(f"Total: {_pesos(total)}", "big")
        else:
            ui.label("Aún no hay ítems en esta cotización. Agrega el primero con «Nuevo ítem».", "muted")

    @staticmethod
    def _acciones_item(it: dict):
        return UI.actions(("Editar", "produccion.coti_ver", {"id": it["id"]}),
                          ("Archivar", "produccion.coti_ver", {"id": it["id"], "archivar": True}))

    def _tabla_items(self, ui: UI, items: list[dict]) -> None:
        rows = [[it["concepto"], str(it["cantidad"]), _pesos(it["valor_unitario"]),
                 "—" if not it["descuento_pct"] else str(it["descuento_pct"]),
                 _pesos(subtotal_item(it)), self._acciones_item(it)] for it in items]
        ui.table(["Concepto", "Cantidad", "Valor unit.", "Desc. %", "Subtotal", "Acciones"], rows, narrow_hide=[3])

    def _seleccion_item(self, ui: UI, items: list[dict], sel: dict) -> None:
        fila = None
        if sel.get("id") is not None:
            fila = next((i for i in items if i["id"] == sel["id"]), None)
            if fila is None:
                return
        if sel.get("archivar"):
            self._confirmar_item(ui, fila)
            return
        borrador = sel.get("borrador") if fila is None else None
        ui.label("Nuevo ítem" if fila is None else fila["concepto"], "title")
        valores = ({k: x if isinstance(x, str) else "" for k, x in borrador.items()} if borrador is not None
                   else self._valores_item(fila))
        ui.form("produccion.coti_campo", self._campos_item(valores))
        ui.label("Rellena los campos y pulsa «Guardar»." if borrador is not None
                 else "Los cambios se guardan al salir de cada campo.", "muted")
        with ui.row():
            if borrador is not None:
                ui.button("Guardar", "produccion.coti_guardar")
                ui.button("Cancelar", "produccion.coti_cerrar")
            else:
                ui.button("Listo", "produccion.coti_cerrar")

    def _confirmar_item(self, ui: UI, fila: dict) -> None:
        ui.label(f"¿Archivar el ítem «{fila['concepto']}»?", "title")
        ui.label("Dejará de sumar al total y de verse aquí. Queda guardado en la base, pero esta pantalla todavía no "
                 "permite recuperarlo.")
        with ui.row():
            ui.button("Archivar", "cotizacion_item.archivar", {"id": fila["id"]})
            ui.button("Cancelar", "produccion.coti_cerrar")

    @staticmethod
    def _valores_item(fila: dict) -> dict:
        return {"concepto": fila["concepto"],
                "cantidad": "" if fila["cantidad"] is None else str(fila["cantidad"]),
                "valor_unitario": "" if fila["valor_unitario"] is None else f"{fila['valor_unitario']:,}".replace(",", "."),
                "descuento_pct": "" if fila["descuento_pct"] is None else str(fila["descuento_pct"])}

    def _campos_item(self, v: dict) -> list[dict]:
        return [{"key": "concepto", "label": "Concepto", "kind": "text", "value": v.get("concepto", ""),
                 "placeholder": "Por ejemplo Cuña 30s franja mañana"},
                {"key": "cantidad", "label": "Cantidad", "kind": "text", "value": v.get("cantidad", ""),
                 "placeholder": "Por ejemplo 60"},
                {"key": "valor_unitario", "label": "Valor unitario (COP)", "kind": "text",
                 "value": v.get("valor_unitario", ""), "placeholder": "Por ejemplo 50.000"},
                {"key": "descuento_pct", "label": "Descuento (%)", "kind": "text", "value": v.get("descuento_pct", ""),
                 "placeholder": "Opcional, de 0 a 100"}]
