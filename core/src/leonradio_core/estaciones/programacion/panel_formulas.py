"""Pestañas «Fórmulas» y «Rankings» del panel Parrilla (A4d-2). Se mezclan en `ParrillaPanel` (ver `panel_parrilla.py`).

Todo texto va por `ui.label` / `ui.table` (se pinta con `textContent`). Los rankings muestran título, artista y año: nunca la ruta.
"""

from __future__ import annotations

from ... import paleta
from ...entities import norm
from ...uischema import UI
from . import formulas, rankings
from . import parrilla as P

ATAJOS = (5, 10, 20, 40, 50, 100)
SIN_FORMULAS = ("Aún no hay fórmulas. Una fórmula es un patrón de categorías que se repite sobre la música del reloj: por "
                "ejemplo 1 en español y 1 en inglés, o un Top 10.")
SIN_RANKINGS = ("Aún no hay rankings. Un ranking es una lista numerada de canciones elegida por ti (Top 5, 10, 20, 40, 50, 100…) "
                "que una fórmula de Top reparte por los espacios de música del reloj.")


def _texto(key: str, label: str, value, placeholder: str = "") -> dict:
    return {"key": key, "label": label, "kind": "text", "value": value, "placeholder": placeholder}


def _select(key: str, label: str, value: str, opciones: list[str]) -> dict:
    if value and value not in opciones:
        opciones = [*opciones, value]
    return {"key": key, "label": label, "kind": "select", "value": value or opciones[0], "options": opciones}


def _host(ctx):
    """El anfitrión detrás del contexto: solo para las dos lecturas de piezas (sin rutas) que `entities` no hace (IN y COUNT)."""
    ctx.entities                                            # exige el permiso de lectura de entidades
    return ctx._host


def _activos(d: dict, e: str, **donde) -> list[dict]:
    return [r for r in d[e] if not r["archived"] and all(r[k] == v for k, v in donde.items())]


def _pasos(d: dict, formula_id: int) -> list[dict]:
    return sorted(_activos(d, "formula_paso", formula_id=formula_id), key=lambda p: (p["orden"], p["id"]))


def _items(d: dict, ranking_id: int) -> dict[int, int]:
    return {i["posicion"]: i["pieza_id"] for i in _activos(d, "ranking_item", ranking_id=ranking_id)}


def _plano(d: dict, f: dict) -> dict | None:
    """La fórmula, de lo ya leído, en la forma de `vista_previa` (sin consultar la base)."""
    if f["tipo"] == "patron":
        return {"tipo": "patron", "pasos": _pasos(d, f["id"])}
    r = d["por_id"]["ranking"].get(f["ranking_id"])
    return {"tipo": "top", "sentido": f["sentido"], "ranking": {"tamano": r["tamano"], "items": {}}} if r else None


def _que_toca(d: dict, f: dict) -> str:
    if f["tipo"] == "patron":
        cats = d["por_id"]["categoria"]
        pasos = _pasos(d, f["id"])
        return ", ".join(f"{p['repeticiones']} × {(cats.get(p['categoria_id']) or {}).get('nombre', '(categoría no disponible)')}"
                         for p in pasos) or "Sin pasos todavía"
    r = d["por_id"]["ranking"].get(f["ranking_id"])
    return f"{r['nombre'] if r else '(ranking no disponible)'}, {formulas.SENTIDOS[f['sentido']].lower()}"


def _usada_en(d: dict, f: dict) -> str:
    return ", ".join(sorted((r["nombre"] for r in _activos(d, "reloj", formula_id=f["id"])), key=norm)) or "—"


def marca_origen(res: dict | None, categorias: dict) -> str:
    """De dónde sale la categoría de un espacio de música de un reloj con fórmula: «Inglés (fórmula)», «Top n.º 7 (fórmula)»,
    «Rock (propia)» o `""`."""
    if not res or not res["origen"]:
        return ""
    n = len(res.get("canciones", ()))
    if n > 1:                                                # bloque de música (A4d-bloque)
        return f"{n} canciones ({'fórmula' if res['origen'] == 'formula' else 'propia'})"
    if res["posicion"]:
        return f"Top n.º {res['posicion']} (fórmula)"
    nombre = (categorias.get(res["categoria_id"]) or {}).get("nombre", "(categoría no disponible)")
    return f"{nombre} ({'fórmula' if res['origen'] == 'formula' else 'propia'})"


class FormulasMixin:
    def _extras_slot(self, ui: UI, ctx, d: dict, valores: dict) -> None:
        """Debajo del formulario de un espacio de música: qué es un bloque y, si el reloj tiene fórmula, cómo se reparte (A4d-bloque)."""
        if (valores.get("momento") or "").lower() not in ("música", "musica"):
            return
        ui.label("Una canción dura unos 4 minutos. Un espacio más largo es un bloque: la fórmula reparte sus canciones.", "muted")
        reloj = d["por_id"]["reloj"].get(ctx.state.get("parrilla.reloj"))
        if not reloj or reloj.get("formula_id") is None:
            return
        plano = formulas.reloj_plano(ctx.entities, reloj)["formula"]
        try:
            seg = P._duracion(valores.get("duracion_obj_s") or "", 3600)
        except ValueError:
            return
        propia = valores.get("categoria_id") or ""
        if propia and not propia.startswith("("):
            return                                            # con categoría propia manda ella: la fórmula no reparte este espacio
        vista = formulas.vista_bloque(plano, d["por_id"]["categoria"], seg) if plano else ""
        if vista:
            ui.label(vista, "ok")

    # -- el reloj abierto ----------------------------------------------------------------------------------------------------
    def _musica_del_reloj(self, ctx, d: dict, reloj: dict) -> tuple[list[dict] | None, str, list[str]]:
        """(resultado de `resolver_musica` o `None` si el reloj no tiene fórmula aplicable, línea «Fórmula: …», avisos)."""
        if reloj.get("formula_id") is None:
            return None, "", []
        f = d["por_id"]["formula"].get(reloj["formula_id"])
        plano = formulas.reloj_plano(ctx.entities, reloj)
        usable = plano["formula"] is not None
        avisos = formulas.avisos_reloj(plano, {"nombre": f["nombre"] if f else "", "usable": usable})
        avisos = [a[0].upper() + a[1:] + "." for a in avisos]
        if not usable:
            return None, "", avisos
        vista = formulas.vista_previa(plano["formula"], d["por_id"]["categoria"])
        linea = f"Fórmula: «{f['nombre']}» — Una hora de 12 canciones: {vista}"
        if any(formulas.canciones_de(s["duracion_obj_s"]) > 1 for s in plano["slots"] if s["tipo"] == "musica"):
            linea += f" — Este reloj: {formulas.texto_canciones(plano)}"
        return formulas.resolver_musica(plano), linea, avisos

    # -- pestaña Fórmulas ----------------------------------------------------------------------------------------------------
    def _pestana_formula(self, ui: UI, ctx, d: dict) -> None:
        archivados = self._botones(ui, ctx, "formula")
        self._formulario(ui, ctx, d, "formula")
        filas = sorted((r for r in d["formula"] if bool(r["archived"]) == archivados), key=lambda r: (norm(r["nombre"]), r["id"]))
        if not filas:
            ui.label("No hay fórmulas archivadas." if archivados else SIN_FORMULAS, "muted")
            return
        rows = []
        for f in filas:
            clave = f["color"] if f["color"] in paleta.CLAVES else None
            rows.append([{"swatch": paleta.hex_efectivo(clave, f["id"]), "text": paleta.nombre_de(clave) if clave else "Automático"},
                         f["nombre"], formulas.TIPOS[f["tipo"]], _que_toca(d, f), _usada_en(d, f),
                         self._acciones("formula", f, archivados)])
        ui.table(["Color", "Fórmula", "Tipo", "Qué toca", "Usada en", "Acciones"], rows, narrow_hide=[3, 4])
        ui.label(f"{len(filas)} fórmula{'s' if len(filas) != 1 else ''}", "muted")

    def _valores_formula(self, d: dict, fila: dict) -> dict:
        r = d["por_id"]["ranking"].get(fila["ranking_id"]) if fila["ranking_id"] else None
        return {"nombre": fila["nombre"], "descripcion": fila["descripcion"] or "", "tipo": formulas.TIPOS[fila["tipo"]],
                "ranking_id": r["nombre"] if r else "", "sentido": self._etiqueta_sentido(r, fila["sentido"]),
                "color": fila["color"] or ""}

    @staticmethod
    def _etiqueta_sentido(ranking: dict | None, sentido: str) -> str:
        n = ranking["tamano"] if ranking else None
        flecha = {"regresivo": f"{n} → 1", "progresivo": f"1 → {n}"}[sentido] if n else ""
        return f"{formulas.SENTIDOS[sentido]} ({flecha})" if flecha else formulas.SENTIDOS[sentido]

    def _campos_formula(self, d: dict, v: dict) -> list[dict]:
        tipo = v.get("tipo") or "(elige el tipo)"
        campos = [_texto("nombre", "Nombre", v.get("nombre", ""), "Por ejemplo 1 en español y 1 en inglés"),
                  _texto("descripcion", "Descripción", v.get("descripcion", ""), "Opcional. Sin datos personales"),
                  _select("tipo", "Tipo", tipo, ["(elige el tipo)", *formulas.TIPOS.values()])]
        if tipo == formulas.TIPOS["top"]:
            nombres = sorted((r["nombre"] for r in d["ranking"] if not r["archived"]), key=norm)
            elegido = v.get("ranking_id") or ""
            campos.append(_select("ranking_id", "Ranking", elegido or "(elige el ranking)",
                                  [*([] if elegido else ["(elige el ranking)"]), *nombres]))
            r = next((x for x in d["ranking"] if x["nombre"] == elegido), None)
            sentido = "progresivo" if (v.get("sentido") or "").lower().startswith("en orden") else "regresivo"
            campos.append(_select("sentido", "Sentido", self._etiqueta_sentido(r, sentido),
                                  [self._etiqueta_sentido(r, s) for s in formulas.SENTIDOS]))
        return campos

    def _extras_formula(self, ui: UI, ctx, d: dict, fila: dict | None, valores: dict) -> None:
        """Debajo del formulario de una fórmula: color, ayuda, y (patrón ya creado) pasos, avisos y vista previa."""
        clave = valores.get("color") or ""
        clave = clave if clave in paleta.CLAVES else ""
        ui.label("Color", "muted")
        ui.custom("muestras", colores=paleta.como_lista(), actual=clave, command="parrilla.color", sin_color="Sin color (automático)")
        ui.label("El color solo identifica la fórmula en su lista; el reloj no cambia de color.", "muted")
        if valores.get("tipo") == formulas.TIPOS["top"] and not _activos(d, "ranking"):
            ui.label("Primero crea un ranking en la pestaña «Rankings».", "warn")
        if valores.get("tipo") == formulas.TIPOS["patron"]:
            ui.label("Un patrón se repite sobre los espacios de música del reloj, en orden. Ejemplo: 1 de Español y 1 de Inglés "
                     "suena Español, Inglés, Español, Inglés…", "muted")
        if fila is None:
            return
        if fila["tipo"] == "patron":
            self._pasos(ui, ctx, d, fila)
        plano = _plano(d, fila)
        if plano and (plano["tipo"] == "top" or plano["pasos"]):
            ui.label(f"Una hora de 12 canciones: {formulas.vista_previa(plano, d['por_id']['categoria'])}", "ok")
            bloque = formulas.vista_bloque(plano, d["por_id"]["categoria"], 3000)
            ui.label(f"Un bloque de música de {bloque}", "ok")

    def _pasos(self, ui: UI, ctx, d: dict, f: dict) -> None:
        cats = d["por_id"]["categoria"]
        pasos = _pasos(d, f["id"])
        ui.label("Pasos", "title")
        if pasos:
            rows = []
            for n, p in enumerate(pasos, 1):
                botones = []
                if n > 1:
                    botones.append(("Subir", "formula.paso_mover", {"id": p["id"], "delta": -1}))
                if n < len(pasos):
                    botones.append(("Bajar", "formula.paso_mover", {"id": p["id"], "delta": 1}))
                botones.append(("Quitar", "formula.paso_quitar", {"id": p["id"]}))
                rows.append([n, (cats.get(p["categoria_id"]) or {}).get("nombre", "(categoría no disponible)"), p["repeticiones"],
                             UI.actions(*botones)])
            ui.table(["N.º", "Categoría", "Repeticiones", "Acciones"], rows)
            host = _host(ctx)
            criterios = {}
            for c in d["categoria_criterio"]:
                if not c["archived"]:
                    criterios.setdefault(c["categoria_id"], []).append(c)
            for cid in dict.fromkeys(p["categoria_id"] for p in pasos):          # ≤ 12 conteos, solo de la fórmula abierta
                cat = cats.get(cid)
                if cat and not rankings.contar_musica(host, criterios.get(cid, [])):
                    ui.label(f"«{cat['nombre']}» no tiene ninguna canción en la biblioteca: el generador no podrá llenar esos "
                             f"turnos.", "warn")
        else:
            ui.label("Esta fórmula aún no tiene pasos. Agrega el primero: una categoría y cuántas canciones seguidas.", "muted")
        b = ctx.state.get("parrilla.paso") or {}
        nombres = sorted((c["nombre"] for c in d["categoria"] if not c["archived"]), key=norm)
        if not nombres:
            ui.label("Antes de agregar pasos crea categorías en la pestaña «Categorías».", "muted")
            return
        ui.form("formula.paso_campo", [
            _select("categoria", "Categoría", b.get("categoria") or "(elige la categoría)", ["(elige la categoría)", *nombres]),
            _texto("repeticiones", "Repeticiones", b.get("repeticiones", "1"), "De 1 a 12")])
        ui.button("Agregar paso", "formula.paso_aplicar")

    # -- pestaña Rankings -----------------------------------------------------------------------------------------------------
    def _pestana_ranking(self, ui: UI, ctx, d: dict) -> None:
        archivados = self._botones(ui, ctx, "ranking")
        self._formulario(ui, ctx, d, "ranking")
        filas = sorted((r for r in d["ranking"] if bool(r["archived"]) == archivados), key=lambda r: (norm(r["nombre"]), r["id"]))
        if not filas:
            ui.label("No hay rankings archivados." if archivados else SIN_RANKINGS, "muted")
            return
        rows = []
        for r in filas:
            con = len(_items(d, r["id"]))
            usado = ", ".join(sorted((f["nombre"] for f in _activos(d, "formula", ranking_id=r["id"])), key=norm)) or "—"
            rows.append([r["nombre"], f"{con} de {r['tamano']} con canción", self._vigencia(r), usado,
                         self._acciones("ranking", r, archivados)])
        ui.table(["Ranking", "Posiciones", "Vigencia", "Usado en", "Acciones"], rows, narrow_hide=[2, 3])
        ui.label(f"{len(filas)} ranking{'s' if len(filas) != 1 else ''}", "muted")

    @staticmethod
    def _vigencia(r: dict) -> str:
        if r["vigente_desde"] and r["vigente_hasta"]:
            return f"Del {P.fecha_corta(r['vigente_desde'])} al {P.fecha_corta(r['vigente_hasta'])}"
        if r["vigente_desde"]:
            return f"Desde el {P.fecha_corta(r['vigente_desde'])}"
        return f"Hasta el {P.fecha_corta(r['vigente_hasta'])}" if r["vigente_hasta"] else "Sin fechas"

    @staticmethod
    def _valores_ranking(d: dict, fila: dict) -> dict:
        return {"nombre": fila["nombre"], "descripcion": fila["descripcion"] or "", "tamano": str(fila["tamano"]),
                "vigente_desde": P.fecha_corta(fila["vigente_desde"]) if fila["vigente_desde"] else "",
                "vigente_hasta": P.fecha_corta(fila["vigente_hasta"]) if fila["vigente_hasta"] else ""}

    @staticmethod
    def _campos_ranking(d: dict, v: dict) -> list[dict]:
        return [_texto("nombre", "Nombre", v.get("nombre", ""), "Por ejemplo Top 10 de diciembre"),
                _texto("descripcion", "Descripción", v.get("descripcion", ""), "Opcional. Sin datos personales"),
                _texto("tamano", "Tamaño (canciones)", v.get("tamano", ""), "De 1 a 200"),
                _texto("vigente_desde", "Vigente desde (opcional)", v.get("vigente_desde", ""), "DD/MM/AAAA"),
                _texto("vigente_hasta", "Vigente hasta (opcional)", v.get("vigente_hasta", ""), "DD/MM/AAAA")]

    def _extras_ranking(self, ui: UI, ctx, d: dict, fila: dict | None) -> None:
        with ui.row():
            ui.label("Tamaño rápido:", "muted")
            for n in ATAJOS:
                ui.button(f"Top {n}", "parrilla.campo", {"tamano": str(n)}, size="sm")
        if fila is not None:
            self._posiciones(ui, ctx, d, fila)

    def _posiciones(self, ui: UI, ctx, d: dict, r: dict) -> None:
        items = _items(d, r["id"])
        piezas = rankings.piezas_de(_host(ctx), items.values())            # UNA consulta para todas las posiciones
        vacias = [p for p in range(1, r["tamano"] + 1) if p not in items]
        elegida = ctx.state.get("parrilla.posicion")
        destino = elegida if isinstance(elegida, int) and 1 <= elegida <= r["tamano"] else (vacias[0] if vacias else None)
        ui.label(f"Posiciones de «{r['nombre']}»", "title")
        rows = []
        for p in range(1, r["tamano"] + 1):
            pz = piezas.get(items.get(p))
            botones = []
            if p in items:
                botones.append(("Cambiar", "ranking.elegir", {"posicion": p}))
                botones.append(("Quitar", "ranking.quitar", {"ranking_id": r["id"], "posicion": p}))
                if p > 1:
                    botones.append(("Subir", "ranking.mover", {"ranking_id": r["id"], "posicion": p, "delta": -1}))
                if p < r["tamano"]:
                    botones.append(("Bajar", "ranking.mover", {"ranking_id": r["id"], "posicion": p, "delta": 1}))
                if pz is None:
                    titulo, artista = "(canción no disponible)", ""
                else:
                    titulo = pz["titulo"] + (f" ({pz['anio']})" if pz["anio"] else "") + ("" if pz["activa"] else " — retirada")
                    artista = pz["artista"]
            else:
                botones.append(("Elegir", "ranking.elegir", {"posicion": p}))
                titulo, artista = "Sin canción", ""
            rows.append([f"{p}{' ◂' if p == destino else ''}", titulo, artista, UI.actions(*botones)])
        ui.table(["N.º", "Canción", "Artista", "Acciones"], rows, narrow_hide=[2])
        if vacias:
            ui.label(f"Faltan canciones en {len(vacias)} posicion{'es' if len(vacias) != 1 else ''} de {r['tamano']}.", "warn")
        else:
            ui.label("El ranking está completo.", "ok")
        self._buscador(ui, ctx, r, destino)

    def _buscador(self, ui: UI, ctx, r: dict, destino: int | None) -> None:
        ui.label("Buscar canciones", "title")
        b = ctx.state.get("parrilla.busqueda") or {}
        ui.form("ranking.buscar_campo", [_texto("texto", "Buscar por título o artista", ctx.state.get("parrilla.busqueda_texto") or "",
                                                  "Al menos 2 letras")])
        ui.button("Buscar", "ranking.buscar")
        if "resultados" not in b:
            return
        if not b["resultados"]:
            ui.label(f"No hay canciones de música con «{b['texto']}» en la biblioteca.", "muted")
            return
        ui.label(f"Se muestran hasta 20 canciones. {'Se pondrán en la posición ' + str(destino) + '.' if destino else 'El ranking está completo: elige una posición con «Cambiar».'}",
                 "muted")
        rows = [[f"{x['titulo']} — {x['artista'] or 'sin artista'}" + (f" ({x['anio']})" if x["anio"] else ""),
                 UI.actions(*([(f"Poner en la posición {destino}", "ranking.poner",
                                {"ranking_id": r["id"], "posicion": destino, "pieza_id": x["id"]})] if destino else []))]
                for x in b["resultados"]]
        ui.table(["Canción", "Acciones"], rows)
