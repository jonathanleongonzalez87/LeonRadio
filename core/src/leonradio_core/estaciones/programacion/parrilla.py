"""Reglas de la parrilla de Programación (A4a, A4c-1): semanas, franjas, relojes, espacios, categorías y asignaciones.

Capa propia en vez de `register_crud`: las validaciones combinadas (solapes, «reloj o programa», dependientes en uso) no se
pueden saltar por `<entidad>.editar`. Los mensajes van con las etiquetas del formulario, nunca con columnas ni SQL.
"""

from __future__ import annotations

import math
import re
import sqlite3
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from ... import entities, sdk
from ... import paleta
from . import dimensiones

ENT = {"daypart": "daypart", "reloj": "reloj", "slot": "reloj_slot", "parrilla": "parrilla", "categoria": "categoria",
       "semana": "semana"}
NOMBRE = {"daypart": "Franja", "reloj": "Reloj", "slot": "Espacio", "parrilla": "Asignación", "categoria": "Categoría",
          "semana": "Semana"}
FEM = {"daypart": True, "reloj": False, "slot": False, "parrilla": True, "categoria": True, "semana": True}
CLAVES = {
    "daypart": ("nombre", "desde", "hasta"),
    "reloj": ("nombre", "notas"),
    "categoria": ("nombre", "descripcion", "criterios"),
    "slot": ("reloj_id", "tipo", "categoria_id", "duracion_obj_s", "etiqueta"),
    "parrilla": ("semana_id", "dias", "dia_semana", "daypart_id", "reloj_id", "programa_id", "hora_desde", "hora_hasta", "notas"),
    "semana": ("nombre", "vigente_desde", "vigente_hasta", "notas"),
}
OBLIGATORIOS = {
    "daypart": ("nombre", "desde", "hasta"), "reloj": ("nombre",), "categoria": ("nombre",),
    "slot": ("reloj_id", "tipo", "duracion_obj_s"), "parrilla": ("daypart_id",),
    "semana": ("nombre", "vigente_desde"),
}
ETIQUETA = {     # clave de la API o columna → etiqueta del formulario
    "daypart": {"nombre": "nombre", "nombre_norm": "nombre", "desde": "desde", "hasta": "hasta"},
    "reloj": {"nombre": "nombre", "nombre_norm": "nombre", "notas": "notas"},
    "categoria": {"nombre": "nombre", "nombre_norm": "nombre", "descripcion": "descripción"},
    "slot": {"reloj_id": "reloj", "tipo": "tipo", "categoria_id": "categoría", "duracion_obj_s": "duración",
             "etiqueta": "etiqueta"},
    "parrilla": {"semana_id": "semana", "dias": "días", "dia_semana": "día", "daypart_id": "franja", "reloj_id": "reloj",
                 "programa_id": "programa", "hora_desde": "Desde (hora)", "hora_hasta": "Hasta (hora)", "notas": "notas"},
    "semana": {"nombre": "nombre", "nombre_norm": "nombre", "vigente_desde": "Vigente desde",
               "vigente_hasta": "Vigente hasta", "notas": "notas"},
}
TIPOS = {"musica": "Música", "jingle": "Jingle", "pisador": "Pisador", "separador": "Separador", "tanda": "Tanda",
         "mencion": "Mención"}
DIAS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
PRESETS = {"lunes a viernes": [0, 1, 2, 3, 4], "sábado": [5], "domingo": [6], "todos": [0, 1, 2, 3, 4, 5, 6]}
INESPERADO = ("ocurrió un problema al guardar. Vuelve a intentarlo; si sigue igual, avisa a quien administra la "
              "plataforma")
FECHA = re.compile(r"^\d{4}-\d{2}-\d{2}$")
FECHA_LOCAL = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{4})$")
HORA = re.compile(r"^([01]\d|2[0-3]):00$")
ARCHIVADO = {"daypart": "la franja está archivada: restáurala primero", "reloj": "el reloj está archivado: restáuralo primero",
             "categoria": "la categoría está archivada: restáurala primero",
             "slot": "el espacio está archivado: restáuralo primero",
             "parrilla": "la asignación está archivada: restáurala primero",
             "semana": "la semana está archivada: restáurala primero"}
SIN_REGISTRO = "No se guardó: abre primero un registro con «Editar» o con «Nuevo …»."
SEMANA = 7 * 1440
MAX_TEXTO = 2000


# -- fechas y zona -------------------------------------------------------------------------------------------------
def zona(config) -> ZoneInfo | None:
    """Zona de la emisora; `None` si el sistema no trae la base de zonas: se usa la del equipo (como Al Aire)."""
    try:
        return ZoneInfo(config["timezone"])
    except Exception:  # noqa: BLE001
        return None


def hoy(tz) -> date:
    return (datetime.now(tz) if tz else datetime.now().astimezone()).date()


def fecha_corta(d: date | str) -> str:
    return (date.fromisoformat(d) if isinstance(d, str) else d).strftime("%d/%m/%Y")


# -- valores -------------------------------------------------------------------------------------------------------
def _vacio(v) -> bool:
    return v is None or (isinstance(v, str) and not v.strip())


def _fecha(v, etiqueta: str) -> date:
    if isinstance(v, str) and FECHA.match(v.strip()):
        try:
            d = date.fromisoformat(v.strip())
        except ValueError:
            pass
        else:
            if 2000 <= d.year <= 2100:
                return d
            raise ValueError(f"«{etiqueta}» debe ser una fecha entre 2000 y 2100, por ejemplo 01/12/2026")
    raise ValueError(f"«{etiqueta}» debe ser una fecha, por ejemplo 01/12/2026")


def _hora(v) -> str:
    if isinstance(v, str) and HORA.match(v.strip()):
        return v.strip()
    raise ValueError("las horas van en punto, por ejemplo 06:00")


def _entero(v, malo: str, minimo: int, maximo: int) -> int:
    if isinstance(v, bool):
        raise ValueError(malo)
    if isinstance(v, float) and math.isfinite(v) and v == int(v):
        v = int(v)
    if isinstance(v, str) and re.fullmatch(r"\s*\d{1,9}\s*", v):
        v = int(v)
    if not isinstance(v, int) or not minimo <= v <= maximo:
        raise ValueError(malo)
    return v


def _duracion(v) -> int:
    """«3:30» (mm:ss) o segundos («210»); de 0:01 a 30:00."""
    malo = "la duración va como mm:ss, por ejemplo 3:30 (o en segundos), de 0:01 a 30:00"
    if isinstance(v, str):
        m = re.fullmatch(r"\s*(\d{1,2}):([0-5]\d)\s*", v)
        if m:
            v = int(m.group(1)) * 60 + int(m.group(2))
    return _entero(v, malo, 1, 1800)


def _fila(reg, entidad: str, id, si_falta: str) -> dict:
    try:
        return reg.get(entidad, entities.check_id(id))
    except ValueError:
        raise ValueError(si_falta) from None


def _activa(reg, entidad: str, id, si_falta: str) -> dict:
    fila = _fila(reg, entidad, id, si_falta)
    if fila["archived"]:
        raise ValueError(si_falta)
    return fila


def todas(reg, entidad: str, **kw) -> list[dict]:
    """Todas las páginas de una lista (decenas de filas)."""
    items: list[dict] = []
    while True:
        page = reg.list(entidad, limit=200, offset=len(items), **kw)
        items += page["items"]
        if not page["items"] or len(items) >= page["total"]:
            return items


def asignaciones_de(reg, semana_id) -> int:
    """Cuántas asignaciones activas tiene una semana (las que dejan de aplicarse si se archiva)."""
    return reg.list("parrilla", where={"semana_id": entities.check_id(semana_id)}, limit=1)["total"]


def mensaje_en_uso(reg, entidad: str, fila: dict) -> str | None:
    """Por qué no se puede archivar (con nombre y lugar), o `None` si nada lo usa. Sirve a los comandos y al panel."""
    if entidad in ("daypart", "reloj"):
        n = reg.list("parrilla", where={f"{entidad}_id": fila["id"]}, limit=1)["total"]
        if n:
            return (f"«{fila['nombre']}» está en {n} asignaci{'ón' if n == 1 else 'ones'} de la pestaña «Semana». "
                    f"Quítal{'a' if n == 1 else 'as'} primero.")
    if entidad == "categoria":
        slots = todas(reg, "reloj_slot", where={"categoria_id": fila["id"]})
        if slots:
            relojes = sorted({reg.get("reloj", s["reloj_id"])["nombre"] for s in slots})
            n = len(slots)
            return (f"«{fila['nombre']}» está en {n} espacio{'s' if n != 1 else ''} de relojes "
                    f"({', '.join(f'«{r}»' for r in relojes)}). Cámbiala o quítala primero.")
    return None


# -- solapes ---------------------------------------------------------------------------------------------------------
def _partir(ini: int, largo: int) -> list[tuple[int, int]]:
    """Minutos de la semana desde `ini` durante `largo`; lo que pasa del domingo sigue el lunes."""
    ini %= SEMANA
    fin = ini + largo
    return [(ini, fin)] if fin <= SEMANA else [(ini, SEMANA), (0, fin - SEMANA)]


def _intervalos(dia: int, desde: str, hasta: str) -> list[tuple[int, int]]:
    """Minutos de la semana ocupados por una franja que empieza ese día; si cruza la medianoche, sigue al día siguiente."""
    h1, h2 = int(desde[:2]), int(hasta[:2])
    return _partir(dia * 1440 + h1 * 60, ((h2 - h1) % 24) * 60)


def _rel(dp: dict, fila: dict) -> tuple[int, int]:
    """Horas del programa medidas desde el inicio de su franja (sirve cuando la franja cruza la medianoche)."""
    h1 = int(dp["desde"][:2])
    return (int(fila["hora_desde"][:2]) - h1) % 24, (int(fila["hora_hasta"][:2]) - h1) % 24 or 24


def _intervalos_fila(fila: dict, dp: dict) -> list[tuple[int, int]]:
    if fila.get("hora_desde") and fila.get("hora_hasta"):
        d, h = _rel(dp, fila)
        return _partir(fila["dia_semana"] * 1440 + (int(dp["desde"][:2]) + d) * 60, (h - d) * 60)
    return _intervalos(fila["dia_semana"], dp["desde"], dp["hasta"])


def _dentro(reg, fila: dict) -> None:
    """Un programa lleva horas en punto dentro de su franja; una fila con reloj no lleva horas."""
    if fila.get("programa_id") is None:
        if fila.get("hora_desde") or fila.get("hora_hasta"):
            raise ValueError("las horas son solo para programas: quítalas si la fila es de un reloj")
        return
    if not fila.get("hora_desde") or not fila.get("hora_hasta"):
        raise ValueError("un programa necesita «Desde (hora)» y «Hasta (hora)»: escribe en qué horas suena dentro de la franja")
    dp = reg.get("daypart", fila["daypart_id"])
    d, h = _rel(dp, fila)
    if fila["hora_desde"] == fila["hora_hasta"]:
        raise ValueError("«Hasta (hora)» debe ser después de «Desde (hora)»: ajusta las horas")
    largo = (int(dp["hasta"][:2]) - int(dp["desde"][:2])) % 24
    if d >= largo or h > largo:
        raise ValueError(f"el programa debe quedar dentro de la franja «{dp['nombre']}» ({dp['desde']}–{dp['hasta']}): "
                         f"ajusta las horas")
    if h <= d:
        raise ValueError("«Hasta (hora)» debe ser después de «Desde (hora)»: ajusta las horas")


def _se_cruzan(a: dict, b: dict) -> bool:        # dos vigencias (de semanas) que comparten algún día
    return a["vigente_desde"] <= (b.get("vigente_hasta") or "9999") and b["vigente_desde"] <= (a.get("vigente_hasta") or "9999")


def _revisar_solape(reg, cand: dict, excluir: int | None = None) -> None:
    """`cand`: semana_id, dia_semana, daypart_id y horas (si es programa). Choca con otra fila activa de la MISMA semana y del
    mismo tipo (base con base, programa con programa) si se cruzan las horas; un programa dentro de una franja con base
    no choca: así se anida."""
    dayparts = {d["id"]: d for d in todas(reg, "daypart", include_archived=True)}
    prog = cand.get("programa_id") is not None
    mios = _intervalos_fila(cand, dayparts[cand["daypart_id"]])
    for otra in todas(reg, "parrilla"):
        if otra["id"] == excluir or otra["semana_id"] != cand["semana_id"] or (otra["programa_id"] is not None) != prog:
            continue
        dp2 = dayparts.get(otra["daypart_id"])
        if dp2 is None:
            continue
        if any(a < d and c < b for a, b in mios for c, d in _intervalos_fila(otra, dp2)):
            if prog:
                nombre = reg.get("programa", otra["programa_id"])["nombre"]
                raise ValueError(f"«{nombre}» ya suena el {DIAS[otra['dia_semana']]} de {otra['hora_desde']} a "
                                 f"{otra['hora_hasta']} en esa semana: cambia las horas, o archiva la otra asignación")
            raise ValueError(f"ya hay «{dp2['nombre']}» el {DIAS[otra['dia_semana']]} en esa semana: "
                             f"cambia la franja o archiva la otra asignación")


def _revisar_cruce_semana(reg, cand: dict, excluir: int | None = None) -> None:
    """Dos semanas activas no pueden estar vigentes a la vez: los días contiguos (31/12 y 01/01) sí se aceptan."""
    for otra in todas(reg, "semana"):
        if otra["id"] != excluir and _se_cruzan(cand, otra):
            raise ValueError(f"ya hay la semana «{otra['nombre']}» en esas fechas: cambia las fechas o archiva la otra semana")


# -- preparar: valores de la API → columnas validadas ------------------------------------------------------------------
def preparar(reg, entidad: str, actual: dict | None, valores: dict, parcial: bool = False) -> dict:
    """Valores de la API → columnas validadas. `actual` = fila guardada al editar.
    `parcial=True` (borrador del panel): solo el formato de lo que llega, sin obligatorios ni combinaciones."""
    for k in valores:
        if k not in CLAVES[entidad]:
            raise ValueError(f"«{NOMBRE[entidad]}» no tiene el campo «{k}»")
    v = {k: (None if _vacio(x) else x) for k, x in valores.items()}
    if not parcial:
        for k in OBLIGATORIOS[entidad]:
            if (actual is None and v.get(k) is None) or (k in v and v[k] is None):
                raise ValueError(f"falta «{ETIQUETA[entidad].get(k, k)}»")
    return {"daypart": _daypart, "reloj": _reloj, "categoria": _categoria, "slot": _slot,
            "parrilla": _parrilla, "semana": _semana}[entidad](reg, actual, v, parcial)


def _daypart(reg, actual, v, parcial) -> dict:
    out = {k: v[k] for k in ("nombre",) if k in v}
    for k in ("desde", "hasta"):
        if v.get(k) is not None:
            out[k] = _hora(v[k])
    if parcial or not ({"desde", "hasta"} & set(v)):
        return out
    d, h = out.get("desde") or actual["desde"], out.get("hasta") or actual["hasta"]
    if d == h:
        raise ValueError("la franja no puede empezar y terminar a la misma hora")
    return out


def _semana(reg, actual, v, parcial) -> dict:
    out = {k: v[k] for k in ("nombre", "notas") if k in v}
    for k in ("vigente_desde", "vigente_hasta"):
        if v.get(k) is not None:
            out[k] = _fecha(v[k], ETIQUETA["semana"][k]).isoformat()
        elif k in v:
            out[k] = None
    if parcial:
        return out
    juntas = {**(actual or {}), **out}
    if juntas.get("vigente_hasta") and juntas["vigente_hasta"] < juntas["vigente_desde"]:
        raise ValueError("«Vigente hasta» no puede ser anterior a «Vigente desde»")
    return out


def _reloj(reg, actual, v, parcial) -> dict:
    return {k: v[k] for k in ("nombre", "notas") if k in v}


def _categoria(reg, actual, v, parcial) -> dict:
    out = {k: v[k] for k in ("nombre", "descripcion") if k in v}
    if v.get("criterios") is not None:
        if actual is not None:
            raise ValueError("los criterios se agregan uno por uno, con «Agregar criterio»")
        if not isinstance(v["criterios"], list) or any(
                not isinstance(c, dict) or set(c) - {"dimension", "valor"} for c in v["criterios"]):
            raise ValueError("cada criterio necesita una dimensión y un valor")
        out["criterios"] = v["criterios"]
    return out


def _slot(reg, actual, v, parcial) -> dict:
    out: dict = {}
    if v.get("reloj_id") is not None:
        out["reloj_id"] = _activa(reg, "reloj", v["reloj_id"], "elige un reloj activo")["id"]
    if v.get("tipo") is not None:
        t = v["tipo"].strip().lower() if isinstance(v["tipo"], str) else None
        t = next((k for k, n in TIPOS.items() if t in (k, n.lower())), None)
        if t is None:
            raise ValueError("el tipo debe ser música, jingle, pisador, separador, tanda o mención")
        out["tipo"] = t
    if v.get("duracion_obj_s") is not None:
        out["duracion_obj_s"] = _duracion(v["duracion_obj_s"])
    if "etiqueta" in v:
        if v["etiqueta"] is not None and (not isinstance(v["etiqueta"], str) or len(v["etiqueta"].strip()) > 80):
            raise ValueError("la etiqueta admite hasta 80 caracteres")
        out["etiqueta"] = v["etiqueta"]
    if v.get("categoria_id") is not None:
        out["categoria_id"] = _activa(reg, "categoria", v["categoria_id"], "elige una categoría activa")["id"]
    elif "categoria_id" in v:
        out["categoria_id"] = None
    if parcial:
        return out
    tipo = out.get("tipo") or (actual or {}).get("tipo")
    cat = out["categoria_id"] if "categoria_id" in out else (actual or {}).get("categoria_id")
    if cat is not None and tipo != "musica":
        raise ValueError("solo la música lleva categoría: quítala primero")
    return out


def _dias(v) -> list[int]:
    malo = ValueError("elige los días")
    if not isinstance(v, list) or not v:
        raise malo
    if any(isinstance(d, bool) or not isinstance(d, int) or not 0 <= d <= 6 for d in v) or len(set(v)) != len(v):
        raise malo
    return list(v)


def _parrilla(reg, actual, v, parcial) -> dict:
    out: dict = {}
    if v.get("dias") is not None:
        out["dias"] = _dias(v["dias"])
    if v.get("dia_semana") is not None:
        out["dia_semana"] = _dias([v["dia_semana"]])[0]
    for k in ("hora_desde", "hora_hasta"):
        if v.get(k) is not None:
            out[k] = _hora(v[k])
        elif k in v:
            out[k] = None
    if v.get("semana_id") is not None:
        out["semana_id"] = _activa(reg, "semana", v["semana_id"], "elige una semana activa")["id"]
    if v.get("daypart_id") is not None:
        out["daypart_id"] = _activa(reg, "daypart", v["daypart_id"], "elige una franja activa")["id"]
    if v.get("reloj_id") is not None:
        out["reloj_id"] = _activa(reg, "reloj", v["reloj_id"], "elige un reloj activo")["id"]
    elif "reloj_id" in v:
        out["reloj_id"] = None
    if v.get("programa_id") is not None:
        out["programa_id"] = _activa(reg, "programa", v["programa_id"], "elige un programa activo")["id"]
    elif "programa_id" in v:
        out["programa_id"] = None
    if "notas" in v:
        out["notas"] = v["notas"]
    if actual is not None:                       # al cambiar uno de los dos se quita el otro
        if out.get("reloj_id") is not None and "programa_id" not in out:
            out["programa_id"] = None
            out.setdefault("hora_desde", None)
            out.setdefault("hora_hasta", None)
        if out.get("programa_id") is not None and "reloj_id" not in out:
            out["reloj_id"] = None
    if parcial:
        return out
    if actual is None and "semana_id" not in out:      # una sola semana activa: se usa; si no, hay que elegir
        activas = todas(reg, "semana")
        if len(activas) != 1:
            raise ValueError("elige la semana")
        out["semana_id"] = activas[0]["id"]
    juntas = {**(actual or {}), **out}
    if juntas.get("reloj_id") is None and juntas.get("programa_id") is None:
        raise ValueError("elige un reloj o un programa")
    if juntas.get("reloj_id") is not None and juntas.get("programa_id") is not None:
        raise ValueError("elige solo uno: reloj o programa")
    if out.get("reloj_id") is not None and not reg.list("reloj_slot", where={"reloj_id": out["reloj_id"]}, limit=1)["total"]:
        nombre = reg.get("reloj", out["reloj_id"])["nombre"]
        raise ValueError(f"el reloj «{nombre}» no tiene espacios: ábrelo en la pestaña «Relojes», agrégalos y vuelve")
    _dentro(reg, juntas)
    return out


# -- escritura -------------------------------------------------------------------------------------------------------
def _mensaje(entidad: str, exc: ValueError) -> ValueError:
    """El `Writer` nombra columnas («duracion_obj_s»): se pasan a la etiqueta del formulario («duración»)."""
    text = str(exc)
    if text.startswith(f"«{NOMBRE[entidad]}» no tiene el campo"):
        return ValueError(text)
    for col, etiqueta in sorted(ETIQUETA[entidad].items(), key=lambda kv: -len(kv[0])):
        text = text.replace(f"«{col}»", f"«{etiqueta}»")
    return ValueError(text)


def _seguro(entidad: str, fn):
    try:
        return fn()
    except ValueError as exc:
        raise _mensaje(entidad, exc) from None
    except (sqlite3.Error, OverflowError) as exc:
        sdk.log.warning("Programación: no se pudo guardar (%s)", type(exc).__name__)
        raise ValueError(INESPERADO) from None


def _escritor(host):
    return host.entities.writer("programacion")


def crear(host, entidad: str, valores: dict, who: str):
    """Crea un registro; `parrilla` devuelve la lista de ids (una fila por día), `categoria` acepta `criterios`."""
    reg, w = host.entities, _escritor(host)

    def run():
        limpio = preparar(reg, entidad, None, valores)
        with reg.transaction():
            if entidad == "parrilla":
                dias = limpio.pop("dias", None)
                if dias is None and "dia_semana" in limpio:
                    dias = [limpio["dia_semana"]]
                limpio.pop("dia_semana", None)
                if dias is None:
                    raise ValueError("falta «días»")
                sem = reg.get("semana", limpio["semana_id"])       # columnas legadas: NOT NULL, sin leerse jamás
                ids = []
                for d in dias:
                    fila = {**limpio, "dia_semana": d, "vigente_desde": sem["vigente_desde"],
                            "vigente_hasta": sem["vigente_hasta"]}
                    _revisar_solape(reg, fila)
                    ids.append(w.create("parrilla", fila, who=who))
                return ids
            if entidad == "semana":
                _revisar_cruce_semana(reg, limpio)
            if entidad == "slot":
                orden = max((s["orden"] for s in todas(reg, "reloj_slot", where={"reloj_id": limpio["reloj_id"]},
                                                       include_archived=True)), default=0) + 1
                return w.create("reloj_slot", {**limpio, "orden": orden}, who=who)
            criterios = limpio.pop("criterios", None)
            nuevo = w.create(ENT[entidad], limpio, who=who)
            for c in criterios or []:
                _criterio(host, nuevo, c.get("dimension"), c.get("valor"), who)
            return nuevo
    return _seguro(entidad, run)


def editar(host, entidad: str, id, valores: dict, who: str) -> None:
    reg = host.entities

    def run() -> None:
        actual = reg.get(ENT[entidad], entities.check_id(id))
        if actual["archived"]:
            raise ValueError(ARCHIVADO[entidad])
        vals = valores
        if entidad == "parrilla" and "dias" in vals:
            vals = {k: x for k, x in vals.items() if k != "dias"}
            if not _vacio(valores["dias"]):
                if not isinstance(valores["dias"], list) or len(valores["dias"]) != 1:
                    raise ValueError("al editar una asignación elige un solo día")
                vals["dia_semana"] = valores["dias"][0]
        limpio = preparar(reg, entidad, actual, vals)
        if not limpio:
            return
        with reg.transaction():
            if entidad == "parrilla":
                _revisar_solape(reg, {**actual, **limpio}, excluir=actual["id"])
            if entidad == "semana" and {"vigente_desde", "vigente_hasta"} & set(limpio):
                _revisar_cruce_semana(reg, {**actual, **limpio}, excluir=actual["id"])
            _escritor(host).update(ENT[entidad], id, limpio, who=who)
            if entidad == "daypart" and {"desde", "hasta"} & set(limpio):
                for fila in todas(reg, "parrilla", where={"daypart_id": id}):
                    _dentro(reg, fila)
                    _revisar_solape(reg, fila, excluir=fila["id"])
    _seguro(entidad, run)


def archivar(host, entidad: str, id, who: str) -> None:
    reg = host.entities

    def run() -> None:
        uso = mensaje_en_uso(reg, entidad, reg.get(ENT[entidad], entities.check_id(id)))
        if uso:
            raise ValueError(uso)
        _escritor(host).archive(ENT[entidad], id, who=who)
    _seguro(entidad, run)


def restaurar(host, entidad: str, id, who: str) -> None:
    reg = host.entities

    def run() -> None:
        fila = reg.get(ENT[entidad], entities.check_id(id))
        with reg.transaction():
            if entidad == "slot":
                _activa(reg, "reloj", fila["reloj_id"], "su reloj está archivado: restáuralo primero")
                if fila["categoria_id"] is not None:
                    _activa(reg, "categoria", fila["categoria_id"], "su categoría está archivada: restáurala primero")
            if entidad == "parrilla":
                _activa(reg, "daypart", fila["daypart_id"], "su franja está archivada: restáurala primero")
                _activa(reg, "semana", fila["semana_id"], "su semana está archivada: restáurala primero")
                if fila["reloj_id"] is not None:
                    _activa(reg, "reloj", fila["reloj_id"], "su reloj está archivado: restáuralo primero")
                else:
                    _activa(reg, "programa", fila["programa_id"], "su programa está archivado: no se puede restaurar")
                _revisar_solape(reg, fila, excluir=fila["id"])
            if entidad == "semana":
                _revisar_cruce_semana(reg, fila, excluir=fila["id"])
            _escritor(host).restore(ENT[entidad], id, who=who)
    _seguro(entidad, run)


def mover(host, id, delta, who: str) -> None:
    """Sube (-1) o baja (1) un espacio: intercambia su orden con el vecino activo; en los extremos no hace nada."""
    reg = host.entities

    def run() -> None:
        if isinstance(delta, bool) or delta not in (-1, 1):
            raise ValueError("elige subir o bajar")
        fila = reg.get("reloj_slot", entities.check_id(id))
        if fila["archived"]:
            raise ValueError(ARCHIVADO["slot"])
        hermanos = sorted(todas(reg, "reloj_slot", where={"reloj_id": fila["reloj_id"]}), key=lambda s: (s["orden"], s["id"]))
        i = next(n for n, s in enumerate(hermanos) if s["id"] == fila["id"])
        if not 0 <= i + delta < len(hermanos):
            return
        otro = hermanos[i + delta]
        with reg.transaction():
            _escritor(host).update("reloj_slot", fila["id"], {"orden": otro["orden"]}, who=who)
            _escritor(host).update("reloj_slot", otro["id"], {"orden": fila["orden"]}, who=who)
    _seguro("slot", run)


def _criterio(host, categoria_id, dimension, valor, who: str) -> int:
    reg = host.entities
    cat = _activa(reg, "categoria", categoria_id, "elige una categoría activa")
    dim = dimensiones.dimension(dimension)
    if not isinstance(valor, str) or not valor.strip():
        raise ValueError("falta el valor del criterio")
    guardado = dim.validar(host, valor)
    if any(c["dimension"] == dim.clave and c["valor"] == guardado
           for c in todas(reg, "categoria_criterio", where={"categoria_id": cat["id"]})):
        raise ValueError("ese criterio ya está en la categoría")
    return _escritor(host).create("categoria_criterio", {"categoria_id": cat["id"], "dimension": dim.clave,
                                                         "valor": guardado}, who=who)


def criterio_agregar(host, categoria_id, dimension, valor, who: str) -> int:
    return _seguro("categoria", lambda: _criterio(host, categoria_id, dimension, valor, who))


def criterio_quitar(host, id, who: str) -> None:
    _seguro("categoria", lambda: _escritor(host).archive("categoria_criterio", entities.check_id(id), who=who))


# -- lecturas ----------------------------------------------------------------------------------------------------------
def criterios_de(reg, categoria_id: int) -> list[dict]:
    return sorted(todas(reg, "categoria_criterio", where={"categoria_id": categoria_id}), key=lambda c: c["id"])


def resumen_reloj(host, id) -> dict:
    """Suma de las duraciones objetivo de un reloj contra 3600 s. La diferencia es aviso, nunca error."""
    reg = host.entities
    reloj = reg.get("reloj", entities.check_id(id))
    espacios = todas(reg, "reloj_slot", where={"reloj_id": reloj["id"]})
    planeado = sum(s["duracion_obj_s"] for s in espacios)
    return {"reloj_id": reloj["id"], "nombre": reloj["nombre"], "espacios": len(espacios), "planeado_s": planeado,
            "diferencia_s": planeado - 3600}


def vigente_en(fila: dict, iso: str) -> bool:
    return fila["vigente_desde"] <= iso and (not fila["vigente_hasta"] or iso <= fila["vigente_hasta"])


def semanas_vigentes(reg, iso: str) -> list[dict]:
    """Semanas activas vigentes ese día, la de `vigente_desde` más reciente primero. Normalmente es una sola: el cruce se
    rechaza al guardar; varias solo aparecen en datos heredados."""
    return sorted((s for s in todas(reg, "semana") if vigente_en(s, iso)), key=lambda s: (s["vigente_desde"], s["id"]),
                  reverse=True)


def semana_para(host, fecha: date | str) -> dict | None:
    """La semana activa vigente ese día, o `None`. Es el gancho de las excepciones por fecha (festivos «tratar como
    domingo» o «usar otra semana»): se resolverían aquí, sin tocar `celda_en` ni el panel."""
    iso = fecha if isinstance(fecha, str) else fecha.isoformat()
    vigentes = semanas_vigentes(host.entities, iso)
    return vigentes[0] if vigentes else None


def semana_elegida(reg, state, tz) -> dict | None:
    """La semana que muestra el panel: la elegida (si sigue activa), si no la vigente hoy, si no la de vigencia más reciente."""
    activas = todas(reg, "semana")
    elegida = next((s for s in activas if s["id"] == state.get("parrilla.semana")), None)
    if elegida or not activas:
        return elegida
    vigentes = semanas_vigentes(reg, hoy(tz).isoformat())
    return vigentes[0] if vigentes else max(activas, key=lambda s: (s["vigente_desde"], s["id"]))


def celda_en(host, cuando: datetime) -> dict | None:
    """¿Qué reloj o programa toca a esa hora? Puro: no escribe. `cuando` aware (cualquier zona) o naive (hora local).
    Solo cuentan las filas de una semana activa y vigente el día en que empezó la franja (ver `semana_para`).
    Gana el programa que cubre esa hora (con su propio inicio y fin); si no hay, el reloj base de la franja.
    El fin es exclusivo; la parte de una franja que cruza la medianoche cuenta en el día en que empezó."""
    tz = zona(host.config)
    if cuando.tzinfo is None:
        loc = cuando.replace(tzinfo=tz) if tz else cuando.astimezone()
    else:
        loc = cuando.astimezone(tz) if tz else cuando.astimezone()
    dia_hoy = loc.date()
    dia_ayer = dia_hoy - timedelta(days=1)
    dayparts = {d["id"]: d for d in todas(host.entities, "daypart")}
    por_dia = {dia: {s["id"]: s for s in semanas_vigentes(host.entities, dia.isoformat())} for dia in (dia_hoy, dia_ayer)}
    hallados = []
    for r in todas(host.entities, "parrilla"):
        dp = dayparts.get(r["daypart_id"])
        if dp is None:
            continue
        h1, h2 = int(dp["desde"][:2]), int(dp["hasta"][:2])
        cruza = h2 < h1
        for dia in (dia_hoy, dia_ayer):
            if r["dia_semana"] != dia.weekday():
                continue
            ok = (loc.hour >= h1 if cruza else h1 <= loc.hour < h2) if dia == dia_hoy else (cruza and loc.hour < h2)
            if ok and r["semana_id"] in por_dia[dia]:
                hallados.append((r, dp, por_dia[dia][r["semana_id"]]["vigente_desde"]))
    inicio = loc.replace(minute=0, second=0, microsecond=0)
    fin = inicio + timedelta(hours=1)
    programas = []
    for r, dp, desde in hallados:
        if r["programa_id"] is not None and r["hora_desde"] and r["hora_hasta"]:
            d, h = _rel(dp, r)
            ahora_rel = (loc.hour - int(dp["desde"][:2])) % 24
            if d <= ahora_rel < h:
                programas.append((r, dp, desde, inicio - timedelta(hours=ahora_rel - d),
                                  inicio + timedelta(hours=h - ahora_rel)))
    if programas:                                  # empates (semanas cruzadas heredadas): la de vigencia más reciente
        r, dp, _, inicio, fin = max(programas, key=lambda x: (x[2], x[0]["id"]))
    else:
        bases = [(r, dp, desde) for r, dp, desde in hallados if r["programa_id"] is None]
        if not bases:
            return None
        r, dp, _ = max(bases, key=lambda x: (x[2], x[0]["id"]))
    return {"parrilla_id": r["id"], "daypart": {"id": dp["id"], "nombre": dp["nombre"], "desde": dp["desde"],
                                                 "hasta": dp["hasta"]},
            "reloj_id": r["reloj_id"], "programa_id": r["programa_id"], "inicio_hora": inicio, "fin_hora": fin,
            "semana_id": r["semana_id"]}


def _trozos(dia: int, ini: int, fin: int) -> list[tuple[int, int, int]]:
    """Minutos (desde las 0:00 de `dia`, pueden pasar de 1440) → trozos (día, desde, hasta) que no cruzan la medianoche."""
    if ini >= 1440:
        dia, ini, fin = (dia + 1) % 7, ini - 1440, fin - 1440
    if fin <= 1440:
        return [(dia, ini, fin)]
    return [(dia, ini, 1440), ((dia + 1) % 7, 0, fin - 1440)]


def bloques_semana(filas: list[dict], dayparts: dict, relojes: dict, programas: dict) -> list[dict]:
    """Función pura: filas de la parrilla de UNA semana (el panel pasa solo las de la semana elegida; las archivadas no
    cuentan) → bloques de la vista semanal.
    Fila base = horas de su franja (de las 19:00 a las 00:00 → 19:00–24:00; si cruza de verdad, se parte en dos días);
    fila de programa = sus horas dentro de la franja. `dayparts`, `relojes` y `programas` van por id.
    Devuelve primero los bloques de reloj y luego los de programa: {dia, desde_min, hasta_min, tipo, titulo, detalle,
    franja, parrilla_id, color_key}."""
    vigentes = [r for r in filas if not r["archived"] and r["daypart_id"] in dayparts]
    bases: dict[tuple, dict] = {}
    for r in vigentes:                                    # una base por franja y día (dentro de una semana no se repite)
        if r["programa_id"] is None:
            k = (r["daypart_id"], r["dia_semana"])
            if k not in bases or r["id"] > bases[k]["id"]:
                bases[k] = r
    reloj, programa = [], []
    for r in bases.values():
        dp = dayparts[r["daypart_id"]]
        h1, h2 = int(dp["desde"][:2]), int(dp["hasta"][:2])
        largo = ((h2 - h1) % 24) * 60
        rl = relojes.get(r["reloj_id"])
        for dia, a, z in _trozos(r["dia_semana"], h1 * 60, h1 * 60 + largo):
            reloj.append({"dia": dia, "desde_min": a, "hasta_min": z, "tipo": "reloj",
                          "titulo": rl["nombre"] if rl else "(reloj no disponible)", "detalle": "", "franja": dp["nombre"],
                          "parrilla_id": r["id"], "color_key": r["reloj_id"] or 0, "color": None})
    for r in vigentes:
        if r["programa_id"] is None or not r["hora_desde"] or not r["hora_hasta"]:
            continue
        dp = dayparts[r["daypart_id"]]
        d, h = _rel(dp, r)
        h1 = int(dp["desde"][:2])
        pr = programas.get(r["programa_id"])
        archivado = pr is None or pr["archived"]
        for dia, a, z in _trozos(r["dia_semana"], (h1 + d) * 60, (h1 + h) * 60):
            programa.append({"dia": dia, "desde_min": a, "hasta_min": z, "tipo": "programa",
                             "titulo": "Programa archivado" if archivado else pr["nombre"],
                             "detalle": "" if archivado else (pr.get("formato") or ""), "franja": dp["nombre"],
                             "parrilla_id": r["id"], "color_key": r["programa_id"],
                             "color": paleta.hex_efectivo(None if archivado else pr.get("color"), r["programa_id"])})
    clave = lambda b: (b["dia"], b["desde_min"], b["parrilla_id"])  # noqa: E731
    return sorted(reloj, key=clave) + sorted(programa, key=clave)


def reloj_al_aire(host, reloj_id: int, cuando: datetime) -> dict | None:
    """Función pura: si ese reloj es el que toca a `cuando` (reloj de la celda actual de la parrilla, no un programa),
    devuelve {minuto, angulo} (minuto de la hora y grados en sentido horario desde las 12); si no, `None`."""
    celda = celda_en(host, cuando)
    if celda is None or celda["programa_id"] is not None or celda["reloj_id"] != reloj_id:
        return None
    tz = zona(host.config)
    loc = (cuando.replace(tzinfo=tz) if tz else cuando.astimezone()) if cuando.tzinfo is None         else (cuando.astimezone(tz) if tz else cuando.astimezone())
    seg = (loc.replace(microsecond=0) - loc.replace(minute=0, second=0, microsecond=0)).total_seconds()
    return {"minuto": int(seg // 60), "angulo": seg * 360 / 3600}


# Color de cada tipo de espacio en el reloj-torta: claves de la paleta del núcleo, distintos entre sí.
COLOR_TIPO = {"musica": "naranja-tostado", "jingle": "mostaza", "pisador": "verde-oliva", "separador": "azul-polvo",
              "tanda": "borgona", "mencion": "lavanda-gris"}


def mmss(s: int) -> str:
    return f"{s // 60:02d}:{s % 60:02d}"


def _texto_claro(hex_: str) -> bool:
    """¿Va mejor tinta clara sobre este color? (la cuña se dibuja al 80 % sobre papel crema)."""
    papel = (0xF2, 0xE8, 0xDA)
    r, g, b = (round(int(hex_[i:i + 2], 16) * 0.8 + p * 0.2) for i, p in zip((1, 3, 5), papel))
    return (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255 < 0.5


def geometria_reloj(nombre: str, slots: list[dict], categorias: dict) -> dict:
    """Función pura: espacios ACTIVOS de un reloj → datos del reloj-torta (ángulos en grados, en sentido horario desde las 12).
    Cada espacio es una cuña proporcional a su duración. Si suma menos de 3600 s queda una cuña vacía; si suma más, las cuñas
    se reparten los 360° y `sobran_s` lo avisa (la suma es aviso, nunca error). `categorias` va por id."""
    ordenados = sorted(slots, key=lambda x: (x["orden"], x["id"]))
    total = sum(x["duracion_obj_s"] for x in ordenados)
    base = max(total, 3600)
    grados = lambda seg: seg * 360 / base  # noqa: E731
    cunas, t = [], 0
    for n, x in enumerate(ordenados, 1):
        cat = categorias.get(x["categoria_id"]) if x["categoria_id"] else None
        color = paleta.hex_de(COLOR_TIPO[x["tipo"]])
        cunas.append({"id": x["id"], "n": n, "tipo": x["tipo"], "tipo_nombre": TIPOS[x["tipo"]], "categoria": cat["nombre"] if cat else "",
                      "etiqueta": x["etiqueta"] or "", "desde_s": t, "hasta_s": t + x["duracion_obj_s"],
                      "dur_s": x["duracion_obj_s"], "ang_desde": grados(t), "ang_hasta": grados(t + x["duracion_obj_s"]),
                      "rango": f"{mmss(t)}–{mmss(t + x['duracion_obj_s'])}", "dur": f"{x['duracion_obj_s'] // 60}:{x['duracion_obj_s'] % 60:02d}",
                      "color": color, "tinta": "claro" if _texto_claro(color) else "oscuro"})
        t += x["duracion_obj_s"]
    vacio = None
    if 0 < total < 3600:
        vacio = {"desde_s": total, "hasta_s": 3600, "dur_s": 3600 - total, "ang_desde": grados(total), "ang_hasta": 360.0,
                 "texto": f"Faltan {(3600 - total) // 60}:{(3600 - total) % 60:02d}"}
    sobran = max(0, total - 3600)
    return {"nombre": nombre, "total_s": total, "objetivo_s": 3600, "texto_total": f"{mmss(total)} de 60:00",
            "cunas": cunas, "vacio": vacio, "sobran_s": sobran,
            "texto_sobran": f"Sobran {sobran // 60}:{sobran % 60:02d}" if sobran else ""}


def nombre_de(entidad: str, fila: dict) -> str:
    """Cómo se nombra un registro en los avisos: «Franja «Mañana»», «Espacio», «Asignación»."""
    if entidad in ("daypart", "reloj", "categoria", "semana"):
        return f"{NOMBRE[entidad]} «{fila['nombre']}»"
    return NOMBRE[entidad]


# -- estado del panel (una selección por servidor, como «Comercial») ---------------------------------------------------------
def avisar(ctx, entidad: str | None, aviso: str | None = None, listo: str | None = None) -> None:
    ctx.set_state("parrilla.aviso", aviso)
    ctx.set_state("parrilla.listo", listo)
    ctx.set_state("parrilla.aviso_de", entidad)


def _entidad(entidad) -> str:
    if entidad not in NOMBRE:
        raise ValueError("entidad desconocida")
    return entidad


def _por_nombre(reg, entidad: str, texto: str, malo: str) -> int:
    hallado = reg.list(entidad, where={"nombre_norm": entities.norm(texto)}, limit=1)["items"]
    if not hallado:
        raise ValueError(malo)
    return hallado[0]["id"]


def del_formulario(reg, entidad: str, clave: str, raw):
    """Texto de un campo del panel → valor de la API (los select muestran nombres; la API usa ids y AAAA-MM-DD)."""
    if not isinstance(raw, str):
        return raw
    if raw.startswith(("(elige", "(sin", "(ninguno")):
        return None
    texto = raw.strip()
    if not texto:
        return None
    if entidad == "slot" and clave == "tipo":
        return next((k for k, n in TIPOS.items() if n.lower() == texto.lower()), texto)
    if entidad == "slot" and clave == "categoria_id":
        return _por_nombre(reg, "categoria", texto, "elige una categoría activa")
    if entidad == "parrilla":
        if clave == "dias":
            low = texto.lower()
            if low in PRESETS:
                return PRESETS[low]
            if low in DIAS:
                return [DIAS.index(low)]
            raise ValueError("elige los días de la lista")
        if clave == "daypart_id":
            return _por_nombre(reg, "daypart", texto.rsplit(" (", 1)[0], "elige una franja activa")
        if clave == "reloj_id":
            return _por_nombre(reg, "reloj", texto, "elige un reloj activo")
        if clave == "programa_id":
            return _por_nombre(reg, "programa", texto, "elige un programa activo")
    if entidad == "semana" and clave in ("vigente_desde", "vigente_hasta"):
        m = FECHA_LOCAL.match(texto)
        if m:
            try:
                return date(int(m.group(3)), int(m.group(2)), int(m.group(1))).isoformat()
            except ValueError:
                raise ValueError(f"«{ETIQUETA['semana'][clave]}» debe ser una fecha, por ejemplo 01/12/2026") from None
    return texto


def _texto_del_campo(entidad: str, clave: str, raw) -> str:
    """Lo que se anota en el borrador es siempre texto; la duración llega como número."""
    if isinstance(raw, str):
        if len(raw) > MAX_TEXTO:
            raise ValueError(f"«{ETIQUETA[entidad].get(clave, clave)}» es demasiado largo (máximo {MAX_TEXTO} caracteres)")
        return raw
    if raw is None:
        return ""
    if clave == "duracion_obj_s" and isinstance(raw, (int, float)) and not isinstance(raw, bool) and math.isfinite(raw):
        return str(int(raw)) if raw == int(raw) else str(raw)
    raise ValueError(f"«{ETIQUETA[entidad].get(clave, clave)}» no es un valor válido")


def register(host: sdk.Host) -> None:
    reg = host.entities

    def make(entidad: str) -> None:
        host.register_command(f"{entidad}.crear", lambda ctx, **valores: crear(host, entidad, valores, ctx.principal),
                              risk="datos")
        host.register_command(f"{entidad}.editar",
                              lambda ctx, id, **valores: editar(host, entidad, id, valores, ctx.principal), risk="datos")
        suf = "a" if FEM[entidad] else "o"

        def archivar_cmd(ctx, id) -> None:
            try:
                dejan = asignaciones_de(reg, id) if entidad == "semana" else 0
                archivar(host, entidad, id, ctx.principal)
            except ValueError as exc:
                avisar(ctx, entidad, aviso=f"No se pudo archivar: {str(exc).rstrip('.')}.")
                raise
            aviso = (f" Deja de aplicar {dejan} asignaci{'ón' if dejan == 1 else 'ones'}." if dejan else "")
            avisar(ctx, entidad, listo=f"{nombre_de(entidad, reg.get(ENT[entidad], id))} archivad{suf}.{aviso} "
                                       f"Puedes restaurarl{suf} desde «Archivados».")
            ctx.set_state("parrilla.sel", None)

        def restaurar_cmd(ctx, id) -> None:
            try:
                restaurar(host, entidad, id, ctx.principal)
            except ValueError as exc:
                avisar(ctx, entidad, aviso=f"No se pudo restaurar: {exc}.")
                raise
            avisar(ctx, entidad, listo=f"{nombre_de(entidad, reg.get(ENT[entidad], id))} restaurad{suf}.")
            ctx.set_state("parrilla.sel", None)

        host.register_command(f"{entidad}.archivar", archivar_cmd, risk="datos")
        host.register_command(f"{entidad}.restaurar", restaurar_cmd, risk="datos")

    for entidad in NOMBRE:
        make(entidad)
    host.register_command("slot.mover", lambda ctx, id, delta: mover(host, id, delta, ctx.principal), risk="datos")
    host.register_command("categoria.criterio_agregar",
                          lambda ctx, categoria_id, dimension, valor: criterio_agregar(host, categoria_id, dimension, valor,
                                                                                       ctx.principal), risk="datos")
    host.register_command("categoria.criterio_quitar", lambda ctx, id: criterio_quitar(host, id, ctx.principal), risk="datos")

    def ver(ctx, entidad, id=None, archivar=False) -> None:
        entidad = _entidad(entidad)
        if id is not None:
            reg.get(ENT[entidad], entities.check_id(id))
        elif archivar:
            raise ValueError("elige qué archivar")
        sel = {"entidad": entidad, "id": id}
        if id is None:
            sel["borrador"] = {}
            if entidad == "parrilla" and semana_elegida(reg, ctx.state, zona(host.config)) is None:
                raise ValueError("crea primero una semana")
            if entidad == "semana":           # «Vigente desde» arranca con hoy (hora de la emisora)
                sel["borrador"] = {"vigente_desde": fecha_corta(hoy(zona(host.config)))}
            if entidad == "slot":
                abierto = ctx.state.get("parrilla.reloj")
                if abierto is None:
                    raise ValueError("elige primero un reloj")
                sel["reloj_id"] = abierto
        if archivar:
            sel["archivar"] = True
        ctx.set_state("parrilla.sel", sel)
        ctx.set_state("parrilla.criterio", {})
        avisar(ctx, None)

    def abrir(ctx, id) -> None:
        reg.get("reloj", entities.check_id(id))
        ctx.set_state("parrilla.reloj", id)
        ctx.set_state("parrilla.sel", None)
        avisar(ctx, None)

    def cerrar(ctx) -> None:
        ctx.set_state("parrilla.sel", None)
        avisar(ctx, None)

    def campo(ctx, **valores) -> None:
        sel = ctx.state.get("parrilla.sel")
        if not sel or sel.get("archivar"):
            avisar(ctx, (sel or {}).get("entidad"), aviso=SIN_REGISTRO)
            raise ValueError("elige primero qué editar")
        entidad = sel["entidad"]
        try:
            crit = {k: x for k, x in valores.items() if k in ("criterio_dimension", "criterio_valor")}
            if crit:                                      # borrador del criterio de una categoría (se agrega con su botón)
                if entidad != "categoria" or sel["id"] is None or len(crit) != len(valores):
                    raise ValueError("elige primero una categoría")
                nuevo = {**(ctx.state.get("parrilla.criterio") or {}),
                         **{k: _texto_del_campo(entidad, k, x) for k, x in crit.items()}}
                ctx.set_state("parrilla.criterio", nuevo)
                avisar(ctx, None)
                return
            if sel["id"] is None:                         # borrador: se anota lo escrito y se valida el formato
                preparar(reg, entidad, None, {k: None for k in valores}, parcial=True)
                valores = {k: _texto_del_campo(entidad, k, raw) for k, raw in valores.items()}
                bor = {**sel["borrador"], **valores}
                if entidad == "parrilla":          # reloj y programa son excluyentes; las horas son solo del programa
                    elige = lambda k: isinstance(bor.get(k), str) and bor[k].strip() and not bor[k].startswith("(")  # noqa: E731
                    if "programa_id" in valores and elige("programa_id"):
                        bor["reloj_id"] = ""
                    elif "reloj_id" in valores and elige("reloj_id"):
                        bor.update(programa_id="", hora_desde="", hora_hasta="")
                    elif "programa_id" in valores:          # volvió a «(ninguno)»: sin programa no hay horas
                        bor.update(hora_desde="", hora_hasta="")
                sel = {**sel, "borrador": bor}
                ctx.set_state("parrilla.sel", sel)
                api = {k: del_formulario(reg, entidad, k, raw) for k, raw in valores.items()}
                _seguro(entidad, lambda: preparar(reg, entidad, None, api, parcial=True))
            else:
                api = {k: del_formulario(reg, entidad, k, raw) for k, raw in valores.items()}
                editar(host, entidad, sel["id"], api, ctx.principal)
        except ValueError as exc:
            avisar(ctx, entidad, aviso=f"No se guardó: {_mensaje(entidad, exc)}.")
            raise
        avisar(ctx, None)

    def guardar(ctx):
        sel = ctx.state.get("parrilla.sel")
        if not sel or sel.get("id") is not None or sel.get("archivar"):
            avisar(ctx, (sel or {}).get("entidad"), aviso=SIN_REGISTRO)
            raise ValueError("no hay nada nuevo que guardar")
        entidad = sel["entidad"]
        try:
            api = {k: del_formulario(reg, entidad, k, raw) for k, raw in sel["borrador"].items()}
            if entidad == "slot":
                api["reloj_id"] = sel["reloj_id"]
            if entidad == "parrilla":
                elegida = semana_elegida(reg, ctx.state, zona(host.config))
                if elegida is None:
                    raise ValueError("elige la semana")
                api["semana_id"] = elegida["id"]
            nuevo = crear(host, entidad, api, ctx.principal)
        except ValueError as exc:
            avisar(ctx, entidad, aviso=f"No se guardó: {_mensaje(entidad, exc)}.")
            raise
        if entidad == "parrilla":
            ctx.set_state("parrilla.sel", None)
            avisar(ctx, entidad, listo=f"Asignación creada ({len(nuevo)} día{'s' if len(nuevo) != 1 else ''}).")
            return nuevo
        if entidad == "semana":
            ctx.set_state("parrilla.semana", nuevo)
        ctx.set_state("parrilla.sel", None if entidad == "slot" else {"entidad": entidad, "id": nuevo})
        avisar(ctx, entidad, listo=f"{nombre_de(entidad, reg.get(ENT[entidad], nuevo))} "
                                   f"{'creada' if FEM[entidad] else 'creado'}.")
        if entidad == "reloj":
            ctx.set_state("parrilla.reloj", nuevo)
        return nuevo

    def criterio(ctx) -> None:
        sel = ctx.state.get("parrilla.sel")
        if not sel or sel.get("entidad") != "categoria" or sel.get("id") is None:
            avisar(ctx, "categoria", aviso=SIN_REGISTRO)
            raise ValueError("elige primero una categoría")
        borrador = ctx.state.get("parrilla.criterio") or {}
        try:
            dim = next((k for k, d in dimensiones.DIMENSIONES.items()
                        if d.etiqueta.lower() == (borrador.get("criterio_dimension") or "").strip().lower()), None)
            criterio_agregar(host, sel["id"], dim, borrador.get("criterio_valor"), ctx.principal)
        except ValueError as exc:
            avisar(ctx, "categoria", aviso=f"No se agregó el criterio: {_mensaje('categoria', exc)}.")
            raise
        ctx.set_state("parrilla.criterio", {})
        avisar(ctx, "categoria", listo="Criterio agregado.")

    def elegir_semana(ctx, id=None, semana=None) -> None:
        """Fija la semana que muestra el panel: por id (botones) o por nombre (el desplegable del panel)."""
        if id is None:
            id = _por_nombre(reg, "semana", semana if isinstance(semana, str) else "", "elige una semana de la lista")
        _activa(reg, "semana", id, "elige una semana activa")
        ctx.set_state("parrilla.semana", id)
        ctx.set_state("parrilla.sel", None)
        avisar(ctx, None)

    def archivados(ctx, entidad, ver=None) -> None:
        entidad = _entidad(entidad)
        estado = dict(ctx.state.get("parrilla.archivados") or {})
        estado[entidad] = (not estado.get(entidad)) if ver is None else bool(ver)
        ctx.set_state("parrilla.archivados", estado)
        if (ctx.state.get("parrilla.sel") or {}).get("entidad") == entidad:
            ctx.set_state("parrilla.sel", None)

    for name, fn, risk in (("parrilla.ver", ver, "normal"), ("parrilla.abrir", abrir, "normal"),
                           ("parrilla.cerrar", cerrar, "normal"), ("parrilla.campo", campo, "datos"),
                           ("parrilla.guardar", guardar, "datos"), ("parrilla.criterio", criterio, "datos"),
                           ("parrilla.archivados", archivados, "normal"), ("parrilla.semana", elegir_semana, "normal")):
        host.register_command(name, fn, risk=risk)
