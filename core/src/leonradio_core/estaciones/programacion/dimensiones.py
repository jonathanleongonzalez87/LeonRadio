"""Dimensiones de una categoría: por qué se puede filtrar la música (A4a).

Cada emisora define sus categorías con criterios (dimensión + valor). Las dimensiones salen de este registro: agregar
una (nacionalidad, idioma, ámbito…) es una entrada nueva más su columna en `assets`, sin tocar relojes ni parrilla.
Los nombres de columna salen SOLO de aquí (nunca de la petición), por eso `condicion_sql` es segura.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable

from ... import entities


@dataclass(frozen=True)
class Dimension:
    clave: str
    etiqueta: str                      # nombre visible
    columna: str                       # columna de `assets` que se compara
    ejemplo: str
    validar: Callable                  # (host, texto) -> valor guardado (texto); ValueError con mensaje en español
    mostrar: Callable                  # (host, valor guardado) -> texto para la pantalla


def _decada(host, texto: str) -> str:
    v = texto.strip().lower()
    if not re.fullmatch(r"\d{2}s", v):
        raise ValueError("la década va como 80s, 90s o 00s")
    return v


def _genero(host, texto: str) -> str:
    """Acepta el id o el nombre de un género activo; se guarda el id (una sola referencia, sin copiar el nombre)."""
    t = texto.strip()
    try:
        if re.fullmatch(r"\d{1,18}", t):
            fila = host.entities.get("genero", int(t))
        else:
            hallado = host.entities.list("genero", where={"nombre_norm": entities.norm(t)}, limit=1)["items"]
            fila = hallado[0] if hallado else None
    except ValueError:
        fila = None
    if not fila or fila["archived"]:
        raise ValueError("elige un género activo del catálogo")
    return str(fila["id"])


def _mostrar_genero(host, valor: str) -> str:
    try:
        return host.entities.get("genero", int(valor))["nombre"]
    except (ValueError, TypeError):
        return "(género no disponible)"


DIMENSIONES: dict[str, Dimension] = {
    "decada": Dimension("decada", "Década", "decade", "80s", _decada, lambda host, v: v),
    "genero": Dimension("genero", "Género", "genero_id", "Rock", _genero, _mostrar_genero),
}


def dimension(clave) -> Dimension:
    try:
        return DIMENSIONES[clave]
    except (KeyError, TypeError):
        raise ValueError("elige una dimensión válida") from None


def condicion_sql(criterios: list[dict]) -> tuple[str, list]:
    """Criterios (`dimension`, `valor`) → fragmento WHERE con `?`. Varios valores de una dimensión: cualquiera; varias
    dimensiones: todas. Sin criterios devuelve `("", [])`: la categoría no filtra y quien llama no debe agregar WHERE."""
    por_dim: dict[str, list] = {}
    for c in criterios:
        por_dim.setdefault(c["dimension"], []).append(int(c["valor"]) if c["dimension"] == "genero" else c["valor"])
    partes, params = [], []
    for clave, valores in por_dim.items():
        partes.append(f"{dimension(clave).columna} IN ({', '.join('?' * len(valores))})")
        params += valores
    return " AND ".join(partes), params
