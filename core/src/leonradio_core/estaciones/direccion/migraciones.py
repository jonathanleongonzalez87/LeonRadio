"""Migraciones de Dirección. SQL literal: una migración publicada no cambia nunca."""

import sqlite3


def m5_programa_y_persona(conn: sqlite3.Connection) -> None:
    std = """archived INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0,1)),
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL, created_by TEXT NOT NULL, updated_by TEXT NOT NULL"""
    conn.execute(f"""CREATE TABLE IF NOT EXISTS persona (id INTEGER PRIMARY KEY,
        nombre TEXT NOT NULL, nombre_norm TEXT NOT NULL,
        rol TEXT CHECK (rol IS NULL OR rol IN ('locutor','productor','tecnico','director','otro')), notas TEXT, {std})""")
    conn.execute(f"""CREATE TABLE IF NOT EXISTS programa (id INTEGER PRIMARY KEY,
        nombre TEXT NOT NULL, nombre_norm TEXT NOT NULL UNIQUE, concepto TEXT, formato TEXT,
        estado TEXT CHECK (estado IS NULL OR estado IN ('idea','activo','pausado','finalizado')),
        responsable_id INTEGER REFERENCES persona(id), {std})""")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_persona_nombre ON persona(nombre_norm, id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_programa_responsable ON programa(responsable_id)")


def m10_color_programa(conn: sqlite3.Connection) -> None:
    """Color elegido para el programa (clave de la paleta del núcleo; NULL = automático). Solo agrega una columna."""
    if "color" not in {r["name"] for r in conn.execute("PRAGMA table_info(programa)")}:
        conn.execute("ALTER TABLE programa ADD COLUMN color TEXT")


def m23_identidad_programa(conn: sqlite3.Connection) -> None:
    """Identidad y línea artística del programa (B3a): público, tono, eslogan, qué suena y qué se evita. Solo agrega columnas."""
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(programa)")}
    if "publico" not in cols:
        conn.execute("ALTER TABLE programa ADD COLUMN publico TEXT")
    if "tono" not in cols:
        conn.execute("ALTER TABLE programa ADD COLUMN tono TEXT")
    if "slogan" not in cols:
        conn.execute("ALTER TABLE programa ADD COLUMN slogan TEXT")
    if "suena" not in cols:
        conn.execute("ALTER TABLE programa ADD COLUMN suena TEXT")
    if "evita" not in cols:
        conn.execute("ALTER TABLE programa ADD COLUMN evita TEXT")
