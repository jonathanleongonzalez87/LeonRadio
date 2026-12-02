"""Fórmulas de programación musical y rankings Top N (A4d-2).

Una fórmula dice qué categoría (patrón) o qué posición de un ranking (Top) toca en cada espacio de MÚSICA de un reloj. Se asigna
al reloj completo (`reloj.formula_id`); un espacio con categoría propia manda sobre la fórmula y no gasta turno del patrón.

La primera mitad son funciones PURAS (sin base, sin importar `parrilla`): datos planos dentro y fuera; las usa el panel y las usará
el generador (A4b). La segunda mitad son las reglas de guardado (validan y dicen por qué no), que usan `parrilla` con import tardío.
"""

from __future__ import annotations

from ... import entities, paleta
from . import momentos

MAX_PASOS = 12
MAX_TURNOS = 24
MAX_REPETICIONES = 12
MAX_NOMBRE = 80
MAX_TEXTO = 2000
TIPOS = {"patron": "Patrón de categorías", "top": "Top con ranking"}
SENTIDOS = {"regresivo": "Cuenta regresiva", "progresivo": "En orden"}
# A4d-bloque: una canción dura ~4:00 (estimación; A4b usará las duraciones reales al llenar el bloque). Un espacio de música de hasta
# 1,5 × esto (6:00) es UNA canción; si es mayor es un BLOQUE de `max(2, round(duracion / 240))` canciones estimadas.
DURACION_CANCION_S = 240


# -- funciones puras -----------------------------------------------------------------------------------------------------
def expandir(pasos: list[dict]) -> list[int]:
    """Los pasos activos de un patrón → la lista de categorías que se repite (`[A, A, B]`), por `(orden, id)`."""
    out: list[int] = []
    for p in sorted(pasos, key=lambda p: (p["orden"], p.get("id", 0))):
        out += [p["categoria_id"]] * p["repeticiones"]
    return out


def canciones_de(duracion_s) -> int:
    """Cuántas canciones estimadas caben en un espacio de música de esa duración (sin dato = 1). Hasta 360 s es una; más, un
    bloque de `max(2, round(duracion / 240))` (redondeo al par más cercano: 3000 s = 12,5 → 12)."""
    if not isinstance(duracion_s, (int, float)) or isinstance(duracion_s, bool) or duracion_s <= 1.5 * DURACION_CANCION_S:
        return 1
    return max(2, round(duracion_s / DURACION_CANCION_S))


def resolver_musica(reloj: dict, offset: int = 0) -> list[dict]:
    """Una entrada por espacio de MÚSICA del reloj, en orden: `{n, slot_id, categoria_id, origen, posicion, pieza_id, canciones}`.

    `reloj` = `{"slots": [{id, orden, tipo, categoria_id, duracion_obj_s?}] (solo activos), "formula": None | {"tipo": "patron",
    "pasos": [...]} | {"tipo": "top", "sentido", "ranking": {"tamano", "items": {posicion: pieza_id}}}}`. `origen`: `"espacio"`
    (categoría propia), `"formula"` o `None`. `canciones` (A4d-bloque): una `{categoria_id, origen, posicion, pieza_id}` por canción
    estimada del espacio (`canciones_de(duracion_obj_s)`; sin duración, una); los campos de arriba son los de la PRIMERA, así que un
    espacio de una canción queda idéntico a antes. Un contador `k` (arranca en `offset`) avanza canción a canción por TODO el
    reloj, solo en las canciones libres (sin categoría propia): el espacio con categoría propia manda en todas las suyas y NO gasta
    turno. Patrón: `expandido[k % largo]`; Top regresivo: posición `tamano - k`; progresivo: `k + 1`; fuera de `1..tamano` queda
    `None` (nada se repite ni se rellena)."""
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        raise ValueError("el desplazamiento debe ser un entero desde 0")
    formula = reloj.get("formula")
    patron = expandir(formula["pasos"]) if formula and formula["tipo"] == "patron" else []
    k, n, out = offset, 0, []
    for s in sorted(reloj["slots"], key=lambda x: (x["orden"], x["id"])):
        if s["tipo"] != "musica":
            continue
        n += 1
        canciones = []
        for _ in range(canciones_de(s.get("duracion_obj_s"))):
            c = {"categoria_id": None, "origen": None, "posicion": None, "pieza_id": None}
            if s.get("categoria_id") is not None:
                c.update(categoria_id=s["categoria_id"], origen="espacio")
            elif formula and formula["tipo"] == "patron" and patron:
                c.update(categoria_id=patron[k % len(patron)], origen="formula")
                k += 1
            elif formula and formula["tipo"] == "top":
                r = formula["ranking"]
                pos = r["tamano"] - k if formula.get("sentido", "regresivo") == "regresivo" else k + 1
                k += 1
                if 1 <= pos <= r["tamano"]:
                    c.update(origen="formula", posicion=pos, pieza_id=r["items"].get(pos))
            canciones.append(c)
        out.append({"n": n, "slot_id": s["id"], **canciones[0], "canciones": canciones})
    return out


def _entrada(reloj: dict, n: int, offset: int) -> dict:
    if isinstance(n, bool) or not isinstance(n, int) or n < 1:
        raise ValueError("el número del espacio de música empieza en 1")
    res = resolver_musica(reloj, offset)
    if n > len(res):
        raise ValueError(f"el reloj solo tiene {len(res)} espacios de música: el {n} no existe")
    return res[n - 1]


def categoria_del_espacio(reloj: dict, n: int, offset: int = 0) -> int | None:
    """La categoría del n-ésimo espacio de música (n desde 1) — lo que A4b usa; `None` = sin restricción. `ValueError` si no existe."""
    return _entrada(reloj, n, offset)["categoria_id"]


def posicion_top(reloj: dict, n: int, offset: int = 0) -> int | None:
    """La posición del Top que toca en el n-ésimo espacio de música, o `None` (sin Top, categoría propia o más espacios que posiciones)."""
    return _entrada(reloj, n, offset)["posicion"]


def canciones_del_espacio(reloj: dict, n: int, offset: int = 0) -> list[dict]:
    """Las canciones estimadas del n-ésimo espacio de música (n desde 1): `[{categoria_id, origen, posicion, pieza_id}, …]`. Lo que
    A4b usa para llenar un bloque: una por una, con su categoría o su pieza fijada. `ValueError` si el espacio no existe."""
    return _entrada(reloj, n, offset)["canciones"]


def texto_canciones(reloj: dict) -> str:
    """«12 canciones» (todo espacios de una canción), «12 canciones + 1» (un bloque de 12 y un espacio de una canción) o `""` si no
    hay música. Cada bloque suma su cantidad; los espacios de una canción se cuentan juntos al final."""
    cant = [canciones_de(s.get("duracion_obj_s")) for s in reloj["slots"] if s["tipo"] == "musica"]
    bloques, sueltas = [c for c in cant if c > 1], sum(1 for c in cant if c == 1)
    if not cant:
        return ""
    if not bloques:
        return f"{sueltas} canción" if sueltas == 1 else f"{sueltas} canciones"
    return " + ".join([f"{b} canciones" if i == 0 else str(b) for i, b in enumerate(bloques)] + ([str(sueltas)] if sueltas else []))


def _corto(texto: str, n: int = 14) -> str:
    return texto if len(texto) <= n else texto[:n - 1] + "…"


def vista_previa(formula: dict, categorias: dict, total: int = 12) -> str:
    """Cómo suena una hora de `total` canciones: «Español · Inglés · …» (patrón; nombres cortados a 14 caracteres) o «n.º 10 · n.º 9 …»
    (Top, con el aviso si el ranking tiene menos posiciones). `categorias`: {id: fila}."""
    if formula["tipo"] == "patron":
        patron = expandir(formula["pasos"])
        c = lambda i: categorias.get(i) or {}  # noqa: E731
        nombre = lambda i: _corto(c(i)["nombre"]) if c(i).get("nombre") else "(categoría no disponible)"  # noqa: E731
        return " · ".join(nombre(patron[k % len(patron)]) for k in range(total)) if patron else ""
    t = formula["ranking"]["tamano"]
    regresivo = formula.get("sentido", "regresivo") == "regresivo"
    lista = " · ".join(f"n.º {t - k if regresivo else k + 1}" for k in range(min(total, t)))
    if t < total:
        lista += f" — el ranking tiene {t} posiciones: de la {t + 1}.ª canción en adelante queda libre"
    return lista


def vista_bloque(formula: dict, categorias: dict, duracion_s: int, offset: int = 0) -> str:
    """Un bloque de esa duración con la fórmula: «50:00 ≈ 12 canciones: Español · Inglés · …» (como `vista_previa`, desde `offset`);
    `""` si la duración es de una sola canción."""
    n = canciones_de(duracion_s)
    if n == 1:
        return ""
    r = resolver_musica({"slots": [{"id": 1, "orden": 1, "tipo": "musica", "categoria_id": None, "duracion_obj_s": duracion_s}],
                         "formula": formula}, offset)[0]["canciones"]
    if formula["tipo"] == "patron":
        c = lambda i: categorias.get(i) or {}  # noqa: E731
        txt = " · ".join(_corto(c(x["categoria_id"])["nombre"]) if c(x["categoria_id"]).get("nombre") else "(categoría no disponible)"
                         for x in r)
    else:
        txt = " · ".join(f"n.º {x['posicion']}" if x["posicion"] else "libre" for x in r)
    return f"{duracion_s // 60}:{duracion_s % 60:02d} ≈ {n} canciones: {txt}"


def avisos_reloj(reloj: dict, formula_ok: dict) -> list[str]:
    """Avisos (nunca errores) de un reloj con fórmula. `formula_ok`: `{"nombre", "usable": bool}`; si no es usable el reloj no
    la aplica (`reloj["formula"]` va como `None`) y solo se avisa eso."""
    if not formula_ok:
        return []
    if not formula_ok.get("usable", True):
        return [f"la fórmula «{formula_ok.get('nombre', '')}» no se puede usar (está archivada o incompleta): el reloj no la aplica"]
    musica = [s for s in reloj["slots"] if s["tipo"] == "musica"]
    if not musica:
        return ["este reloj no tiene espacios de música: la fórmula no se usa"]
    libres = [s for s in musica if s.get("categoria_id") is None]
    hay_bloque = any(canciones_de(s.get("duracion_obj_s")) > 1 for s in musica)
    if not libres:
        return ["todos los espacios de música tienen categoría propia: la fórmula no se usa"]
    formula, avisos = reloj.get("formula"), []
    if formula and formula["tipo"] == "top":
        r = formula["ranking"]
        t, libre = r["tamano"], sum(canciones_de(s.get("duracion_obj_s")) for s in libres)   # canciones (A4d-bloque), no espacios
        unidad = "canciones" if hay_bloque else "espacios"
        if libre > t:
            avisos.append(f"solo se cubren {t} de {libre} {unidad} con el Top {t}: los demás quedan sin pieza fijada")
        elif libre < t:
            avisos.append(f"solo se cubren {libre} de {t} posiciones del Top {t}: el reloj tiene pocas canciones" if hay_bloque
                          else f"solo se cubren {libre} de {t} posiciones del Top {t}: el reloj tiene pocos espacios de música")
        vacias = sum(1 for p in range(1, t + 1) if p not in r["items"])
        if vacias:
            avisos.append(f"el ranking tiene {vacias} posicion{'es' if vacias != 1 else ''} sin pieza")
    return avisos


def lista_nombres(nombres: list[str]) -> str:
    """«A», «A» y «B», «A», «B» y «C» (con comillas angulares)."""
    q = [f"«{x}»" for x in nombres]
    return q[0] if len(q) == 1 else f"{', '.join(q[:-1])} y {q[-1]}"


# -- lecturas de la base (por id, con `reg`) --------------------------------------------------------------------------------
def pasos_de(reg, formula_id: int) -> list[dict]:
    from .parrilla import todas
    return sorted(todas(reg, "formula_paso", where={"formula_id": formula_id}), key=lambda p: (p["orden"], p["id"]))


def items_de(reg, ranking_id: int) -> dict[int, int]:
    from .parrilla import todas
    return {i["posicion"]: i["pieza_id"] for i in todas(reg, "ranking_item", where={"ranking_id": ranking_id})}


def para_resolver(reg, formula: dict | None) -> dict | None:
    """Una fórmula activa → la forma plana que entienden las funciones puras; `None` si no se puede aplicar (sin fórmula, archivada,
    sin pasos, con una categoría o ranking archivados)."""
    if not formula or formula["archived"]:
        return None
    if formula["tipo"] == "patron":
        pasos = pasos_de(reg, formula["id"])
        if not pasos or any(reg.get("categoria", p["categoria_id"])["archived"] for p in pasos):
            return None
        return {"tipo": "patron", "pasos": [{"id": p["id"], "orden": p["orden"], "categoria_id": p["categoria_id"],
                                             "repeticiones": p["repeticiones"]} for p in pasos]}
    if formula["ranking_id"] is None:
        return None
    ranking = reg.get("ranking", formula["ranking_id"])
    if ranking["archived"]:
        return None
    return {"tipo": "top", "sentido": formula["sentido"],
            "ranking": {"tamano": ranking["tamano"], "items": items_de(reg, ranking["id"])}}


def reloj_plano(reg, reloj: dict) -> dict:
    """Un reloj (fila) → `{"slots", "formula"}` para `resolver_musica`, con sus espacios activos y su fórmula (`None` si no aplica)."""
    from .parrilla import todas
    slots = todas(reg, "reloj_slot", where={"reloj_id": reloj["id"]})
    formula = reg.get("formula", reloj["formula_id"]) if reloj.get("formula_id") else None
    return {"slots": [{"id": s["id"], "orden": s["orden"], "tipo": s["tipo"], "categoria_id": s["categoria_id"],
                       "duracion_obj_s": s["duracion_obj_s"]} for s in slots],
            "formula": para_resolver(reg, formula)}


# -- usos (por qué no se puede archivar) -----------------------------------------------------------------------------------------
def formulas_con_categoria(reg, categoria_id: int) -> list[dict]:
    """Fórmulas ACTIVAS que usan la categoría en uno de sus pasos activos."""
    from .parrilla import todas
    ids = {p["formula_id"] for p in todas(reg, "formula_paso", where={"categoria_id": categoria_id})}
    activas = [reg.get("formula", i) for i in sorted(ids)]
    return sorted((f for f in activas if not f["archived"]), key=lambda f: (entities.norm(f["nombre"]), f["id"]))


def relojes_con_formula(reg, formula_id: int) -> list[dict]:
    from .parrilla import todas
    return sorted(todas(reg, "reloj", where={"formula_id": formula_id}), key=lambda r: (entities.norm(r["nombre"]), r["id"]))


def formulas_con_ranking(reg, ranking_id: int) -> list[dict]:
    from .parrilla import todas
    return sorted(todas(reg, "formula", where={"ranking_id": ranking_id}), key=lambda f: (entities.norm(f["nombre"]), f["id"]))


def uso_categoria(reg, categoria: dict) -> str | None:
    fs = formulas_con_categoria(reg, categoria["id"])
    if not fs:
        return None
    lista = lista_nombres([f["nombre"] for f in fs])
    return f"«{categoria['nombre']}» ya no se puede archivar: está en {'la fórmula' if len(fs) == 1 else 'las fórmulas'} {lista}. Quítala de {'ella' if len(fs) == 1 else 'ellas'} primero."


def uso_formula(reg, formula: dict) -> str | None:
    rs = relojes_con_formula(reg, formula["id"])
    if not rs:
        return None
    n = len(rs)
    return (f"«{formula['nombre']}» está en {n} reloj{'es' if n != 1 else ''} ({', '.join(f'«{r['nombre']}»' for r in rs)}). "
            f"Quítala de {'él' if n == 1 else 'ellos'} primero.")


def uso_ranking(reg, ranking: dict) -> str | None:
    fs = formulas_con_ranking(reg, ranking["id"])
    if not fs:
        return None
    lista = lista_nombres([f["nombre"] for f in fs])
    return (f"«{ranking['nombre']}» está en {'la fórmula' if len(fs) == 1 else 'las fórmulas'} {lista}. "
            f"Cámbialo o quítalo de {'ella' if len(fs) == 1 else 'ellas'} primero.")


# -- reglas de guardado ------------------------------------------------------------------------------------------------------------
def _texto(v, etiqueta: str, maximo: int) -> str:
    if not isinstance(v, str) or len(v.strip()) > maximo:
        raise ValueError(f"«{etiqueta}» admite hasta {maximo} caracteres")
    return v.strip()


def _nombre(reg, entidad: str, actual, valor, parcial: bool) -> str:
    nombre = _texto(valor, "nombre", MAX_NOMBRE)
    if nombre.startswith("("):
        raise ValueError("el nombre no puede empezar con «(»: elige otro")
    if not parcial:
        from .parrilla import todas
        fem = entidad == "formula"
        for otro in todas(reg, entidad, include_archived=True):
            if momentos.sin_tildes(otro["nombre"]) == momentos.sin_tildes(nombre) and otro["id"] != (actual or {}).get("id"):
                aviso = f" (está archivad{'a' if fem else 'o'}: restáural{'a' if fem else 'o'} desde «Archivados»)" if otro["archived"] else ""
                raise ValueError(f"ya hay {'una fórmula llamada' if fem else 'un ranking llamado'} «{otro['nombre']}»{aviso}")
    return nombre


def utilizable(reg, formula: dict) -> None:
    """`ValueError` con el motivo si la fórmula no se puede poner en un reloj."""
    if formula["archived"]:
        raise ValueError(f"la fórmula «{formula['nombre']}» está archivada: restáurala primero")
    if formula["tipo"] == "patron":
        pasos = pasos_de(reg, formula["id"])
        if not pasos:
            raise ValueError(f"la fórmula «{formula['nombre']}» no tiene pasos: agrégale uno primero")
        for p in pasos:
            cat = reg.get("categoria", p["categoria_id"])
            if cat["archived"]:
                raise ValueError(f"la categoría «{cat['nombre']}» de la fórmula «{formula['nombre']}» está archivada: restáurala primero")
    else:
        if formula["ranking_id"] is None or reg.get("ranking", formula["ranking_id"])["archived"]:
            raise ValueError(f"el ranking de la fórmula «{formula['nombre']}» no está disponible: elige otro")


def preparar_formula(reg, actual: dict | None, v: dict, parcial: bool) -> dict:
    """Valores de la API (sin vacíos) → columnas validadas de `formula`. `parcial`: solo el formato de lo que llega."""
    from .parrilla import _activa
    out: dict = {}
    if v.get("nombre") is not None:
        out["nombre"] = _nombre(reg, "formula", actual, v["nombre"], parcial)
    if "descripcion" in v:
        out["descripcion"] = None if v["descripcion"] is None else _texto(v["descripcion"], "descripción", MAX_TEXTO)
    if v.get("tipo") is not None:
        if v["tipo"] not in TIPOS:
            raise ValueError("el tipo debe ser patrón de categorías o Top con ranking")
        out["tipo"] = v["tipo"]
    if v.get("color") is not None:
        out["color"] = paleta.valida(v["color"])
    elif "color" in v:
        out["color"] = None
    if v.get("ranking_id") is not None:
        out["ranking_id"] = _activa(reg, "ranking", v["ranking_id"], "elige un ranking activo")["id"]
    elif "ranking_id" in v:
        out["ranking_id"] = None
    if v.get("sentido") is not None:
        if v["sentido"] not in SENTIDOS:
            raise ValueError("el sentido debe ser cuenta regresiva o en orden")
        out["sentido"] = v["sentido"]
    if parcial:
        return out
    antes = actual or {}
    tipo = out.get("tipo", antes.get("tipo"))
    if actual is not None and tipo != actual["tipo"]:
        uso = uso_formula(reg, actual)
        if uso:
            raise ValueError(f"no se puede cambiar su tipo. {uso}")
        if pasos_de(reg, actual["id"]):
            raise ValueError("no se puede cambiar su tipo mientras tenga pasos: quítalos primero")
        if tipo == "patron" and "ranking_id" not in out:
            out["ranking_id"] = None                              # al volverse patrón ya no lleva ranking
    ranking = out["ranking_id"] if "ranking_id" in out else antes.get("ranking_id")
    if tipo == "top" and ranking is None:
        raise ValueError("una fórmula de Top necesita un ranking: elige uno")
    if tipo == "patron" and ranking is not None:
        raise ValueError("solo una fórmula de Top lleva ranking: quítalo")
    return out


def preparar_ranking(reg, actual: dict | None, v: dict, parcial: bool) -> dict:
    from .parrilla import _entero, _fecha
    out: dict = {}
    if v.get("nombre") is not None:
        out["nombre"] = _nombre(reg, "ranking", actual, v["nombre"], parcial)
    if "descripcion" in v:
        out["descripcion"] = None if v["descripcion"] is None else _texto(v["descripcion"], "descripción", MAX_TEXTO)
    if v.get("tamano") is not None:
        out["tamano"] = _entero(v["tamano"], "el tamaño del ranking va de 1 a 200 canciones", 1, 200)
    for k, etiqueta in (("vigente_desde", "Vigente desde"), ("vigente_hasta", "Vigente hasta")):
        if v.get(k) is not None:
            out[k] = _fecha(v[k], etiqueta).isoformat()
        elif k in v:
            out[k] = None
    if parcial:
        return out
    if actual is None and "tamano" not in out:
        raise ValueError("falta «tamaño»")
    juntas = {**(actual or {}), **out}
    if juntas.get("vigente_hasta") and juntas.get("vigente_desde") and juntas["vigente_hasta"] < juntas["vigente_desde"]:
        raise ValueError("«Vigente hasta» no puede ser anterior a «Vigente desde»")
    if actual is not None and "tamano" in out:
        mayor = max(items_de(reg, actual["id"]), default=0)
        if out["tamano"] < mayor:
            raise ValueError(f"«{actual['nombre']}» tiene ocupada la posición {mayor}: quita esa canción o muévela antes de "
                             f"bajar el tamaño")
    return out


def reloj_formula(reg, actual, valor) -> int | None:
    """`reloj.formula_id`: `None` la quita; si no, una fórmula activa que se pueda aplicar."""
    from .parrilla import _activa
    if valor is None:
        return None
    f = _activa(reg, "formula", valor, "elige una fórmula activa")
    utilizable(reg, f)
    return f["id"]


def revisar_restaurar(reg, entidad: str, fila: dict) -> None:
    """Al restaurar: una fórmula necesita su ranking y sus categorías activos; un reloj, su fórmula."""
    from .parrilla import _activa
    if entidad == "reloj" and fila.get("formula_id") is not None:
        _activa(reg, "formula", fila["formula_id"], "su fórmula está archivada: restáurala primero")
    if entidad == "formula":
        if fila["ranking_id"] is not None:
            _activa(reg, "ranking", fila["ranking_id"], "su ranking está archivado: restáuralo primero")
        for p in pasos_de(reg, fila["id"]):
            _activa(reg, "categoria", p["categoria_id"], "una categoría de sus pasos está archivada: restáurala primero")


def del_formulario(reg, entidad: str, clave: str, texto: str):
    """Texto de un campo del panel → valor de la API (`NotImplemented` si el campo no necesita traducción)."""
    from . import parrilla as P
    bajo = texto.lower()
    if entidad == "formula":
        if clave == "tipo":
            return next((k for k, n in TIPOS.items() if n.lower() == bajo), texto)
        if clave == "sentido":
            return next((k for k, n in SENTIDOS.items() if bajo.startswith(n.lower())), texto)
        if clave == "ranking_id":
            return P._por_nombre(reg, "ranking", texto.rsplit(" (", 1)[0] if bajo.endswith(")") else texto,
                                 "elige un ranking activo")
    if entidad == "reloj" and clave == "formula_id":
        return P._por_nombre(reg, "formula", texto, "elige una fórmula activa")
    if entidad == "ranking" and clave in ("vigente_desde", "vigente_hasta"):
        m = P.FECHA_LOCAL.match(texto)
        if m:
            from datetime import date
            try:
                return date(int(m.group(3)), int(m.group(2)), int(m.group(1))).isoformat()
            except ValueError:
                raise ValueError(f"«{P.ETIQUETA['ranking'][clave]}» debe ser una fecha, por ejemplo 01/12/2026") from None
    return NotImplemented


# -- pasos de un patrón (comandos propios) --------------------------------------------------------------------------------------------
def _formula_activa(reg, id) -> dict:
    from .parrilla import _activa
    return _activa(reg, "formula", id, "elige una fórmula activa")


def paso_agregar(host, formula_id, categoria_id, repeticiones, who: str) -> int:
    from . import parrilla as P

    def run() -> int:
        reg = host.entities
        f = _formula_activa(reg, formula_id)
        if f["tipo"] != "patron":
            raise ValueError("una fórmula de Top no lleva pasos: su orden sale del ranking")
        cat = P._activa(reg, "categoria", categoria_id, "elige una categoría activa")
        rep = P._entero(1 if repeticiones is None else repeticiones, f"las repeticiones van de 1 a {MAX_REPETICIONES}", 1,
                        MAX_REPETICIONES)
        pasos = pasos_de(reg, f["id"])
        if len(pasos) >= MAX_PASOS:
            raise ValueError(f"una fórmula admite hasta {MAX_PASOS} pasos")
        if sum(p["repeticiones"] for p in pasos) + rep > MAX_TURNOS:
            raise ValueError(f"el patrón no puede pasar de {MAX_TURNOS} canciones en total: baja las repeticiones o quita un paso")
        orden = max((p["orden"] for p in P.todas(reg, "formula_paso", where={"formula_id": f["id"]}, include_archived=True)),
                    default=0) + 1
        return P._escritor(host).create("formula_paso", {"formula_id": f["id"], "orden": orden, "categoria_id": cat["id"],
                                                         "repeticiones": rep}, who=who)
    return P._seguro("formula", run)


def paso_quitar(host, id, who: str) -> None:
    from . import parrilla as P

    def run() -> None:
        reg = host.entities
        paso = reg.get("formula_paso", entities.check_id(id))
        if paso["archived"]:
            raise ValueError("el paso ya está quitado")
        f = reg.get("formula", paso["formula_id"])
        if not f["archived"] and len(pasos_de(reg, f["id"])) == 1:
            uso = uso_formula(reg, f)
            if uso:
                raise ValueError(f"no se puede quitar su último paso. {uso}")
        P._escritor(host).archive("formula_paso", paso["id"], who=who)
    P._seguro("formula", run)


def paso_mover(host, id, delta, who: str) -> None:
    """Sube (-1) o baja (1) un paso: intercambia su `orden` con el vecino activo; en los extremos no hace nada."""
    from . import parrilla as P

    def run() -> None:
        reg = host.entities
        if isinstance(delta, bool) or delta not in (-1, 1):
            raise ValueError("elige subir o bajar")
        paso = reg.get("formula_paso", entities.check_id(id))
        if paso["archived"]:
            raise ValueError("el paso está quitado")
        hermanos = pasos_de(reg, paso["formula_id"])
        i = next(n for n, p in enumerate(hermanos) if p["id"] == paso["id"])
        if not 0 <= i + delta < len(hermanos):
            return
        otro = hermanos[i + delta]
        with reg.transaction():
            P._escritor(host).update("formula_paso", paso["id"], {"orden": otro["orden"]}, who=who)
            P._escritor(host).update("formula_paso", otro["id"], {"orden": paso["orden"]}, who=who)
    P._seguro("formula", run)


def register(host) -> None:
    """Comandos propios de las fórmulas (los `formula.crear|editar|archivar|restaurar` los genera `parrilla.register`)."""
    from . import parrilla as P
    reg = host.entities

    def agregar(ctx, formula_id, categoria_id, repeticiones=1):
        return paso_agregar(host, formula_id, categoria_id, repeticiones, ctx.principal)

    def quitar(ctx, id) -> None:
        paso_quitar(host, id, ctx.principal)

    def mover(ctx, id, delta) -> None:
        paso_mover(host, id, delta, ctx.principal)

    def campo(ctx, **valores) -> None:
        """Borrador del formulario «Agregar paso» (solo texto; se aplica con su botón)."""
        malos = set(valores) - {"categoria", "repeticiones"}
        if malos or any(not isinstance(x, str) or len(x) > 80 for x in valores.values()):
            raise ValueError("«Agregar paso» no tiene ese campo o el valor no es válido")
        ctx.set_state("parrilla.paso", {**(ctx.state.get("parrilla.paso") or {}), **valores})
        P.avisar(ctx, None)

    def aplicar(ctx) -> None:
        sel = ctx.state.get("parrilla.sel") or {}
        b = ctx.state.get("parrilla.paso") or {}
        try:
            if sel.get("entidad") != "formula" or sel.get("id") is None:
                raise ValueError("abre primero una fórmula con «Editar»")
            nombre = (b.get("categoria") or "").strip()
            if not nombre or nombre.startswith("("):
                raise ValueError("elige la categoría del paso")
            cat = P._por_nombre(reg, "categoria", nombre, "elige una categoría activa")
            paso_agregar(host, sel["id"], cat, (b.get("repeticiones") or "1").strip() or "1", ctx.principal)
        except ValueError as exc:
            P.avisar(ctx, "formula", aviso=f"No se agregó el paso: {P._mensaje('formula', exc)}.")
            raise
        ctx.set_state("parrilla.paso", {**b, "repeticiones": "1"})
        P.avisar(ctx, "formula", listo="Paso agregado.")

    host.register_command("formula.paso_agregar", agregar, risk="datos")
    host.register_command("formula.paso_quitar", quitar, risk="datos")
    host.register_command("formula.paso_mover", mover, risk="datos")
    host.register_command("formula.paso_campo", campo, risk="normal")
    host.register_command("formula.paso_aplicar", aplicar, risk="datos")
