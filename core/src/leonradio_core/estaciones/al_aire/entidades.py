"""Entidades de Al Aire: invitados de un programa. Solo nombre y notas: sin teléfono, correo ni documento."""

from ...entities import Entity, Field

INVITADO = Entity(
    "invitado", "invitado", owner="al_aire", label="Invitado", about="Persona que participa en un programa",
    fields=(Field("nombre", required=True), Field("programa_id", "int", required=True, ref="programa"),
            Field("persona_id", "int", ref="persona"), Field("fecha", "date"), Field("notas", max_len=2000)))

ALL = (INVITADO,)
