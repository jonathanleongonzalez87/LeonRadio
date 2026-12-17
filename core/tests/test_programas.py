"""Panel «Programas» de Dirección, paleta de colores y color de programa. `:memory:`/carpetas temporales, datos inventados."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from leonradio_core import db, entities, estaciones, paleta, sdk
from leonradio_core.estaciones.direccion import entidades, migraciones
from leonradio_core.estaciones.programacion import parrilla
from leonradio_core.server import create_app

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture
def host():
    h = sdk.Host(":memory:")
    estaciones.register_all(h)
    return h


def run(host, name, **args):
    return host.run_command(name, args)


def err(host, name, **args) -> str:
    with pytest.raises(ValueError) as exc:
        run(host, name, **args)
    return str(exc.value)


def _walk(node):
    yield node
    for ch in node.get("children", []):
        yield from _walk(ch)
    for tab in node.get("tabs", []):
        for ch in tab.get("children", []):
            yield from _walk(ch)


def _tab(tree, label):
    tabs = next(n for n in _walk(tree) if n["t"] == "tabs")
    tab = next(t for t in tabs["tabs"] if t["label"] == label)
    return [n for ch in tab["children"] for n in _walk(ch)]


def panel(host, pestana):
    return _tab(host.draw_editor("direccion.programas"), pestana)


# --- paleta ------------------------------------------------------------------------------------------------------------------
def test_paleta_sin_duplicados_y_con_nombre():
    claves = [c for c, _n, _h in paleta.PALETA]
    assert 16 <= len(claves) <= 24 and len(set(claves)) == len(claves)
    assert len({h.lower() for _c, _n, h in paleta.PALETA}) == len(claves)
    assert all(n.strip() and h.startswith("#") and len(h) == 7 for _c, n, h in paleta.PALETA)
    assert set(paleta._AUTO) == set(claves) and len(paleta._AUTO) == len(claves)
    assert paleta.hex_de("bronce") == "#C58F5E" and paleta.hex_de("bronce-profundo") == "#865632"      # tonos del manual
    assert paleta.automatico(3) == paleta.automatico(3 + len(claves))
    assert paleta.hex_efectivo(None, 4) == paleta.hex_de(paleta.automatico(4))
    assert paleta.hex_efectivo("ya-no-existe", 4) == paleta.hex_de(paleta.automatico(4))
    with pytest.raises(ValueError, match="elige un color de la paleta"):
        paleta.valida("fucsia")


# --- migración ---------------------------------------------------------------------------------------------------------------
def test_migracion10_desde_v9_conserva_programas(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "MIGRATIONS", db.MIGRATIONS[:9])
    conn = db.connect(tmp_path / "v9.db")
    ahora = "2026-12-01T00:00:00Z"
    for i in range(3):
        conn.execute("INSERT INTO programa (nombre, nombre_norm, formato, created_at, updated_at, created_by, updated_by) "
                     "VALUES (?, ?, 'Formato', ?, ?, 'x', 'x')", (f"Programa {i}", f"programa {i}", ahora, ahora))
    conn.commit()
    conn.close()
    monkeypatch.undo()
    conn = db.connect(tmp_path / "v9.db")
    assert db.version(conn) == len(db.MIGRATIONS) >= 10
    assert [r["nombre"] for r in conn.execute("SELECT nombre FROM programa ORDER BY id")] == ["Programa 0", "Programa 1", "Programa 2"]
    assert conn.execute("SELECT COUNT(*) FROM programa WHERE color IS NULL").fetchone()[0] == 3
    esquema = conn.execute("SELECT sql FROM sqlite_master ORDER BY name").fetchall()
    migraciones.m10_color_programa(conn)               # idempotente
    assert conn.execute("SELECT sql FROM sqlite_master ORDER BY name").fetchall() == esquema
    assert entities.check_declaration(conn, entidades.PROGRAMA) == []
    conn.close()


def test_migracion23_desde_v22_agrega_identidad(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "MIGRATIONS", db.MIGRATIONS[:22])
    conn = db.connect(tmp_path / "v22.db")
    ahora = "2026-12-01T00:00:00Z"
    conn.execute("INSERT INTO programa (nombre, nombre_norm, formato, created_at, updated_at, created_by, updated_by) "
                 "VALUES ('El Jolgorio', 'el jolgorio', 'Rock', ?, ?, 'x', 'x')", (ahora, ahora))
    conn.commit()
    conn.close()
    monkeypatch.undo()
    conn = db.connect(tmp_path / "v22.db")
    assert db.version(conn) == len(db.MIGRATIONS) >= 23
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(programa)")}
    assert {"publico", "tono", "slogan", "suena", "evita"} <= cols
    assert tuple(conn.execute("SELECT publico, tono, slogan, suena, evita FROM programa").fetchone()) == (None,) * 5
    assert conn.execute("SELECT nombre FROM programa").fetchone()["nombre"] == "El Jolgorio"
    esquema = conn.execute("SELECT sql FROM sqlite_master ORDER BY name").fetchall()
    migraciones.m23_identidad_programa(conn)           # idempotente
    assert conn.execute("SELECT sql FROM sqlite_master ORDER BY name").fetchall() == esquema
    assert entities.check_declaration(conn, entidades.PROGRAMA) == []
    assert entities.check_declaration(conn, entidades.PERSONA) == []    # B3a no toca PERSONA
    conn.close()


# --- comandos del panel ------------------------------------------------------------------------------------------------------
NORMAL = ["programas.ver", "programas.cerrar", "programas.archivados"]
DATOS = ["programas.campo", "programas.color", "programas.guardar", "programas.archivar", "programas.restaurar"]


def test_riesgo_de_comandos_y_los_genericos_siguen(host):
    nuestros = [n for n in host.commands if n.startswith("programas.")]
    assert sorted(nuestros) == sorted(NORMAL + DATOS)
    assert all(host.command_risk[n] == "datos" for n in DATOS) and all(host.command_risk[n] == "normal" for n in NORMAL)
    pid = run(host, "programa.crear", nombre="Programa Genérico", estado="activo", color="mostaza")    # la siembra los usa
    assert host.entities.get("programa", pid)["color"] == "mostaza"
    assert "debe ser uno de" in err(host, "programa.crear", nombre="Otro", color="fucsia")             # el marco también valida
    assert host.editors["direccion.programas"][0].station == "direccion"


def test_crear_programa_desde_el_panel_con_color_y_responsable(host):
    run(host, "programas.ver", entidad="persona")
    run(host, "programas.campo", nombre="Persona Uno", rol="Locutor", notas="nota")
    pers = run(host, "programas.guardar")
    assert host.state["programas.listo"] == "Persona «Persona Uno» creada."
    assert host.entities.get("persona", pers)["rol"] == "locutor"
    run(host, "programas.ver", entidad="programa")
    run(host, "programas.campo", nombre="El Jolgorio", formato="Rock de fiesta", estado="Activo", responsable_id="Persona Uno")
    run(host, "programas.color", clave="mostaza")
    assert host.state["programas.sel"]["borrador"]["color"] == "mostaza"
    nuevo = run(host, "programas.guardar")
    fila = host.entities.get("programa", nuevo)
    assert (fila["nombre"], fila["formato"], fila["estado"], fila["responsable_id"], fila["color"], fila["created_by"]) == \
        ("El Jolgorio", "Rock de fiesta", "activo", pers, "mostaza", "local")
    assert host.state["programas.listo"] == "Programa «El Jolgorio» creado."
    run(host, "programas.color", clave="azul-pizarra")                     # ya existe: se guarda directo
    assert host.entities.get("programa", nuevo)["color"] == "azul-pizarra"
    run(host, "programas.color", clave="")                                 # «sin color»
    assert host.entities.get("programa", nuevo)["color"] is None
    run(host, "programas.campo", formato="Rock")
    assert host.entities.get("programa", nuevo)["formato"] == "Rock"


def test_validaciones_del_programa(host):
    run(host, "programas.ver", entidad="programa")
    run(host, "programas.campo", nombre="El Jolgorio")
    run(host, "programas.guardar")
    run(host, "programas.ver", entidad="programa")
    assert err(host, "programas.campo", nombre="  el jolgorio ") == "ya existe un programa con ese nombre"
    assert host.state["programas.aviso"] == "No se guardó: ya existe un programa con ese nombre."
    assert err(host, "programas.color", clave="fucsia") == "elige un color de la paleta"
    assert "color" not in host.state["programas.sel"]["borrador"]
    assert err(host, "programas.campo", estado="soñado") == "el estado debe ser idea, activo, pausado o finalizado"
    assert err(host, "programas.campo", responsable_id="Nadie") == "elige una persona activa como responsable"
    assert "admite hasta 2000" in err(host, "programas.campo", concepto="x" * 2001)
    run(host, "programas.ver", entidad="programa")
    assert err(host, "programas.guardar") == "falta «nombre»"


def test_identidad_y_linea_artistica_se_guardan(host):
    run(host, "programas.ver", entidad="programa")
    run(host, "programas.campo", nombre="El Jolgorio", publico="Jóvenes del barrio", tono="Cercano y alegre",
        slogan="La fiesta suena aquí", suena="Salsa, champeta y crossover", evita="Reguetón explícito y política")
    pid = run(host, "programas.guardar")
    fila = host.entities.get("programa", pid)
    assert (fila["publico"], fila["tono"], fila["slogan"], fila["suena"], fila["evita"]) == \
        ("Jóvenes del barrio", "Cercano y alegre", "La fiesta suena aquí", "Salsa, champeta y crossover",
         "Reguetón explícito y política")
    run(host, "programas.ver", entidad="programa", id=pid)
    run(host, "programas.campo", tono="Serio y reflexivo")          # editar un campo nuevo a secas
    assert host.entities.get("programa", pid)["tono"] == "Serio y reflexivo"
    # Los campos nuevos salen en el formulario de la ficha (identidad y línea artística), agrupados.
    nodos = panel(host, "Programas")
    claves = [f["key"] for n in nodos if n["t"] == "form" for f in n["fields"]]
    assert {"publico", "tono", "slogan", "suena", "evita"} <= set(claves)
    assert {"IDENTIDAD", "LÍNEA ARTÍSTICA"} <= {n.get("text") for n in nodos if n["t"] == "label"}


def test_max_len_de_identidad_se_valida(host):
    # Borrador: el eslogan (200) también falla al salir del campo, no solo al guardar.
    run(host, "programas.ver", entidad="programa")
    assert "admite hasta 200 caracteres" in err(host, "programas.campo", slogan="x" * 201)
    run(host, "programas.campo", nombre="Programa Largo")
    pid = run(host, "programas.guardar")
    run(host, "programas.ver", entidad="programa", id=pid)
    assert "admite hasta 200 caracteres" in err(host, "programas.campo", slogan="x" * 201)
    assert "admite hasta 2000" in err(host, "programas.campo", publico="x" * 2001)
    assert host.entities.get("programa", pid)["slogan"] is None


def test_responsables_con_el_mismo_nombre_se_distinguen(host):
    a = run(host, "persona.crear", nombre="Ana Prueba")
    b = run(host, "persona.crear", nombre="ana prueba")
    run(host, "programas.ver", entidad="programa")
    campos = next(n for n in panel(host, "Programas") if n["t"] == "form")["fields"]
    opciones = next(f for f in campos if f["key"] == "responsable_id")["options"]
    assert f"Ana Prueba (n.º {a})" in opciones and f"ana prueba (n.º {b})" in opciones
    run(host, "programas.campo", nombre="Programa Prueba", responsable_id=f"ana prueba (n.º {b})")
    assert host.entities.get("programa", run(host, "programas.guardar"))["responsable_id"] == b


def test_persona_crud_y_privacidad(host):
    run(host, "programas.ver", entidad="persona")
    run(host, "programas.campo", nombre="Persona Dos")
    pid = run(host, "programas.guardar")
    assert err(host, "programas.campo", rol="astronauta") == "el rol debe ser locutor, productor, técnico, director u otro"
    run(host, "programas.campo", rol="Técnico")
    assert host.entities.get("persona", pid)["rol"] == "tecnico"
    textos = [n.get("text") for n in panel(host, "Personas") if n["t"] == "label"]
    assert "Solo nombre, rol y notas: sin teléfonos, correos ni documentos." in textos
    run(host, "programas.archivar", entidad="persona", id=pid)
    assert host.entities.get("persona", pid)["archived"] == 1 and host.db.execute("SELECT COUNT(*) FROM persona").fetchone()[0] == 1
    assert host.state["programas.listo"] == "Persona «Persona Dos» archivada. Puedes restaurarla desde «Archivados»."
    run(host, "programas.restaurar", entidad="persona", id=pid)
    assert host.entities.get("persona", pid)["archived"] == 0


def test_archivar_programa_en_uso_avisa(host):
    run(host, "semana.crear", nombre="Parrilla 2026", vigente_desde="2026-12-01")
    man = run(host, "daypart.crear", nombre="Mañana Semana", desde="06:00", hasta="12:00")
    pid = run(host, "programa.crear", nombre="El Jolgorio")
    run(host, "parrilla.crear", dias=[0], daypart_id=man, programa_id=pid, hora_desde="10:00", hora_hasta="12:00")
    run(host, "programas.ver", entidad="programa", id=pid, archivar=True)
    textos = [n.get("text") or n.get("label") for n in panel(host, "Programas") if n["t"] in ("label", "button")]
    assert "No se puede archivar todavía" in textos and "Entendido" in textos and "Archivar" not in textos
    assert "«El Jolgorio» está en 1 asignación de la parrilla (Programación ▸ Parrilla). Quítala primero." in textos
    assert err(host, "programas.archivar", entidad="programa", id=pid).startswith("«El Jolgorio» está en 1 asignación")
    assert host.state["programas.aviso"].startswith("No se pudo archivar: «El Jolgorio» está en 1 asignación")
    assert host.entities.get("programa", pid)["archived"] == 0
    resp = run(host, "persona.crear", nombre="Persona Tres")
    run(host, "programa.editar", id=pid, responsable_id=resp)
    assert "es responsable de un programa" in err(host, "programas.archivar", entidad="persona", id=resp)


def test_panel_emite_muestras_y_celda_con_muestra(host):
    pid = run(host, "programa.crear", nombre="El Jolgorio", color="mostaza")
    sin = run(host, "programa.crear", nombre="Sin Color Prueba")
    tabla = next(n for n in panel(host, "Programas") if n["t"] == "table")
    assert tabla["columns"][:2] == ["Color", "Programa"]
    celdas = {r[1]: r[0] for r in tabla["rows"]}
    assert celdas["El Jolgorio"] == {"swatch": "#D4A21F", "text": "Mostaza"}
    assert celdas["Sin Color Prueba"] == {"swatch": paleta.hex_de(paleta.automatico(sin)), "text": "Automático"}
    run(host, "programas.ver", entidad="programa", id=pid)
    nodo = next(n for n in panel(host, "Programas") if n["t"] == "custom" and n["component"] == "muestras")
    assert nodo["props"]["command"] == "programas.color" and nodo["props"]["actual"] == "mostaza"
    assert len(nodo["props"]["colores"]) == len(paleta.PALETA) and nodo["props"]["sin_color"]
    assert "Jonathan" not in json.dumps(host.draw_editor("direccion.programas"), ensure_ascii=False)


def test_http_crea_y_error_legible(tmp_path, monkeypatch):
    monkeypatch.setenv("LEONRADIO_CONFIG", str(tmp_path / "ajustes" / "config.json"))
    monkeypatch.setenv("LEONRADIO_DB", str(tmp_path / "ajustes" / "leonradio.db"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "localappdata"))
    app = create_app(tick=False, ui_dir=Path("/nonexistent"), addon_dirs=[])
    with TestClient(app) as c:
        assert c.post("/api/commands/programas.ver", json={"args": {"entidad": "programa"}}).status_code == 200
        assert c.post("/api/commands/programas.campo", json={"args": {"nombre": "El Jolgorio"}}).status_code == 200
        r = c.post("/api/commands/programas.guardar", json={})
        assert r.status_code == 200
        assert app.state.host.entities.get("programa", r.json()["result"])["created_by"] == "local"
        c.post("/api/commands/programas.ver", json={"args": {"entidad": "programa"}})
        mal = c.post("/api/commands/programas.color", json={"args": {"clave": "fucsia"}})
        assert mal.status_code == 400 and mal.json()["detail"] == "elige un color de la paleta"
        fallo = c.post("/api/commands/programas.campo", json={"args": {"nombre": "el jolgorio"}})
        assert fallo.status_code == 400 and fallo.json()["detail"] == "ya existe un programa con ese nombre"
        for body in (mal, fallo):
            assert "IntegrityError" not in body.text and "SELECT" not in body.text


# --- la hoja «Semana» usa el color del programa ---------------------------------------------------------------------------------
def test_bloques_semana_llevan_el_color_del_programa():
    dps = {1: {"id": 1, "nombre": "Mañana Semana", "desde": "06:00", "hasta": "12:00"}}
    fila = {"id": 1, "archived": 0, "dia_semana": 0, "daypart_id": 1, "reloj_id": None, "programa_id": 5, "hora_desde": "10:00",
            "hora_hasta": "12:00", "semana_id": 1}
    con = {5: {"nombre": "El Jolgorio", "formato": None, "archived": 0, "color": "borgona"}}
    sin = {5: {"nombre": "El Jolgorio", "formato": None, "archived": 0, "color": None}}
    assert parrilla.bloques_semana([fila], dps, {}, {}, con)[0]["color"] == paleta.hex_de("borgona")
    assert parrilla.bloques_semana([fila], dps, {}, {}, sin)[0]["color"] == paleta.hex_de(paleta.automatico(5))


def test_componentes_js_nuevos_registrados_sin_innerhtml():
    js = REPO / "ui" / "src" / "js"
    assert "muestras" in (js / "components" / "index.js").read_text(encoding="utf-8")
    for f in ("muestras.js", "semana.js"):
        codigo = (js / "components" / f).read_text(encoding="utf-8")
        assert "innerHTML" not in codigo and "Jonathan" not in codigo, f
