"""Panel «Parrilla» de Programación (A4a, A4c): semanas, relojes, franjas (con sus horas por día) y categorías de música."""

from __future__ import annotations

from datetime import datetime

from ... import paleta, sdk
from ...entities import norm
from ...uischema import UI
from . import dimensiones, momentos
from . import parrilla as P
from .panel_formulas import FormulasMixin, marca_origen

PESTANAS = (("semana", "Semana"), ("reloj", "Relojes"), ("daypart", "Franjas"), ("categoria", "Categorías"),
            ("momento", "Momentos"), ("formula", "Fórmulas"), ("ranking", "Rankings"))
NUEVO = {"daypart": "Nueva franja", "reloj": "Nuevo reloj", "slot": "Nuevo espacio", "parrilla": "Nueva asignación",
         "categoria": "Nueva categoría", "semana": "Nueva semana", "momento": "Nuevo momento", "formula": "Nueva fórmula",
         "ranking": "Nuevo ranking"}
SIN_ARCHIVADOS = {"daypart": "No hay franjas archivadas.", "reloj": "No hay relojes archivados.",
                  "categoria": "No hay categorías archivadas.", "parrilla": "No hay asignaciones archivadas.",
                  "momento": "No hay momentos archivados.", "formula": "No hay fórmulas archivadas.",
                  "ranking": "No hay rankings archivados."}
DIAS_CORTOS = ("Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom")
ERROR = "No se pudo cargar la parrilla. Vuelve a intentarlo; si sigue igual, avisa a quien administra la plataforma."


def _mmss(s: int) -> str:
    return f"{s // 60}:{s % 60:02d}"


def _leer(ctx: sdk.Context) -> dict:
    ents = ctx.entities
    d = {e: P.todas(ents, e, include_archived=True)
         for e in ("semana", "daypart", "reloj", "reloj_slot", "parrilla", "parrilla_hora", "categoria", "categoria_criterio", "programa",
                                                                "momento", "formula", "formula_paso", "ranking", "ranking_item")}
    d["por_id"] = {e: {r["id"]: r for r in d[e]}
                   for e in ("semana", "daypart", "reloj", "categoria", "programa", "momento", "formula", "ranking")}
    d["horarios"] = P.horarios_de(ents)                   # ajustes por día de las franjas: {(franja, día): fila}
    d["sueltas"] = {}                                     # relojes de horas sueltas de filas activas: {fila: {hora: reloj}}
    for h in d["parrilla_hora"]:
        if not h["archived"]:
            d["sueltas"].setdefault(h["parrilla_id"], {})[h["hora"]] = h["reloj_id"]
    return d


def _texto(nombre: str, key: str, label: str, value, placeholder: str = "", kind: str = "text") -> dict:
    return {"key": key, "label": label, "kind": kind, "value": value, "placeholder": placeholder}


def _select(key: str, label: str, value: str, opciones: list[str]) -> dict:
    if value and value not in opciones:
        opciones = [*opciones, value]
    return {"key": key, "label": label, "kind": "select", "value": value or opciones[0], "options": opciones}


class ParrillaPanel(FormulasMixin, sdk.Editor):
    id, label, icon = "programacion.parrilla", "Parrilla", "▦"
    station = "programacion"

    def draw(self, ui: UI, ctx: sdk.Context) -> None:
        ui.label("Parrilla", "title")
        ui.label("Define las franjas del día, arma los relojes de una hora y decide qué reloj o programa va en cada día.",
                 "muted")
        try:
            d = _leer(ctx)
            tz = P.zona(ctx.config)
            ahora = datetime.now(tz) if tz else datetime.now().astimezone()
        except Exception:  # noqa: BLE001 - nunca el texto técnico en pantalla
            sdk.log.exception("Programación: no se pudo leer la parrilla")
            ui.label(ERROR, "warn")
            ui.button("Reintentar", "parrilla.cerrar")
            return
        d["ahora"] = ahora
        with ui.tabs("programacion.parrilla") as t:
            for clave, nombre in PESTANAS:
                with t.tab(nombre):
                    self._avisos(ui, ctx, clave)
                    getattr(self, f"_pestana_{clave}")(ui, ctx, d)

    # -- piezas comunes --------------------------------------------------------------------------------------------------
    @staticmethod
    def _avisos(ui: UI, ctx: sdk.Context, clave: str) -> None:
        st = ctx.state
        propias = {"semana": ("parrilla", "semana"), "reloj": ("reloj", "slot"), "daypart": ("daypart",),
                   "categoria": ("categoria",), "momento": ("momento",), "formula": ("formula",),
                   "ranking": ("ranking",)}[clave]
        if st.get("parrilla.aviso_de") in (*propias, None):
            if st.get("parrilla.aviso"):
                ui.label(st["parrilla.aviso"], "warn")
            if st.get("parrilla.listo"):
                ui.label(st["parrilla.listo"], "ok")

    @staticmethod
    def _botones(ui: UI, ctx: sdk.Context, e: str, nuevo: bool = True) -> bool:
        archivados = bool((ctx.state.get("parrilla.archivados") or {}).get(e))
        with ui.row():
            if nuevo and not archivados:
                ui.button(NUEVO[e], "parrilla.ver", {"entidad": e})
            ui.button("Activos", "parrilla.archivados", {"entidad": e, "ver": False}, size="sm", selected=not archivados)
            ui.button("Archivados", "parrilla.archivados", {"entidad": e, "ver": True}, size="sm", selected=archivados)
        return archivados

    @staticmethod
    def _acciones(e: str, r: dict, archivados: bool):
        if archivados:
            return UI.actions(("Restaurar", f"{e}.restaurar", {"id": r["id"]}))
        return UI.actions(("Editar", "parrilla.ver", {"entidad": e, "id": r["id"]}),
                          ("Archivar", "parrilla.ver", {"entidad": e, "id": r["id"], "archivar": True}))

    def _formulario(self, ui: UI, ctx: sdk.Context, d: dict, e: str) -> None:
        sel = ctx.state.get("parrilla.sel")
        if not sel or sel.get("entidad") != e:
            return
        fila = None
        if sel.get("id") is not None:
            fila = next((r for r in d[P.ENT[e]] if r["id"] == sel["id"]), None)
            if fila is None:
                return
        if sel.get("archivar"):
            self._confirmar(ui, ctx, e, fila)
            return
        borrador = sel.get("borrador") if fila is None else None
        ui.label(NUEVO[e] if fila is None else self._titulo(e, fila), "title")
        valores = ({k: x if isinstance(x, str) else "" for k, x in borrador.items()} if borrador is not None
                   else self._valores(d, e, fila))
        ui.form("parrilla.campo", getattr(self, f"_campos_{e}")(d, valores))
        if e == "semana":
            ui.label("Dos semanas no pueden estar vigentes a la vez: si una termina el 31/12, la siguiente empieza el 01/01.",
                     "muted")
        if e == "parrilla" and (borrador is not None or (fila and fila["programa_id"] is not None)):
            ui.label("¿No está el programa? Créalo en Dirección ▸ Programas.", "muted")
        if e == "categoria" and fila is not None:
            self._criterios(ui, ctx, d, fila)
        if e == "momento":
            self._color_momento(ui, d, fila, valores)
        if e == "formula":
            self._extras_formula(ui, ctx, d, fila, valores)
        if e == "ranking":
            self._extras_ranking(ui, ctx, d, fila)
        if e == "slot":
            self._extras_slot(ui, ctx, d, valores)
        if e == "reloj":
            ui.label("«Fórmula de música» se aplica a los espacios de música que no tengan categoría propia. Se crean en la "
                     "pestaña «Fórmulas».", "muted")
        ui.label("Rellena los campos y pulsa «Guardar»." if borrador is not None
                 else "Los cambios se guardan al salir de cada campo.", "muted")
        with ui.row():
            if borrador is not None:
                ui.button("Guardar", "parrilla.guardar")
                ui.button("Cancelar", "parrilla.cerrar")
            else:
                ui.button("Cerrar", "parrilla.cerrar")

    @staticmethod
    def _color_momento(ui: UI, d: dict, fila: dict | None, valores: dict) -> None:
        clave = valores.get("color") or ""
        clave = clave if clave in paleta.CLAVES else ""
        ui.label("Color", "muted")
        ui.custom("muestras", colores=paleta.como_lista(), actual=clave, command="parrilla.color", sin_color="Sin color (automático)")
        otros = sorted(m["nombre"] for m in d["momento"] if m["color"] == clave and clave and (fila is None or m["id"] != fila["id"])
                       and not m["archived"])
        if otros:
            ui.label(f"Ya lo usa «{otros[0]}»" + (f" y {len(otros) - 1} más" if len(otros) > 1 else "") +
                     ": puedes repetirlo, pero costará distinguirlos en el reloj.", "muted")
        elif not clave:
            ui.label("Sin color elegido se usa uno automático, siempre el mismo para este momento.", "muted")
        ui.label("Pieza de la biblioteca: elige una pieza según su tipo. Hueco comercial: lo llena la tanda. Nota para el locutor: "
                 "una indicación que lee al aire. Marcador: ocupa su tiempo sin audio.", "muted")
        ui.label("«Protegido» garantiza la posición: no se mueve, no se recorta y no se mezcla en la tanda.", "muted")

    @staticmethod
    def _titulo(e: str, fila: dict) -> str:
        return P.nombre_de(e, fila) if e != "slot" else "Espacio del reloj"

    def _confirmar(self, ui: UI, ctx: sdk.Context, e: str, fila: dict) -> None:
        uso = P.mensaje_en_uso(ctx.entities, e, fila) if e != "slot" else None
        if uso:
            ui.label("No se puede archivar todavía", "title")
            ui.label(uso, "warn")
            ui.button("Entendido", "parrilla.cerrar")
            return
        if e == "slot":
            ui.label(f"¿Archivar {self._nombre_espacio(ctx, fila)}?", "title")
        else:
            ui.label(f"¿Archivar {self._titulo(e, fila)}?", "title")
        if e == "semana":
            n = P.asignaciones_de(ctx.entities, fila["id"])
            ui.label(f"Dejará de sonar lo que tiene ({n} asignaci{'ón' if n == 1 else 'ones'}). No se borra nada: puedes "
                     f"restaurarla desde «Semanas archivadas».")
        else:
            ui.label("Dejará de aparecer en las listas. No se borra nada: puedes restaurarlo desde «Archivados».")
        with ui.row():
            ui.button("Archivar", f"{e}.archivar", {"id": fila["id"]})
            ui.button("Cancelar", "parrilla.cerrar")

    @staticmethod
    def _nombre_espacio(ctx: sdk.Context, fila: dict) -> str:
        """«el espacio 3 (Música · Rock 80)»: su lugar entre los espacios activos del reloj."""
        hermanos = sorted(P.todas(ctx.entities, "reloj_slot", where={"reloj_id": fila["reloj_id"]}),
                          key=lambda x: (x["orden"], x["id"]))
        n = next((i for i, x in enumerate(hermanos, 1) if x["id"] == fila["id"]), None)
        cat = ctx.entities.get("categoria", fila["categoria_id"])["nombre"] if fila["categoria_id"] else None
        mom = ctx.entities.get("momento", fila["momento_id"]) if fila.get("momento_id") else None
        detalle = " · ".join(x for x in (mom["nombre"] if mom else P.TIPOS[fila["tipo"]], cat or fila["etiqueta"]) if x)
        return f"el espacio {n} ({detalle})" if n else f"el espacio ({detalle})"

    # -- pestaña Semana ----------------------------------------------------------------------------------------------------
    def _que(self, d: dict, r: dict) -> str:
        """«Reloj Rock · 2.ª h: Reloj Acústico», o «Programa: X · Reloj Rock (3 h)»: el reloj de la fila y los de sus horas."""
        nombre = lambda i: (d["por_id"]["reloj"].get(i) or {}).get("nombre", "(reloj no disponible)")  # noqa: E731
        por_defecto = r["reloj_id"] if r["programa_id"] is None else r["reloj_programa_id"]
        dp = d["por_id"]["daypart"].get(r["daypart_id"])
        horas = P.horas_de(r, P.horario_efectivo(dp, r["dia_semana"], d["horarios"])) if dp else []
        sueltas = d["sueltas"].get(r["id"], {})
        cambios = [f"{n}.ª h: {nombre(i)}" for n, h in enumerate(horas, 1)
                   if (i := sueltas.get(h)) is not None and i != por_defecto]
        if por_defecto is not None and not cambios and r["programa_id"] is not None and len(horas) > 1:
            reloj = f"{nombre(por_defecto)} ({len(horas)} h)"
        else:
            reloj = " · ".join([*([nombre(por_defecto)] if por_defecto is not None else []), *cambios])
        if r["programa_id"] is None:
            return reloj or "(reloj no disponible)"
        prog = d["por_id"]["programa"].get(r["programa_id"])
        if prog is None or prog["archived"]:
            return "Programa archivado"
        return f"Programa: {prog['nombre']}" + (f" · {reloj}" if reloj else "")

    @staticmethod
    def _horas(r: dict) -> str:
        return f"{r['hora_desde']}–{r['hora_hasta']}" if r["programa_id"] is not None and r["hora_desde"] else "Toda la franja"

    def _pestana_semana(self, ui: UI, ctx: sdk.Context, d: dict) -> None:
        tz = P.zona(ctx.config)
        activas = sorted((x for x in d["semana"] if not x["archived"]), key=lambda x: (x["vigente_desde"], x["id"]),
                         reverse=True)
        sem = P.semana_elegida(ctx.entities, ctx.state, tz)
        archivadas = [x for x in d["semana"] if x["archived"]]
        self._selector_semana(ui, ctx, d, sem, activas)
        self._formulario(ui, ctx, d, "semana")
        if sem is None:
            ui.label("Aún no hay semanas. Crea la primera con «Nueva semana»: una semana es la plantilla de la parrilla, "
                     "con su nombre y las fechas en que vale.", "muted")
            self._semanas_archivadas(ui, archivadas)
            return
        dayparts = sorted((x for x in d["daypart"] if not x["archived"]), key=lambda x: (x["desde"], x["id"]))
        con_espacios = {s["reloj_id"] for s in d["reloj_slot"] if not s["archived"]}
        hay_reloj = any(not x["archived"] and x["id"] in con_espacios for x in d["reloj"])
        hay_programa = any(not x["archived"] for x in d["programa"])
        archivados = self._botones(ui, ctx, "parrilla", nuevo=bool(dayparts and (hay_reloj or hay_programa)))
        self._formulario(ui, ctx, d, "parrilla")
        propias = [r for r in d["parrilla"] if r["semana_id"] == sem["id"]]
        filas = [r for r in propias if bool(r["archived"]) == archivados]
        if not archivados:
            if not dayparts and not (hay_reloj or hay_programa):
                ui.label("Antes de armar la semana necesitas una franja (pestaña «Franjas») y un reloj con espacios "
                         "(pestaña «Relojes»).", "muted")
            elif not dayparts:
                ui.label("Te falta una franja: créala en la pestaña «Franjas».", "muted")
            elif not (hay_reloj or hay_programa):
                ui.label("Te falta un reloj con espacios: créalo en la pestaña «Relojes».", "muted")
            actual = P.celda_en(_Anfitrion(ctx, d), d["ahora"]) if dayparts else None
            if actual:
                fila_ahora = next(r for r in d["parrilla"] if r["id"] == actual["parrilla_id"])
                reloj = d["por_id"]["reloj"].get(actual["reloj_id"]) if fila_ahora["programa_id"] is not None else None
                ui.label(f"Ahora: {actual['daypart']['nombre']} · {self._que(d, fila_ahora)}"
                         + (f" · suena {reloj['nombre']}" if reloj else ""), "ok")
            ui.custom("semana", bloques=P.bloques_semana(propias, d["por_id"]["daypart"], d["horarios"], d["por_id"]["reloj"],
                                                          d["por_id"]["programa"],
                                                          d["sueltas"]),
                      franjas=P.franjas_semana(dayparts, d["horarios"]),
                      ahora={"dia": d["ahora"].weekday(), "min": d["ahora"].hour * 60 + d["ahora"].minute},
                      command="parrilla.ver")
        if not filas:
            ui.label(SIN_ARCHIVADOS["parrilla"] if archivados else "Esta semana aún no tiene asignaciones.", "muted")
        else:
            filas.sort(key=lambda r: (r["dia_semana"], d["por_id"]["daypart"][r["daypart_id"]]["desde"], r["id"]))
            ui.table(["Día", "Franja", "Qué suena", "Horas", "Acciones"],
                     [[P.DIAS[r["dia_semana"]].capitalize(), d["por_id"]["daypart"][r["daypart_id"]]["nombre"],
                       self._que(d, r), self._horas(r), self._acciones("parrilla", r, archivados)] for r in filas],
                     narrow_hide=[3])
            ui.label(f"{len(filas)} asignaci{'ón' if len(filas) == 1 else 'ones'}", "muted")
        self._semanas_archivadas(ui, archivadas)

    def _selector_semana(self, ui: UI, ctx: sdk.Context, d: dict, sem: dict | None, activas: list[dict]) -> None:
        with ui.row():
            if activas and sem is not None:
                ui.form("parrilla.semana", [_select("semana", "Semana", sem["nombre"], [x["nombre"] for x in activas])])
            ui.button(NUEVO["semana"], "parrilla.ver", {"entidad": "semana"})
            if sem is not None:
                ui.button("Editar", "parrilla.ver", {"entidad": "semana", "id": sem["id"]}, size="sm")
                ui.button("Archivar", "parrilla.ver", {"entidad": "semana", "id": sem["id"], "archivar": True}, size="sm")
        if sem is None:
            return
        hoy_iso = P.hoy(P.zona(ctx.config)).isoformat()
        vigencia = (f"Vigente del {P.fecha_corta(sem['vigente_desde'])} al {P.fecha_corta(sem['vigente_hasta'])}"
                    if sem["vigente_hasta"] else f"Vigente desde el {P.fecha_corta(sem['vigente_desde'])}, sin fecha final")
        if P.vigente_en(sem, hoy_iso):
            ui.label(f"{vigencia}: es la semana que suena hoy.", "muted")
        else:
            ui.label(f"{vigencia}: hoy no está vigente, así que lo que ves aquí no suena todavía o ya terminó.", "warn")
        if sem["notas"]:
            ui.label(sem["notas"], "muted")

    @staticmethod
    def _semanas_archivadas(ui: UI, archivadas: list[dict]) -> None:
        if not archivadas:
            return
        ui.separator()
        ui.label("Semanas archivadas", "title")
        ui.table(["Semana", "Vigencia", "Acciones"],
                 [[x["nombre"], P.fecha_corta(x["vigente_desde"]) + " – " + (P.fecha_corta(x["vigente_hasta"]) if x["vigente_hasta"] else "sin fin"),
                   UI.actions(("Restaurar", "semana.restaurar", {"id": x["id"]}))] for x in sorted(archivadas, key=lambda x: x["id"])],
                 narrow_hide=[1])

    # -- pestaña Relojes -----------------------------------------------------------------------------------------------------
    def _pestana_reloj(self, ui: UI, ctx: sdk.Context, d: dict) -> None:
        archivados = self._botones(ui, ctx, "reloj")
        self._formulario(ui, ctx, d, "reloj")
        filas = sorted((r for r in d["reloj"] if bool(r["archived"]) == archivados), key=lambda r: (norm(r["nombre"]), r["id"]))
        if not filas:
            ui.label(SIN_ARCHIVADOS["reloj"] if archivados else "Aún no hay relojes. Crea el primero con «Nuevo reloj».", "muted")
            return
        activos = [s for s in d["reloj_slot"] if not s["archived"]]
        total = {r["id"]: sum(s["duracion_obj_s"] for s in activos if s["reloj_id"] == r["id"]) for r in filas}
        rows = []
        for r in filas:
            acc = (UI.actions(("Restaurar", "reloj.restaurar", {"id": r["id"]})) if archivados else
                   UI.actions(("Abrir", "parrilla.abrir", {"id": r["id"]}),
                              ("Editar", "parrilla.ver", {"entidad": "reloj", "id": r["id"]}),
                              ("Archivar", "parrilla.ver", {"entidad": "reloj", "id": r["id"], "archivar": True})))
            rows.append([r["nombre"], f"{_mmss(total[r['id']])} de 60:00", acc])
        ui.table(["Reloj", "Total", "Acciones"], rows)
        if not archivados:
            for r in filas:
                t = total[r["id"]]
                if t and t != 3600:
                    dif = (f"Faltan {_mmss(3600 - t)}: agrega o ajusta espacios." if t < 3600
                           else f"Sobran {_mmss(t - 3600)}: quita o ajusta espacios.")
                    ui.label(f"«{r['nombre']}» suma {_mmss(t)}; una hora completa es 60:00. {dif}", "warn")
        abierto = d["por_id"]["reloj"].get(ctx.state.get("parrilla.reloj"))
        if abierto is None or archivados:
            return
        ui.separator()
        musica, linea, avisos = self._musica_del_reloj(ctx, d, abierto)
        if linea:
            ui.label(linea, "muted")
        for aviso in avisos:
            ui.label(aviso, "warn")
        res = {m["slot_id"]: m for m in musica or []}
        ui.custom("reloj", **P.geometria_reloj(abierto["nombre"], [x for x in activos if x["reloj_id"] == abierto["id"]],
                                               d["por_id"]["categoria"], d["por_id"]["momento"], musica), command="parrilla.ver",
                  al_aire=P.reloj_al_aire(_Anfitrion(ctx, d), abierto["id"], d["ahora"]),
                  abierto=self._espacio_abierto(ctx, abierto["id"], d),
                  vacio_texto="Este reloj no tiene espacios. Agrega el primero con «Nuevo espacio».")
        ui.label(f"Espacios de «{abierto['nombre']}»", "title")
        self._formulario(ui, ctx, d, "slot")
        ver_arch = self._botones(ui, ctx, "slot", nuevo=False)
        if not ver_arch:
            with ui.row():
                ui.button(NUEVO["slot"], "parrilla.ver", {"entidad": "slot"})
        todos = sorted((s for s in d["reloj_slot"] if s["reloj_id"] == abierto["id"] and bool(s["archived"]) == ver_arch),
                       key=lambda s: (s["orden"], s["id"]))
        if not todos:
            ui.label("No hay espacios archivados." if ver_arch else
                     "Este reloj no tiene espacios. Agrega el primero con «Nuevo espacio».", "muted")
            return
        rows = []
        for n, s in enumerate(todos, 1):
            cat = d["por_id"]["categoria"].get(s["categoria_id"]) if s["categoria_id"] else None
            marca = marca_origen(res.get(s["id"]), d["por_id"]["categoria"])
            detalle = " · ".join(x for x in (marca or (cat["nombre"] if cat else None), s["etiqueta"]) if x) or "—"
            if ver_arch:
                acc = UI.actions(("Restaurar", "slot.restaurar", {"id": s["id"]}))
            else:
                botones = []
                if n > 1:
                    botones.append(("Subir", "slot.mover", {"id": s["id"], "delta": -1}))
                if n < len(todos):
                    botones.append(("Bajar", "slot.mover", {"id": s["id"], "delta": 1}))
                botones += [("Editar", "parrilla.ver", {"entidad": "slot", "id": s["id"]}),
                            ("Archivar", "parrilla.ver", {"entidad": "slot", "id": s["id"], "archivar": True})]
                acc = UI.actions(*botones)
            mom = d["por_id"]["momento"].get(s["momento_id"]) if s["momento_id"] else None
            tipo = P.TIPOS[s["tipo"]] if mom is None else mom["nombre"] + (" · protegido" if mom["protegido"] else "")
            rows.append([n, tipo, detalle, _mmss(s["duracion_obj_s"]), acc])
        ui.table(["N.º", "Tipo", "Detalle", "Duración objetivo", "Acciones"], rows, narrow_hide=[2])
        ui.label(f"{len(todos)} espacio{'s' if len(todos) != 1 else ''}", "muted")

    @staticmethod
    def _espacio_abierto(ctx: sdk.Context, reloj_id: int, d: dict) -> int | None:
        """Id del espacio de este reloj que está abierto en edición (borrador `parrilla.sel`), o `None`."""
        sel = ctx.state.get("parrilla.sel")
        if not sel or sel.get("entidad") != "slot" or sel.get("id") is None or sel.get("archivar"):
            return None
        fila = next((s for s in d["reloj_slot"] if s["id"] == sel["id"]), None)
        return fila["id"] if fila and fila["reloj_id"] == reloj_id and not fila["archived"] else None

    # -- pestaña Franjas -------------------------------------------------------------------------------------------------------
    def _pestana_daypart(self, ui: UI, ctx: sdk.Context, d: dict) -> None:
        archivados = self._botones(ui, ctx, "daypart")
        self._formulario(ui, ctx, d, "daypart")
        filas = sorted((r for r in d["daypart"] if bool(r["archived"]) == archivados), key=lambda r: (r["desde"], r["id"]))
        if not filas:
            ui.label(SIN_ARCHIVADOS["daypart"] if archivados else
                     "Aún no hay franjas. Crea la primera, por ejemplo «Mañana» de 06:00 a 12:00.", "muted")
            return
        ui.table(["Franja", "Predeterminado", "Acciones"],
                 [[r["nombre"], f"{r['desde']}–{r['hasta']}", self._acciones("daypart", r, archivados)] for r in filas])
        ui.label("Las horas van en punto. Si la franja cruza la medianoche (19:00 a 02:00) también vale. Las franjas son las "
                 "mismas todos los días; cada día puede tener sus propias horas.", "muted")
        if not archivados:
            self._horas_por_dia(ui, ctx, d, filas)

    def _horas_por_dia(self, ui: UI, ctx: sdk.Context, d: dict, franjas: list[dict]) -> None:
        ui.separator()
        ui.label("Horas de cada día", "title")
        hor = d["horarios"]
        filas = []
        for f in franjas:
            celdas = []
            for dia in range(7):
                hr = P.horario_efectivo(f, dia, hor)
                texto = f"{hr['desde']}–{hr['hasta']}"
                celdas.append(f"• {texto}" if (f["id"], dia) in hor else texto)
            filas.append([f["nombre"], f"{f['desde']}–{f['hasta']}", *celdas])
        ui.table(["Franja", "Predeterminado", *DIAS_CORTOS], filas, narrow_hide=[1])
        ui.label("Los días con • tienen horas distintas de las predeterminadas.", "muted")
        for aviso in P.avisos_franjas(franjas, hor):
            ui.label(aviso, "warn")
        b = ctx.state.get("parrilla.horario") or {}
        ui.label("Ajustar horas", "title")
        ui.form("parrilla.horario_campo", [
            _select("franja", "Franja", b.get("franja") or "(elige la franja)", ["(elige la franja)", *(f["nombre"] for f in franjas)]),
            _select("dias", "Días", b.get("dias") or "(elige los días)",
                    ["(elige los días)", "Lunes a jueves", "Viernes", "Sábado", "Domingo", "Todos",
                     *(x.capitalize() for x in P.DIAS if x not in ("viernes", "sábado", "domingo"))]),
            _texto("", "desde", "Desde", b.get("desde", ""), "Hora en punto, por ejemplo 07:00"),
            _texto("", "hasta", "Hasta", b.get("hasta", ""), "Hora en punto, por ejemplo 13:00")])
        with ui.row():
            ui.button("Ajustar horas", "parrilla.horario_aplicar")
            ui.button("Quitar ajuste", "parrilla.horario_quitar")
        ui.label("«Quitar ajuste» devuelve esos días a las horas predeterminadas de la franja.", "muted")

    # -- pestaña Categorías -----------------------------------------------------------------------------------------------------
    def _pestana_categoria(self, ui: UI, ctx: sdk.Context, d: dict) -> None:
        archivados = self._botones(ui, ctx, "categoria")
        self._formulario(ui, ctx, d, "categoria")
        filas = sorted((r for r in d["categoria"] if bool(r["archived"]) == archivados), key=lambda r: (norm(r["nombre"]), r["id"]))
        if not filas:
            ui.label(SIN_ARCHIVADOS["categoria"] if archivados else
                     "Aún no hay categorías. Una categoría agrupa música por criterios que defines tú (década, género…).", "muted")
            return
        crit = {}
        for c in d["categoria_criterio"]:
            if not c["archived"]:
                crit.setdefault(c["categoria_id"], []).append(c)
        rows = [[r["nombre"], self._resumen_criterios(ctx, crit.get(r["id"], [])), self._acciones("categoria", r, archivados)]
                for r in filas]
        ui.table(["Categoría", "Criterios", "Acciones"], rows, narrow_hide=[1])

    @staticmethod
    def _resumen_criterios(ctx: sdk.Context, criterios: list[dict]) -> str:
        if not criterios:
            return "Sin criterios (toda la música)"
        host = _Anfitrion(ctx, None)
        return "; ".join(f"{dimensiones.DIMENSIONES[c['dimension']].etiqueta}: "
                         f"{dimensiones.DIMENSIONES[c['dimension']].mostrar(host, c['valor'])}"
                         for c in sorted(criterios, key=lambda c: c["id"]) if c["dimension"] in dimensiones.DIMENSIONES)

    def _criterios(self, ui: UI, ctx: sdk.Context, d: dict, cat: dict) -> None:
        host = _Anfitrion(ctx, None)
        crit = sorted((c for c in d["categoria_criterio"] if c["categoria_id"] == cat["id"] and not c["archived"]),
                      key=lambda c: c["id"])
        ui.label("La música debe cumplir todos los criterios. Si repites una dimensión, basta con uno de sus valores.", "muted")
        if crit:
            ui.table(["Dimensión", "Valor", "Acciones"],
                     [[dimensiones.DIMENSIONES[c["dimension"]].etiqueta if c["dimension"] in dimensiones.DIMENSIONES else c["dimension"],
                       dimensiones.DIMENSIONES[c["dimension"]].mostrar(host, c["valor"]) if c["dimension"] in dimensiones.DIMENSIONES else c["valor"],
                       UI.actions(("Quitar", "categoria.criterio_quitar", {"id": c["id"]}))] for c in crit])
        borrador = ctx.state.get("parrilla.criterio") or {}
        etiquetas = [x.etiqueta for x in dimensiones.DIMENSIONES.values()]
        ui.form("parrilla.campo", [
            _select("criterio_dimension", "Dimensión", borrador.get("criterio_dimension") or etiquetas[0], etiquetas),
            _texto("", "criterio_valor", "Valor", borrador.get("criterio_valor", ""), "Por ejemplo 80s o el nombre de un género")])
        ui.button("Agregar criterio", "parrilla.criterio")

    # -- pestaña Momentos ----------------------------------------------------------------------------------------------------------
    def _pestana_momento(self, ui: UI, ctx: sdk.Context, d: dict) -> None:
        archivados = self._botones(ui, ctx, "momento")
        self._formulario(ui, ctx, d, "momento")
        filas = sorted((r for r in d["momento"] if bool(r["archived"]) == archivados), key=lambda r: (norm(r["nombre"]), r["id"]))
        if not filas:
            ui.label(SIN_ARCHIVADOS["momento"] if archivados else
                     "Aún no hay momentos. Crea el primero con «Nuevo momento»: un momento es un tipo de espacio del reloj "
                     "(tanda, cuña, mención…).", "muted")
            return
        rows = []
        for r in filas:
            clave = r["color"] if r["color"] in paleta.CLAVES else None
            comp = momentos.COMPORTAMIENTOS.get(r["comportamiento"], "—")
            if r["kind"] in momentos.KINDS:
                comp += f" · {momentos.KINDS[r['kind']]}"
            rows.append([{"swatch": paleta.hex_efectivo(clave, r["id"]), "text": paleta.nombre_de(clave) if clave else "Automático"},
                         r["nombre"], comp, _mmss(r["duracion_defecto_s"]) if r["duracion_defecto_s"] else "—",
                         "Sí" if r["protegido"] else "—", self._acciones("momento", r, archivados)])
        ui.table(["Color", "Momento", "Comportamiento", "Duración", "Protegido", "Acciones"], rows, narrow_hide=[2, 3])
        ui.label(f"{len(filas)} momento{'s' if len(filas) != 1 else ''}", "muted")

    # -- formularios -------------------------------------------------------------------------------------------------------------
    def _valores(self, d: dict, e: str, fila: dict) -> dict:
        if e == "daypart":
            return {"nombre": fila["nombre"], "desde": fila["desde"], "hasta": fila["hasta"]}
        if e == "reloj":
            return {"nombre": fila["nombre"], "notas": fila["notas"] or "", "formula_id": self._nombre_formula(d, fila)}
        if e == "categoria":
            return {"nombre": fila["nombre"], "descripcion": fila["descripcion"] or ""}
        if e == "semana":
            return {"nombre": fila["nombre"], "vigente_desde": P.fecha_corta(fila["vigente_desde"]),
                    "vigente_hasta": P.fecha_corta(fila["vigente_hasta"]) if fila["vigente_hasta"] else "",
                    "notas": fila["notas"] or ""}
        if e == "formula":
            return self._valores_formula(d, fila)
        if e == "ranking":
            return self._valores_ranking(d, fila)
        if e == "momento":
            return {"nombre": fila["nombre"], "descripcion": fila["descripcion"] or "",
                    "comportamiento": momentos.COMPORTAMIENTOS[fila["comportamiento"]],
                    "kind": momentos.KINDS.get(fila["kind"], ""),
                    "duracion_defecto_s": _mmss(fila["duracion_defecto_s"]) if fila["duracion_defecto_s"] else "",
                    "protegido": momentos.PROTEGIDO[1 if fila["protegido"] else 0], "color": fila["color"] or ""}
        if e == "slot":
            cat = d["por_id"]["categoria"].get(fila["categoria_id"]) if fila["categoria_id"] else None
            mom = d["por_id"]["momento"].get(fila["momento_id"]) if fila["momento_id"] else None
            return {"momento": self._nombre(d, "momento", mom["id"]) if mom else P.TIPOS[fila["tipo"]], "categoria_id": cat["nombre"] if cat else "",
                    "duracion_obj_s": _mmss(fila["duracion_obj_s"]), "etiqueta": fila["etiqueta"] or ""}
        dp = d["por_id"]["daypart"].get(fila["daypart_id"])
        return {"dias": P.DIAS[fila["dia_semana"]].capitalize(), "daypart_id": self._op_franja(dp) if dp else "",
                "reloj_id": self._nombre(d, "reloj", fila["reloj_id"]), "programa_id": self._nombre(d, "programa", fila["programa_id"]),
                "reloj_programa_id": self._nombre(d, "reloj", fila["reloj_programa_id"]),
                "hora_desde": fila["hora_desde"] or "", "hora_hasta": fila["hora_hasta"] or "", "_edita": "1",
                **self._valores_horas(d, fila, dp)}

    def _valores_horas(self, d: dict, fila: dict, dp: dict | None) -> dict:
        """Un valor «hora_HH» por cada hora de la fila (solo si tiene más de una): el reloj propio de esa hora, o vacío."""
        horas = P.horas_de(fila, P.horario_efectivo(dp, fila["dia_semana"], d["horarios"])) if dp else []
        if len(horas) < 2:
            return {}
        return {f"hora_{h[:2]}": self._nombre(d, "reloj", d["sueltas"].get(fila["id"], {}).get(h)) for h in horas}

    @staticmethod
    def _nombre(d: dict, e: str, id) -> str:
        fila = d["por_id"][e].get(id) if id is not None else None
        return "" if fila is None else fila["nombre"] + (" (archivado)" if fila["archived"] else "")

    @staticmethod
    def _op_franja(dp: dict) -> str:
        return f"{dp['nombre']} ({dp['desde']}–{dp['hasta']})"

    def _campos_daypart(self, d: dict, v: dict) -> list[dict]:
        return [_texto("", "nombre", "Nombre", v.get("nombre", ""), "Por ejemplo Mañana"),
                _texto("", "desde", "Desde", v.get("desde", ""), "Hora en punto, por ejemplo 06:00"),
                _texto("", "hasta", "Hasta", v.get("hasta", ""), "Hora en punto, por ejemplo 10:00")]

    def _campos_semana(self, d: dict, v: dict) -> list[dict]:
        return [_texto("", "nombre", "Nombre", v.get("nombre", ""), "Por ejemplo Parrilla 2026"),
                _texto("", "vigente_desde", "Vigente desde", v.get("vigente_desde", ""), "DD/MM/AAAA"),
                _texto("", "vigente_hasta", "Vigente hasta (opcional)", v.get("vigente_hasta", ""), "DD/MM/AAAA"),
                _texto("", "notas", "Notas", v.get("notas", ""), "Opcional")]

    @staticmethod
    def _nombre_formula(d: dict, fila: dict) -> str:
        f = d["por_id"]["formula"].get(fila.get("formula_id")) if fila.get("formula_id") else None
        return "" if f is None else f["nombre"] + (" (archivada)" if f["archived"] else "")

    def _campos_reloj(self, d: dict, v: dict) -> list[dict]:
        nombres = sorted((f["nombre"] for f in d["formula"] if not f["archived"]), key=norm)
        return [_texto("", "nombre", "Nombre", v.get("nombre", ""), "Por ejemplo Reloj Rock Uno"),
                _texto("", "notas", "Notas", v.get("notas", ""), "Opcional"),
                _select("formula_id", "Fórmula de música", v.get("formula_id") or "(sin fórmula)", ["(sin fórmula)", *nombres])]

    def _campos_categoria(self, d: dict, v: dict) -> list[dict]:
        return [_texto("", "nombre", "Nombre", v.get("nombre", ""), "Por ejemplo Rock de los 80"),
                _texto("", "descripcion", "Descripción", v.get("descripcion", ""), "Opcional")]

    def _campos_momento(self, d: dict, v: dict) -> list[dict]:
        comp = v.get("comportamiento") or "(elige el comportamiento)"
        campos = [_texto("", "nombre", "Nombre", v.get("nombre", ""), "Por ejemplo Cuña protegida"),
                  _texto("", "descripcion", "Descripción", v.get("descripcion", ""), "Opcional. Sin datos personales"),
                  _select("comportamiento", "Comportamiento", comp,
                          ["(elige el comportamiento)", *momentos.COMPORTAMIENTOS.values()])]
        if comp == momentos.COMPORTAMIENTOS["biblioteca"]:
            campos.append(_select("kind", "Tipo de pieza", v.get("kind") or "(elige el tipo de pieza)",
                                  ["(elige el tipo de pieza)", *momentos.KINDS.values()]))
        campos.append(_texto("", "duracion_defecto_s", "Duración típica (mm:ss)", v.get("duracion_defecto_s", ""),
                             "Opcional, por ejemplo 0:30"))
        if comp != momentos.COMPORTAMIENTOS["hueco"]:
            campos.append(_select("protegido", "Protegido", v.get("protegido") or momentos.PROTEGIDO[0], list(momentos.PROTEGIDO)))
        return campos

    def _campos_slot(self, d: dict, v: dict) -> list[dict]:
        cats = sorted((c["nombre"] for c in d["categoria"] if not c["archived"]), key=norm)
        moms = sorted((m for m in d["momento"] if not m["archived"]), key=lambda m: (norm(m["nombre"]), m["id"]))
        dur = v.get("duracion_obj_s", "")
        elegido = v.get("momento") or ""
        elegido = "" if elegido.startswith("(") else elegido
        mom = next((m for m in moms if m["nombre"] == elegido), None)
        tipico = f"Vacío = lo típico del momento ({_mmss(mom['duracion_defecto_s'])})" if mom and mom["duracion_defecto_s"] else \
            "Por ejemplo 3:30"
        return [_select("momento", "Momento", elegido or "(elige el momento)",
                        [*([] if elegido else ["(elige el momento)"]), "Música", *(m["nombre"] for m in moms)]),
                _select("categoria_id", "Categoría de música", v.get("categoria_id") or "(sin categoría)",
                        ["(sin categoría)", *cats]),
                _texto("", "duracion_obj_s", "Duración (mm:ss)", "" if dur in (None, 0) else dur, tipico),
                _texto("", "etiqueta", "Etiqueta", v.get("etiqueta", ""), "Opcional, hasta 80 caracteres")]

    def _campos_parrilla(self, d: dict, v: dict) -> list[dict]:
        franjas = [self._op_franja(x) for x in sorted((x for x in d["daypart"] if not x["archived"]),
                                                      key=lambda x: (x["desde"], x["id"]))]
        relojes = [x["nombre"] for x in sorted((x for x in d["reloj"] if not x["archived"]), key=lambda x: norm(x["nombre"]))]
        progs = [x["nombre"] for x in sorted((x for x in d["programa"] if not x["archived"]), key=lambda x: norm(x["nombre"]))]
        dias = ["Lunes a viernes", "Todos", *(x.capitalize() for x in P.DIAS)]
        elige = lambda k: bool(v.get(k)) and not str(v[k]).startswith("(")  # noqa: E731
        edita = bool(v.get("_edita"))
        es_programa = elige("programa_id")
        campos = [_select("dias", "Días", v.get("dias") or "(elige los días)", ["(elige los días)", *dias]),
                  _select("daypart_id", "Franja", v.get("daypart_id") or "(elige una franja)", ["(elige una franja)", *franjas])]
        if es_programa:         # un programa tiene su horario dentro de la franja y no lleva reloj
            campos += [_select("programa_id", "Programa", v["programa_id"], ["(ninguno)", *progs]),
                       _texto("", "hora_desde", "Desde (hora)", v.get("hora_desde", ""), "Hora en punto, por ejemplo 10:00"),
                       _texto("", "hora_hasta", "Hasta (hora)", v.get("hora_hasta", ""), "Hora en punto, por ejemplo 12:00"),
                       _select("reloj_programa_id", "Reloj de sus horas", v.get("reloj_programa_id") or "(ninguno)",
                               ["(ninguno)", *relojes])]
        else:
            campos.append(_select("reloj_id", "Reloj", v.get("reloj_id") or "(ninguno)", ["(ninguno)", *relojes]))
            if not edita:
                campos.append(_select("programa_id", "Programa (con su propio horario)", "(ninguno)", ["(ninguno)", *progs]))
        for k in sorted(k for k in v if P.HORA_CAMPO.match(k)):      # una fila por hora, solo al editar una fila de varias horas
            campos.append(_select(k, f"Reloj de las {k[5:]}:00", v[k] or "(el de arriba)", ["(el de arriba)", *relojes]))
        return campos


class _Anfitrion:
    """Lo mínimo de `Host` que usan `celda_en` y las dimensiones, sobre el contexto de solo lectura del panel."""

    def __init__(self, ctx: sdk.Context, d: dict | None) -> None:
        self.entities, self.config = ctx.entities, ctx.config
