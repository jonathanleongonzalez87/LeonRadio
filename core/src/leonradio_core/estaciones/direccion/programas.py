"""Reglas del panel «Programas» de Dirección: programas y personas (responsables).

Capa propia para las validaciones (nombre único sin importar mayúsculas, color de la paleta, responsable activo). Los comandos
genéricos `programa.*` y `persona.*` (`register_crud`) siguen existiendo; el color lo valida el propio marco (`choices`).
Los mensajes van con las etiquetas del formulario, nunca con columnas ni SQL.
"""

from __future__ import annotations

import re
import sqlite3

from ... import entities, paleta, sdk

NOMBRE = {"programa": "Programa", "persona": "Persona"}
CLAVES = {"programa": ("nombre", "formato", "concepto", "estado", "responsable_id", "color",
                       "publico", "tono", "slogan", "suena", "evita"),
          "persona": ("nombre", "rol", "notas")}
ETIQUETA = {"programa": {"nombre": "nombre", "nombre_norm": "nombre", "formato": "formato", "concepto": "concepto",
                         "estado": "estado", "responsable_id": "responsable", "color": "color",
                         "publico": "público", "tono": "tono", "slogan": "eslogan", "suena": "qué suena",
                         "evita": "qué se evita"},
            "persona": {"nombre": "nombre", "nombre_norm": "nombre", "rol": "rol", "notas": "notas"}}
ESTADOS = {"idea": "Idea", "activo": "Activo", "pausado": "Pausado", "finalizado": "Finalizado"}
ROLES = {"locutor": "Locutor", "productor": "Productor", "tecnico": "Técnico", "director": "Director", "otro": "Otro"}
INESPERADO = ("ocurrió un problema al guardar. Vuelve a intentarlo; si sigue igual, avisa a quien administra la "
              "plataforma")
SIN_REGISTRO = "No se guardó: abre primero un registro con «Editar» o con «Nuevo …»."
MAX_TEXTO = 2000
AUTONUM = re.compile(r"\(n\.º (\d{1,18})\)$")


def _vacio(v) -> bool:
    return v is None or (isinstance(v, str) and not v.strip())


def _clave(texto, tabla: dict, malo: str) -> str:
    t = texto.strip().lower() if isinstance(texto, str) else None
    for k, n in tabla.items():
        if t in (k, n.lower()):
            return k
    raise ValueError(malo)


def preparar(reg, entidad: str, actual: dict | None, valores: dict, parcial: bool = False) -> dict:
    for k in valores:
        if k not in CLAVES[entidad]:
            raise ValueError(f"«{NOMBRE[entidad]}» no tiene el campo «{k}»")
    v = {k: (None if _vacio(x) else x) for k, x in valores.items()}
    if not parcial and ((actual is None and v.get("nombre") is None) or ("nombre" in v and v["nombre"] is None)):
        raise ValueError("falta «nombre»")
    out = {k: x for k, x in v.items()
           if k in ("nombre", "formato", "concepto", "notas", "publico", "tono", "slogan", "suena", "evita")}
    if isinstance(out.get("nombre"), str):
        otros = reg.list(entidad, where={"nombre_norm": entities.norm(out["nombre"])}, include_archived=True, limit=1)["items"] \
            if entidad == "programa" else []
        if otros and (actual is None or otros[0]["id"] != actual["id"]):
            raise ValueError("ya existe un programa con ese nombre")
    if v.get("estado") is not None:
        out["estado"] = _clave(v["estado"], ESTADOS, "el estado debe ser idea, activo, pausado o finalizado")
    elif "estado" in v:
        out["estado"] = None
    if v.get("rol") is not None:
        out["rol"] = _clave(v["rol"], ROLES, "el rol debe ser locutor, productor, técnico, director u otro")
    elif "rol" in v:
        out["rol"] = None
    if v.get("responsable_id") is not None:
        try:
            p = reg.get("persona", entities.check_id(v["responsable_id"]))
        except ValueError:
            p = None
        if not p or p["archived"]:
            raise ValueError("elige una persona activa como responsable")
        out["responsable_id"] = p["id"]
    elif "responsable_id" in v:
        out["responsable_id"] = None
    if v.get("color") is not None:
        out["color"] = paleta.valida(v["color"])
    elif "color" in v:
        out["color"] = None
    return out


def _mensaje(entidad: str, exc: ValueError) -> ValueError:
    text = str(exc)
    if text.startswith(f"«{NOMBRE[entidad]}» no tiene el campo"):
        return ValueError(text)
    if text == "ya existe un registro igual":
        text = "ya existe un programa con ese nombre"
    for col, etiqueta in sorted(ETIQUETA[entidad].items(), key=lambda kv: -len(kv[0])):
        text = text.replace(f"«{col}»", f"«{etiqueta}»")
    return ValueError(text)


def _seguro(entidad: str, fn):
    try:
        return fn()
    except ValueError as exc:
        raise _mensaje(entidad, exc) from None
    except (sqlite3.Error, OverflowError) as exc:
        sdk.log.warning("Dirección: no se pudo guardar (%s)", type(exc).__name__)
        raise ValueError(INESPERADO) from None


def crear(host, entidad: str, valores: dict, who: str) -> int:
    return _seguro(entidad, lambda: host.entities.writer("direccion").create(
        entidad, preparar(host.entities, entidad, None, valores), who=who))


def editar(host, entidad: str, id, valores: dict, who: str) -> None:
    def run() -> None:
        actual = host.entities.get(entidad, entities.check_id(id))
        if actual["archived"]:
            raise ValueError("el programa está archivado: restáuralo primero" if entidad == "programa"
                             else "la persona está archivada: restáurala primero")
        limpio = preparar(host.entities, entidad, actual, valores)
        if limpio:
            host.entities.writer("direccion").update(entidad, id, limpio, who=who)
    _seguro(entidad, run)


def mensaje_en_uso(reg, entidad: str, fila: dict) -> str | None:
    """Por qué no se puede archivar (con nombre y lugar), o `None`. Lo usan el comando y el panel."""
    if entidad == "programa":
        n = reg.list("parrilla", where={"programa_id": fila["id"]}, limit=1)["total"]
        if n:
            return (f"«{fila['nombre']}» está en {n} asignaci{'ón' if n == 1 else 'ones'} de la parrilla "
                    f"(Programación ▸ Parrilla). Quítal{'a' if n == 1 else 'as'} primero.")
    else:
        n = reg.list("programa", where={"responsable_id": fila["id"]}, limit=1)["total"]
        if n:
            return f"«{fila['nombre']}» es responsable de {'un programa' if n == 1 else 'varios programas'}. Cambia el responsable primero."
    return None


def archivar(host, entidad: str, id, who: str) -> None:
    def run() -> None:
        uso = mensaje_en_uso(host.entities, entidad, host.entities.get(entidad, entities.check_id(id)))
        if uso:
            raise ValueError(uso)
        host.entities.writer("direccion").archive(entidad, id, who=who)
    _seguro(entidad, run)


def restaurar(host, entidad: str, id, who: str) -> None:
    _seguro(entidad, lambda: host.entities.writer("direccion").restore(entidad, entities.check_id(id), who=who))


def nombre_de(entidad: str, fila: dict) -> str:
    return f"{NOMBRE[entidad]} «{fila['nombre']}»"


# -- estado del panel (una selección por servidor, como «Comercial» y «Parrilla») ---------------------------------------------
def avisar(ctx, entidad: str | None, aviso: str | None = None, listo: str | None = None) -> None:
    ctx.set_state("programas.aviso", aviso)
    ctx.set_state("programas.listo", listo)
    ctx.set_state("programas.aviso_de", entidad)


def _entidad(entidad) -> str:
    if entidad not in NOMBRE:
        raise ValueError("entidad desconocida")
    return entidad


def opcion_persona(personas: list[dict], p: dict) -> str:
    """«Nombre» o, si hay otra persona con el mismo nombre, «Nombre (n.º 7)»: los nombres de personas pueden repetirse."""
    repetido = sum(1 for x in personas if entities.norm(x["nombre"]) == entities.norm(p["nombre"])) > 1
    return f"{p['nombre']} (n.º {p['id']})" if repetido else p["nombre"]


def del_formulario(reg, entidad: str, clave: str, raw):
    if not isinstance(raw, str):
        return raw
    if raw.startswith(("(elige", "(sin", "(ninguno")):
        return None
    texto = raw.strip()
    if not texto:
        return None
    if entidad == "programa" and clave == "responsable_id":
        m = AUTONUM.search(texto)
        if m:
            return int(m.group(1))
        hallado = reg.list("persona", where={"nombre_norm": entities.norm(texto)}, limit=1)["items"]
        if not hallado:
            raise ValueError("elige una persona activa como responsable")
        return hallado[0]["id"]
    return texto


def _max_len(reg, entidad: str, clave: str) -> int:
    return next((f.max_len for f in reg.get_entity(entidad).fields if f.name == clave), MAX_TEXTO)


def _texto_del_campo(reg, entidad: str, clave: str, raw) -> str:
    if isinstance(raw, str):
        maximo = _max_len(reg, entidad, clave)
        if len(raw) > maximo:
            raise ValueError(f"«{clave}» admite hasta {maximo} caracteres")
        return raw
    if raw is None:
        return ""
    raise ValueError(f"«{clave}» no es un valor válido")


def register(host: sdk.Host) -> None:
    reg = host.entities

    def ver(ctx, entidad, id=None, archivar=False) -> None:
        entidad = _entidad(entidad)
        if id is not None:
            reg.get(entidad, entities.check_id(id))
        elif archivar:
            raise ValueError("elige qué archivar")
        sel = {"entidad": entidad, "id": id}
        if id is None:
            sel["borrador"] = {}
        if archivar:
            sel["archivar"] = True
        ctx.set_state("programas.sel", sel)
        avisar(ctx, None)

    def cerrar(ctx) -> None:
        ctx.set_state("programas.sel", None)
        avisar(ctx, None)

    def campo(ctx, **valores) -> None:
        sel = ctx.state.get("programas.sel")
        if not sel or sel.get("archivar"):
            avisar(ctx, (sel or {}).get("entidad"), aviso=SIN_REGISTRO)
            raise ValueError("elige primero qué editar")
        entidad = sel["entidad"]
        try:
            if sel["id"] is None:
                preparar(reg, entidad, None, {k: None for k in valores}, parcial=True)
                valores = {k: _texto_del_campo(reg, entidad, k, raw) for k, raw in valores.items()}
                ctx.set_state("programas.sel", {**sel, "borrador": {**sel["borrador"], **valores}})
                api = {k: del_formulario(reg, entidad, k, raw) for k, raw in valores.items()}
                _seguro(entidad, lambda: preparar(reg, entidad, None, api, parcial=True))
            else:
                for k, raw in valores.items():
                    _texto_del_campo(reg, entidad, k, raw)
                editar(host, entidad, sel["id"], {k: del_formulario(reg, entidad, k, raw) for k, raw in valores.items()},
                       ctx.principal)
        except ValueError as exc:
            avisar(ctx, entidad, aviso=f"No se guardó: {_mensaje(entidad, exc)}.")
            raise
        avisar(ctx, None)

    def color(ctx, clave="") -> None:
        """Lo llama el selector de muestras: anota el color en el borrador o lo guarda si el programa ya existe."""
        sel = ctx.state.get("programas.sel")
        if not sel or sel.get("entidad") != "programa" or sel.get("archivar"):
            avisar(ctx, "programa", aviso=SIN_REGISTRO)
            raise ValueError("elige primero un programa")
        try:
            if not isinstance(clave, str):
                raise ValueError("elige un color de la paleta")
            if clave:
                paleta.valida(clave)
            if sel["id"] is None:
                ctx.set_state("programas.sel", {**sel, "borrador": {**sel["borrador"], "color": clave}})
            else:
                editar(host, "programa", sel["id"], {"color": clave or None}, ctx.principal)
        except ValueError as exc:
            avisar(ctx, "programa", aviso=f"No se guardó: {_mensaje('programa', exc)}.")
            raise
        avisar(ctx, None)

    def guardar(ctx) -> int:
        sel = ctx.state.get("programas.sel")
        if not sel or sel.get("id") is not None or sel.get("archivar"):
            avisar(ctx, (sel or {}).get("entidad"), aviso=SIN_REGISTRO)
            raise ValueError("no hay nada nuevo que guardar")
        entidad = sel["entidad"]
        try:
            nuevo = crear(host, entidad, {k: del_formulario(reg, entidad, k, raw) for k, raw in sel["borrador"].items()},
                          ctx.principal)
        except ValueError as exc:
            avisar(ctx, entidad, aviso=f"No se guardó: {_mensaje(entidad, exc)}.")
            raise
        ctx.set_state("programas.sel", {"entidad": entidad, "id": nuevo})
        avisar(ctx, entidad, listo=f"{nombre_de(entidad, reg.get(entidad, nuevo))} {'creado' if entidad == 'programa' else 'creada'}.")
        return nuevo

    def archivar_cmd(ctx, entidad, id) -> None:
        entidad = _entidad(entidad)
        try:
            archivar(host, entidad, id, ctx.principal)
        except ValueError as exc:
            avisar(ctx, entidad, aviso=f"No se pudo archivar: {str(exc).rstrip('.')}.")
            raise
        o = "o" if entidad == "programa" else "a"
        avisar(ctx, entidad, listo=f"{nombre_de(entidad, reg.get(entidad, id))} archivad{o}. Puedes restaurarl{o} desde «Archivados».")
        ctx.set_state("programas.sel", None)

    def restaurar_cmd(ctx, entidad, id) -> None:
        entidad = _entidad(entidad)
        try:
            restaurar(host, entidad, id, ctx.principal)
        except ValueError as exc:
            avisar(ctx, entidad, aviso=f"No se pudo restaurar: {exc}.")
            raise
        avisar(ctx, entidad, listo=f"{nombre_de(entidad, reg.get(entidad, id))} restaurad{'o' if entidad == 'programa' else 'a'}.")
        ctx.set_state("programas.sel", None)

    def archivados(ctx, entidad, ver=None) -> None:
        entidad = _entidad(entidad)
        estado = dict(ctx.state.get("programas.archivados") or {})
        estado[entidad] = (not estado.get(entidad)) if ver is None else bool(ver)
        ctx.set_state("programas.archivados", estado)
        if (ctx.state.get("programas.sel") or {}).get("entidad") == entidad:
            ctx.set_state("programas.sel", None)

    for name, fn, risk in (("programas.ver", ver, "normal"), ("programas.cerrar", cerrar, "normal"),
                           ("programas.archivados", archivados, "normal"), ("programas.campo", campo, "datos"),
                           ("programas.color", color, "datos"), ("programas.guardar", guardar, "datos"),
                           ("programas.archivar", archivar_cmd, "datos"), ("programas.restaurar", restaurar_cmd, "datos")):
        host.register_command(name, fn, risk=risk)
