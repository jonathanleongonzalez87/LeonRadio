"""Entidades de Dirección: personas (talento) y programas. Solo nombre y notas: sin teléfono, correo ni documento."""

from ...entities import Entity, Field
from ...paleta import CLAVES as COLORES

PERSONA = Entity(
    "persona", "persona", owner="direccion", label="Persona", about="Locutores, productores y equipo de la emisora",
    fields=(Field("nombre", required=True), Field("nombre_norm", derived_from="nombre"),
            Field("rol", choices=("locutor", "productor", "tecnico", "director", "otro")),
            Field("notas", max_len=2000)))

PROGRAMA = Entity(
    "programa", "programa", owner="direccion", label="Programa", about="Espacio de la emisora con concepto, formato y responsable",
    fields=(Field("nombre", required=True), Field("nombre_norm", derived_from="nombre", unique=True),
            Field("concepto", max_len=2000), Field("formato"),
            Field("estado", choices=("idea", "activo", "pausado", "finalizado")),
            Field("responsable_id", "int", ref="persona"), Field("color", choices=COLORES, max_len=30),
            # Identidad y línea artística (B3a): a quién le habla, su tono, su frase, qué suena y qué se evita.
            Field("publico", max_len=2000), Field("tono", max_len=2000), Field("slogan", max_len=200),
            Field("suena", max_len=2000), Field("evita", max_len=2000)))

ALL = (PERSONA, PROGRAMA)
