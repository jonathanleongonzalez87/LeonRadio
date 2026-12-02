"""A4d-1: catálogo editable de momentos del reloj (migración 14). `tmp_path` o `:memory:`, datos inventados."""

import json
import sqlite3
from pathlib import Path

import pytest

import v10_sintetica as v10
import v13_sintetica as v13
from leonradio_core import db, entities, estaciones, paleta, sdk
from leonradio_core.estaciones.programacion import entidades, migraciones, momentos, parrilla

DATOS = Path(__file__).parent / "data"
SEMBRADOS = ["Jingle", "Pisador", "Separador", "Tanda", "Mención", "Cápsula", "Cuña protegida", "Noticias / boletín",
             "Hora y clima", "Autopromoción", "Concurso / llamada", "Saludos y pedidos", "Apertura de programa",
             "Cierre de programa"]
VIEJAS = ("reloj_slot", "parrilla", "parrilla_hora", "reloj", "categoria", "semana", "daypart")


def run(host, name, **args):
    return host.run_command(name, args)


def err(host, name, **args) -> str:
    with pytest.raises(ValueError) as exc:
        run(host, name, **args)
    return str(exc.value)


@pytest.fixture
def host():
    h = sdk.Host(":memory:")
    estaciones.register_all(h)
    return h


def por_nombre(host, nombre) -> dict:
    return host.entities.list("momento", where={"nombre_norm": entities.norm(nombre)}, include_archived=True)["items"][0]


def reloj_con(host, *momentos_) -> tuple[int, list[int]]:
    """Un reloj con un espacio por cada nombre de momento; devuelve (id del reloj, ids de los espacios)."""
    r = run(host, "reloj.crear", nombre="Reloj Rock Uno")
    return r, [run(host, "slot.crear", reloj_id=r, momento_id=por_nombre(host, n)["id"]) for n in momentos_]


# --- migración 14 desde una base v13 ------------------------------------------------------------------------------------
def tabla(conn, t, sin=()):
    cols = [r["name"] for r in conn.execute(f"PRAGMA table_info({t})") if r["name"] not in sin]
    return [tuple(r) for r in conn.execute(f"SELECT {', '.join(cols)} FROM {t} ORDER BY id")]


@pytest.fixture
def v13_db(tmp_path):
    v13.crear(tmp_path / "v13.db").close()
    return tmp_path / "v13.db"


def test_base_sintetica_tiene_lo_que_dice_el_plan(v13_db):
    c = sqlite3.connect(str(v13_db))
    assert c.execute("PRAGMA user_version").fetchone()[0] == 13
    cuenta = lambda t: c.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]  # noqa: E731
    assert (cuenta("reloj"), cuenta("reloj_slot"), cuenta("semana"), cuenta("parrilla")) == (2, 12, 2, 100)
    assert {r[0] for r in c.execute("SELECT tipo FROM reloj_slot")} == set(parrilla.TIPOS)
    c.close()


def test_m14_desde_v13_conserva_todo_y_siembra(v13_db):
    viejo = db.sqlite3.connect(str(v13_db))
    viejo.row_factory = sqlite3.Row
    antes = {t: tabla(viejo, t) for t in VIEJAS}
    viejo.close()
    conn = db.connect(v13_db)
    assert db.version(conn) == len(db.MIGRATIONS) >= 14
    for t in VIEJAS:                                                   # fila por fila, columnas anteriores
        assert tabla(conn, t, sin=("momento_id", "formula_id")) == antes[t], t   # m15 suma reloj.formula_id
    assert conn.execute("SELECT COUNT(*) FROM reloj_slot").fetchone()[0] == 12
    assert conn.execute("SELECT COUNT(*) FROM reloj_slot WHERE momento_id IS NULL").fetchone()[0] == 12
    filas = conn.execute("SELECT * FROM momento ORDER BY id").fetchall()
    assert [f["nombre"] for f in filas] == SEMBRADOS
    assert all(f["color"] in paleta.CLAVES and f["created_by"] == "sistema" and not f["archived"] for f in filas)
    idx = {r["name"] for r in conn.execute("PRAGMA index_list(reloj_slot)")}
    assert "idx_slot_momento" in idx
    assert entities.check_declaration(conn, entidades.MOMENTO) == []
    assert entities.check_declaration(conn, entidades.RELOJ_ESPACIO) == []
    conn.close()


def test_m14_es_idempotente_y_respeta_lo_editado(v13_db):
    conn = db.connect(v13_db)
    migraciones.m14_momentos(conn)
    migraciones.m14_momentos(conn)
    assert conn.execute("SELECT COUNT(*) FROM momento").fetchone()[0] == 14
    conn.execute("UPDATE momento SET nombre = 'Mi tanda', nombre_norm = 'mi tanda' WHERE nombre = 'Tanda'")
    conn.execute("UPDATE momento SET archived = 1 WHERE nombre = 'Cápsula'")
    antes = tabla(conn, "momento")
    migraciones.m14_momentos(conn)                                    # tras renombrar y archivar
    assert tabla(conn, "momento")[:len(antes)] == antes
    nombres = [r[0] for r in conn.execute("SELECT nombre FROM momento ORDER BY id")]
    assert nombres.count("Cápsula") == 1 and "Mi tanda" in nombres
    assert conn.execute("SELECT archived FROM momento WHERE nombre = 'Cápsula'").fetchone()[0] == 1
    assert len(nombres) == 14 and "Tanda" not in nombres               # lo renombrado no se repone con su nombre original
    conn.close()


def test_m14_que_falla_deja_v13(v13_db, monkeypatch):
    def m14_rota(conn):
        migraciones.m14_momentos(conn)
        raise RuntimeError("falla a medias")
    monkeypatch.setattr(db, "MIGRATIONS", [*db.MIGRATIONS[:13], m14_rota])
    with pytest.raises(RuntimeError):
        db.connect(v13_db)
    viejo = sqlite3.connect(str(v13_db))
    assert viejo.execute("PRAGMA user_version").fetchone()[0] == 13
    assert "momento" not in {r[0] for r in viejo.execute("SELECT name FROM sqlite_master")}
    assert "momento_id" not in {r[1] for r in viejo.execute("PRAGMA table_info(reloj_slot)")}
    viejo.close()


def test_siembra_catalogo(host):
    filas = host.entities.list("momento", limit=50)["items"]
    assert sorted(f["nombre"] for f in filas) == sorted(SEMBRADOS)
    por = {f["nombre"]: f for f in filas}
    for nombre, tipo in (("Jingle", "jingle"), ("Pisador", "pisador"), ("Separador", "separador"), ("Tanda", "tanda"),
                         ("Mención", "mencion")):
        assert por[nombre]["color"] == parrilla.COLOR_TIPO[tipo]            # elegirlo no cambia cómo se ve el reloj
        assert momentos.tipo_de(por[nombre]) == tipo
    assert (por["Cápsula"]["kind"], por["Cuña protegida"]["kind"], por["Autopromoción"]["kind"]) == ("voice", "spot", "spot")
    assert por["Cuña protegida"]["protegido"] == 1 and sum(f["protegido"] for f in filas) == 1
    assert por["Tanda"]["comportamiento"] == "hueco" and por["Tanda"]["duracion_defecto_s"] == 180
    assert {por[n]["comportamiento"] for n in ("Apertura de programa", "Cierre de programa")} == {"marcador"}
    assert por["Apertura de programa"]["duracion_defecto_s"] == 30
    assert all(f["comportamiento"] == "biblioteca" or f["kind"] is None for f in filas)


# --- no cambia lo que suena ni lo que se ve -------------------------------------------------------------------------------
def test_celdas_identicas_tras_migrar_a_v14(tmp_path):
    v10.crear(tmp_path / "v10.db")
    h = sdk.Host(str(tmp_path / "v10.db"))                              # abre y migra v10 → última
    estaciones.register_all(h)
    assert db.version(h.db) >= 14
    base = json.loads((DATOS / "celdas_v10.json").read_text(encoding="utf-8"))
    despues = v10.celdas(h)
    assert len(base) == len(despues) == 336 and [(a, b) for a, b in zip(base, despues) if a != b] == []
    h.db.close()


def test_geometria_sin_momentos_identica_a_la_linea_base_v13(v13_db):
    base = json.loads((DATOS / "geometria_v13.json").read_text(encoding="utf-8"))
    h = sdk.Host(str(v13_db))                                           # migra v13 → v14: los espacios quedan sin momento
    estaciones.register_all(h)
    despues = v13.geometrias(h)
    assert set(despues) == set(base) == {"Reloj Rock Uno", "Reloj Acústico"}
    for nombre, geo in despues.items():
        nueva = json.loads(json.dumps(geo))
        for c in nueva["cunas"]:
            assert (c.pop("momento"), c.pop("protegido")) == ("", False)    # claves nuevas
        assert nueva == base[nombre], nombre
    # con el diccionario de momentos pasado pero sin asignar a ningún espacio, lo mismo
    reg = h.entities
    moms = {m["id"]: m for m in parrilla.todas(reg, "momento", include_archived=True)}
    cats = {c["id"]: c for c in parrilla.todas(reg, "categoria", include_archived=True)}
    r = parrilla.todas(reg, "reloj")[0]
    de = parrilla.geometria_reloj(r["nombre"], parrilla.todas(reg, "reloj_slot", where={"reloj_id": r["id"]}), cats, moms)
    assert de == despues[r["nombre"]]
    h.db.close()


def test_bloques_y_resumen_sin_cambios_con_momentos(host):
    r, (a, b) = reloj_con(host, "Tanda", "Cuña protegida")
    antes = run(host, "reloj.crear", nombre="Reloj Dos")
    run(host, "slot.crear", reloj_id=antes, tipo="tanda", duracion_obj_s=180)
    run(host, "slot.crear", reloj_id=antes, tipo="jingle", duracion_obj_s=30)
    assert parrilla.resumen_reloj(host, r)["planeado_s"] == parrilla.resumen_reloj(host, antes)["planeado_s"] == 210


# --- comandos y reglas ------------------------------------------------------------------------------------------------------
def test_comandos_de_momento_son_de_datos(host):
    nombres = [n for n in host.commands if n.startswith("momento.")]
    assert sorted(nombres) == ["momento.archivar", "momento.crear", "momento.editar", "momento.restaurar"]
    assert all(host.command_risk[n] == "datos" for n in nombres) and host.command_risk["parrilla.color"] == "datos"


def test_crear_editar_archivar_restaurar(host):
    m = run(host, "momento.crear", nombre="Concurso de la tarde", comportamiento="nota", color="salvia", duracion_defecto_s="2:00")
    f = host.entities.get("momento", m)
    assert (f["comportamiento"], f["kind"], f["color"], f["duracion_defecto_s"], f["protegido"]) == ("nota", None, "salvia", 120, 0)
    run(host, "momento.editar", id=m, nombre="Concurso", descripcion="Llamada al aire", color=None, protegido=True,
        duracion_defecto_s=90)
    f = host.entities.get("momento", m)
    assert (f["nombre"], f["color"], f["protegido"], f["duracion_defecto_s"]) == ("Concurso", None, 1, 90)
    run(host, "momento.archivar", id=m)
    assert host.entities.get("momento", m)["archived"] == 1
    assert "Archivados" in host.state["parrilla.listo"] or host.state["parrilla.listo"].startswith("Momento «Concurso» archivado")
    run(host, "momento.restaurar", id=m)
    assert host.entities.get("momento", m)["archived"] == 0


@pytest.mark.parametrize("args, texto", [
    ({"nombre": "Tanda", "comportamiento": "hueco"}, "ya hay un momento llamado «Tanda»"),
    ({"nombre": "TANDA", "comportamiento": "hueco"}, "ya hay un momento"),
    ({"nombre": "mencion", "comportamiento": "nota"}, "ya hay un momento llamado «Mención»"),     # sin importar tildes
    ({"nombre": "  ", "comportamiento": "nota"}, "falta «nombre»"),
    ({"comportamiento": "nota"}, "falta «nombre»"),
    ({"nombre": "Música", "comportamiento": "nota"}, "«Música» no es un momento"),
    ({"nombre": "MUSICA", "comportamiento": "nota"}, "no es un momento"),
    ({"nombre": "(algo)", "comportamiento": "nota"}, "no puede empezar con «(»"),
    ({"nombre": "X" * 81, "comportamiento": "nota"}, "hasta 80 caracteres"),
    ({"nombre": "Nuevo", "comportamiento": "nota", "color": "fucsia"}, "elige un color de la paleta"),
    ({"nombre": "Nuevo", "comportamiento": "tanda"}, "el comportamiento debe ser"),
    ({"nombre": "Nuevo"}, "falta «comportamiento»"),
    ({"nombre": "Nuevo", "comportamiento": "biblioteca"}, "elige el tipo de pieza"),
    ({"nombre": "Nuevo", "comportamiento": "biblioteca", "kind": "music"}, "elige un tipo de pieza de la lista"),
    ({"nombre": "Nuevo", "comportamiento": "nota", "kind": "spot"}, "solo una pieza de la biblioteca lleva tipo de pieza"),
    ({"nombre": "Nuevo", "comportamiento": "hueco", "protegido": True}, "un hueco comercial no puede ser protegido"),
    ({"nombre": "Nuevo", "comportamiento": "nota", "protegido": "quizás"}, "«protegido» es sí o no"),
    ({"nombre": "Nuevo", "comportamiento": "nota", "duracion_defecto_s": 0}, "duración"),
    ({"nombre": "Nuevo", "comportamiento": "nota", "duracion_defecto_s": 1801}, "duración"),
    ({"nombre": "Nuevo", "comportamiento": "nota", "duracion_defecto_s": "abc"}, "duración"),
    ({"nombre": "Nuevo", "comportamiento": "nota", "descripcion": "x" * 2001}, "descripción"),
    ({"nombre": "Nuevo", "comportamiento": "nota", "sistema": 1}, "no tiene el campo"),
])
def test_validaciones_de_crear(host, args, texto):
    mensaje = err(host, "momento.crear", **args)
    assert texto in mensaje and "sqlite" not in mensaje.lower() and "500" not in mensaje


def test_nombre_repetido_incluso_contra_archivados(host):
    m = run(host, "momento.crear", nombre="Sorteo", comportamiento="nota")
    run(host, "momento.archivar", id=m)
    assert "archivado" in err(host, "momento.crear", nombre="sorteo", comportamiento="nota")
    otro = run(host, "momento.crear", nombre="Otro", comportamiento="nota")
    assert "ya hay un momento llamado «Sorteo»" in err(host, "momento.editar", id=otro, nombre="SORTEO")
    run(host, "momento.editar", id=otro, nombre="OTRO")                 # cambiarse a sí mismo (mayúsculas) sí se puede


def test_editar_cambia_el_comportamiento_si_nadie_lo_usa(host):
    m = run(host, "momento.crear", nombre="Aviso", comportamiento="biblioteca", kind="spot", protegido=True)
    run(host, "momento.editar", id=m, comportamiento="hueco")           # deja de ser pieza: sin tipo y sin protección
    f = host.entities.get("momento", m)
    assert (f["comportamiento"], f["kind"], f["protegido"]) == ("hueco", None, 0)
    assert "elige el tipo de pieza" in err(host, "momento.editar", id=m, comportamiento="biblioteca")
    run(host, "momento.editar", id=m, comportamiento="biblioteca", kind="voice")
    assert err(host, "momento.editar", id=m, protegido=True, comportamiento="hueco", kind=None).startswith("un hueco")


@pytest.mark.parametrize("comp, kind, tipo", [
    ("hueco", None, "tanda"), ("nota", None, "mencion"), ("marcador", None, "mencion"),
    ("biblioteca", "pisador", "pisador"), ("biblioteca", "separador", "separador"), ("biblioteca", "jingle", "jingle"),
    ("biblioteca", "spot", "jingle"), ("biblioteca", "voice", "jingle"), ("biblioteca", "effect", "jingle"),
    ("biblioteca", "other", "jingle")])
def test_tipo_de(comp, kind, tipo):
    assert momentos.tipo_de({"comportamiento": comp, "kind": kind}) == tipo
    assert momentos.tipo_de({"comportamiento": comp, "kind": kind}) in parrilla.TIPOS


# --- espacios con momento ------------------------------------------------------------------------------------------------
def test_espacio_con_momento_deriva_tipo_y_duracion(host):
    r = run(host, "reloj.crear", nombre="Reloj Rock Uno")
    cuña = por_nombre(host, "Cuña protegida")
    s = run(host, "slot.crear", reloj_id=r, momento_id=cuña["id"])
    f = host.entities.get("reloj_slot", s)
    assert (f["momento_id"], f["tipo"], f["duracion_obj_s"]) == (cuña["id"], "jingle", 30)
    s2 = run(host, "slot.crear", reloj_id=r, momento_id=por_nombre(host, "Tanda")["id"], duracion_obj_s="2:30")
    assert host.entities.get("reloj_slot", s2)["duracion_obj_s"] == 150
    s3 = run(host, "slot.crear", reloj_id=r, momento_id=por_nombre(host, "Apertura de programa")["id"], tipo="mencion")
    assert host.entities.get("reloj_slot", s3)["tipo"] == "mencion"
    for m in parrilla.todas(host.entities, "momento"):                  # coherencia: tipo == tipo_de(momento) siempre
        sl = host.entities.get("reloj_slot", run(host, "slot.crear", reloj_id=r, momento_id=m["id"]))
        assert sl["tipo"] == momentos.tipo_de(m)


def test_espacio_con_momento_reglas(host):
    r = run(host, "reloj.crear", nombre="Reloj Rock Uno")
    tanda, cuña = por_nombre(host, "Tanda"), por_nombre(host, "Cuña protegida")
    assert "el tipo no corresponde al momento «Tanda»" in err(host, "slot.crear", reloj_id=r, momento_id=tanda["id"], tipo="musica")
    cat = run(host, "categoria.crear", nombre="Rock de los 80")
    assert err(host, "slot.crear", reloj_id=r, momento_id=tanda["id"], categoria_id=cat) == \
        "solo la música lleva categoría: quítala primero"
    assert err(host, "slot.crear", reloj_id=r, momento_id=99999) == "elige un momento activo"
    run(host, "momento.archivar", id=cuña["id"])
    assert err(host, "slot.crear", reloj_id=r, momento_id=cuña["id"]) == "elige un momento activo"
    assert err(host, "slot.crear", reloj_id=r) == "elige el momento o el tipo"
    assert err(host, "slot.crear", reloj_id=r, tipo="musica") == "falta «duración»"
    sin_dur = run(host, "momento.crear", nombre="Sin duración", comportamiento="nota")
    assert err(host, "slot.crear", reloj_id=r, momento_id=sin_dur) == "falta «duración»"
    s = run(host, "slot.crear", reloj_id=r, tipo="musica", categoria_id=cat, duracion_obj_s=200)     # sin momento: como hoy
    assert host.entities.get("reloj_slot", s)["momento_id"] is None


def test_editar_espacio_cambia_o_quita_el_momento(host):
    r, (s,) = reloj_con(host, "Tanda")
    nota = por_nombre(host, "Mención")
    run(host, "slot.editar", id=s, momento_id=nota["id"])
    f = host.entities.get("reloj_slot", s)
    assert (f["tipo"], f["momento_id"], f["duracion_obj_s"]) == ("mencion", nota["id"], 180)         # la duración no cambia sola
    assert "no corresponde al momento" in err(host, "slot.editar", id=s, tipo="tanda")                # incoherente con el momento
    run(host, "slot.editar", id=s, momento_id=None)                                                    # quitar: conserva el tipo
    f = host.entities.get("reloj_slot", s)
    assert (f["tipo"], f["momento_id"]) == ("mencion", None)
    run(host, "slot.editar", id=s, tipo="musica")
    assert host.entities.get("reloj_slot", s)["tipo"] == "musica"


def test_archivar_momento_en_uso_dice_donde(host):
    r, _ = reloj_con(host, "Cuña protegida", "Cuña protegida")
    r2 = run(host, "reloj.crear", nombre="Reloj Tarde")
    cuña = por_nombre(host, "Cuña protegida")
    run(host, "slot.crear", reloj_id=r2, momento_id=cuña["id"])
    esperado = "«Cuña protegida» está en 3 espacios de relojes («Reloj Rock Uno», «Reloj Tarde»). Cámbialo o quítalo primero."
    assert err(host, "momento.archivar", id=cuña["id"]) == esperado
    assert host.state["parrilla.aviso"] == f"No se pudo archivar: {esperado[:-1]}."
    assert host.entities.get("momento", cuña["id"])["archived"] == 0
    assert parrilla.mensaje_en_uso(host.entities, "momento", cuña) == esperado
    libre = por_nombre(host, "Hora y clima")                           # sin uso: se archiva y se restaura
    run(host, "momento.archivar", id=libre["id"])
    run(host, "momento.restaurar", id=libre["id"])
    assert host.entities.get("momento", libre["id"])["archived"] == 0


def test_un_espacio_archivado_no_cuenta_como_uso(host):
    r, (s,) = reloj_con(host, "Hora y clima")
    m = por_nombre(host, "Hora y clima")
    assert "1 espacio de relojes («Reloj Rock Uno»)" in err(host, "momento.archivar", id=m["id"])
    run(host, "slot.archivar", id=s)
    run(host, "momento.archivar", id=m["id"])
    assert "su momento está archivado: restáuralo primero" in err(host, "slot.restaurar", id=s)
    run(host, "momento.restaurar", id=m["id"])
    run(host, "slot.restaurar", id=s)
    assert host.entities.get("reloj_slot", s)["archived"] == 0


def test_cambios_bloqueados_con_uso(host):
    r, (s,) = reloj_con(host, "Cuña protegida")
    m = por_nombre(host, "Cuña protegida")
    uso = "«Cuña protegida» está en 1 espacio de relojes («Reloj Rock Uno»). Cámbialo o quítalo primero."
    assert err(host, "momento.editar", id=m["id"], comportamiento="nota", kind=None) == \
        f"no se puede cambiar su comportamiento ni su tipo de pieza. {uso}"
    assert uso in err(host, "momento.editar", id=m["id"], kind="voice")
    assert uso in err(host, "momento.editar", id=m["id"], comportamiento="hueco")
    run(host, "momento.editar", id=m["id"], comportamiento="biblioteca", kind="spot")               # sin cambio real: pasa
    run(host, "momento.editar", id=m["id"], nombre="Cuña blindada", descripcion="Se emite siempre", color="grafito",
        duracion_defecto_s=45, protegido=False)
    f = host.entities.get("momento", m["id"])
    assert (f["nombre"], f["color"], f["duracion_defecto_s"], f["protegido"]) == ("Cuña blindada", "grafito", 45, 0)
    assert host.entities.get("reloj_slot", s)["tipo"] == "jingle"                                    # el espacio sigue coherente


# --- geometría con momento ------------------------------------------------------------------------------------------------
def test_geometria_con_momento(host):
    r, (a, b) = reloj_con(host, "Cuña protegida", "Tanda")
    run(host, "slot.crear", reloj_id=r, tipo="musica", duracion_obj_s=200)
    run(host, "momento.editar", id=por_nombre(host, "Tanda")["id"], color=None)
    reg = host.entities
    moms = {m["id"]: m for m in parrilla.todas(reg, "momento", include_archived=True)}
    g = parrilla.geometria_reloj("R", parrilla.todas(reg, "reloj_slot", where={"reloj_id": r}), {}, moms)
    cuña, tanda, musica = g["cunas"]
    assert (cuña["tipo_nombre"], cuña["momento"], cuña["protegido"]) == ("Cuña protegida", "Cuña protegida", True)
    assert cuña["color"] == paleta.hex_de("terracota") and cuña["tipo"] == "jingle"
    assert (tanda["tipo_nombre"], tanda["protegido"], tanda["color"]) == ("Tanda", False, paleta.hex_efectivo(None, por_nombre(host, "Tanda")["id"]))
    assert (musica["tipo_nombre"], musica["momento"], musica["protegido"], musica["color"]) == \
        ("Música", "", False, paleta.hex_de(parrilla.COLOR_TIPO["musica"]))
    sin = parrilla.geometria_reloj("R", parrilla.todas(reg, "reloj_slot", where={"reloj_id": r}), {})   # sin `momentos`: respaldo por tipo
    assert [c["tipo_nombre"] for c in sin["cunas"]] == ["Jingle", "Tanda", "Música"] and not any(c["protegido"] for c in sin["cunas"])


def test_geometria_de_un_momento_archivado_en_uso_sigue_viva(host):
    r, (s,) = reloj_con(host, "Autopromoción")
    host.db.execute("UPDATE momento SET archived = 1 WHERE nombre = 'Autopromoción'")     # datos heredados: archivado con uso
    moms = {m["id"]: m for m in parrilla.todas(host.entities, "momento", include_archived=True)}
    g = parrilla.geometria_reloj("R", parrilla.todas(host.entities, "reloj_slot", where={"reloj_id": r}), {}, moms)
    assert g["cunas"][0]["tipo_nombre"] == "Autopromoción" and g["cunas"][0]["color"] == paleta.hex_de("durazno")


# --- panel -----------------------------------------------------------------------------------------------------------------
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


def _textos(nodos):
    return [n.get("text", "") for n in nodos if n["t"] == "label"]


def _form(nodos):
    return next(n for n in nodos if n["t"] == "form")


def _campo(form, key):
    return next(c for c in form["fields"] if c["key"] == key)


def test_panel_momentos_con_14_con_0_y_con_uno_archivado_en_uso(host):
    tree = host.draw_editor("programacion.parrilla")
    nodos = _tab(tree, "Momentos")
    tabla_ = next(n for n in nodos if n["t"] == "table")
    assert tabla_["columns"] == ["Color", "Momento", "Comportamiento", "Duración", "Protegido", "Acciones"]
    assert len(tabla_["rows"]) == 14 and "14 momentos" in _textos(nodos)
    fila = next(r for r in tabla_["rows"] if r[1] == "Cuña protegida")
    assert fila[0] == {"swatch": paleta.hex_de("terracota"), "text": "Terracota"} and fila[2] == "Pieza de la biblioteca · Cuña"
    assert (fila[3], fila[4]) == ("0:30", "Sí")
    assert "Nuevo momento" in [n.get("label") for n in nodos if n["t"] == "button"]
    r, (s,) = reloj_con(host, "Autopromoción")                          # uno archivado con uso (datos heredados)
    host.db.execute("UPDATE momento SET archived = 1 WHERE nombre = 'Autopromoción'")
    run(host, "parrilla.abrir", id=r)
    assert any(n["t"] == "custom" and n["component"] == "reloj" for n in _tab(host.draw_editor("programacion.parrilla"), "Relojes"))
    run(host, "parrilla.archivados", entidad="momento", ver=True)
    nodos = _tab(host.draw_editor("programacion.parrilla"), "Momentos")
    assert [r_[1] for r_ in next(n for n in nodos if n["t"] == "table")["rows"]] == ["Autopromoción"]
    host.db.execute("DELETE FROM reloj_slot")
    host.db.execute("DELETE FROM momento")                              # 0 momentos
    nodos = _tab(host.draw_editor("programacion.parrilla"), "Momentos")
    assert "No hay momentos archivados." in _textos(nodos)
    run(host, "parrilla.archivados", entidad="momento", ver=False)
    nodos = _tab(host.draw_editor("programacion.parrilla"), "Momentos")
    assert any(t.startswith("Aún no hay momentos. Crea el primero con «Nuevo momento»") for t in _textos(nodos))
    assert not any(n["t"] == "table" for n in nodos)


def test_panel_error_de_lectura_sin_texto_tecnico(host, monkeypatch):
    def rota(ctx):
        raise RuntimeError("boom con detalles internos")
    monkeypatch.setattr("leonradio_core.estaciones.programacion.panel_parrilla._leer", rota)
    tree = host.draw_editor("programacion.parrilla")
    textos = _textos(list(_walk(tree)))
    assert any(t.startswith("No se pudo cargar la parrilla") for t in textos) and not any("boom" in t for t in textos)


def test_panel_crear_un_momento_con_formulario_y_muestras(host):
    run(host, "parrilla.ver", entidad="momento")
    nodos = _tab(host.draw_editor("programacion.parrilla"), "Momentos")
    form = _form(nodos)
    assert [c["key"] for c in form["fields"]] == ["nombre", "descripcion", "comportamiento", "duracion_defecto_s", "protegido"]
    assert _campo(form, "comportamiento")["value"] == "(elige el comportamiento)"
    assert any("Sin datos personales" in c["placeholder"] for c in form["fields"] if c["key"] == "descripcion")
    muestras = next(n for n in nodos if n["t"] == "custom" and n["component"] == "muestras")
    assert muestras["props"]["command"] == "parrilla.color" and len(muestras["props"]["colores"]) == len(paleta.CLAVES)
    run(host, "parrilla.campo", nombre="Cuña del patrocinador")
    assert "falta «comportamiento»" in err(host, "parrilla.guardar")
    assert host.state["parrilla.aviso"] == "No se guardó: falta «comportamiento»."
    run(host, "parrilla.campo", comportamiento="Pieza de la biblioteca")
    form = _form(_tab(host.draw_editor("programacion.parrilla"), "Momentos"))
    assert _campo(form, "kind")["value"] == "(elige el tipo de pieza)"                # aparece solo con «Pieza de la biblioteca»
    assert "elige el tipo de pieza" in err(host, "parrilla.guardar")
    run(host, "parrilla.campo", kind="Cuña", duracion_defecto_s="0:20", protegido="Sí, posición garantizada")
    run(host, "parrilla.color", clave="rosa-viejo")
    nuevo = run(host, "parrilla.guardar")
    f = host.entities.get("momento", nuevo)
    assert (f["nombre"], f["comportamiento"], f["kind"], f["duracion_defecto_s"], f["protegido"], f["color"]) == \
        ("Cuña del patrocinador", "biblioteca", "spot", 20, 1, "rosa-viejo")
    assert host.state["parrilla.listo"] == "Momento «Cuña del patrocinador» creado."
    nodos = _tab(host.draw_editor("programacion.parrilla"), "Momentos")             # queda abierto para editar
    assert _campo(_form(nodos), "protegido")["value"] == "Sí, posición garantizada"
    assert err(host, "parrilla.color", clave="fucsia") == "elige un color de la paleta"
    assert host.state["parrilla.aviso"].startswith("No se guardó: elige un color")
    run(host, "parrilla.color", clave="")
    assert host.entities.get("momento", nuevo)["color"] is None


def test_panel_ya_lo_usa_otro_momento(host):
    run(host, "parrilla.ver", entidad="momento")
    run(host, "parrilla.color", clave="terracota")
    textos = _textos(_tab(host.draw_editor("programacion.parrilla"), "Momentos"))
    assert any(t.startswith("Ya lo usa «Cuña protegida»") for t in textos)


def test_panel_hueco_no_ofrece_protegido(host):
    run(host, "parrilla.ver", entidad="momento", id=por_nombre(host, "Tanda")["id"])
    form = _form(_tab(host.draw_editor("programacion.parrilla"), "Momentos"))
    assert "protegido" not in [c["key"] for c in form["fields"]] and "kind" not in [c["key"] for c in form["fields"]]


def test_panel_cambiar_comportamiento_de_un_momento_libre(host):
    m = run(host, "momento.crear", nombre="Aviso", comportamiento="nota")
    run(host, "parrilla.ver", entidad="momento", id=m)
    run(host, "parrilla.campo", comportamiento="Pieza de la biblioteca")
    assert host.entities.get("momento", m)["kind"] == "other"
    run(host, "parrilla.campo", kind="Voces")
    run(host, "parrilla.campo", comportamiento="Marcador")
    f = host.entities.get("momento", m)
    assert (f["comportamiento"], f["kind"]) == ("marcador", None)


def test_panel_archivar_en_uso_muestra_el_detalle(host):
    r, _ = reloj_con(host, "Cuña protegida")
    cuña = por_nombre(host, "Cuña protegida")
    run(host, "parrilla.ver", entidad="momento", id=cuña["id"], archivar=True)
    nodos = _tab(host.draw_editor("programacion.parrilla"), "Momentos")
    textos = _textos(nodos)
    assert "No se puede archivar todavía" in textos and any("«Reloj Rock Uno»" in t for t in textos)
    assert not any(n["t"] == "button" and n.get("label") == "Archivar" for n in nodos)
    libre = por_nombre(host, "Hora y clima")
    run(host, "parrilla.ver", entidad="momento", id=libre["id"], archivar=True)
    nodos = _tab(host.draw_editor("programacion.parrilla"), "Momentos")
    assert any(t.startswith("¿Archivar Momento «Hora y clima»?") for t in _textos(nodos))
    run(host, "momento.archivar", id=libre["id"])
    assert host.state["parrilla.listo"] == "Momento «Hora y clima» archivado. Puedes restaurarlo desde «Archivados»."


def test_panel_selector_momento_en_el_espacio(host):
    r = run(host, "reloj.crear", nombre="Reloj Rock Uno")
    legado = run(host, "slot.crear", reloj_id=r, tipo="jingle", duracion_obj_s=15)         # espacio antiguo, sin momento
    run(host, "parrilla.abrir", id=r)
    run(host, "parrilla.ver", entidad="slot")
    form = _form(_tab(host.draw_editor("programacion.parrilla"), "Relojes"))
    sel = _campo(form, "momento")
    assert sel["label"] == "Momento" and sel["value"] == "(elige el momento)"
    assert sel["options"][:3] == ["(elige el momento)", "Música", "Apertura de programa"] and len(sel["options"]) == 2 + 14
    assert "Tipo" not in [c["label"] for c in form["fields"]]
    run(host, "parrilla.campo", momento="Cuña protegida")
    assert "Vacío = lo típico del momento (0:30)" in _campo(_form(_tab(host.draw_editor("programacion.parrilla"), "Relojes")),
                                                          "duracion_obj_s")["placeholder"]
    nuevo = run(host, "parrilla.guardar")
    f = host.entities.get("reloj_slot", nuevo)
    assert (f["momento_id"], f["duracion_obj_s"], f["tipo"]) == (por_nombre(host, "Cuña protegida")["id"], 30, "jingle")
    # tabla de espacios y leyenda: el nombre del momento y «protegido»
    nodos = _tab(host.draw_editor("programacion.parrilla"), "Relojes")
    filas = next(n for n in nodos if n["t"] == "table" and n["columns"][0] == "N.º")["rows"]
    assert [fila[1] for fila in filas] == ["Jingle", "Cuña protegida · protegido"]
    reloj = next(n for n in nodos if n["t"] == "custom" and n["component"] == "reloj")["props"]
    assert [(c["tipo_nombre"], c["protegido"]) for c in reloj["cunas"]] == [("Jingle", False), ("Cuña protegida", True)]
    # el espacio antiguo sigue mostrando su tipo y no cambia hasta que alguien lo toque
    run(host, "parrilla.ver", entidad="slot", id=legado)
    assert _campo(_form(_tab(host.draw_editor("programacion.parrilla"), "Relojes")), "momento")["value"] == "Jingle"
    assert host.entities.get("reloj_slot", legado)["momento_id"] is None
    # elegir «Música» o un momento en un espacio existente
    run(host, "parrilla.campo", momento="Tanda")
    f = host.entities.get("reloj_slot", legado)
    assert (f["momento_id"], f["tipo"], f["duracion_obj_s"]) == (por_nombre(host, "Tanda")["id"], "tanda", 15)
    run(host, "parrilla.campo", momento="Música")
    f = host.entities.get("reloj_slot", legado)
    assert (f["momento_id"], f["tipo"]) == (None, "musica")
    assert "elige un momento de la lista" in err(host, "parrilla.campo", momento="Inventado")


def test_panel_espacio_con_momento_archivado_conserva_su_etiqueta(host):
    r, (s,) = reloj_con(host, "Jingle")
    run(host, "slot.archivar", id=s)
    run(host, "momento.archivar", id=por_nombre(host, "Jingle")["id"])
    run(host, "parrilla.abrir", id=r)
    run(host, "parrilla.archivados", entidad="slot", ver=True)
    nodos = _tab(host.draw_editor("programacion.parrilla"), "Relojes")
    filas = next(n for n in nodos if n["t"] == "table" and n["columns"][0] == "N.º")["rows"]
    assert filas[0][1] == "Jingle"
    run(host, "parrilla.ver", entidad="slot", id=s)
    assert _campo(_form(_tab(host.draw_editor("programacion.parrilla"), "Relojes")), "momento")["value"] == "Jingle (archivado)"


def test_del_formulario_del_espacio(host):
    reg = host.entities
    assert parrilla.del_formulario(reg, "slot", "momento", "Música") == {"tipo": "musica", "momento_id": None}
    assert parrilla.del_formulario(reg, "slot", "momento", "tanda") == {"momento_id": por_nombre(host, "Tanda")["id"]}
    assert parrilla.del_formulario(reg, "slot", "momento", "(elige el momento)") is None
    run(host, "momento.archivar", id=por_nombre(host, "Jingle")["id"])
    assert parrilla.del_formulario(reg, "slot", "momento", "Jingle") == {"tipo": "jingle", "momento_id": None}
    assert parrilla.del_formulario(reg, "momento", "comportamiento", "Marcador") == "marcador"
    assert parrilla.del_formulario(reg, "momento", "kind", "Cuña") == "spot"
    assert parrilla.del_formulario(reg, "momento", "protegido", "No") == 0


def test_declaracion_y_solo_agrega():
    texto = Path(migraciones.__file__).read_text(encoding="utf-8")
    cuerpo = texto[texto.index("def m14_momentos"):]
    assert "DROP TABLE" not in cuerpo and "DELETE FROM" not in cuerpo and "UPDATE reloj_slot" not in cuerpo
    assert entidades.MOMENTO in entidades.ALL and entidades.MOMENTO.owner == "programacion"


def test_solo_programacion_escribe_momentos(host):
    with pytest.raises(sdk.PermissionDenied):
        host.entities.writer("direccion").create("momento", {"nombre": "Intruso", "comportamiento": "nota"}, who="local")
