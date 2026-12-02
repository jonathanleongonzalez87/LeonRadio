"""A4d-2: fórmulas de programación musical y rankings Top N (migración 15). `tmp_path` o `:memory:`, datos inventados."""

import json
import sqlite3
import time
from pathlib import Path

import pytest

import v10_sintetica as v10
import v13_sintetica as v13
import v14_sintetica as v14
from leonradio_core import db, entities, estaciones, paleta, sdk
from leonradio_core.estaciones.programacion import entidades, formulas, migraciones, parrilla, rankings
from leonradio_core.estaciones.programacion.formulas import (avisos_reloj, categoria_del_espacio, expandir, posicion_top,
                                                              resolver_musica, vista_previa)

DATOS = Path(__file__).parent / "data"
VIEJAS = ("reloj", "reloj_slot", "parrilla", "parrilla_hora", "categoria", "semana", "daypart", "momento")
NUEVAS = ("formula", "formula_paso", "ranking", "ranking_item")


# --- funciones puras ------------------------------------------------------------------------------------------------------
A, B, X = 10, 20, 30


def slots(*tipos):
    """Espacios activos en orden: cada elemento es un tipo ('musica', 'jingle'…) o un par (tipo, categoria_id)."""
    out = []
    for n, t in enumerate(tipos, 1):
        tipo, cat = t if isinstance(t, tuple) else (t, None)
        out.append({"id": 100 + n, "orden": n, "tipo": tipo, "categoria_id": cat})
    return out


def patron(*pasos):
    return {"tipo": "patron", "pasos": [{"id": i, "orden": i, "categoria_id": c, "repeticiones": r} for i, (c, r) in enumerate(pasos, 1)]}


def top(tamano, sentido="regresivo", items=None):
    return {"tipo": "top", "sentido": sentido, "ranking": {"tamano": tamano, "items": items or {}}}


def cats(r, **kw):
    return [x["categoria_id"] for x in resolver_musica({"slots": r, "formula": kw.get("formula")}, kw.get("offset", 0))]


def test_uno_y_uno_alterna():
    assert cats(slots(*["musica"] * 6), formula=patron((A, 1), (B, 1))) == [A, B, A, B, A, B]


def test_dos_y_uno():
    assert cats(slots(*["musica"] * 6), formula=patron((A, 2), (B, 1))) == [A, A, B, A, A, B]


def test_un_solo_paso_y_sin_pasos():
    assert cats(slots(*["musica"] * 4), formula=patron((A, 1))) == [A] * 4
    assert cats(slots("musica", "musica"), formula=patron()) == [None, None]            # patrón vacío: nada que repartir


def test_el_espacio_manda_y_no_gasta_turno():
    r = slots("musica", ("musica", X), "musica", "musica")
    res = resolver_musica({"slots": r, "formula": patron((A, 1), (B, 1))})
    assert [(e["categoria_id"], e["origen"]) for e in res] == [(A, "formula"), (X, "espacio"), (B, "formula"), (A, "formula")]


def test_sin_formula_solo_la_categoria_propia():
    res = resolver_musica({"slots": slots("musica", ("musica", X)), "formula": None})
    assert [(e["categoria_id"], e["origen"]) for e in res] == [(None, None), (X, "espacio")]
    assert categoria_del_espacio({"slots": slots("musica", ("musica", X)), "formula": None}, 2) == X


def test_los_que_no_son_musica_no_cuentan_en_n():
    r = slots("jingle", "musica", "tanda", "musica", "mencion", "musica")
    rel = {"slots": r, "formula": patron((A, 1), (B, 1))}
    res = resolver_musica(rel)
    assert [e["n"] for e in res] == [1, 2, 3] and [e["slot_id"] for e in res] == [102, 104, 106]
    assert [categoria_del_espacio(rel, n) for n in (1, 2, 3)] == [A, B, A]


def test_orden_de_los_espacios_es_por_orden_y_id():
    desordenado = [{"id": 5, "orden": 2, "tipo": "musica", "categoria_id": None}, {"id": 9, "orden": 1, "tipo": "musica", "categoria_id": None}]
    assert [e["slot_id"] for e in resolver_musica({"slots": desordenado, "formula": patron((A, 1), (B, 1))})] == [9, 5]
    assert expandir([{"id": 2, "orden": 2, "categoria_id": B, "repeticiones": 2}, {"id": 1, "orden": 1, "categoria_id": A, "repeticiones": 1}]) == [A, B, B]


@pytest.mark.parametrize("n", [0, -1, 7, True, "1", 1.5])
def test_n_fuera_de_rango_es_value_error(n):
    rel = {"slots": slots(*["musica"] * 6), "formula": patron((A, 1))}
    with pytest.raises(ValueError):
        categoria_del_espacio(rel, n)
    with pytest.raises(ValueError):
        posicion_top(rel, n)


def test_n_sin_espacios_de_musica():
    with pytest.raises(ValueError, match="solo tiene 0 espacios de música"):
        categoria_del_espacio({"slots": slots("jingle"), "formula": patron((A, 1))}, 1)


def test_top_regresivo_y_progresivo():
    rel = lambda f: {"slots": slots("musica", "jingle", "musica", "musica"), "formula": f}       # noqa: E731
    assert [posicion_top(rel(top(5)), n) for n in (1, 2, 3)] == [5, 4, 3]
    assert [posicion_top(rel(top(5, "progresivo")), n) for n in (1, 2, 3)] == [1, 2, 3]


def test_top_con_mas_espacios_que_posiciones_no_repite_ni_rellena():
    rel = {"slots": slots(*["musica"] * 5), "formula": top(3, items={3: 77, 1: 88})}
    res = resolver_musica(rel)
    assert [(e["posicion"], e["pieza_id"], e["origen"]) for e in res] == \
        [(3, 77, "formula"), (2, None, "formula"), (1, 88, "formula"), (None, None, None), (None, None, None)]
    assert [e["categoria_id"] for e in res] == [None] * 5
    prog = resolver_musica({"slots": slots(*["musica"] * 4), "formula": top(2, "progresivo")})
    assert [e["posicion"] for e in prog] == [1, 2, None, None]


def test_top_espacio_propio_no_gasta_posicion_y_patron_no_da_posicion():
    rel = {"slots": slots("musica", ("musica", X), "musica"), "formula": top(5)}
    assert [posicion_top(rel, n) for n in (1, 2, 3)] == [5, None, 4]
    assert posicion_top({"slots": slots("musica"), "formula": patron((A, 1))}, 1) is None
    assert posicion_top({"slots": slots("musica"), "formula": None}, 1) is None


def test_offset_continua_el_patron_y_el_top():
    rel = {"slots": slots(*["musica"] * 4), "formula": patron((A, 2), (B, 1))}
    assert [x["categoria_id"] for x in resolver_musica(rel, offset=1)] == [A, B, A, A]
    assert [x["categoria_id"] for x in resolver_musica(rel)] == [A, A, B, A]                          # sin offset: de cero
    t = {"slots": slots(*["musica"] * 4), "formula": top(5)}
    assert [x["posicion"] for x in resolver_musica(t, offset=2)] == [3, 2, 1, None]
    for malo in (-1, True, "1", 1.0):
        with pytest.raises(ValueError):
            resolver_musica(t, offset=malo)


def test_vista_previa_patron_y_top():
    cs = {A: {"nombre": "Español"}, B: {"nombre": "Una categoría con un nombre larguísimo"}}
    assert vista_previa(patron((A, 1), (B, 1)), cs, 4) == "Español · Una categoría… · Español · Una categoría…"
    assert vista_previa(patron((A, 1), (99, 1)), cs, 2) == "Español · (categoría no disponible)"
    assert vista_previa(patron(), cs) == ""
    assert len(vista_previa(patron((A, 1)), cs).split(" · ")) == 12
    assert vista_previa(top(20), {}) == " · ".join(f"n.º {n}" for n in range(20, 8, -1))
    assert vista_previa(top(5, "progresivo"), {}, 3) == "n.º 1 · n.º 2 · n.º 3"
    assert vista_previa(top(10), {}) == " · ".join(f"n.º {n}" for n in range(10, 0, -1)) + \
        " — el ranking tiene 10 posiciones: de la 11.ª canción en adelante queda libre"


def test_avisos_reloj():
    ok = {"nombre": "F", "usable": True}
    assert avisos_reloj({"slots": [], "formula": None}, {}) == []
    assert avisos_reloj({"slots": slots("jingle"), "formula": patron((A, 1))}, ok) == \
        ["este reloj no tiene espacios de música: la fórmula no se usa"]
    assert avisos_reloj({"slots": slots(("musica", X)), "formula": patron((A, 1))}, ok) == \
        ["todos los espacios de música tienen categoría propia: la fórmula no se usa"]
    assert avisos_reloj({"slots": slots("musica"), "formula": None}, {"nombre": "F", "usable": False})[0].startswith("la fórmula «F» no se puede usar")
    rel = {"slots": slots(*["musica"] * 8), "formula": top(5, items={1: 1, 2: 2})}
    assert avisos_reloj(rel, ok) == ["solo se cubren 5 de 8 espacios con el Top 5: los demás quedan sin pieza fijada",
                                     "el ranking tiene 3 posiciones sin pieza"]
    corto = {"slots": slots(*["musica"] * 3), "formula": top(5, items={n: n for n in range(1, 6)})}
    assert avisos_reloj(corto, ok) == ["solo se cubren 3 de 5 posiciones del Top 5: el reloj tiene pocos espacios de música"]
    assert avisos_reloj({"slots": slots("musica"), "formula": patron((A, 1))}, ok) == []


# --- migración 15 desde una base v14 ----------------------------------------------------------------------------------------
def tabla(conn, t, sin=()):
    cols = [r["name"] for r in conn.execute(f"PRAGMA table_info({t})") if r["name"] not in sin]
    return [tuple(r) for r in conn.execute(f"SELECT {', '.join(cols)} FROM {t} ORDER BY id")]


@pytest.fixture
def v14_db(tmp_path):
    v14.crear(tmp_path / "v14.db").close()
    return tmp_path / "v14.db"


def test_base_v14_sintetica(v14_db):
    c = sqlite3.connect(str(v14_db))
    assert c.execute("PRAGMA user_version").fetchone()[0] == 14
    cuenta = lambda t: c.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]  # noqa: E731
    assert (cuenta("reloj"), cuenta("reloj_slot"), cuenta("semana"), cuenta("parrilla")) == (2, 12, 2, 100)
    assert "momento" in {r[0] for r in c.execute("SELECT name FROM sqlite_master")} and "formula" not in {r[0] for r in c.execute("SELECT name FROM sqlite_master")}
    c.close()


def test_m15_desde_v14_solo_agrega(v14_db):
    viejo = sqlite3.connect(str(v14_db))
    viejo.row_factory = sqlite3.Row
    antes = {t: tabla(viejo, t) for t in VIEJAS}
    viejo.close()
    conn = db.connect(v14_db)
    assert db.version(conn) == len(db.MIGRATIONS) >= 15
    for t in NUEVAS:                                                    # vacías: no se siembra nada
        assert conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] == 0, t
    assert conn.execute("SELECT COUNT(*) FROM reloj WHERE formula_id IS NULL").fetchone()[0] == 2
    for t in VIEJAS:                                                    # fila por fila, columnas anteriores
        assert tabla(conn, t, sin=("formula_id",)) == antes[t], t
    idx = {r["name"] for r in conn.execute("PRAGMA index_list(reloj)")}
    assert "idx_reloj_formula" in idx
    for e in (entidades.FORMULA, entidades.FORMULA_PASO, entidades.RANKING, entidades.RANKING_ITEM, entidades.RELOJ):
        assert entities.check_declaration(conn, e) == [], e.name
    conn.close()


def test_m15_es_idempotente(v14_db):
    conn = db.connect(v14_db)
    antes = {t: tabla(conn, t) for t in (*VIEJAS, *NUEVAS)}
    migraciones.m15_formulas(conn)
    migraciones.m15_formulas(conn)
    assert {t: tabla(conn, t) for t in (*VIEJAS, *NUEVAS)} == antes
    assert [r["name"] for r in conn.execute("PRAGMA table_info(reloj)")].count("formula_id") == 1
    conn.close()


def test_m15_que_falla_deja_v14(v14_db, monkeypatch):
    def m15_rota(conn):
        migraciones.m15_formulas(conn)
        raise RuntimeError("falla a medias")
    monkeypatch.setattr(db, "MIGRATIONS", [*db.MIGRATIONS[:14], m15_rota])
    with pytest.raises(RuntimeError):
        db.connect(v14_db)
    viejo = sqlite3.connect(str(v14_db))
    assert viejo.execute("PRAGMA user_version").fetchone()[0] == 14
    assert "formula" not in {r[0] for r in viejo.execute("SELECT name FROM sqlite_master")}
    assert "formula_id" not in {r[1] for r in viejo.execute("PRAGMA table_info(reloj)")}
    viejo.close()


def test_m15_solo_agrega_en_el_codigo():
    texto = Path(migraciones.__file__).read_text(encoding="utf-8")
    cuerpo = texto[texto.index("def m15_formulas"):]
    assert "DROP TABLE" not in cuerpo and "DELETE FROM" not in cuerpo and "UPDATE " not in cuerpo and "INSERT" not in cuerpo
    assert all(e.owner == "programacion" for e in (entidades.FORMULA, entidades.RANKING, entidades.FORMULA_PASO, entidades.RANKING_ITEM))


def test_geometria_sin_formula_identica_a_la_linea_base_v13(v14_db):
    base = json.loads((DATOS / "geometria_v13.json").read_text(encoding="utf-8"))
    h = sdk.Host(str(v14_db))                                           # v14 → v15
    estaciones.register_all(h)
    despues = v13.geometrias(h)
    for nombre, geo in despues.items():
        nueva = json.loads(json.dumps(geo))
        for c in nueva["cunas"]:
            assert (c.pop("momento"), c.pop("protegido")) == ("", False)
            assert "origen" not in c and "posicion" not in c           # sin `musica` no se agrega nada
        assert nueva == base[nombre], nombre
    h.db.close()


def test_celdas_identicas_tras_migrar_a_v15(tmp_path):
    v10.crear(tmp_path / "v10.db")
    h = sdk.Host(str(tmp_path / "v10.db"))
    estaciones.register_all(h)
    assert db.version(h.db) == len(db.MIGRATIONS) >= 15
    base = json.loads((DATOS / "celdas_v10.json").read_text(encoding="utf-8"))
    despues = v10.celdas(h)
    assert len(base) == len(despues) == 336 and [(a, b) for a, b in zip(base, despues) if a != b] == []
    h.db.close()


# --- comandos y reglas ------------------------------------------------------------------------------------------------------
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


def musica(host, n, titulo="Canción", artista="Artista", **kw):
    """Inserta `n` canciones sintéticas con ruta (para vigilar que nunca salga)."""
    ids = []
    for i in range(n):
        cur = host.db.execute("INSERT INTO assets (path, kind, title, artist, year, status) VALUES (?,?,?,?,?,?)",
                              (f"C:\\Música\\privada\\{titulo}{i}.mp3", kw.get("kind", "music"), f"{titulo} {i}",
                               f"{artista} {i % 3}", 1980 + i % 40, kw.get("status", "active")))
        ids.append(cur.lastrowid)
    return ids


def cat(host, nombre, **crit):
    return run(host, "categoria.crear", nombre=nombre, criterios=[{"dimension": "decada", "valor": v} for v in crit.get("decadas", [])])


def formula(host, nombre, *pasos, **kw):
    f = run(host, "formula.crear", nombre=nombre, tipo="patron", **kw)
    for c, r in pasos:
        run(host, "formula.paso_agregar", formula_id=f, categoria_id=c, repeticiones=r)
    return f


def reloj(host, nombre, *tipos, **kw):
    r = run(host, "reloj.crear", nombre=nombre, **kw)
    ids = []
    for t in tipos:
        tipo, c = t if isinstance(t, tuple) else (t, None)
        ids.append(run(host, "slot.crear", reloj_id=r, tipo=tipo, categoria_id=c, duracion_obj_s=200))
    return r, ids


def test_comandos_son_de_datos_y_la_busqueda_solo_lee(host):
    esperados = ["formula.crear", "formula.editar", "formula.archivar", "formula.restaurar", "formula.paso_agregar",
                 "formula.paso_quitar", "formula.paso_mover", "formula.paso_aplicar", "ranking.crear", "ranking.editar",
                 "ranking.archivar", "ranking.restaurar", "ranking.poner", "ranking.quitar", "ranking.mover"]
    assert all(host.command_risk[n] == "datos" for n in esperados)
    assert host.command_risk["ranking.buscar"] == "normal" and host.command_risk["formula.paso_campo"] == "normal"


def test_crear_editar_archivar_restaurar_formula_y_ranking(host):
    r = run(host, "ranking.crear", nombre="Top 10 de diciembre", tamano=10, vigente_desde="2026-12-01", vigente_hasta="2026-12-31")
    f = run(host, "formula.crear", nombre="Top 10 en cuenta regresiva", tipo="top", ranking_id=r, color="mostaza")
    fila = host.entities.get("formula", f)
    assert (fila["tipo"], fila["ranking_id"], fila["sentido"], fila["color"]) == ("top", r, "regresivo", "mostaza")
    assert host.entities.get("ranking", r)["tamano"] == 10
    run(host, "formula.editar", id=f, sentido="progresivo", descripcion="De 1 a 10")
    assert host.entities.get("formula", f)["sentido"] == "progresivo"
    run(host, "formula.archivar", id=f)
    assert host.state["parrilla.listo"] == "Fórmula «Top 10 en cuenta regresiva» archivada. Puedes restaurarla desde «Archivados»."
    run(host, "ranking.archivar", id=r)
    assert "su ranking está archivado" in err(host, "formula.restaurar", id=f)
    run(host, "ranking.restaurar", id=r)
    run(host, "formula.restaurar", id=f)
    assert host.entities.get("formula", f)["archived"] == 0


@pytest.mark.parametrize("args, texto", [
    ({"nombre": "1 y 1", "tipo": "patron"}, "ya hay una fórmula llamada «1 y 1»"),
    ({"nombre": "1 Y 1", "tipo": "patron"}, "ya hay una fórmula llamada"),
    ({"nombre": "  ", "tipo": "patron"}, "falta «nombre»"),
    ({"tipo": "patron"}, "falta «nombre»"),
    ({"nombre": "Otra"}, "falta «tipo»"),
    ({"nombre": "Otra", "tipo": "mezcla"}, "el tipo debe ser patrón de categorías o Top con ranking"),
    ({"nombre": "Otra", "tipo": "patron", "color": "fucsia"}, "elige un color de la paleta"),
    ({"nombre": "Otra", "tipo": "top"}, "una fórmula de Top necesita un ranking"),
    ({"nombre": "Otra", "tipo": "top", "ranking_id": 9999}, "elige un ranking activo"),
    ({"nombre": "(Otra)", "tipo": "patron"}, "no puede empezar con «(»"),
    ({"nombre": "X" * 81, "tipo": "patron"}, "hasta 80 caracteres"),
    ({"nombre": "Otra", "tipo": "patron", "sentido": "al revés"}, "el sentido debe ser"),
])
def test_formula_crear_400(host, args, texto):
    formula(host, "1 y 1")
    assert texto in err(host, "formula.crear", **args)


def test_formula_patron_con_ranking_es_400(host):
    r = run(host, "ranking.crear", nombre="Top 5", tamano=5)
    assert "solo una fórmula de Top lleva ranking" in err(host, "formula.crear", nombre="Rara", tipo="patron", ranking_id=r)


def test_nombre_repetido_incluso_contra_archivados_sin_tildes(host):
    f = formula(host, "Fórmula Ñandú")
    run(host, "formula.archivar", id=f)
    assert "(está archivada: restáurala desde «Archivados»)" in err(host, "formula.crear", nombre="formula ñandu", tipo="patron")
    ra = run(host, "ranking.crear", nombre="Otro", tamano=3)
    run(host, "ranking.archivar", id=ra)
    assert "ya hay un ranking llamado «Otro» (está archivado" in err(host, "ranking.crear", nombre="OTRO", tamano=3)


@pytest.mark.parametrize("args, texto", [
    ({"nombre": "Nuevo"}, "falta «tamaño»"),
    ({"nombre": "Nuevo", "tamano": 0}, "el tamaño del ranking va de 1 a 200 canciones"),
    ({"nombre": "Nuevo", "tamano": 201}, "el tamaño del ranking va de 1 a 200 canciones"),
    ({"nombre": "Nuevo", "tamano": "diez"}, "el tamaño del ranking va de 1 a 200 canciones"),
    ({"nombre": "Nuevo", "tamano": 10, "vigente_desde": "2026-12-10", "vigente_hasta": "2026-12-01"}, "«Vigente hasta» no puede ser anterior"),
    ({"nombre": "Nuevo", "tamano": 10, "vigente_desde": "ayer"}, "«Vigente desde» debe ser una fecha"),
    ({"nombre": "", "tamano": 10}, "falta «nombre»"),
])
def test_ranking_crear_400(host, args, texto):
    assert texto in err(host, "ranking.crear", **args)


def test_pasos_agregar_validaciones(host):
    a, b = cat(host, "Español"), cat(host, "Inglés")
    f = formula(host, "1 y 1")
    arch = cat(host, "Vieja")
    run(host, "categoria.archivar", id=arch)
    assert "elige una categoría activa" in err(host, "formula.paso_agregar", formula_id=f, categoria_id=arch)
    assert "elige una categoría activa" in err(host, "formula.paso_agregar", formula_id=f, categoria_id=9999)
    for rep in (0, 13, "x", True):
        assert "las repeticiones van de 1 a 12" in err(host, "formula.paso_agregar", formula_id=f, categoria_id=a, repeticiones=rep)
    r = run(host, "ranking.crear", nombre="Top 5", tamano=5)
    t = run(host, "formula.crear", nombre="Top 5 f", tipo="top", ranking_id=r)
    assert "una fórmula de Top no lleva pasos" in err(host, "formula.paso_agregar", formula_id=t, categoria_id=a)
    g = run(host, "formula.crear", nombre="Larga", tipo="patron")
    run(host, "formula.paso_agregar", formula_id=g, categoria_id=a, repeticiones=12)
    run(host, "formula.paso_agregar", formula_id=g, categoria_id=b, repeticiones=12)
    assert "no puede pasar de 24 canciones" in err(host, "formula.paso_agregar", formula_id=g, categoria_id=a)
    h = run(host, "formula.crear", nombre="Muchos", tipo="patron")
    for _ in range(12):
        run(host, "formula.paso_agregar", formula_id=h, categoria_id=a)
    assert "hasta 12 pasos" in err(host, "formula.paso_agregar", formula_id=h, categoria_id=b)
    run(host, "formula.archivar", id=h)
    assert "elige una fórmula activa" in err(host, "formula.paso_agregar", formula_id=h, categoria_id=b)


def test_pasos_mover_y_quitar(host):
    a, b, c = cat(host, "A"), cat(host, "B"), cat(host, "C")
    f = formula(host, "Tres", (a, 1), (b, 2), (c, 1))
    ids = [p["id"] for p in formulas.pasos_de(host.entities, f)]
    run(host, "formula.paso_mover", id=ids[0], delta=1)
    assert [p["categoria_id"] for p in formulas.pasos_de(host.entities, f)] == [b, a, c]
    run(host, "formula.paso_mover", id=ids[0], delta=1)
    run(host, "formula.paso_mover", id=ids[0], delta=1)                 # ya es el último: no hace nada
    assert [p["categoria_id"] for p in formulas.pasos_de(host.entities, f)] == [b, c, a]
    assert "elige subir o bajar" in err(host, "formula.paso_mover", id=ids[0], delta=2)
    run(host, "formula.paso_quitar", id=ids[1])
    assert [p["categoria_id"] for p in formulas.pasos_de(host.entities, f)] == [c, a]
    assert host.entities.get("formula_paso", ids[1])["archived"] == 1       # se archiva, no se borra
    assert "ya está quitado" in err(host, "formula.paso_quitar", id=ids[1])


def test_no_se_quita_el_ultimo_paso_de_una_formula_en_uso(host):
    a = cat(host, "A")
    f = formula(host, "Una", (a, 1))
    r, _ = reloj(host, "Reloj Rock", "musica")
    run(host, "reloj.editar", id=r, formula_id=f)
    p = formulas.pasos_de(host.entities, f)[0]["id"]
    assert "no se puede quitar su último paso" in err(host, "formula.paso_quitar", id=p)


def test_asignar_formula_al_reloj(host):
    a = cat(host, "A")
    r, _ = reloj(host, "Reloj Rock", "musica")
    vacia = run(host, "formula.crear", nombre="1 y 1", tipo="patron")
    assert err(host, "reloj.editar", id=r, formula_id=vacia) == "la fórmula «1 y 1» no tiene pasos: agrégale uno primero"
    run(host, "formula.paso_agregar", formula_id=vacia, categoria_id=a, repeticiones=1)
    run(host, "reloj.editar", id=r, formula_id=vacia)
    assert host.entities.get("reloj", r)["formula_id"] == vacia
    run(host, "reloj.editar", id=r, formula_id=None)
    assert host.entities.get("reloj", r)["formula_id"] is None
    assert "elige una fórmula activa" in err(host, "reloj.editar", id=r, formula_id=9999)
    solo_jingles, _ = reloj(host, "Sin música", "jingle")
    run(host, "reloj.editar", id=solo_jingles, formula_id=vacia)                   # un reloj sin música sí la acepta (el panel avisa)
    rk = run(host, "ranking.crear", nombre="Top 5", tamano=5)
    t = run(host, "formula.crear", nombre="Top f", tipo="top", ranking_id=rk)
    run(host, "reloj.editar", id=r, formula_id=t)
    run(host, "formula.archivar", id=run(host, "formula.crear", nombre="Vieja", tipo="patron"))
    arch = host.entities.list("formula", where={"nombre": "Vieja"}, include_archived=True)["items"][0]["id"]
    assert "elige una fórmula activa" in err(host, "reloj.editar", id=r, formula_id=arch)


def test_usos_y_archivado(host):
    a, b = cat(host, "Ska"), cat(host, "Reggae")
    f1, f2 = formula(host, "1 y 1", (a, 1), (b, 1)), formula(host, "Ska y reggae", (a, 2), (b, 1))
    assert err(host, "categoria.archivar", id=a) == \
        "«Ska» ya no se puede archivar: está en las fórmulas «1 y 1» y «Ska y reggae». Quítala de ellas primero."
    assert host.state["parrilla.aviso"].startswith("No se pudo archivar: «Ska» ya no se puede archivar")
    run(host, "formula.archivar", id=f2)
    assert err(host, "categoria.archivar", id=a) == "«Ska» ya no se puede archivar: está en la fórmula «1 y 1». Quítala de ella primero."
    r1, _ = reloj(host, "Reloj Rock", "musica")
    r2, _ = reloj(host, "Reloj Tarde", "musica")
    top10 = run(host, "ranking.crear", nombre="Top 10", tamano=10)
    ft = run(host, "formula.crear", nombre="Top 10 f", tipo="top", ranking_id=top10)
    for r in (r1, r2):
        run(host, "reloj.editar", id=r, formula_id=ft)
    assert err(host, "formula.archivar", id=ft) == "«Top 10 f» está en 2 relojes («Reloj Rock», «Reloj Tarde»). Quítala de ellos primero."
    assert err(host, "ranking.archivar", id=top10) == \
        "«Top 10» está en la fórmula «Top 10 f». Cámbialo o quítalo de ella primero."
    run(host, "reloj.editar", id=r2, formula_id=None)
    assert "está en 1 reloj («Reloj Rock»). Quítala de él primero." in err(host, "formula.archivar", id=ft)
    assert "no se puede cambiar su tipo" in err(host, "formula.editar", id=ft, tipo="patron")
    assert "no se puede cambiar su tipo" in err(host, "formula.editar", id=f1, tipo="top")      # tiene pasos


def test_restaurar_reloj_con_formula_archivada_y_formula_con_categoria_archivada(host):
    a = cat(host, "Ska")
    f = formula(host, "Solo ska", (a, 1))
    r, _ = reloj(host, "Reloj Rock", "musica")
    run(host, "reloj.editar", id=r, formula_id=f)
    run(host, "reloj.archivar", id=r)
    run(host, "formula.archivar", id=f)                                         # ya ningún reloj activo la usa
    assert "su fórmula está archivada: restáurala primero" in err(host, "reloj.restaurar", id=r)
    run(host, "categoria.archivar", id=a)                                       # la fórmula archivada no la retiene
    assert "una categoría de sus pasos está archivada" in err(host, "formula.restaurar", id=f)
    run(host, "categoria.restaurar", id=a)
    run(host, "formula.restaurar", id=f)
    run(host, "reloj.restaurar", id=r)
    assert host.entities.get("reloj", r)["archived"] == 0


def test_cambiar_tipo_de_formula_libre(host):
    a = cat(host, "A")
    rk = run(host, "ranking.crear", nombre="Top 3", tamano=3)
    top_ = run(host, "formula.crear", nombre="T", tipo="top", ranking_id=rk)
    run(host, "formula.editar", id=top_, tipo="patron")                          # sin uso: pasa y suelta el ranking
    f = host.entities.get("formula", top_)
    assert (f["tipo"], f["ranking_id"]) == ("patron", None)
    run(host, "formula.paso_agregar", formula_id=top_, categoria_id=a)
    assert "mientras tenga pasos" in err(host, "formula.editar", id=top_, tipo="top", ranking_id=rk)


# --- el espacio manda en la geometría -------------------------------------------------------------------------------------
def test_geometria_con_formula_el_espacio_manda(host):
    es, en, rock = cat(host, "Español"), cat(host, "Inglés"), cat(host, "Rock")
    f = formula(host, "1 y 1", (es, 1), (en, 1))
    r, _ = reloj(host, "Reloj Rock", "musica", ("musica", rock), "jingle", "musica", "musica")
    run(host, "reloj.editar", id=r, formula_id=f)
    plano = formulas.reloj_plano(host.entities, host.entities.get("reloj", r))
    res = resolver_musica(plano)
    cats_ = {c["id"]: c for c in parrilla.todas(host.entities, "categoria", include_archived=True)}
    slots_ = parrilla.todas(host.entities, "reloj_slot", where={"reloj_id": r})
    g = parrilla.geometria_reloj("R", slots_, cats_, None, res)
    musicas = [c for c in g["cunas"] if c["tipo"] == "musica"]
    assert [(c["categoria"], c["origen"], c["posicion"]) for c in musicas] == \
        [("Español", "formula", 0), ("Rock", "espacio", 0), ("Inglés", "formula", 0), ("Español", "formula", 0)]
    jingle = next(c for c in g["cunas"] if c["tipo"] == "jingle")
    assert (jingle["categoria"], jingle["origen"], jingle["posicion"]) == ("", "", 0)
    sin = parrilla.geometria_reloj("R", slots_, cats_)                          # sin `musica`: como siempre
    assert all("origen" not in c for c in sin["cunas"]) and [c["categoria"] for c in sin["cunas"]] == ["", "Rock", "", "", ""]


def test_geometria_con_top(host):
    pz = musica(host, 3)
    rk = run(host, "ranking.crear", nombre="Top 5", tamano=5)
    run(host, "ranking.poner", ranking_id=rk, posicion=5, pieza_id=pz[0])
    f = run(host, "formula.crear", nombre="Top f", tipo="top", ranking_id=rk)
    r, _ = reloj(host, "Reloj Top", "musica", "musica")
    run(host, "reloj.editar", id=r, formula_id=f)
    res = resolver_musica(formulas.reloj_plano(host.entities, host.entities.get("reloj", r)))
    assert [(e["posicion"], e["pieza_id"]) for e in res] == [(5, pz[0]), (4, None)]
    g = parrilla.geometria_reloj("R", parrilla.todas(host.entities, "reloj_slot", where={"reloj_id": r}), {}, None, res)
    assert [(c["origen"], c["posicion"], c["categoria"]) for c in g["cunas"]] == [("formula", 5, ""), ("formula", 4, "")]


def test_reloj_con_formula_archivada_heredada_no_se_aplica(host):
    a = cat(host, "A")
    f = formula(host, "Una", (a, 1))
    r, _ = reloj(host, "R", "musica")
    run(host, "reloj.editar", id=r, formula_id=f)
    host.db.execute("UPDATE formula SET archived = 1")                           # datos heredados: archivada con uso
    plano = formulas.reloj_plano(host.entities, host.entities.get("reloj", r))
    assert plano["formula"] is None and resolver_musica(plano)[0]["origen"] is None


# --- rankings --------------------------------------------------------------------------------------------------------------
def test_ranking_poner_quitar_mover(host):
    p = musica(host, 4)
    rk = run(host, "ranking.crear", nombre="Top 3", tamano=3)
    run(host, "ranking.poner", ranking_id=rk, posicion=1, pieza_id=p[0])
    run(host, "ranking.poner", ranking_id=rk, posicion=1, pieza_id=p[1])             # cambia la pieza, no duplica
    assert rankings_items(host, rk) == {1: p[1]}
    assert host.entities.list("ranking_item", where={"ranking_id": rk}, include_archived=True)["total"] == 1
    run(host, "ranking.poner", ranking_id=rk, posicion=1, pieza_id=p[1])             # misma pieza: no hace nada
    run(host, "ranking.poner", ranking_id=rk, posicion=2, pieza_id=p[2])
    assert "Esa canción ya está en la posición 1 de este ranking. Quítala de ahí primero" in err(host, "ranking.poner", ranking_id=rk, posicion=3, pieza_id=p[1])
    run(host, "ranking.mover", ranking_id=rk, posicion=2, delta=-1)                  # vecina ocupada: se intercambian
    assert rankings_items(host, rk) == {1: p[2], 2: p[1]}
    run(host, "ranking.mover", ranking_id=rk, posicion=2, delta=1)                   # vecina vacía: la pieza se mueve
    assert rankings_items(host, rk) == {1: p[2], 3: p[1]}
    run(host, "ranking.mover", ranking_id=rk, posicion=3, delta=1)                   # extremo: nada
    assert rankings_items(host, rk) == {1: p[2], 3: p[1]}
    assert "está vacía" in err(host, "ranking.mover", ranking_id=rk, posicion=2, delta=1)
    run(host, "ranking.quitar", ranking_id=rk, posicion=1)
    assert rankings_items(host, rk) == {3: p[1]}
    assert "ya está vacía" in err(host, "ranking.quitar", ranking_id=rk, posicion=1)
    run(host, "ranking.poner", ranking_id=rk, posicion=1, pieza_id=p[0])             # la posición liberada vuelve a servir
    assert rankings_items(host, rk) == {1: p[0], 3: p[1]}


def rankings_items(host, rk):
    return formulas.items_de(host.entities, rk)


def test_ranking_poner_validaciones(host):
    p = musica(host, 1)[0]
    otro = musica(host, 1, "Jingle", kind="jingle")[0]
    retirada = musica(host, 1, "Vieja", status="retired")[0]
    rk = run(host, "ranking.crear", nombre="Top 10 de diciembre", tamano=10)
    assert err(host, "ranking.poner", ranking_id=rk, posicion=11, pieza_id=p) == \
        "«Top 10 de diciembre» solo tiene 10 posiciones: la posición 11 no existe"
    for pos in (0, -1, "x", True):
        assert "la posición debe ser un número entero desde 1" in err(host, "ranking.poner", ranking_id=rk, posicion=pos, pieza_id=p)
    for malo in (otro, retirada):
        assert "esa pieza no está disponible" in err(host, "ranking.poner", ranking_id=rk, posicion=1, pieza_id=malo)
    assert "elige una canción de la biblioteca" in err(host, "ranking.poner", ranking_id=rk, posicion=1, pieza_id=999999)
    assert "elige un ranking activo" in err(host, "ranking.poner", ranking_id=9999, posicion=1, pieza_id=p)
    run(host, "ranking.poner", ranking_id=rk, posicion=10, pieza_id=p)
    assert "tiene ocupada la posición 10" in err(host, "ranking.editar", id=rk, tamano=9)
    run(host, "ranking.editar", id=rk, tamano=20)
    run(host, "ranking.archivar", id=rk)
    assert "elige un ranking activo" in err(host, "ranking.poner", ranking_id=rk, posicion=1, pieza_id=p)


def test_buscar_piezas(host):
    musica(host, 5, "Rock en Español")
    musica(host, 2, "Balada")
    host.db.execute("INSERT INTO assets (path, kind, title, artist, status) VALUES ('x1.mp3','music','100% Pop','Los_Raros','active')")
    host.db.execute("INSERT INTO assets (path, kind, title, artist, status) VALUES ('x2.mp3','music','Comillas \"dobles\" y ''simples''','Alguien','active')")
    host.db.execute("INSERT INTO assets (path, kind, title, artist, status) VALUES ('x3.mp3','jingle','Rock jingle','Alguien','active')")
    host.db.execute("INSERT INTO assets (path, kind, title, artist, status) VALUES ('x4.mp3','music','Rock retirado','Alguien','retired')")
    res = run(host, "ranking.buscar", texto="rock")
    assert [x["titulo"] for x in res] == [f"Rock en Español {i}" for i in range(5)]
    assert set(res[0]) == {"id", "titulo", "artista", "anio"} and host.state["parrilla.busqueda"]["resultados"] == res
    assert [x["titulo"] for x in run(host, "ranking.buscar", texto="artista 1")] == ["Balada 1", "Rock en Español 1", "Rock en Español 4"]
    assert [x["titulo"] for x in run(host, "ranking.buscar", texto="100%")] == ["100% Pop"]           # el % vale como texto
    assert [x["titulo"] for x in run(host, "ranking.buscar", texto="0%")] == ["100% Pop"]
    assert run(host, "ranking.buscar", texto="%%") == []                                              # ni % ni _ son comodines
    host.db.execute("INSERT INTO assets (path, kind, title, artist, status) VALUES ('x5.mp3','music','Otro','LosXRaros','active')")
    assert [x["artista"] for x in run(host, "ranking.buscar", texto="Los_R")] == ["Los_Raros"]
    assert len(run(host, "ranking.buscar", texto='"dobles"')) == 1 and len(run(host, "ranking.buscar", texto="'simples'")) == 1
    assert run(host, "ranking.buscar", texto="\\\\") == []
    assert "al menos 2 letras" in err(host, "ranking.buscar", texto="a")
    assert "hasta 80 caracteres" in err(host, "ranking.buscar", texto="x" * 81)
    assert host.state["parrilla.busqueda"] is None
    assert "escribe qué buscar" in err(host, "ranking.buscar", texto=5)
    run(host, "ranking.buscar_campo", texto="  rock  ")
    assert len(run(host, "ranking.buscar")) == 5                                                     # usa el texto del campo
    musica(host, 30, "Muchas")
    assert len(run(host, "ranking.buscar", texto="Muchas")) == 20                                    # hasta 20
    assert run(host, "ranking.buscar", texto="Muchas'; DROP TABLE assets; --") == []
    assert host.db.execute("SELECT COUNT(*) FROM assets").fetchone()[0] > 30


def test_sin_rutas_en_ninguna_salida(host):
    p = musica(host, 3, "Tema")
    rk = run(host, "ranking.crear", nombre="Top 3", tamano=3)
    for n, i in enumerate(p, 1):
        run(host, "ranking.poner", ranking_id=rk, posicion=n, pieza_id=i)
    f = run(host, "formula.crear", nombre="Top f", tipo="top", ranking_id=rk)
    r, _ = reloj(host, "Reloj Top", "musica", "musica")
    run(host, "reloj.editar", id=r, formula_id=f)
    run(host, "parrilla.abrir", id=r)
    res = run(host, "ranking.buscar", texto="Tema")
    vistos = [res, rankings.piezas_de(host, p), host.entities.list("ranking_item", where={"ranking_id": rk}),
              host.entities.get("ranking", rk), host.entities.get("formula", f), run(host, "ranking.buscar", texto="Artista")]
    run(host, "parrilla.ver", entidad="ranking", id=rk)
    vistos += [host.draw_editor("programacion.parrilla"), dict(host.state)]
    claves = set()

    def recorre(x):
        if isinstance(x, dict):
            claves.update(x)
            [recorre(v) for v in x.values()]
        elif isinstance(x, (list, tuple)):
            [recorre(v) for v in x]
    recorre(vistos)
    assert not ({"path", "ruta", "file", "archivo"} & {str(k).lower() for k in claves})
    texto = json.dumps(vistos, ensure_ascii=False, default=str)
    assert "C:\\\\" not in texto and ".mp3" not in texto and "privada" not in texto
    fuente = Path(rankings.__file__).read_text(encoding="utf-8")            # que nadie agregue `SELECT *` ni la ruta
    assert "SELECT *" not in fuente.upper().replace("SELECT  *", "SELECT *") and "path" not in fuente.lower()


def test_buscador_con_20000_piezas_responde_en_menos_de_100_ms(host):
    host.db.executemany("INSERT INTO assets (path, kind, title, artist, year, status) VALUES (?, 'music', ?, ?, ?, 'active')",
                        [(f"/m/{i}.mp3", f"Canción número {i}", f"Artista {i % 500}", 1970 + i % 50) for i in range(20000)])
    assert host.db.execute("SELECT COUNT(*) FROM assets").fetchone()[0] == 20000
    for texto in ("Canción", "número 19999", "Artista 7"):               # lo peor: todas coinciden
        t0 = time.perf_counter()
        res = rankings.buscar_piezas(host, texto)
        ms = (time.perf_counter() - t0) * 1000
        assert 1 <= len(res) <= 20 and ms < 100, (texto, ms)


# --- panel ------------------------------------------------------------------------------------------------------------------
def _walk(node):
    yield node
    for ch in node.get("children", []):
        yield from _walk(ch)
    for tab in node.get("tabs", []):
        for ch in tab.get("children", []):
            yield from _walk(ch)


def _tab(host, label):
    tree = host.draw_editor("programacion.parrilla")
    tabs = next(n for n in _walk(tree) if n["t"] == "tabs")
    tab = next(t for t in tabs["tabs"] if t["label"] == label)
    return [n for ch in tab["children"] for n in _walk(ch)]


def _textos(nodos):
    return [n.get("text", "") for n in nodos if n["t"] == "label"]


def _form(nodos, n=0):
    return [x for x in nodos if x["t"] == "form"][n]


def _campo(form, key):
    return next(c for c in form["fields"] if c["key"] == key)


def _tabla(nodos, primera):
    return next(n for n in nodos if n["t"] == "table" and n["columns"][0] == primera)


def test_panel_con_cero_formulas_y_cero_rankings(host):
    f = _tab(host, "Fórmulas")
    assert any(t.startswith("Aún no hay fórmulas. Una fórmula es un patrón de categorías") for t in _textos(f))
    assert not any(n["t"] == "table" for n in f) and "Nueva fórmula" in [n.get("label") for n in f if n["t"] == "button"]
    r = _tab(host, "Rankings")
    assert any(t.startswith("Aún no hay rankings.") for t in _textos(r)) and "Nuevo ranking" in [n.get("label") for n in r if n["t"] == "button"]
    run(host, "parrilla.archivados", entidad="formula", ver=True)
    assert "No hay fórmulas archivadas." in _textos(_tab(host, "Fórmulas"))


def test_panel_error_de_lectura_sin_texto_tecnico(host, monkeypatch):
    def rota(ctx):
        raise RuntimeError("boom con detalles internos")
    monkeypatch.setattr("leonradio_core.estaciones.programacion.panel_parrilla._leer", rota)
    textos = _textos(list(_walk(host.draw_editor("programacion.parrilla"))))
    assert any(t.startswith("No se pudo cargar la parrilla") for t in textos) and not any("boom" in t for t in textos)


def test_panel_tres_formulas_patron_top_y_archivada_en_uso(host):
    es, en = cat(host, "Español"), cat(host, "Inglés")
    f1 = formula(host, "1 y 1", (es, 1), (en, 1), color="mostaza")
    f2 = formula(host, "2 y 1", (es, 2), (en, 1))
    rk = run(host, "ranking.crear", nombre="Top 10 de diciembre", tamano=10)
    ft = run(host, "formula.crear", nombre="Top 10", tipo="top", ranking_id=rk)
    r, _ = reloj(host, "Reloj Rock", "musica", "musica", "musica")
    run(host, "reloj.editar", id=r, formula_id=f2)
    host.db.execute("UPDATE formula SET archived = 1 WHERE id = ?", (f2,))                        # archivada y en uso (heredado)
    nodos = _tab(host, "Fórmulas")
    t = _tabla(nodos, "Color")
    assert t["columns"] == ["Color", "Fórmula", "Tipo", "Qué toca", "Usada en", "Acciones"]
    assert [x[1] for x in t["rows"]] == ["1 y 1", "Top 10"] and "2 fórmulas" in _textos(nodos)
    assert t["rows"][0][2:5] == ["Patrón de categorías", "1 × Español, 1 × Inglés", "—"]
    assert t["rows"][0][0] == {"swatch": paleta.hex_de("mostaza"), "text": "Mostaza"}
    assert t["rows"][1][2:5] == ["Top con ranking", "Top 10 de diciembre, cuenta regresiva", "—"]
    run(host, "parrilla.archivados", entidad="formula", ver=True)
    a = _tabla(_tab(host, "Fórmulas"), "Color")
    assert a["rows"][0][1:5] == ["2 y 1", "Patrón de categorías", "2 × Español, 1 × Inglés", "Reloj Rock"]
    run(host, "parrilla.abrir", id=r)                                                             # el reloj con fórmula archivada dibuja igual
    nodos = _tab(host, "Relojes")
    assert any("no se puede usar" in x for x in _textos(nodos)) and next(n for n in nodos if n["t"] == "custom")["props"]["cunas"]
    assert ft and f1


def test_panel_formula_abierta_pasos_vista_previa_y_avisos(host):
    es, en = cat(host, "Español"), cat(host, "Inglés")
    f = formula(host, "1 y 1", (es, 1), (en, 1))
    host.db.execute("INSERT INTO assets (path, kind, title, status, decade) VALUES ('a.mp3','music','Uno','active','80s')")
    c80 = run(host, "categoria.crear", nombre="Solo ochenta", criterios=[{"dimension": "decada", "valor": "50s"}])
    run(host, "formula.paso_agregar", formula_id=f, categoria_id=c80, repeticiones=1)
    run(host, "parrilla.ver", entidad="formula", id=f)
    nodos = _tab(host, "Fórmulas")
    pasos = _tabla(nodos, "N.º")
    assert pasos["columns"] == ["N.º", "Categoría", "Repeticiones", "Acciones"] and [r[1] for r in pasos["rows"]] == ["Español", "Inglés", "Solo ochenta"]
    assert [b["label"] for b in pasos["rows"][1][3]["actions"]] == ["Subir", "Bajar", "Quitar"]
    textos = _textos(nodos)
    assert "Una hora de 12 canciones: " + " · ".join(["Español", "Inglés", "Solo ochenta"] * 4) in textos
    assert "«Solo ochenta» no tiene ninguna canción en la biblioteca: el generador no podrá llenar esos turnos." in textos
    assert not any("«Español» no tiene" in t for t in textos)                    # sin criterios = toda la música (hay una)
    assert next(n for n in nodos if n["t"] == "custom" and n["component"] == "muestras")["props"]["command"] == "parrilla.color"
    # agregar un paso desde el formulario
    run(host, "formula.paso_campo", categoria="Inglés", repeticiones="2")
    run(host, "formula.paso_aplicar")
    assert host.state["parrilla.listo"] == "Paso agregado."
    assert [p["repeticiones"] for p in formulas.pasos_de(host.entities, f)][-1] == 2
    run(host, "formula.paso_campo", categoria="(elige la categoría)")
    assert "elige la categoría del paso" in err(host, "formula.paso_aplicar")
    assert host.state["parrilla.aviso"] == "No se agregó el paso: elige la categoría del paso."
    run(host, "formula.paso_campo", categoria="Inglés", repeticiones="99")
    assert "las repeticiones van de 1 a 12" in err(host, "formula.paso_aplicar")
    assert "no tiene ese campo" in err(host, "formula.paso_campo", otra="x")


def test_panel_crear_formula_top_con_ranking_y_sentido(host):
    run(host, "parrilla.ver", entidad="formula")
    assert [c["key"] for c in _form(_tab(host, "Fórmulas"))["fields"]] == ["nombre", "descripcion", "tipo"]
    run(host, "parrilla.campo", nombre="Top 10 cuenta regresiva", tipo="Top con ranking")
    nodos = _tab(host, "Fórmulas")
    assert "Primero crea un ranking en la pestaña «Rankings»." in _textos(nodos)
    rk = run(host, "ranking.crear", nombre="Top 10 de diciembre", tamano=10)
    form = _form(_tab(host, "Fórmulas"))
    assert [c["key"] for c in form["fields"]] == ["nombre", "descripcion", "tipo", "ranking_id", "sentido"]
    assert _campo(form, "ranking_id")["options"] == ["(elige el ranking)", "Top 10 de diciembre"]
    assert "necesita un ranking" in err(host, "parrilla.guardar")
    run(host, "parrilla.campo", ranking_id="Top 10 de diciembre")
    sent = _campo(_form(_tab(host, "Fórmulas")), "sentido")
    assert sent["value"] == "Cuenta regresiva (10 → 1)" and sent["options"] == ["Cuenta regresiva (10 → 1)", "En orden (1 → 10)"]
    run(host, "parrilla.campo", sentido="En orden (1 → 10)")
    run(host, "parrilla.color", clave="rosa-viejo")
    nuevo = run(host, "parrilla.guardar")
    fila = host.entities.get("formula", nuevo)
    assert (fila["tipo"], fila["ranking_id"], fila["sentido"], fila["color"]) == ("top", rk, "progresivo", "rosa-viejo")
    assert host.state["parrilla.listo"] == "Fórmula «Top 10 cuenta regresiva» creada."
    assert any(t.startswith("Una hora de 12 canciones: n.º 1 · n.º 2") for t in _textos(_tab(host, "Fórmulas")))
    run(host, "parrilla.color", clave="")
    assert host.entities.get("formula", nuevo)["color"] is None
    assert "elige un color de la paleta" in err(host, "parrilla.color", clave="fucsia")


def test_panel_archivar_en_uso_y_libre(host):
    a = cat(host, "Ska")
    f = formula(host, "Solo ska", (a, 1))
    run(host, "parrilla.ver", entidad="categoria", id=a, archivar=True)
    nodos = _tab(host, "Categorías")
    textos = _textos(nodos)
    assert "No se puede archivar todavía" in textos and any("está en la fórmula «Solo ska»" in t for t in textos)
    assert not any(n["t"] == "button" and n.get("label") == "Archivar" for n in nodos)
    run(host, "parrilla.ver", entidad="formula", id=f, archivar=True)
    assert any(t.startswith("¿Archivar Fórmula «Solo ska»?") for t in _textos(_tab(host, "Fórmulas")))
    run(host, "formula.archivar", id=f)
    assert host.state["parrilla.listo"].startswith("Fórmula «Solo ska» archivada.")


def test_panel_selector_formula_en_el_reloj(host):
    a = cat(host, "A")
    f = formula(host, "1 y 1", (a, 1))
    r, _ = reloj(host, "Reloj Rock", "musica")
    run(host, "parrilla.ver", entidad="reloj", id=r)
    form = _form(_tab(host, "Relojes"))
    sel = _campo(form, "formula_id")
    assert sel["label"] == "Fórmula de música" and sel["options"] == ["(sin fórmula)", "1 y 1"] and sel["value"] == "(sin fórmula)"
    assert any("se aplica a los espacios de música que no tengan categoría propia" in t for t in _textos(_tab(host, "Relojes")))
    run(host, "parrilla.campo", formula_id="1 y 1")
    assert host.entities.get("reloj", r)["formula_id"] == f
    assert _campo(_form(_tab(host, "Relojes")), "formula_id")["value"] == "1 y 1"
    run(host, "parrilla.campo", formula_id="(sin fórmula)")
    assert host.entities.get("reloj", r)["formula_id"] is None
    assert "elige una fórmula activa" in err(host, "parrilla.campo", formula_id="No existe")
    run(host, "parrilla.ver", entidad="reloj")                                                   # reloj nuevo con fórmula desde el borrador
    run(host, "parrilla.campo", nombre="Reloj Nuevo", formula_id="1 y 1")
    nuevo = run(host, "parrilla.guardar")
    assert host.entities.get("reloj", nuevo)["formula_id"] == f


def test_panel_cronometro_leyenda_y_detalle_con_formula(host):
    es, en, rock = cat(host, "Español"), cat(host, "Inglés"), cat(host, "Rock")
    f = formula(host, "1 y 1", (es, 1), (en, 1))
    r, _ = reloj(host, "Reloj Rock", "musica", ("musica", rock), "musica", "jingle", "musica")
    run(host, "parrilla.abrir", id=r)
    sin = next(n for n in _tab(host, "Relojes") if n["t"] == "custom" and n["component"] == "reloj")["props"]
    assert all("origen" not in c for c in sin["cunas"]) and not any(t.startswith("Fórmula:") for t in _textos(_tab(host, "Relojes")))
    run(host, "reloj.editar", id=r, formula_id=f)
    nodos = _tab(host, "Relojes")
    props = next(n for n in nodos if n["t"] == "custom" and n["component"] == "reloj")["props"]
    assert [(c["categoria"], c["origen"]) for c in props["cunas"] if c["tipo"] == "musica"] == \
        [("Español", "formula"), ("Rock", "espacio"), ("Inglés", "formula"), ("Español", "formula")]
    assert any(t.startswith("Fórmula: «1 y 1» — Una hora de 12 canciones: Español · Inglés · Español") for t in _textos(nodos))
    detalle = [fila[2] for fila in _tabla(nodos, "N.º")["rows"]]
    assert detalle == ["Español (fórmula)", "Rock (propia)", "Inglés (fórmula)", "—", "Español (fórmula)"]


def test_panel_avisos_de_reloj_sin_musica_y_top_corto(host):
    a = cat(host, "A")
    f = formula(host, "Una", (a, 1))
    solo, _ = reloj(host, "Solo jingles", "jingle")
    run(host, "reloj.editar", id=solo, formula_id=f)
    run(host, "parrilla.abrir", id=solo)
    assert "Este reloj no tiene espacios de música: la fórmula no se usa." in _textos(_tab(host, "Relojes"))
    rk = run(host, "ranking.crear", nombre="Top 5", tamano=5)
    ft = run(host, "formula.crear", nombre="Top f", tipo="top", ranking_id=rk)
    r, _ = reloj(host, "Reloj corto", "musica", "musica")
    run(host, "reloj.editar", id=r, formula_id=ft)
    run(host, "parrilla.abrir", id=r)
    textos = _textos(_tab(host, "Relojes"))
    assert "Solo se cubren 2 de 5 posiciones del Top 5: el reloj tiene pocos espacios de música." in textos
    assert "El ranking tiene 5 posiciones sin pieza." in textos


@pytest.mark.parametrize("n", [0, 1, 100])
def test_panel_ranking_con_0_1_y_100_posiciones(host, n):
    pz = musica(host, 100, "Tema")
    rk = run(host, "ranking.crear", nombre="Top largo", tamano=max(n, 1))
    for i in range(n):
        run(host, "ranking.poner", ranking_id=rk, posicion=i + 1, pieza_id=pz[i])
    run(host, "parrilla.ver", entidad="ranking", id=rk)
    consultas = []
    host.db.set_trace_callback(lambda s: consultas.append(s) if "FROM assets" in s else None)
    nodos = _tab(host, "Rankings")
    host.db.set_trace_callback(None)
    assert len([c for c in consultas if "title" in c]) == (1 if n else 0)                       # una sola consulta de piezas, no una por posición
    pos = _tabla(nodos, "N.º")
    assert len(pos["rows"]) == max(n, 1) and pos["columns"] == ["N.º", "Canción", "Artista", "Acciones"]
    if n:
        assert pos["rows"][0][1].startswith("Tema 0 (") and pos["rows"][0][2].startswith("Artista")
        assert any("ranking está completo" in t for t in _textos(nodos)) == (n == max(n, 1))
    else:
        assert pos["rows"][0][1] == "Sin canción" and any(t.startswith("Faltan canciones en 1 posicion de 1") for t in _textos(nodos))
    tabla = next(x for x in nodos if x["t"] == "table" and x["columns"][0] == "Ranking")
    assert tabla["rows"][0][1] == f"{n} de {max(n, 1)} con canción"


def test_panel_ranking_buscador_y_poner(host):
    pz = musica(host, 3, "Rock")
    rk = run(host, "ranking.crear", nombre="Top 3", tamano=3)
    run(host, "parrilla.ver", entidad="ranking", id=rk)
    nodos = _tab(host, "Rankings")
    assert [b["label"] for b in nodos if b["t"] == "button" and b["label"].startswith("Top ")] == [f"Top {n}" for n in (5, 10, 20, 40, 50, 100)]
    assert _form(nodos, 1)["fields"][0]["label"] == "Buscar por título o artista"
    run(host, "ranking.buscar_campo", texto="rock")
    run(host, "ranking.buscar")
    nodos = _tab(host, "Rankings")
    resultados = _tabla(nodos, "Canción")
    assert len(resultados["rows"]) == 3 and resultados["rows"][0][1]["actions"][0]["label"] == "Poner en la posición 1"
    run(host, "ranking.elegir", posicion=3)
    boton = _tabla(_tab(host, "Rankings"), "Canción")["rows"][0][1]["actions"][0]
    assert boton["label"] == "Poner en la posición 3"
    run(host, boton["command"], **boton["args"])
    assert rankings_items(host, rk) == {3: pz[0]} and host.state["parrilla.listo"] == "Canción puesta en el ranking."
    assert host.state["parrilla.posicion"] is None
    assert _tabla(_tab(host, "Rankings"), "Canción")["rows"][0][1]["actions"][0]["label"] == "Poner en la posición 1"     # la primera vacía
    run(host, "ranking.buscar_campo", texto="zzzz")
    run(host, "ranking.buscar")
    assert any("No hay canciones de música con «zzzz»" in t for t in _textos(_tab(host, "Rankings")))
    assert "al menos 2 letras" in err(host, "ranking.buscar", texto="z")
    assert host.state["parrilla.aviso"].startswith("No se buscó: escribe al menos 2 letras")
    err(host, "ranking.poner", ranking_id=rk, posicion=9, pieza_id=pz[0])
    assert host.state["parrilla.aviso"].startswith("No se pudo: «Top 3» solo tiene 3 posiciones")
    run(host, "parrilla.campo", tamano="10")                                                    # atajo de tamaño sobre un ranking abierto
    assert host.entities.get("ranking", rk)["tamano"] == 10


def test_panel_crear_ranking_con_fechas_y_atajo(host):
    run(host, "parrilla.ver", entidad="ranking")
    run(host, "parrilla.campo", nombre="Top de fin de año", tamano="40", vigente_desde="01/12/2026", vigente_hasta="31/12/2026")
    nuevo = run(host, "parrilla.guardar")
    f = host.entities.get("ranking", nuevo)
    assert (f["tamano"], f["vigente_desde"], f["vigente_hasta"]) == (40, "2026-12-01", "2026-12-31")
    tabla = next(x for x in _tab(host, "Rankings") if x["t"] == "table" and x["columns"][0] == "Ranking")
    assert tabla["rows"][0][:3] == ["Top de fin de año", "0 de 40 con canción", "Del 01/12/2026 al 31/12/2026"]
    assert "una fecha, por ejemplo 01/12/2026" in err(host, "parrilla.campo", vigente_desde="31/02/2026")


def test_panel_formulas_con_20_formulas_de_12_pasos_pinta_rapido(host):
    cs = [cat(host, f"Categoría {i}") for i in range(12)]
    for n in range(20):
        formula(host, f"Fórmula {n}", *[(c, 1) for c in cs])
    run(host, "parrilla.ver", entidad="formula", id=host.entities.list("formula", limit=1)["items"][0]["id"])
    host.draw_editor("programacion.parrilla")                                                    # calienta
    t0 = time.perf_counter()
    tree = host.draw_editor("programacion.parrilla")
    ms = (time.perf_counter() - t0) * 1000
    tabs = next(n for n in _walk(tree) if n["t"] == "tabs")
    assert any(t["label"] == "Fórmulas" for t in tabs["tabs"])
    assert ms < 100, ms
    assert len(_tabla(_tab(host, "Fórmulas"), "Color")["rows"]) == 20


def test_solo_programacion_escribe_formulas_y_rankings(host):
    with pytest.raises(sdk.PermissionDenied):
        host.entities.writer("direccion").create("formula", {"nombre": "Intruso", "tipo": "patron"}, who="local")
    with pytest.raises(sdk.PermissionDenied):
        host.entities.writer("produccion").create("ranking", {"nombre": "Intruso", "tamano": 3}, who="local")


def test_del_formulario_de_formulas(host):
    reg = host.entities
    assert parrilla.del_formulario(reg, "formula", "tipo", "Top con ranking") == "top"
    assert parrilla.del_formulario(reg, "formula", "sentido", "En orden (1 → 10)") == "progresivo"
    assert parrilla.del_formulario(reg, "formula", "sentido", "Cuenta regresiva") == "regresivo"
    assert parrilla.del_formulario(reg, "formula", "nombre", " 1 y 1 ") == "1 y 1"
    assert parrilla.del_formulario(reg, "ranking", "vigente_desde", "01/12/2026") == "2026-12-01"
    assert parrilla.del_formulario(reg, "reloj", "formula_id", "(sin fórmula)") is None
    assert parrilla.del_formulario(reg, "momento", "kind", "Cuña") == "spot"
