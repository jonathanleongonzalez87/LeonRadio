"""Base v14 SINTÉTICA (datos inventados) para A4d-2: la base v13 de `v13_sintetica` (2 relojes, 12 espacios, 2 semanas, 100
asignaciones) más la migración 14 real (momentos). Sirve para probar que m15 solo agrega."""

import v13_sintetica as v13
from leonradio_core import db


def crear(path):
    """Crea la base en versión 14 y devuelve la conexión abierta."""
    conn = v13.crear(path)
    conn.execute("BEGIN IMMEDIATE")
    db.MIGRATIONS[13](conn)                    # m14_momentos
    conn.execute("PRAGMA user_version = 14")
    conn.execute("COMMIT")
    return conn
