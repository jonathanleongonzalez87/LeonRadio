"""S10: Persona y Programa (Dirección), Invitado (Al Aire). `:memory:`, datos inventados."""

import sqlite3

import pytest

from leonradio_core import db, estaciones, sdk


@pytest.fixture
def host():
    h = sdk.Host(":memory:")
    estaciones.register_all(h)
    return h


def run(host, name, **args):
    return host.run_command(name, args)


def test_invitado_referencia_programa_de_otra_estacion(host):
    persona = run(host, "persona.crear", nombre="Persona Uno", rol="locutor")
    programa = run(host, "programa.crear", nombre="Programa Uno", estado="activo", responsable_id=persona)
    inv = run(host, "invitado.crear", nombre="Invitado Uno", programa_id=programa, fecha="2026-12-05")
    fila = host.db.execute("SELECT * FROM invitado WHERE id = ?", (inv,)).fetchone()
    assert fila["programa_id"] == programa and "programa_nombre" not in fila.keys()


def test_al_aire_no_crea_programa(host):
    with pytest.raises(sdk.PermissionDenied):
        host.entities.writer("al_aire").create("programa", {"nombre": "Programa Dos"}, who="local")
    host.entities.writer("al_aire").create("invitado", {"nombre": "Invitado Dos", "programa_id": 1}, who="local") \
        if False else None


def test_invitado_exige_programa_existente(host):
    with pytest.raises(ValueError):
        run(host, "invitado.crear", nombre="Invitado Tres", programa_id=999)


def test_programa_nombre_unico_y_estado_valido(host):
    run(host, "programa.crear", nombre="Programa Uno")
    with pytest.raises(ValueError):
        run(host, "programa.crear", nombre="programa uno")
    with pytest.raises(ValueError):
        run(host, "programa.crear", nombre="Programa Tres", estado="inventado")


def test_migraciones_5_y_6_desde_v4(tmp_path):
    conn = sqlite3.connect(str(tmp_path / "v4.db"))
    conn.row_factory = sqlite3.Row
    for fn in db.MIGRATIONS[:4]:
        fn(conn)
    conn.execute("PRAGMA user_version = 4")
    conn.commit()
    db.migrate(conn)
    assert db.version(conn) == len(db.MIGRATIONS) >= 6
    tablas = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"persona", "programa", "invitado", "cliente", "contrato", "artista"} <= tablas
    db.MIGRATIONS[4](conn)
    db.MIGRATIONS[5](conn)          # idempotentes


def test_declaraciones_correctas(host):
    from leonradio_core import entities

    por_nombre = {e.name: e for e in host.entities.all()}
    for nombre in ("persona", "programa", "invitado"):
        assert entities.check_declaration(host.db, por_nombre[nombre]) == []
    assert {por_nombre[n].owner for n in ("persona", "programa")} == {"direccion"}
    assert por_nombre["invitado"].owner == "al_aire"
