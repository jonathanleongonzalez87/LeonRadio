"""Momentos del reloj (A4d-1): reglas del catálogo editable. Sin base salvo `reg` (el registro de entidades de solo lectura).

Un momento es un tipo de espacio con nombre propio (tanda, cápsula, cuña protegida…). Su `comportamiento` es una lista cerrada de
cuatro porque decide código (qué hace A4b con el espacio); el resto (nombre, `kind`, color, duración) lo define la emisora.
`reloj_slot.tipo` queda como respaldo del color y de lo anterior a A4d: si hay `momento_id`, manda el momento, nunca `tipo`.
"""

from __future__ import annotations

import unicodedata

from ... import paleta

COMPORTAMIENTOS = {"biblioteca": "Pieza de la biblioteca", "hueco": "Hueco comercial (tanda)",
                   "nota": "Nota para el locutor", "marcador": "Marcador"}
AYUDA = {"biblioteca": "elige una pieza de la biblioteca según su tipo", "hueco": "reserva el hueco que llena la tanda",
         "nota": "deja una nota para el locutor (el locutor la lee al aire)",
         "marcador": "ocupa su tiempo en el reloj pero no pone audio (el locutor lo hace en vivo)"}
KINDS = {"jingle": "Jingle", "pisador": "Pisador", "separador": "Separador", "spot": "Cuña", "voice": "Voces", "effect": "Efecto",
         "other": "Otro"}
PROTEGIDO = ("No", "Sí, posición garantizada")
MAX_NOMBRE = 80
MAX_TEXTO = 2000


def tipo_de(momento: dict) -> str:
    """`tipo` de respaldo que se guarda en el espacio de ese momento (el color por tipo y lo anterior a A4d lo leen)."""
    comp = momento["comportamiento"]
    if comp == "hueco":
        return "tanda"
    if comp == "biblioteca":
        return momento["kind"] if momento["kind"] in ("pisador", "separador") else "jingle"
    return "mencion"                                 # nota y marcador: solo el momento los distingue


def sin_tildes(texto: str) -> str:
    """Forma para comparar nombres: sin mayúsculas ni tildes («Mención» y «mencion» son el mismo nombre)."""
    base = unicodedata.normalize("NFD", texto)
    return " ".join("".join(c for c in base if not unicodedata.combining(c)).casefold().split())


def en_uso(reg, momento: dict) -> str | None:
    """Por qué no se puede archivar ni cambiar su comportamiento (cuántos espacios y en qué relojes), o `None` si nada lo usa."""
    from .parrilla import todas                      # import tardío: parrilla importa este módulo
    slots = todas(reg, "reloj_slot", where={"momento_id": momento["id"]})
    if not slots:
        return None
    relojes = sorted({reg.get("reloj", s["reloj_id"])["nombre"] for s in slots})
    n = len(slots)
    return (f"«{momento['nombre']}» está en {n} espacio{'s' if n != 1 else ''} de relojes "
            f"({', '.join(f'«{r}»' for r in relojes)}). Cámbialo o quítalo primero.")


def _texto(v, etiqueta: str, maximo: int) -> str:
    if not isinstance(v, str) or len(v.strip()) > maximo:
        raise ValueError(f"«{etiqueta}» admite hasta {maximo} caracteres")
    return v.strip()


def _nombre(reg, actual, v: dict, parcial: bool) -> str:
    nombre = _texto(v, "nombre", MAX_NOMBRE)
    if nombre.startswith("("):
        raise ValueError("el nombre no puede empezar con «(»: elige otro")
    if sin_tildes(nombre) == "musica":
        raise ValueError("«Música» no es un momento: en el espacio del reloj se elige aparte. Usa otro nombre")
    if not parcial:
        from .parrilla import todas
        for otro in todas(reg, "momento", include_archived=True):
            if sin_tildes(otro["nombre"]) == sin_tildes(nombre) and otro["id"] != (actual or {}).get("id"):
                aviso = " (está archivado: restáuralo desde «Archivados»)" if otro["archived"] else ""
                raise ValueError(f"ya hay un momento llamado «{otro['nombre']}»{aviso}")
    return nombre


def preparar_momento(reg, actual: dict | None, v: dict, parcial: bool) -> dict:
    """Valores de la API (ya sin vacíos) → columnas validadas de `momento`. `parcial`: solo el formato de lo que llega."""
    out: dict = {}
    if v.get("nombre") is not None:
        out["nombre"] = _nombre(reg, actual, v["nombre"], parcial)
    if "descripcion" in v:
        out["descripcion"] = None if v["descripcion"] is None else _texto(v["descripcion"], "descripción", MAX_TEXTO)
    if v.get("comportamiento") is not None:
        c = v["comportamiento"]
        if c not in COMPORTAMIENTOS:
            raise ValueError("el comportamiento debe ser: pieza de la biblioteca, hueco comercial, nota para el locutor o marcador")
        out["comportamiento"] = c
    if v.get("kind") is not None:
        if v["kind"] not in KINDS:
            raise ValueError("elige un tipo de pieza de la lista")
        out["kind"] = v["kind"]
    elif "kind" in v:
        out["kind"] = None
    if v.get("color") is not None:
        out["color"] = paleta.valida(v["color"])
    elif "color" in v:
        out["color"] = None
    if v.get("duracion_defecto_s") is not None:
        out["duracion_defecto_s"] = v["duracion_defecto_s"]            # ya validada por `parrilla._duracion` (1–1800)
    elif "duracion_defecto_s" in v:
        out["duracion_defecto_s"] = None
    if v.get("protegido") is not None:
        if v["protegido"] not in (0, 1):                    # True y False valen 1 y 0
            raise ValueError("«protegido» es sí o no")
        out["protegido"] = int(v["protegido"])
    elif "protegido" in v:
        out["protegido"] = 0
    if parcial:
        return out
    antes = actual or {}
    comp = out.get("comportamiento", antes.get("comportamiento"))
    if comp != "biblioteca" and "comportamiento" in out and "kind" not in out:
        out["kind"] = None                                             # al dejar de ser pieza de la biblioteca se quita el tipo
    if comp == "hueco" and "comportamiento" in out and "protegido" not in out:
        out["protegido"] = 0                                           # y un hueco comercial no se protege
    kind = out["kind"] if "kind" in out else antes.get("kind")
    protegido = out["protegido"] if "protegido" in out else antes.get("protegido", 0)
    if comp == "biblioteca" and kind is None:
        raise ValueError("elige el tipo de pieza (jingle, cuña, voces…): una pieza de la biblioteca lo necesita")
    if comp != "biblioteca" and kind is not None:
        raise ValueError("solo una pieza de la biblioteca lleva tipo de pieza: quítalo")
    if comp == "hueco" and protegido:
        raise ValueError("un hueco comercial no puede ser protegido: lo llena la tanda")
    if actual is not None and ({k for k in ("comportamiento", "kind") if k in out and out[k] != actual[k]}):
        uso = en_uso(reg, actual)
        if uso:
            raise ValueError(f"no se puede cambiar su comportamiento ni su tipo de pieza. {uso}")
    return out
