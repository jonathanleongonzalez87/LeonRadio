"""Paleta de colores para etiquetar programas (y, más adelante, franjas, categorías y relojes).

Cada color tiene una CLAVE estable (lo que se guarda en la base), un nombre en español y un hex. Los tonos de marca salen
del manual (naranja ámbar, bronce, bronce profundo, grafito 500 y gris 300: ver docs/marca.md y ui/src/css/tokens.css). El
manual no cubre tantos tonos, así que el resto son acentos «papelería vintage» desaturados, cálidos y fríos, pensados
para verse bien como bloque teñido sobre papel crema en tema claro y oscuro. Sin importar estaciones: es del núcleo.
"""

from __future__ import annotations

# (clave, nombre, hex) en el orden en que se muestran: de cálidos a fríos y neutros.
PALETA: tuple[tuple[str, str, str], ...] = (
    ("naranja-tostado", "Naranja tostado", "#E06A2B"),      # naranja de marca, apagado un punto
    ("durazno", "Durazno", "#E3A27E"),
    ("terracota", "Terracota", "#B5533C"),
    ("mostaza", "Mostaza", "#D4A21F"),
    ("bronce", "Bronce", "#C58F5E"),                          # manual
    ("bronce-profundo", "Bronce profundo", "#865632"),        # manual
    ("cafe", "Café", "#5A3A28"),
    ("borgona", "Borgoña", "#7E2F3B"),
    ("rosa-viejo", "Rosa viejo", "#B96B7B"),
    ("ciruela", "Ciruela", "#6B3A5E"),
    ("lavanda-gris", "Lavanda gris", "#8A82AE"),
    ("azul-polvo", "Azul polvo", "#7C9BB5"),
    ("azul-pizarra", "Azul pizarra", "#4F6882"),
    ("azul-petroleo", "Azul petróleo", "#2F6F7A"),
    ("turquesa-apagado", "Turquesa apagado", "#5FA39B"),
    ("salvia", "Salvia", "#8AA283"),
    ("verde-oliva", "Verde oliva", "#6E7A3A"),
    ("verde-bosque", "Verde bosque", "#3E6B52"),
    ("grafito", "Grafito", "#6B625A"),                        # manual (gris 500)
    ("arena-oscura", "Arena oscura", "#B5A898"),              # manual (gris 300)
)
CLAVES = tuple(c for c, _n, _h in PALETA)
_POR_CLAVE = {c: (n, h) for c, n, h in PALETA}
# Orden para el color automático (programa sin color): tonos vecinos muy distintos entre sí.
_AUTO = ("naranja-tostado", "azul-pizarra", "mostaza", "verde-oliva", "borgona", "azul-polvo", "terracota", "salvia",
         "ciruela", "turquesa-apagado", "bronce", "lavanda-gris", "verde-bosque", "durazno", "azul-petroleo",
         "rosa-viejo", "bronce-profundo", "arena-oscura", "cafe", "grafito")


def valida(clave) -> str:
    if clave not in _POR_CLAVE:
        raise ValueError("elige un color de la paleta")
    return clave


def nombre_de(clave: str) -> str:
    return _POR_CLAVE[clave][0]


def hex_de(clave: str) -> str:
    return _POR_CLAVE[clave][1]


def automatico(id: int) -> str:
    """Clave estable derivada del id: el mismo programa siempre sale del mismo color."""
    return _AUTO[int(id) % len(_AUTO)]


def hex_efectivo(clave: str | None, id: int) -> str:
    """Hex del color elegido o, si no tiene (o ya no existe en la paleta), el automático de su id."""
    return hex_de(clave if clave in _POR_CLAVE else automatico(id))


def como_lista() -> list[dict]:
    return [{"clave": c, "nombre": n, "hex": h} for c, n, h in PALETA]
