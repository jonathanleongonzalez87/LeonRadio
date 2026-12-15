"""Migraciones de Producción. SQL literal: una migración publicada no cambia nunca (solo `sqlite3` y `datetime`)."""

import sqlite3
from datetime import datetime, timezone


def m4_comercial(conn: sqlite3.Connection) -> None:
    """Cliente y Contrato nuevos; `commitments` (de v1) pasa a ser entidad gestionada. Solo agrega: `playlog` no se toca."""
    std = """archived INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0,1)),
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL, created_by TEXT NOT NULL, updated_by TEXT NOT NULL"""
    conn.execute(f"""CREATE TABLE IF NOT EXISTS cliente (id INTEGER PRIMARY KEY,
        nombre TEXT NOT NULL, nombre_norm TEXT NOT NULL UNIQUE, notas TEXT, {std})""")
    conn.execute(f"""CREATE TABLE IF NOT EXISTS contrato (id INTEGER PRIMARY KEY,
        codigo TEXT NOT NULL UNIQUE, cliente_id INTEGER NOT NULL REFERENCES cliente(id),
        tipo TEXT NOT NULL CHECK (tipo IN ('pauta','patrocinio')), desde TEXT NOT NULL, hasta TEXT NOT NULL,
        valor_cop INTEGER CHECK (valor_cop IS NULL OR valor_cop >= 0), descripcion TEXT, {std})""")
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(commitments)")}
    for name, ddl in (("contrato_id", "INTEGER REFERENCES contrato(id)"),
                      ("archived", "INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0,1))"),
                      ("created_at", "TEXT NOT NULL DEFAULT ''"), ("updated_at", "TEXT NOT NULL DEFAULT ''"),
                      ("created_by", "TEXT NOT NULL DEFAULT ''"), ("updated_by", "TEXT NOT NULL DEFAULT ''")):
        if name not in cols:
            conn.execute(f"ALTER TABLE commitments ADD COLUMN {name} {ddl}")
    now = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
    conn.execute("UPDATE commitments SET created_at = ?, updated_at = ?, created_by = 'sistema', updated_by = 'sistema' "
                 "WHERE created_at = ''", (now, now))
    conn.execute("CREATE INDEX IF NOT EXISTS idx_cliente_nombre ON cliente(nombre, id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_contrato_cliente ON contrato(cliente_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_contrato_desde ON contrato(desde)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_commitments_contrato ON commitments(contrato_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_commitments_inicio ON commitments(window_start, id)")


def m17_inventario(conn: sqlite3.Connection) -> None:
    """Inventario de equipos de estudio (B1a). Solo agrega: ninguna tabla existente se toca."""
    std = """archived INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0,1)),
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL, created_by TEXT NOT NULL, updated_by TEXT NOT NULL"""
    conn.execute(f"""CREATE TABLE IF NOT EXISTS equipo (id INTEGER PRIMARY KEY,
        nombre TEXT NOT NULL, nombre_norm TEXT NOT NULL UNIQUE,
        categoria TEXT, ubicacion TEXT,
        estado TEXT CHECK (estado IS NULL OR estado IN ('operativo','en_mantenimiento','averiado','de_baja')),
        marca TEXT, modelo TEXT, serie TEXT, fecha_adquisicion TEXT,
        valor_cop INTEGER CHECK (valor_cop IS NULL OR valor_cop >= 0), notas TEXT, {std})""")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_equipo_nombre ON equipo(nombre, id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_equipo_categoria ON equipo(categoria)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_equipo_estado ON equipo(estado)")


def m18_mantenimiento(conn: sqlite3.Connection) -> None:
    """Mantenimiento de equipos (B1b). Solo agrega: ninguna tabla existente se toca."""
    std = """archived INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0,1)),
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL, created_by TEXT NOT NULL, updated_by TEXT NOT NULL"""
    conn.execute(f"""CREATE TABLE IF NOT EXISTS mantenimiento (id INTEGER PRIMARY KEY,
        equipo_id INTEGER NOT NULL REFERENCES equipo(id),
        fecha TEXT NOT NULL,
        tipo TEXT CHECK (tipo IS NULL OR tipo IN ('preventivo','correctivo')),
        estado TEXT CHECK (estado IS NULL OR estado IN ('programado','hecho')),
        descripcion TEXT,
        costo_cop INTEGER CHECK (costo_cop IS NULL OR costo_cop >= 0),
        proxima_revision TEXT,
        responsable_id INTEGER REFERENCES persona(id),
        proveedor TEXT, notas TEXT, {std})""")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_mantenimiento_equipo ON mantenimiento(equipo_id, fecha)")


def m19_cotizaciones(conn: sqlite3.Connection) -> None:
    """Cotizaciones comerciales a clientes y sus ítems (B1c-1). Dos tablas, como m4. Solo agrega: nada existente se toca."""
    std = """archived INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0,1)),
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL, created_by TEXT NOT NULL, updated_by TEXT NOT NULL"""
    conn.execute(f"""CREATE TABLE IF NOT EXISTS cotizacion (id INTEGER PRIMARY KEY,
        codigo TEXT NOT NULL UNIQUE, cliente_id INTEGER NOT NULL REFERENCES cliente(id),
        tipo TEXT NOT NULL CHECK (tipo IN ('pauta','patrocinio')),
        fecha TEXT NOT NULL, valido_hasta TEXT,
        estado TEXT CHECK (estado IS NULL OR estado IN ('borrador','enviada','aceptada','rechazada')),
        iva_pct INTEGER NOT NULL DEFAULT 19 CHECK (iva_pct >= 0 AND iva_pct <= 100),
        descripcion TEXT, contrato_id INTEGER REFERENCES contrato(id), {std})""")
    conn.execute(f"""CREATE TABLE IF NOT EXISTS cotizacion_item (id INTEGER PRIMARY KEY,
        cotizacion_id INTEGER NOT NULL REFERENCES cotizacion(id),
        concepto TEXT NOT NULL, cantidad INTEGER NOT NULL CHECK (cantidad >= 1),
        valor_unitario INTEGER NOT NULL CHECK (valor_unitario >= 0),
        descuento_pct INTEGER CHECK (descuento_pct IS NULL OR (descuento_pct >= 0 AND descuento_pct <= 100)), {std})""")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_cotizacion_cliente ON cotizacion(cliente_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_cotizacion_fecha ON cotizacion(fecha)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_cotizacion_item_cot ON cotizacion_item(cotizacion_id, id)")


def m20_facturas(conn: sqlite3.Connection) -> None:
    """Facturas ya emitidas, ligadas a un contrato (B1d). Solo agrega: ninguna tabla existente se toca."""
    std = """archived INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0,1)),
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL, created_by TEXT NOT NULL, updated_by TEXT NOT NULL"""
    conn.execute(f"""CREATE TABLE IF NOT EXISTS factura (id INTEGER PRIMARY KEY,
        numero TEXT NOT NULL, numero_norm TEXT NOT NULL UNIQUE,
        contrato_id INTEGER NOT NULL REFERENCES contrato(id),
        fecha_emision TEXT NOT NULL, fecha_vencimiento TEXT, fecha_pago TEXT,
        valor_cop INTEGER NOT NULL CHECK (valor_cop >= 0),
        estado_pago TEXT NOT NULL DEFAULT 'pendiente' CHECK (estado_pago IN ('pendiente','pagada')),
        notas TEXT, {std})""")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_factura_contrato ON factura(contrato_id, fecha_emision)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_factura_estado ON factura(estado_pago)")


def m22_derechos_tramite(conn: sqlite3.Connection) -> None:
    """Trámite de derechos musicales (B2a): pasos de la regularización. Solo agrega: ninguna tabla existente se toca."""
    std = """archived INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0,1)),
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL, created_by TEXT NOT NULL, updated_by TEXT NOT NULL"""
    conn.execute(f"""CREATE TABLE IF NOT EXISTS tramite_derechos (id INTEGER PRIMARY KEY,
        sociedad TEXT NOT NULL CHECK (sociedad IN ('SAYCO','ACINPRO','General')),
        clave TEXT NOT NULL, titulo TEXT NOT NULL,
        estado TEXT NOT NULL DEFAULT 'pendiente'
            CHECK (estado IN ('pendiente','en_curso','hecho','no_aplica')),
        fecha_limite TEXT, fecha_cumplimiento TEXT,
        responsable TEXT, nota TEXT, evidencia TEXT, {std})""")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_tramite_derechos_sociedad ON tramite_derechos(sociedad)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_tramite_derechos_estado ON tramite_derechos(estado)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_tramite_derechos_clave ON tramite_derechos(clave)")
