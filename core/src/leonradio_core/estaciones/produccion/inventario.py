"""Inventario de equipos de estudio (B1a): entidad Equipo, dueña Producción.

Calca la forma de `comercial.py`, pero para una sola entidad: reutiliza sus validadores (`_valor`, `_vacio`, `_fecha`) y
el patrón de avisos del panel, con estado propio (`produccion.inv_*`) para no pisar «Comercial». Los mensajes van con la
etiqueta del formulario, nunca con nombres de columna ni SQL. No toca `paneles.py` (convivencia con A6b).
"""

from __future__ import annotations

import re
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
    def run() -> None:
        entities.check_id(id)
        n = host.entities.list("mantenimiento", where={"equipo_id": id}, limit=1)["total"]  # mantenimientos sin archivar
        if n:
            raise ValueError(f"este equipo tiene {n} mantenimiento{'s' if n != 1 else ''} activo{'s' if n != 1 else ''}. "
                             "Archívalo" + ("s" if n != 1 else "") + " primero en la pestaña «Mantenimientos»")
        host.entities.writer("produccion").archive("equipo", id, who=who)
    _seguro(run)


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


# ======================================================================================================================
# Mantenimiento de equipos (B1b): entidad «mantenimiento», dueña Producción. Calca la forma del inventario de arriba.
# ======================================================================================================================
MNT_CLAVES = ("equipo_id", "fecha", "tipo", "estado", "descripcion", "costo_cop", "proxima_revision",
              "responsable_id", "proveedor", "notas")
MNT_ETIQUETA = {"equipo_id": "equipo", "fecha": "fecha", "tipo": "tipo", "estado": "estado",
                "descripcion": "descripción", "costo_cop": "costo", "proxima_revision": "próxima revisión",
                "responsable_id": "responsable", "proveedor": "proveedor", "notas": "notas"}
MNT_TIPOS = {"preventivo": "Preventivo", "correctivo": "Correctivo"}
MNT_ESTADOS = {"programado": "Programado", "hecho": "Hecho"}
MNT_TIPO_POR_LABEL = {v: k for k, v in MNT_TIPOS.items()}
MNT_EST_POR_LABEL = {v: k for k, v in MNT_ESTADOS.items()}
MNT_SIN_REGISTRO = "No se guardó: abre primero un mantenimiento con «Editar» o con «Nuevo mantenimiento»."
MNT_AUTONUM = re.compile(r"\(n\.º (\d{1,18})\)$")  # desambigua homónimos en el select, como Dirección


def _opcion_persona(personas: list[dict], p: dict) -> str:
    """«Nombre» o «Nombre (n.º 7)» si hay otra persona homónima (los nombres de personas pueden repetirse)."""
    repetido = sum(1 for x in personas if entities.norm(x["nombre"]) == entities.norm(p["nombre"])) > 1
    return f"{p['nombre']} (n.º {p['id']})" if repetido else p["nombre"]


def _fecha_mnt(v, etiqueta: str) -> date:
    """Como `_fecha_adq` pero con la etiqueta que toque: acepta DD/MM/AAAA o AAAA-MM-DD, de 1970 a 2100."""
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


def preparar_mnt(reg, actual: dict | None, valores: dict, parcial: bool = False) -> dict:
    """Valores de la API → columnas validadas. `actual` = fila guardada al editar.
    `parcial=True` (borrador del panel): solo el formato de lo que llega, sin el obligatorio."""
    for k in valores:
        if k not in MNT_CLAVES:
            raise ValueError(f"«Mantenimiento» no tiene el campo «{k}»")
    v = {k: (None if C._vacio(x) else x) for k, x in valores.items()}
    if not parcial:
        for k in ("equipo_id", "fecha"):
            if (actual is None and v.get(k) is None) or (k in v and v[k] is None):
                raise ValueError(f"falta «{MNT_ETIQUETA[k]}»")
    out = dict(v)
    if v.get("equipo_id") is not None:
        equipo = C._fila(reg, "equipo", v["equipo_id"], "elige un equipo de la lista")
        if equipo["archived"]:
            raise ValueError("elige un equipo activo")
        out["equipo_id"] = equipo["id"]
    if v.get("tipo") is not None:
        tipo = v["tipo"].strip().lower() if isinstance(v["tipo"], str) else None
        if tipo not in MNT_TIPOS:
            raise ValueError("elige un tipo de la lista")
        out["tipo"] = tipo
    if v.get("estado") is not None:
        est = v["estado"].strip().lower() if isinstance(v["estado"], str) else None
        if est not in MNT_ESTADOS:
            raise ValueError("elige un estado de la lista")
        out["estado"] = est
    if v.get("fecha") is not None:
        out["fecha"] = _fecha_mnt(v["fecha"], "fecha").isoformat()
    if v.get("proxima_revision") is not None:
        out["proxima_revision"] = _fecha_mnt(v["proxima_revision"], "próxima revisión").isoformat()
    if v.get("costo_cop") is not None:
        try:
            out["costo_cop"] = C._valor(v["costo_cop"])
        except ValueError as exc:
            raise ValueError("«costo» va en pesos, sin centavos" if "centavos" in str(exc)
                             else "«costo» debe ser un monto en pesos, por ejemplo 150.000") from None
    if v.get("responsable_id") is not None:
        persona = C._fila(reg, "persona", v["responsable_id"], "elige una persona de la lista")
        if persona["archived"]:
            raise ValueError("elige una persona activa")
        out["responsable_id"] = persona["id"]
    return out


def _mnt_mensaje(exc: ValueError) -> ValueError:
    text = str(exc)
    if text.startswith("«Mantenimiento» no tiene el campo"):
        return ValueError(text)
    for col, etiqueta in sorted(MNT_ETIQUETA.items(), key=lambda kv: -len(kv[0])):
        text = text.replace(f"«{col}»", f"«{etiqueta}»")
    return ValueError(text)


def _mnt_seguro(fn):
    try:
        return fn()
    except ValueError as exc:
        raise _mnt_mensaje(exc) from None
    except (sqlite3.Error, OverflowError) as exc:
        sdk.log.warning("Producción: no se pudo guardar el mantenimiento (%s)", type(exc).__name__)
        raise ValueError(C.INESPERADO) from None


def crear_mnt(host, valores: dict, who: str) -> int:
    return _mnt_seguro(lambda: host.entities.writer("produccion").create(
        "mantenimiento", preparar_mnt(host.entities, None, valores), who=who))


def editar_mnt(host, id, valores: dict, who: str) -> None:
    def run() -> None:
        actual = host.entities.get("mantenimiento", entities.check_id(id))
        if actual["archived"]:
            raise ValueError("el mantenimiento está archivado: restáuralo primero")
        limpio = preparar_mnt(host.entities, actual, valores)
        if limpio:
            host.entities.writer("produccion").update("mantenimiento", id, limpio, who=who)
    _mnt_seguro(run)


def archivar_mnt(host, id, who: str) -> None:
    _mnt_seguro(lambda: host.entities.writer("produccion").archive("mantenimiento", entities.check_id(id), who=who))


def restaurar_mnt(host, id, who: str) -> None:
    def run() -> None:
        actual = host.entities.get("mantenimiento", entities.check_id(id))
        equipo = host.entities.get("equipo", actual["equipo_id"])
        if equipo["archived"]:
            raise ValueError(f"el equipo «{equipo['nombre']}» está archivado: restáuralo primero en la pestaña «Equipos»")
        host.entities.writer("produccion").restore("mantenimiento", id, who=who)
    _mnt_seguro(run)


def _rotulo_mnt(reg, fila: dict) -> str:
    """Cómo se nombra un mantenimiento en los avisos (el equipo puede estar archivado: se lee igual por id)."""
    try:
        nombre = reg.get("equipo", fila["equipo_id"])["nombre"]
    except ValueError:
        nombre = "equipo"
    return f"Mantenimiento de «{nombre}» del {C.fecha_corta(fila['fecha'])}"


def avisar_mnt(ctx, aviso: str | None = None, listo: str | None = None) -> None:
    ctx.set_state("produccion.mnt_aviso", aviso)
    ctx.set_state("produccion.mnt_listo", listo)


def del_formulario_mnt(reg, clave: str, raw):
    """Texto de un campo del panel → valor de la API (los select muestran nombres; las fechas van en DD/MM/AAAA)."""
    if not isinstance(raw, str):
        return raw
    if clave in ("equipo_id", "tipo", "estado", "responsable_id") and raw.startswith(("(elige", "(sin")):
        return None
    texto = raw.strip()
    if not texto:
        return None
    if clave == "equipo_id":
        if texto.endswith(" (archivado)"):
            raise ValueError("ese equipo está archivado: elige uno activo")
        hallado = reg.list("equipo", where={"nombre_norm": entities.norm(texto)}, limit=1)["items"]
        if not hallado:
            raise ValueError("elige un equipo de la lista")
        return hallado[0]["id"]
    if clave == "responsable_id":
        m = MNT_AUTONUM.search(texto)
        if m:
            return int(m.group(1))
        if texto.endswith(" (archivada)"):
            raise ValueError("esa persona está archivada: elige una activa")
        hallado = reg.list("persona", where={"nombre_norm": entities.norm(texto)}, limit=1)["items"]
        if not hallado:
            raise ValueError("elige una persona de la lista")
        return hallado[0]["id"]
    if clave == "tipo":
        return MNT_TIPO_POR_LABEL.get(texto, texto)
    if clave == "estado":
        return MNT_EST_POR_LABEL.get(texto, texto)
    if clave in ("fecha", "proxima_revision"):
        m = C.FECHA_LOCAL.match(texto)
        if m:
            try:
                return date(int(m.group(3)), int(m.group(2)), int(m.group(1))).isoformat()
            except ValueError:
                raise ValueError(f"«{MNT_ETIQUETA[clave]}» debe ser una fecha, por ejemplo 01/12/2026") from None
    return texto


def _texto_del_campo_mnt(clave: str, raw) -> str:
    if isinstance(raw, str):
        return raw
    if raw is None:
        return ""
    raise ValueError(f"«{MNT_ETIQUETA[clave]}» no es un valor válido")


def register_mnt(host: sdk.Host) -> None:
    reg = host.entities

    host.register_command("mantenimiento.crear",
                          lambda ctx, **valores: crear_mnt(host, valores, ctx.principal), risk="datos")
    host.register_command("mantenimiento.editar",
                          lambda ctx, id, **valores: editar_mnt(host, id, valores, ctx.principal), risk="datos")

    def archivar_cmd(ctx, id) -> None:
        try:
            archivar_mnt(host, id, ctx.principal)
        except ValueError as exc:
            avisar_mnt(ctx, aviso=f"No se pudo archivar: {exc}.")
            raise
        avisar_mnt(ctx, listo=f"{_rotulo_mnt(reg, reg.get('mantenimiento', id))} archivado. "
                              "Puedes restaurarlo desde «Archivados».")
        ctx.set_state("produccion.mnt_sel", None)

    def restaurar_cmd(ctx, id) -> None:
        try:
            restaurar_mnt(host, id, ctx.principal)
        except ValueError as exc:
            avisar_mnt(ctx, aviso=f"No se pudo restaurar: {exc}.")
            raise
        avisar_mnt(ctx, listo=f"{_rotulo_mnt(reg, reg.get('mantenimiento', id))} restaurado. "
                              "Vuelve a estar en «Activos».")
        ctx.set_state("produccion.mnt_sel", None)

    host.register_command("mantenimiento.archivar", archivar_cmd, risk="datos")
    host.register_command("mantenimiento.restaurar", restaurar_cmd, risk="datos")

    def ver(ctx, id=None, archivar=False) -> None:
        if id is not None:
            reg.get("mantenimiento", entities.check_id(id))
        elif archivar:
            raise ValueError("elige qué archivar")
        sel = {"id": id}
        if id is None:
            sel["borrador"] = {}
        if archivar:
            sel["archivar"] = True
        ctx.set_state("produccion.mnt_sel", sel)
        avisar_mnt(ctx)

    def cerrar(ctx) -> None:
        ctx.set_state("produccion.mnt_sel", None)
        avisar_mnt(ctx)

    def campo(ctx, **valores) -> None:
        sel = ctx.state.get("produccion.mnt_sel")
        if not sel or sel.get("archivar"):
            avisar_mnt(ctx, aviso=MNT_SIN_REGISTRO)
            raise ValueError("elige primero qué editar")
        try:
            if sel["id"] is None:                       # borrador: se anota lo escrito (no se pierde) y se valida el formato
                preparar_mnt(reg, None, {k: None for k in valores}, parcial=True)   # solo claves conocidas
                valores = {k: _texto_del_campo_mnt(k, raw) for k, raw in valores.items()}
                sel = {**sel, "borrador": {**sel["borrador"], **valores}}
                ctx.set_state("produccion.mnt_sel", sel)
                api = {k: del_formulario_mnt(reg, k, raw) for k, raw in valores.items()}
                _mnt_seguro(lambda: preparar_mnt(reg, None, api, parcial=True))
            else:
                api = {k: del_formulario_mnt(reg, k, raw) for k, raw in valores.items()}
                editar_mnt(host, sel["id"], api, ctx.principal)
        except ValueError as exc:
            avisar_mnt(ctx, aviso=f"No se guardó: {_mnt_mensaje(exc)}.")
            raise
        avisar_mnt(ctx)

    def guardar(ctx) -> int:
        sel = ctx.state.get("produccion.mnt_sel")
        if not sel or sel.get("id") is not None or sel.get("archivar"):
            avisar_mnt(ctx, aviso=MNT_SIN_REGISTRO)
            raise ValueError("no hay nada nuevo que guardar")
        try:
            api = {k: del_formulario_mnt(reg, k, raw) for k, raw in sel["borrador"].items()}
            nuevo = crear_mnt(host, api, ctx.principal)
        except ValueError as exc:
            avisar_mnt(ctx, aviso=f"No se guardó: {_mnt_mensaje(exc)}.")
            raise
        ctx.set_state("produccion.mnt_sel", {"id": nuevo})
        avisar_mnt(ctx, listo=f"{_rotulo_mnt(reg, reg.get('mantenimiento', nuevo))} creado.")
        return nuevo

    def archivados(ctx, ver=None) -> None:
        avisar_mnt(ctx)
        actual = bool(ctx.state.get("produccion.mnt_archivados"))
        ctx.set_state("produccion.mnt_archivados", (not actual) if ver is None else bool(ver))
        ctx.set_state("produccion.mnt_sel", None)
        ctx.set_state("produccion.mnt_offset", 0)

    def pagina(ctx, offset) -> None:
        avisar_mnt(ctx)
        if isinstance(offset, bool) or not isinstance(offset, int):
            raise ValueError("la página no es válida")
        ctx.set_state("produccion.mnt_offset", max(0, min(offset, 2 ** 62)))

    for name, fn, risk in (("produccion.mnt_ver", ver, "normal"), ("produccion.mnt_cerrar", cerrar, "normal"),
                           ("produccion.mnt_campo", campo, "datos"), ("produccion.mnt_guardar", guardar, "datos"),
                           ("produccion.mnt_archivados", archivados, "normal"), ("produccion.mnt_pagina", pagina, "normal")):
        host.register_command(name, fn, risk=risk)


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
        try:
            mantenimientos = C.todas(ctx.entities, "mantenimiento", include_archived=True)
        except Exception:  # noqa: BLE001 - nunca el texto técnico en pantalla
            sdk.log.exception("Producción: no se pudo leer los mantenimientos")
            ui.label("No se pudo cargar el inventario. Vuelve a intentarlo; si sigue igual, avisa a quien administra la "
                     "plataforma.", "warn")
            ui.button("Reintentar", "produccion.inv_cerrar")
            return
        por_id = {r["id"]: r for r in equipos}
        with ui.tabs("produccion.inventario") as t:
            with t.tab("Equipos"):
                self._equipos(ui, ctx, equipos)
            with t.tab("Mantenimientos"):
                self._mantenimientos(ui, ctx, equipos, mantenimientos, por_id)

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
                {"key": "fecha_adquisicion", "label": "Fecha de adquisición", "kind": "date",
                 "value": v.get("fecha_adquisicion", ""), "placeholder": "Opcional, DD/MM/AAAA"},
                {"key": "valor_cop", "label": "Valor (COP)", "kind": "text", "value": v.get("valor_cop", ""),
                 "placeholder": "Opcional, por ejemplo 1.500.000"},
                {"key": "notas", "label": "Notas", "kind": "text", "value": v.get("notas", ""),
                 "placeholder": "Opcional. Sin datos personales"}]

    # -- pestaña «Mantenimientos»: lista global con columna Equipo ------------------------------------------------------
    @staticmethod
    def _con_valor(opciones: list[str], valor, sufijo: str) -> list[str]:
        """Si lo guardado ya no está entre las opciones (archivado), se agrega al final para no mostrar un select vacío."""
        if not isinstance(valor, str):
            return opciones
        if valor and valor not in opciones:
            opciones.append(valor if valor.endswith(")") else f"{valor} ({sufijo})")
        return opciones

    def _mantenimientos(self, ui: UI, ctx: sdk.Context, equipos: list[dict], mantenimientos: list[dict],
                        por_id: dict) -> None:
        st = ctx.state
        if st.get("produccion.mnt_aviso"):
            ui.label(st["produccion.mnt_aviso"], "warn")
        if st.get("produccion.mnt_listo"):
            ui.label(st["produccion.mnt_listo"], "ok")
        archivados = bool(st.get("produccion.mnt_archivados"))
        falta = None if any(not r["archived"] for r in equipos) else (
            "Primero crea un equipo en la pestaña «Equipos».", "normal")
        with ui.row():
            if not archivados and not falta:
                ui.button("Nuevo mantenimiento", "produccion.mnt_ver")
            ui.button("Activos", "produccion.mnt_archivados", {"ver": False}, size="sm", selected=not archivados)
            ui.button("Archivados", "produccion.mnt_archivados", {"ver": True}, size="sm", selected=archivados)
        sel = st.get("produccion.mnt_sel")
        if sel:
            self._seleccion_mnt(ui, ctx, equipos, mantenimientos, por_id, sel)
        filas = [r for r in mantenimientos if bool(r["archived"]) == archivados]
        if not filas:
            if archivados:
                ui.label("No hay mantenimientos archivados.", "muted")
            elif falta:
                ui.label(*falta)
            else:
                ui.label("Aún no hay mantenimientos.")
                ui.label("Registra el primero con «Nuevo mantenimiento».", "muted")
                n = len(mantenimientos)
                if n:
                    ui.label(f"Hay {n} archivado{'s' if n != 1 else ''}; míral{'os' if n != 1 else 'o'} en «Archivados».",
                             "muted")
            return
        filas.sort(key=lambda r: (r["fecha"], r["id"]), reverse=True)
        total = len(filas)
        offset = int(st.get("produccion.mnt_offset") or 0)
        if offset >= total:
            offset = max(0, (total - 1) // POR_PAGINA * POR_PAGINA)
        pagina = filas[offset:offset + POR_PAGINA]
        self._tabla_mnt(ui, pagina, por_id, archivados)
        if total > POR_PAGINA:
            ui.label(f"{offset + 1}–{offset + len(pagina)} de {total}", "muted")
            with ui.row():
                if offset > 0:
                    ui.button("Anteriores", "produccion.mnt_pagina", {"offset": max(0, offset - POR_PAGINA)}, size="sm")
                if offset + POR_PAGINA < total:
                    ui.button("Siguientes", "produccion.mnt_pagina", {"offset": offset + POR_PAGINA}, size="sm")
        else:
            ui.label(f"{total} mantenimiento{'s' if total != 1 else ''}", "muted")

    @staticmethod
    def _acciones_mnt(r: dict, archivados: bool):
        if archivados:
            return UI.actions(("Restaurar", "mantenimiento.restaurar", {"id": r["id"]}))
        return UI.actions(("Editar", "produccion.mnt_ver", {"id": r["id"]}),
                          ("Archivar", "produccion.mnt_ver", {"id": r["id"], "archivar": True}))

    def _tabla_mnt(self, ui: UI, filas: list[dict], por_id: dict, archivados: bool) -> None:
        rows = []
        for r in filas:
            eq = por_id.get(r["equipo_id"])
            nombre = (f"{eq['nombre']} (archivado)" if eq["archived"] else eq["nombre"]) if eq else "—"
            rows.append([nombre, C.fecha_corta(r["fecha"]), MNT_TIPOS.get(r["tipo"], "—"),
                         MNT_ESTADOS.get(r["estado"], "—"), _pesos(r["costo_cop"]), self._acciones_mnt(r, archivados)])
        ui.table(["Equipo", "Fecha", "Tipo", "Estado", "Costo (COP)", "Acciones"], rows, narrow_hide=[2, 4])

    def _seleccion_mnt(self, ui: UI, ctx: sdk.Context, equipos: list[dict], mantenimientos: list[dict], por_id: dict,
                       sel: dict) -> None:
        fila = None
        if sel.get("id") is not None:
            fila = next((r for r in mantenimientos if r["id"] == sel["id"]), None)
            if fila is None:
                return
        if sel.get("archivar"):
            self._confirmar_mnt(ui, ctx, fila)
            return
        borrador = sel.get("borrador") if fila is None else None
        ui.label("Nuevo mantenimiento" if fila is None else _rotulo_mnt(ctx.entities, fila), "title")
        valores = ({k: x if isinstance(x, str) else "" for k, x in borrador.items()} if borrador is not None
                   else self._valores_mnt(ctx, por_id, fila))
        ui.form("produccion.mnt_campo", self._campos_mnt(ctx, equipos, valores))
        ui.label("Rellena los campos y pulsa «Guardar»." if borrador is not None
                 else "Los cambios se guardan al salir de cada campo.", "muted")
        with ui.row():
            if borrador is not None:
                ui.button("Guardar", "produccion.mnt_guardar")
                ui.button("Cancelar", "produccion.mnt_cerrar")
            else:
                ui.button("Cerrar", "produccion.mnt_cerrar")

    def _confirmar_mnt(self, ui: UI, ctx: sdk.Context, fila: dict) -> None:
        ui.label("¿Archivar este mantenimiento?", "title")
        ui.label(_rotulo_mnt(ctx.entities, fila) + ".")
        ui.label("Dejará de aparecer en la lista. No se borra nada: puedes restaurarlo desde «Archivados».")
        with ui.row():
            ui.button("Archivar", "mantenimiento.archivar", {"id": fila["id"]})
            ui.button("Cancelar", "produccion.mnt_cerrar")

    def _valores_mnt(self, ctx: sdk.Context, por_id: dict, fila: dict) -> dict:
        eq = por_id.get(fila["equipo_id"])
        resp = ""
        if fila["responsable_id"]:
            try:
                p = ctx.entities.get("persona", fila["responsable_id"])
                resp = p["nombre"] if p["archived"] else _opcion_persona(
                    ctx.entities.list("persona", limit=1000)["items"], p)
            except ValueError:
                resp = ""
        return {"equipo_id": eq["nombre"] if eq else "",
                "fecha": C.fecha_corta(fila["fecha"]),
                "tipo": MNT_TIPOS.get(fila["tipo"], ""), "estado": MNT_ESTADOS.get(fila["estado"], ""),
                "descripcion": fila["descripcion"] or "",
                "costo_cop": "" if fila["costo_cop"] is None else f"{fila['costo_cop']:,}".replace(",", "."),
                "proxima_revision": C.fecha_corta(fila["proxima_revision"]) if fila["proxima_revision"] else "",
                "responsable_id": resp, "proveedor": fila["proveedor"] or "", "notas": fila["notas"] or ""}

    def _campos_mnt(self, ctx: sdk.Context, equipos: list[dict], v: dict) -> list[dict]:
        activos = sorted((r["nombre"] for r in equipos if not r["archived"]), key=entities.norm)
        equipo = v.get("equipo_id") if isinstance(v.get("equipo_id"), str) else ""
        op_eq = self._con_valor(["(elige un equipo)", *activos], equipo, "archivado")
        if equipo and equipo not in op_eq:
            equipo = op_eq[-1]
        lista = ctx.entities.list("persona", limit=1000)["items"]
        personas = sorted((_opcion_persona(lista, p) for p in lista), key=entities.norm)
        resp = v.get("responsable_id") if isinstance(v.get("responsable_id"), str) else ""
        op_resp = self._con_valor(["(sin responsable)", *personas], resp, "archivada")
        if resp and resp not in op_resp:
            resp = op_resp[-1]
        return [{"key": "equipo_id", "label": "Equipo", "kind": "select", "value": equipo or "(elige un equipo)",
                 "options": op_eq},
                {"key": "fecha", "label": "Fecha", "kind": "date", "value": v.get("fecha", ""),
                 "placeholder": "Obligatoria, DD/MM/AAAA"},
                {"key": "tipo", "label": "Tipo", "kind": "select", "value": v.get("tipo") or "(elige un tipo)",
                 "options": ["(elige un tipo)", *MNT_TIPOS.values()]},
                {"key": "estado", "label": "Estado", "kind": "select", "value": v.get("estado") or "(elige un estado)",
                 "options": ["(elige un estado)", *MNT_ESTADOS.values()]},
                {"key": "descripcion", "label": "Descripción", "kind": "text", "value": v.get("descripcion", ""),
                 "placeholder": "Opcional, qué se hizo o se hará"},
                {"key": "costo_cop", "label": "Costo (COP)", "kind": "text", "value": v.get("costo_cop", ""),
                 "placeholder": "Opcional, por ejemplo 150.000"},
                {"key": "proxima_revision", "label": "Próxima revisión", "kind": "date",
                 "value": v.get("proxima_revision", ""), "placeholder": "Opcional, DD/MM/AAAA"},
                {"key": "responsable_id", "label": "Responsable", "kind": "select",
                 "value": resp or "(sin responsable)", "options": op_resp},
                {"key": "proveedor", "label": "Proveedor", "kind": "text", "value": v.get("proveedor", ""),
                 "placeholder": "Opcional. Nombre de la empresa, sin datos personales"},
                {"key": "notas", "label": "Notas", "kind": "text", "value": v.get("notas", ""),
                 "placeholder": "Opcional. Sin datos personales"}]
