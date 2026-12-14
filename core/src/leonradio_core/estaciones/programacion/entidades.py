"""Entidades de Programación: el catálogo musical y la pieza."""

from ... import paleta
from ...entities import Entity, Field

PIEZA = Entity(
    "pieza", "assets", owner="programacion", label="Pieza", about="Archivo de audio de la biblioteca",
    title="title", managed=False, active_sql="status = 'active'",
    fields=(Field("kind"), Field("title"), Field("artist"), Field("album"), Field("year", "int"), Field("decade"),
            Field("isrc"), Field("label"), Field("composer"), Field("publisher"),
            Field("rights_notes", max_len=2000), Field("duration_ms", "int"), Field("status"),
            Field("artista_id", "int", ref="artista"), Field("album_id", "int", ref="album"),
            Field("genero_id", "int", ref="genero")))

ARTISTA = Entity(
    "artista", "artista", owner="programacion", label="Artista", about="Quien interpreta las piezas",
    fields=(Field("nombre", required=True), Field("nombre_norm", derived_from="nombre", unique=True),
            Field("notas", max_len=2000)))

ALBUM = Entity(
    "album", "album", owner="programacion", label="Álbum", about="Disco o colección de un artista", title="titulo",
    fields=(Field("titulo", required=True), Field("titulo_norm", derived_from="titulo"),
            Field("artista_id", "int", ref="artista"), Field("anio", "int")))

GENERO = Entity(
    "genero", "genero", owner="programacion", label="Género", about="Estilo musical",
    fields=(Field("nombre", required=True), Field("nombre_norm", derived_from="nombre", unique=True)))

DAYPART = Entity(
    "daypart", "daypart", owner="programacion", label="Franja del día", about="Tramo con nombre del día (Mañana, Tarde…); `desde`/`hasta` son su horario predeterminado",
    fields=(Field("nombre", required=True), Field("nombre_norm", derived_from="nombre", unique=True),
            Field("desde", required=True, max_len=5), Field("hasta", required=True, max_len=5)))   # "HH:00"

RELOJ = Entity(
    "reloj", "reloj", owner="programacion", label="Reloj", about="Plantilla de una hora: qué suena y en qué orden",
    fields=(Field("nombre", required=True), Field("nombre_norm", derived_from="nombre", unique=True),
            Field("notas", max_len=2000),
            Field("formula_id", "int", ref="formula")))      # NULL = sin fórmula (A4d-2): manda la categoría propia de cada espacio

CATEGORIA = Entity(
    "categoria", "categoria", owner="programacion", label="Categoría", about="Grupo de música definido por criterios de la emisora",
    fields=(Field("nombre", required=True), Field("nombre_norm", derived_from="nombre", unique=True),
            Field("descripcion", max_len=2000)))

CATEGORIA_CRITERIO = Entity(
    "categoria_criterio", "categoria_criterio", owner="programacion", label="Criterio de categoría",
    about="Una condición de una categoría (dimensión y valor)", title="valor",
    fields=(Field("categoria_id", "int", ref="categoria", required=True), Field("dimension", required=True, max_len=40),
            Field("valor", required=True, max_len=80)))

MOMENTO = Entity(
    "momento", "momento", owner="programacion", label="Momento",
    about="Tipo de espacio del reloj definido por la emisora (tanda, cápsula, cuña protegida…)",
    fields=(Field("nombre", required=True, max_len=80), Field("nombre_norm", derived_from="nombre", unique=True),
            Field("descripcion", max_len=2000),
            Field("comportamiento", required=True, choices=("biblioteca", "hueco", "nota", "marcador")),
            Field("kind", choices=("jingle", "pisador", "separador", "spot", "voice", "effect", "other")),
            Field("color", choices=paleta.CLAVES, max_len=30),
            Field("duracion_defecto_s", "int"), Field("protegido", "bool")))

RELOJ_ESPACIO = Entity(
    "reloj_slot", "reloj_slot", owner="programacion", label="Espacio del reloj", about="Un renglón del reloj", title="etiqueta",
    fields=(Field("reloj_id", "int", ref="reloj", required=True), Field("orden", "int", required=True),
            Field("tipo", required=True, choices=("musica", "jingle", "pisador", "separador", "tanda", "mencion")),
            Field("momento_id", "int", ref="momento"),      # NULL = espacio de antes de A4d-1 o música; si hay momento, manda él
            Field("categoria_id", "int", ref="categoria"), Field("duracion_obj_s", "int", required=True),
            Field("etiqueta", max_len=80)))

PARRILLA = Entity(
    "parrilla", "parrilla", owner="programacion", label="Parrilla", about="Qué reloj o programa va en cada franja y día",
    title="dia_semana",
    fields=(Field("semana_id", "int", ref="semana", required=True),     # la vigencia es de la semana (A4c-1)
            Field("dia_semana", "int", required=True),                 # 0 = lunes … 6 = domingo (date.weekday())
            Field("daypart_id", "int", ref="daypart", required=True),
            Field("reloj_id", "int", ref="reloj"), Field("programa_id", "int", ref="programa"),   # exactamente uno
            Field("hora_desde", max_len=5), Field("hora_hasta", max_len=5),   # solo programas: "HH:00" dentro de la franja
            Field("vigente_desde", "date", required=True), Field("vigente_hasta", "date"),   # legadas: no se leen (ver `semana`)
            Field("daypart_legado_id", "int"),             # franja de antes de m12 (solo rastro: no se lee para resolver)
            Field("reloj_programa_id", "int", ref="reloj"),     # solo programas: reloj por defecto de sus horas (A4c-3)
            Field("notas", max_len=2000)))

PARRILLA_HORA = Entity(
    "parrilla_hora", "parrilla_hora", owner="programacion", label="Reloj de una hora",
    about="Reloj distinto al de la fila para una hora concreta", title="hora",
    fields=(Field("parrilla_id", "int", ref="parrilla", required=True), Field("hora", required=True, max_len=5),
            Field("reloj_id", "int", ref="reloj", required=True)))   # hora "HH:00" absoluta

SEMANA = Entity(
    "semana", "semana", owner="programacion", label="Semana", about="Plantilla de parrilla con nombre y vigencia",
    fields=(Field("nombre", required=True), Field("nombre_norm", derived_from="nombre", unique=True),
            Field("vigente_desde", "date", required=True), Field("vigente_hasta", "date"), Field("notas", max_len=2000)))

DAYPART_HORARIO = Entity(
    "daypart_horario", "daypart_horario", owner="programacion", label="Horario de la franja en un día",
    about="Ajuste de las horas de una franja para un día de la semana", title="dia_semana",
    fields=(Field("daypart_id", "int", ref="daypart", required=True), Field("dia_semana", "int", required=True),
            Field("desde", required=True, max_len=5), Field("hasta", required=True, max_len=5)))   # "HH:00"

RANKING = Entity(
    "ranking", "ranking", owner="programacion", label="Ranking", about="Lista numerada de canciones elegida a mano (Top N)",
    fields=(Field("nombre", required=True, max_len=80), Field("nombre_norm", derived_from="nombre", unique=True),
            Field("descripcion", max_len=2000), Field("tamano", "int", required=True),
            Field("vigente_desde", "date"), Field("vigente_hasta", "date")))

RANKING_ITEM = Entity(
    "ranking_item", "ranking_item", owner="programacion", label="Posición de un ranking",
    about="La canción (por id) que ocupa una posición de un ranking", title="posicion",
    fields=(Field("ranking_id", "int", ref="ranking", required=True), Field("posicion", "int", required=True),
            Field("pieza_id", "int", ref="pieza", required=True)))

FORMULA = Entity(
    "formula", "formula", owner="programacion", label="Fórmula de música",
    about="Regla que dice qué categoría (o qué posición de un Top) toca en cada espacio de música de un reloj",
    fields=(Field("nombre", required=True, max_len=80), Field("nombre_norm", derived_from="nombre", unique=True),
            Field("descripcion", max_len=2000), Field("tipo", required=True, choices=("patron", "top")),
            Field("color", choices=paleta.CLAVES, max_len=30), Field("ranking_id", "int", ref="ranking"),
            Field("sentido", choices=("regresivo", "progresivo"))))

FORMULA_PASO = Entity(
    "formula_paso", "formula_paso", owner="programacion", label="Paso de una fórmula",
    about="Una categoría repetida N veces dentro del patrón de una fórmula", title="orden",
    fields=(Field("formula_id", "int", ref="formula", required=True), Field("orden", "int", required=True),
            Field("categoria_id", "int", ref="categoria", required=True), Field("repeticiones", "int", required=True)))

ALL = (PIEZA, ARTISTA, ALBUM, GENERO, DAYPART, DAYPART_HORARIO, RELOJ, CATEGORIA, CATEGORIA_CRITERIO, MOMENTO, RELOJ_ESPACIO,
       SEMANA, PARRILLA, PARRILLA_HORA, RANKING, RANKING_ITEM, FORMULA, FORMULA_PASO)
