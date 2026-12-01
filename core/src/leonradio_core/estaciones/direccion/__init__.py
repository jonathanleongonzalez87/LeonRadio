"""Estación direccion: aquí van SUS paneles y comandos (ver docs/estaciones.md)."""

from __future__ import annotations

from ... import sdk
from ..panel import make_panel


def register(host: sdk.Host) -> None:
    from ... import entities
    from . import entidades, panel_programas, programas    # import tardío: db importa este paquete antes que entities (como Programación)

    sdk.register_editor(make_panel("direccion"))
    for entity in entidades.ALL:
        host.entities.declare(entity)
    entities.register_crud(host, "direccion", ["persona", "programa"])
    programas.register(host)
    sdk.register_editor(panel_programas.ProgramasPanel)
    # Nuevos paneles de esta estación: sdk.register_editor(MiPanel); comandos: host.register_command(...)
