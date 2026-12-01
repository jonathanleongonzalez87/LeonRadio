"""Migraciones de Al Aire. SQL literal: una migración publicada no cambia nunca."""

import sqlite3


def m6_invitado(conn: sqlite3.Connection) -> None:
    conn.execute("""CREATE TABLE IF NOT EXISTS invitado (id INTEGER PRIMARY KEY,
        nombre TEXT NOT NULL, programa_id INTEGER NOT NULL REFERENCES programa(id),
        persona_id INTEGER REFERENCES persona(id), fecha TEXT, notas TEXT,
        archived INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0,1)),
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL, created_by TEXT NOT NULL, updated_by TEXT NOT NULL)""")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_invitado_programa ON invitado(programa_id, id)")
