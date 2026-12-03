"""Entidades de Producción: clientes, contratos (pauta o patrocinio) y compromisos de pauta."""

from ...entities import Entity, Field

CLIENTE = Entity(
    "cliente", "cliente", owner="produccion", label="Cliente", about="Anunciante o patrocinador que contrata con la emisora",
    fields=(Field("nombre", required=True), Field("nombre_norm", derived_from="nombre", unique=True),
            Field("notas", max_len=2000)))

CONTRATO = Entity(
    "contrato", "contrato", owner="produccion", label="Contrato", about="Acuerdo de pauta o patrocinio con un cliente",
    title="codigo",
    fields=(Field("codigo", required=True, unique=True, max_len=40), Field("cliente_id", "int", required=True, ref="cliente"),
            Field("tipo", required=True, choices=("pauta", "patrocinio")),
            Field("desde", "date", required=True), Field("hasta", "date", required=True),
            Field("valor_cop", "int"), Field("descripcion", max_len=2000)))

COMPROMISO = Entity(                                   # tabla de v1: conserva sus nombres de columna (playlog.commitment_id la apunta)
    "compromiso", "commitments", owner="produccion", label="Compromiso",
    about="Cuñas contratadas: cuántas, de qué pieza, en qué vigencia y franja", title="window_start",
    fields=(Field("contrato_id", "int", required=True, ref="contrato"), Field("asset_id", "int", ref="pieza"),
            Field("campaign"), Field("plays_required", "int", required=True),
            Field("window_start", "datetime", required=True), Field("window_end", "datetime", required=True),
            Field("daypart_start", max_len=5), Field("daypart_end", max_len=5), Field("notes", max_len=2000),
            Field("client"), Field("contract_ref")))  # heredadas de v1: solo lectura para filas antiguas

EQUIPO = Entity(
    "equipo", "equipo", owner="produccion", label="Equipo", about="Equipo de estudio o técnico de la emisora",
    fields=(Field("nombre", required=True), Field("nombre_norm", derived_from="nombre", unique=True),
            Field("categoria", choices=("microfono", "consola", "computador", "audifonos", "reproduccion",
                                        "cableado", "transmision", "mobiliario", "otro")),
            Field("ubicacion"),
            Field("estado", choices=("operativo", "en_mantenimiento", "averiado", "de_baja")),
            Field("marca"), Field("modelo"), Field("serie"),
            Field("fecha_adquisicion", "date"), Field("valor_cop", "int"),
            Field("notas", max_len=2000)))

MANTENIMIENTO = Entity(
    "mantenimiento", "mantenimiento", owner="produccion", label="Mantenimiento",
    about="Mantenimiento de un equipo de estudio: preventivo o correctivo, programado o hecho", title="fecha",
    fields=(Field("equipo_id", "int", required=True, ref="equipo"),
            Field("fecha", "date", required=True),
            Field("tipo", choices=("preventivo", "correctivo")),
            Field("estado", choices=("programado", "hecho")),
            Field("descripcion", max_len=2000),
            Field("costo_cop", "int"),
            Field("proxima_revision", "date"),
            Field("responsable_id", "int", ref="persona"),   # técnico interno por id (Dirección); nunca su nombre como texto
            Field("proveedor"),                               # empresa externa; sin datos personales
            Field("notas", max_len=2000)))

COTIZACION = Entity(
    "cotizacion", "cotizacion", owner="produccion", label="Cotización",
    about="Propuesta comercial a un cliente, previa al contrato de pauta o patrocinio", title="codigo",
    fields=(Field("codigo", required=True, unique=True, max_len=40),
            Field("cliente_id", "int", required=True, ref="cliente"),
            Field("tipo", required=True, choices=("pauta", "patrocinio")),
            Field("fecha", "date", required=True),
            Field("valido_hasta", "date"),                 # vigencia de la oferta; opcional; deriva «vencida»
            Field("estado", choices=("borrador", "enviada", "aceptada", "rechazada")),  # default «borrador» en el CRUD
            Field("iva_pct", "int"),                        # IVA de la cotización, 0-100; default 19; 0 = exenta
            Field("descripcion", max_len=2000),
            Field("contrato_id", "int", ref="contrato")))  # lo usa B1c-2 al convertir; nullable hasta entonces

COTIZACION_ITEM = Entity(
    "cotizacion_item", "cotizacion_item", owner="produccion", label="Ítem de cotización",
    about="Una línea de una cotización: concepto, cantidad, valor unitario y descuento", title="concepto",
    fields=(Field("cotizacion_id", "int", required=True, ref="cotizacion"),
            Field("concepto", required=True),
            Field("cantidad", "int", required=True),       # >= 1 (reusa comercial._cantidad)
            Field("valor_unitario", "int", required=True), # COP >= 0 (reusa comercial._valor)
            Field("descuento_pct", "int")))                # 0-100; NULL = sin descuento

ALL = (CLIENTE, CONTRATO, COMPROMISO, EQUIPO, MANTENIMIENTO, COTIZACION, COTIZACION_ITEM)
