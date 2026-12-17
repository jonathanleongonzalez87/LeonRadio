"""Panel «Programas» de Dirección: programas (con color, formato, estado y responsable) y personas."""

from __future__ import annotations

from ... import paleta, sdk
from ...entities import norm
from ...uischema import UI
from . import programas as G

PESTANAS = (("programa", "Programas"), ("persona", "Personas"))
NUEVO = {"programa": "Nuevo programa", "persona": "Nueva persona"}
SIN_ARCHIVADOS = {"programa": "No hay programas archivados.", "persona": "No hay personas archivadas."}
VACIO = {"programa": ("Aún no hay programas.", "Crea el primero con «Nuevo programa»: la Parrilla los usa para su horario."),
         "persona": ("Aún no hay personas.", "Crea a quien conduce o produce un programa para elegirla como responsable.")}
PRIVACIDAD = "Solo nombre, rol y notas: sin teléfonos, correos ni documentos."
ERROR = "No se pudo cargar la lista. Vuelve a intentarlo; si sigue igual, avisa a quien administra la plataforma."


def _texto(key: str, label: str, value, placeholder: str = "") -> dict:
    return {"key": key, "label": label, "kind": "text", "value": value, "placeholder": placeholder}


def _select(key: str, label: str, value: str, opciones: list[str]) -> dict:
    if value and value not in opciones:
        opciones = [*opciones, value]
    return {"key": key, "label": label, "kind": "select", "value": value or opciones[0], "options": opciones}


def _leer(ctx: sdk.Context) -> dict:
    ents = ctx.entities
    d = {e: G_todas(ents, e) for e in ("programa", "persona")}
    d["persona_por_id"] = {p["id"]: p for p in d["persona"]}
    return d


def G_todas(ents, entidad: str) -> list[dict]:
    items: list[dict] = []
    while True:
        page = ents.list(entidad, limit=200, offset=len(items), include_archived=True)
        items += page["items"]
        if not page["items"] or len(items) >= page["total"]:
            return items


class ProgramasPanel(sdk.Editor):
    id, label, icon = "direccion.programas", "Programas", "▤"
    station = "direccion"

    def draw(self, ui: UI, ctx: sdk.Context) -> None:
        ui.label("Programas", "title")
        ui.label("Aquí defines los programas de la emisora: formato, color, identidad, línea artística y quién los lleva. "
                 "La Parrilla los usa para armar el horario.", "muted")
        try:
            d = _leer(ctx)
        except Exception:  # noqa: BLE001 - nunca el texto técnico en pantalla
            sdk.log.exception("Dirección: no se pudo leer la lista de programas")
            ui.label(ERROR, "warn")
            ui.button("Reintentar", "programas.cerrar")
            return
        with ui.tabs("direccion.programas") as t:
            for entidad, nombre in PESTANAS:
                with t.tab(nombre):
                    self._pestana(ui, ctx, d, entidad)

    def _pestana(self, ui: UI, ctx: sdk.Context, d: dict, e: str) -> None:
        st = ctx.state
        if st.get("programas.aviso_de") in (e, None):
            if st.get("programas.aviso"):
                ui.label(st["programas.aviso"], "warn")
            if st.get("programas.listo"):
                ui.label(st["programas.listo"], "ok")
        archivados = bool((st.get("programas.archivados") or {}).get(e))
        with ui.row():
            if not archivados:
                ui.button(NUEVO[e], "programas.ver", {"entidad": e})
            ui.button("Activos", "programas.archivados", {"entidad": e, "ver": False}, size="sm", selected=not archivados)
            ui.button("Archivados", "programas.archivados", {"entidad": e, "ver": True}, size="sm", selected=archivados)
        sel = st.get("programas.sel")
        if sel and sel.get("entidad") == e:
            self._seleccion(ui, ctx, d, e, sel)
        filas = sorted((r for r in d[e] if bool(r["archived"]) == archivados), key=lambda r: (norm(r["nombre"]), r["id"]))
        if not filas:
            if archivados:
                ui.label(SIN_ARCHIVADOS[e], "muted")
            else:
                ui.label(VACIO[e][0])
                ui.label(VACIO[e][1], "muted")
            return
        if e == "programa":
            rows = [[self._muestra(r), r["nombre"], r["formato"] or "—", G.ESTADOS.get(r["estado"], "—"),
                     self._responsable(d, r), self._acciones(e, r, archivados)] for r in filas]
            ui.table(["Color", "Programa", "Formato", "Estado", "Responsable", "Acciones"], rows, narrow_hide=[2, 4])
        else:
            rows = [[r["nombre"], G.ROLES.get(r["rol"], "—"), self._acciones(e, r, archivados)] for r in filas]
            ui.table(["Nombre", "Rol", "Acciones"], rows)
        ui.label(f"{len(filas)} {('programa' if e == 'programa' else 'persona') + ('s' if len(filas) != 1 else '')}", "muted")

    @staticmethod
    def _muestra(r: dict) -> dict:
        clave = r["color"] if r["color"] in paleta.CLAVES else None
        return {"swatch": paleta.hex_efectivo(clave, r["id"]),
                "text": paleta.nombre_de(clave) if clave else "Automático"}

    @staticmethod
    def _responsable(d: dict, r: dict) -> str:
        p = d["persona_por_id"].get(r["responsable_id"]) if r["responsable_id"] else None
        return "—" if p is None else p["nombre"] + (" (archivada)" if p["archived"] else "")

    @staticmethod
    def _acciones(e: str, r: dict, archivados: bool):
        if archivados:
            return UI.actions(("Restaurar", "programas.restaurar", {"entidad": e, "id": r["id"]}))
        return UI.actions(("Editar", "programas.ver", {"entidad": e, "id": r["id"]}),
                          ("Archivar", "programas.ver", {"entidad": e, "id": r["id"], "archivar": True}))

    # -- bloque superior: edición, borrador o confirmación de archivar -----------------------------------------------------------
    def _seleccion(self, ui: UI, ctx: sdk.Context, d: dict, e: str, sel: dict) -> None:
        fila = None
        if sel.get("id") is not None:
            fila = next((r for r in d[e] if r["id"] == sel["id"]), None)
            if fila is None:
                return
        if sel.get("archivar"):
            self._confirmar(ui, ctx, e, fila)
            return
        borrador = sel.get("borrador") if fila is None else None
        ui.label(NUEVO[e] if fila is None else G.nombre_de(e, fila), "title")
        valores = ({k: x if isinstance(x, str) else "" for k, x in borrador.items()} if borrador is not None
                   else self._valores(d, e, fila))
        if e == "programa":
            ui.form("programas.campo", self._campos_programa(d, valores))
            clave = valores.get("color") or ""
            ui.label("Color", "muted")
            ui.custom("muestras", colores=paleta.como_lista(), actual=clave if clave in paleta.CLAVES else "",
                      command="programas.color", sin_color="Sin color (automático)")
            if not clave:
                ui.label("Sin color elegido se usa uno automático, siempre el mismo para este programa.", "muted")
            ui.label("IDENTIDAD", "accent")
            ui.form("programas.campo", self._campos_identidad(valores))
            ui.label("LÍNEA ARTÍSTICA", "accent")
            ui.label("Guía de lo que suena y lo que no. El horario se arma en la Parrilla.", "muted")
            ui.form("programas.campo", self._campos_linea(valores))
        else:
            ui.form("programas.campo", self._campos_persona(d, valores))
            ui.label(PRIVACIDAD, "muted")
        ui.label("Rellena los campos y pulsa «Guardar»." if borrador is not None
                 else "Los cambios se guardan al salir de cada campo.", "muted")
        with ui.row():
            if borrador is not None:
                ui.button("Guardar", "programas.guardar")
                ui.button("Cancelar", "programas.cerrar")
            else:
                ui.button("Cerrar", "programas.cerrar")

    def _confirmar(self, ui: UI, ctx: sdk.Context, e: str, fila: dict) -> None:
        uso = G.mensaje_en_uso(ctx.entities, e, fila)
        if uso:
            ui.label("No se puede archivar todavía", "title")
            ui.label(uso, "warn")
            ui.button("Entendido", "programas.cerrar")
            return
        ui.label(f"¿Archivar {G.nombre_de(e, fila)}?", "title")
        o = "lo" if e == "programa" else "la"
        ui.label(f"Dejará de aparecer en las listas y en los formularios. No se borra nada: puedes restaurar{o} desde «Archivados».")
        with ui.row():
            ui.button("Archivar", "programas.archivar", {"entidad": e, "id": fila["id"]})
            ui.button("Cancelar", "programas.cerrar")

    # -- formularios ---------------------------------------------------------------------------------------------------------------
    @staticmethod
    def _opcion(d: dict, p: dict | None) -> str:
        if p is None:
            return ""
        return G.opcion_persona([x for x in d["persona"] if not x["archived"]], p) + (" (archivada)" if p["archived"] else "")

    def _valores(self, d: dict, e: str, fila: dict) -> dict:
        if e == "persona":
            return {"nombre": fila["nombre"], "rol": G.ROLES.get(fila["rol"], ""), "notas": fila["notas"] or ""}
        return {"nombre": fila["nombre"], "formato": fila["formato"] or "", "concepto": fila["concepto"] or "",
                "estado": G.ESTADOS.get(fila["estado"], ""), "color": fila["color"] or "",
                "responsable_id": self._opcion(d, d["persona_por_id"].get(fila["responsable_id"]) if fila["responsable_id"] else None),
                "publico": fila["publico"] or "", "tono": fila["tono"] or "", "slogan": fila["slogan"] or "",
                "suena": fila["suena"] or "", "evita": fila["evita"] or ""}

    def _campos_persona(self, d: dict, v: dict) -> list[dict]:
        return [_texto("nombre", "Nombre", v.get("nombre", ""), "Nombre de la persona"),
                _select("rol", "Rol", v.get("rol") or "(elige el rol)", ["(elige el rol)", *G.ROLES.values()]),
                _texto("notas", "Notas", v.get("notas", ""), "Opcional. Sin teléfonos, correos ni documentos")]

    def _campos_programa(self, d: dict, v: dict) -> list[dict]:
        activas = [p for p in d["persona"] if not p["archived"]]
        personas = sorted((G.opcion_persona(activas, p) for p in activas), key=norm)
        return [_texto("nombre", "Nombre", v.get("nombre", ""), "Por ejemplo El Jolgorio"),
                _texto("formato", "Formato", v.get("formato", ""), "Opcional, por ejemplo Rock de fiesta"),
                _texto("concepto", "Concepto", v.get("concepto", ""), "Opcional: de qué trata el programa"),
                _select("estado", "Estado", v.get("estado") or "(elige el estado)", ["(elige el estado)", *G.ESTADOS.values()]),
                _select("responsable_id", "Responsable", v.get("responsable_id") or "(ninguno)", ["(ninguno)", *personas])]

    @staticmethod
    def _campos_identidad(v: dict) -> list[dict]:
        return [_texto("publico", "Público", v.get("publico", ""), "Opcional: a quién le habla, por ejemplo Jóvenes del barrio"),
                _texto("tono", "Tono", v.get("tono", ""), "Opcional: cómo se habla, por ejemplo Cercano y alegre"),
                _texto("slogan", "Eslogan", v.get("slogan", ""), "Opcional: frase corta, hasta 200 letras")]

    @staticmethod
    def _campos_linea(v: dict) -> list[dict]:
        # Deuda UI (uischema): «Qué suena» y «Qué se evita» (y otros textos largos) son input de una línea;
        # convendría un kind:"textarea" de ~3 líneas en el uischema/front. Fuera del alcance de B3a.
        return [_texto("suena", "Qué suena", v.get("suena", ""), "Opcional: géneros y artistas que sí van, por ejemplo Salsa y champeta"),
                _texto("evita", "Qué se evita", v.get("evita", ""), "Opcional: géneros, letras o temas que no van")]
