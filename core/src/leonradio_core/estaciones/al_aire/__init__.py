"""Estación Al Aire. El motor de emisión y sus paneles (Aire, Controles, Emisión, Auxiliares, Varios…) viven en `builtin/`,
que es compartido con todas las estaciones y NO se mueve (decisión de S9).

Los paneles NUEVOS de Al Aire (escaleta, guiones, invitados, menciones…) se crean aquí.
"""

from __future__ import annotations

from ... import sdk


def register(host: sdk.Host) -> None:
    from ... import entities
    from . import entidades    # import tardío: db importa este paquete antes que entities

    for entity in entidades.ALL:
        host.entities.declare(entity)
    entities.register_crud(host, "al_aire", ["invitado"])
