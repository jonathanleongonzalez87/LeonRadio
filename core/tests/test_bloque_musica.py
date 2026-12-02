"""A4d-bloque: bloque de música (un espacio largo cuyas canciones reparte la fórmula) — migración 16, funciones puras, geometría, panel y
cronómetro. `:memory:` o `tmp_path`, datos inventados; nada toca la base real."""

import shutil
import sqlite3
import subprocess
from pathlib import Path

import pytest

import v14_sintetica as v14
from leonradio_core import db, estaciones, sdk
from leonradio_core.estaciones.programacion import formulas, parrilla
from leonradio_core.estaciones.programacion.formulas import (DURACION_CANCION_S, avisos_reloj, canciones_de, canciones_del_espacio,
                                                              categoria_del_espacio, posicion_top, resolver_musica, texto_canciones,
                                                              vista_bloque)

ES, EN, ROCK = 10, 20, 30
RAIZ = Path(__file__).resolve().parents[2]


def slots(*espacios):
    """Cada elemento: `('musica', duracion_s)`, `('musica', duracion_s, categoria_id)` o `'jingle'`."""
    out = []
    for n, e in enumerate(espacios, 1):
        tipo, dur, cat = (e if isinstance(e, tuple) else (e, 30)) + (None,) * (3 - (len(e) if isinstance(e, tuple) else 2))
        out.append({"id": 100 + n, "orden": n, "tipo": tipo, "categoria_id": cat, "duracion_obj_s": dur})
    return out


def patron(*pasos):
    return {"tipo": "patron", "pasos": [{"id": i, "orden": i, "categoria_id": c, "repeticiones": r} for i, (c, r) in enumerate(pasos, 1)]}


def top(tamano, sentido="regresivo", items=None):
    return {"tipo": "top", "sentido": sentido, "ranking": {"tamano": tamano, "items": items or {}}}


def cats_de(res):
    return [[c["categoria_id"] for c in e["canciones"]] for e in res]


# --- cuántas canciones son ----------------------------------------------------------------------------------------------------------
def test_duracion_en_el_borde():
    assert DURACION_CANCION_S == 240
    assert [canciones_de(s) for s in (None, 1, 250, 360)] == [1, 1, 1, 1]          # 6:00 = 1,5 × 4:00: una canción
    assert canciones_de(361) == 2 and canciones_de(480) == 2                        # 6:01 ya es un bloque (mínimo 2)
    assert canciones_de(3000) == 12 and canciones_de(2880) == 12 and canciones_de(3600) == 15
    assert canciones_de(True) == 1 and canciones_de("x") == 1


# --- un espacio de una canción es idéntico a antes -------------------------------------------------------------------------------------
def test_espacio_de_una_cancion_identico_a_antes():
    r = {"slots": slots(("musica", 250), "jingle", ("musica", 360, ROCK), ("musica", 200)), "formula": patron((ES, 1), (EN, 1))}
    res = resolver_musica(r)
    assert [(e["n"], e["categoria_id"], e["origen"], e["posicion"], e["pieza_id"]) for e in res] == \
        [(1, ES, "formula", None, None), (2, ROCK, "espacio", None, None), (3, EN, "formula", None, None)]
    assert all(len(e["canciones"]) == 1 for e in res)
    assert [e["canciones"][0] for e in res] == [{k: e[k] for k in ("categoria_id", "origen", "posicion", "pieza_id")} for e in res]
    sin = [{k: v for k, v in s.items() if k != "duracion_obj_s"} for s in r["slots"]]       # sin duración (datos antiguos): igual
    assert resolver_musica({"slots": sin, "formula": r["formula"]}) == res
    assert categoria_del_espacio(r, 3) == EN and canciones_del_espacio(r, 1) == [res[0]["canciones"][0]]


# --- bloque ---------------------------------------------------------------------------------------------------------------------------
def test_bloque_de_50_minutos_con_uno_y_uno_alterna_doce():
    r = {"slots": slots(("musica", 3000)), "formula": patron((ES, 1), (EN, 1))}
    res = resolver_musica(r)
    assert len(res) == 1 and len(res[0]["canciones"]) == 12
    assert [c["categoria_id"] for c in res[0]["canciones"]] == [ES, EN] * 6
    assert {c["origen"] for c in res[0]["canciones"]} == {"formula"}
    assert (res[0]["categoria_id"], res[0]["origen"]) == (ES, "formula")           # los campos de arriba = la primera canción
    assert categoria_del_espacio(r, 1) == ES and len(canciones_del_espacio(r, 1)) == 12


def test_el_contador_continua_entre_espacios():
    r = {"slots": slots(("musica", 600), ("musica", 600), ("musica", 200)), "formula": patron((ES, 1), (EN, 1), (ROCK, 1))}
    # 600 s = 3 canciones (2,5 → 2? 600/240 = 2,5 → round = 2); se comprueba con la propia función
    n1 = canciones_de(600)
    assert cats_de(resolver_musica(r)) == [[[ES, EN, ROCK][k % 3] for k in range(i, i + n)]
                                           for i, n in ((0, n1), (n1, n1), (2 * n1, 1))]
    assert resolver_musica(r, 1)[0]["canciones"][0]["categoria_id"] == EN        # `offset` también continúa
    r2 = {"slots": slots(("musica", 3000), ("musica", 3000), ("musica", 100)), "formula": patron((ES, 1), (EN, 1))}
    res = resolver_musica(r2)
    assert [len(e["canciones"]) for e in res] == [12, 12, 1]
    assert [c["categoria_id"] for c in res[1]["canciones"]] == [ES, EN] * 6          # 12 es par: el siguiente bloque arranca igual
    assert res[2]["categoria_id"] == ES
    r3 = {"slots": slots(("musica", 3000), ("musica", 1200), ("musica", 100)), "formula": patron((ES, 1), (EN, 1))}
    assert [e["categoria_id"] for e in resolver_musica(r3)] == [ES, ES, EN]                  # 12 + 5 canciones: arranca en la 13.ª


def test_espacio_con_categoria_propia_no_gasta_turno_ni_en_bloque():
    r = {"slots": slots(("musica", 3000, ROCK), ("musica", 1200), ("musica", 100, ROCK), ("musica", 100)),
         "formula": patron((ES, 1), (EN, 1))}
    res = resolver_musica(r)
    assert [c["categoria_id"] for c in res[0]["canciones"]] == [ROCK] * 12 and {c["origen"] for c in res[0]["canciones"]} == {"espacio"}
    assert [c["categoria_id"] for c in res[1]["canciones"]] == [ES, EN, ES, EN, ES]                  # el patrón arranca en 0
    assert res[2]["origen"] == "espacio" and res[3]["categoria_id"] == EN                            # sigue donde iba (la 6.ª)


def test_top_en_bloque_regresivo_progresivo_y_faltantes():
    r = {"slots": slots(("musica", 1200), ("musica", 100)), "formula": top(10, items={10: 7, 9: 8})}
    res = resolver_musica(r)
    assert [(c["posicion"], c["pieza_id"]) for c in res[0]["canciones"]] == [(10, 7), (9, 8), (8, None), (7, None), (6, None)]
    assert res[1]["posicion"] == 5 and posicion_top(r, 1) == 10 and posicion_top(r, 2) == 5
    prog = resolver_musica({"slots": slots(("musica", 1200)), "formula": top(10, "progresivo")})
    assert [c["posicion"] for c in prog[0]["canciones"]] == [1, 2, 3, 4, 5]
    corto = resolver_musica({"slots": slots(("musica", 1200)), "formula": top(3)})                   # faltan posiciones: se cubren las que caben
    assert [c["posicion"] for c in corto[0]["canciones"]] == [3, 2, 1, None, None]
    assert [c["origen"] for c in corto[0]["canciones"]] == ["formula"] * 3 + [None, None]
    assert avisos_reloj({"slots": slots(("musica", 1200)), "formula": top(3)}, {"nombre": "T", "usable": True}) == \
        ["solo se cubren 3 de 5 canciones con el Top 3: los demás quedan sin pieza fijada",
         "el ranking tiene 3 posiciones sin pieza"]


def test_vista_previa_y_avisos_cuentan_canciones():
    sl = slots(("musica", 3000), ("musica", 360))
    assert texto_canciones({"slots": sl}) == "12 canciones + 1"
    assert texto_canciones({"slots": slots(("musica", 200), ("musica", 200), "jingle")}) == "2 canciones"
    assert texto_canciones({"slots": slots(("musica", 200))}) == "1 canción" and texto_canciones({"slots": slots("jingle")}) == ""
    assert texto_canciones({"slots": slots(("musica", 3000))}) == "12 canciones"
    cs = {ES: {"nombre": "ES"}, EN: {"nombre": "EN"}}
    assert vista_bloque(patron((ES, 1), (EN, 1)), cs, 3000) == "50:00 ≈ 12 canciones: " + " · ".join(["ES", "EN"] * 6)
    assert vista_bloque(patron((ES, 1)), cs, 360) == ""                                              # una canción: no es un bloque
    assert vista_bloque(top(5), cs, 1200) == "20:00 ≈ 5 canciones: n.º 5 · n.º 4 · n.º 3 · n.º 2 · n.º 1"
    ok = {"nombre": "T", "usable": True}
    avi = avisos_reloj({"slots": sl, "formula": top(5)}, ok)
    assert avi[0] == "solo se cubren 5 de 13 canciones con el Top 5: los demás quedan sin pieza fijada"   # 12 + 1 canciones, no 2 espacios
    avi = avisos_reloj({"slots": slots(("musica", 480)), "formula": top(10)}, ok)
    assert avi[0] == "solo se cubren 2 de 10 posiciones del Top 10: el reloj tiene pocas canciones"
    assert avisos_reloj({"slots": sl, "formula": patron((ES, 1))}, ok) == []


# --- base: migración 16, tope de 60:00 y geometría ----------------------------------------------------------------------------------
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


def hacer(host, *espacios, formula=True):
    """Un reloj con (tipo, duración, categoría) por espacio; devuelve (id del reloj, ids de espacios, ids de categorías ES y EN)."""
    es = run(host, "categoria.crear", nombre="Rock Anglo")
    en = run(host, "categoria.crear", nombre="Rock en Castellano")
    r = run(host, "reloj.crear", nombre="Reloj Bloque")
    ids = [run(host, "slot.crear", reloj_id=r, tipo=t, duracion_obj_s=d) for t, d in espacios]
    if formula:
        f = run(host, "formula.crear", nombre="1 y 1", tipo="patron")
        for c in (es, en):
            run(host, "formula.paso_agregar", formula_id=f, categoria_id=c, repeticiones=1)
        run(host, "reloj.editar", id=r, formula_id=f)
    return r, ids, (es, en)


def test_tope_de_60_minutos_solo_en_musica(host):
    r, _, _ = hacer(host, formula=False)
    assert run(host, "slot.crear", reloj_id=r, tipo="musica", duracion_obj_s="60:00")
    assert "de 0:01 a 60:00" in err(host, "slot.crear", reloj_id=r, tipo="musica", duracion_obj_s="60:01")
    assert "de 0:01 a 30:00" in err(host, "slot.crear", reloj_id=r, tipo="jingle", duracion_obj_s="31:00")
    m = run(host, "slot.crear", reloj_id=r, tipo="musica", duracion_obj_s="50:00")
    assert "de 0:01 a 30:00" in err(host, "slot.editar", id=m, tipo="jingle")                         # un bloque no se vuelve jingle
    assert host.entities.get("reloj_slot", m)["duracion_obj_s"] == 3000


def test_migracion_16_conserva_las_filas_y_es_idempotente(tmp_path):
    v14.crear(tmp_path / "v14.db").close()
    viejo = sqlite3.connect(str(tmp_path / "v14.db"))
    antes = viejo.execute("SELECT * FROM reloj_slot ORDER BY id").fetchall()
    viejo.close()
    conn = db.connect(tmp_path / "v14.db")
    assert db.version(conn) == len(db.MIGRATIONS) >= 16
    assert [tuple(f) for f in conn.execute("SELECT * FROM reloj_slot ORDER BY id")] == antes and len(antes) == 12
    assert {r["name"] for r in conn.execute("PRAGMA index_list(reloj_slot)")} >= {"idx_slot_reloj", "idx_slot_momento"}
    db.MIGRATIONS[15](conn)                                                                            # idempotente
    assert conn.execute("SELECT COUNT(*) FROM reloj_slot").fetchone()[0] == 12
    conn.execute("UPDATE reloj_slot SET duracion_obj_s = 3600 WHERE id = (SELECT MIN(id) FROM reloj_slot)")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE reloj_slot SET duracion_obj_s = 3601 WHERE id = (SELECT MIN(id) FROM reloj_slot)")
    conn.close()


def test_geometria_un_bloque_es_una_cuña_con_sus_canciones(host):
    r, ids, _ = hacer(host, ("musica", 3000), ("musica", 360), ("jingle", 30))
    plano = formulas.reloj_plano(host.entities, host.entities.get("reloj", r))
    res = resolver_musica(plano)
    cats = {c["id"]: c for c in parrilla.todas(host.entities, "categoria", include_archived=True)}
    g = parrilla.geometria_reloj("R", parrilla.todas(host.entities, "reloj_slot", where={"reloj_id": r}), cats, None, res)
    assert len(g["cunas"]) == 3                                                                         # una cuña por espacio
    bloque, una, jingle = g["cunas"]
    assert bloque["canciones"] == ["Rock Anglo", "Rock en Castellano"] * 6 and bloque["categoria"] == "Rock Anglo"
    assert "canciones" not in una and "canciones" not in jingle                                         # una canción: como hoy
    assert una["categoria"] == "Rock Anglo" and (bloque["ang_hasta"] - bloque["ang_desde"]) == pytest.approx(3000 * 360 / 3600)
    sin = parrilla.geometria_reloj("R", parrilla.todas(host.entities, "reloj_slot", where={"reloj_id": r}), cats)
    assert all("canciones" not in c and "origen" not in c for c in sin["cunas"])                      # sin fórmula: idéntico


# --- panel y cronómetro -------------------------------------------------------------------------------------------------------------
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


def test_panel_reloj_con_bloque_y_formulario_del_espacio(host):
    r, ids, _ = hacer(host, ("musica", 3000), ("musica", 360))
    run(host, "parrilla.abrir", id=r)
    nodos = _tab(host, "Relojes")
    textos = _textos(nodos)
    assert any(t.startswith("Fórmula: «1 y 1»") and t.endswith("Este reloj: 12 canciones + 1") for t in textos)
    props = next(n for n in nodos if n["t"] == "custom" and n["component"] == "reloj")["props"]
    assert len(props["cunas"]) == 2 and len(props["cunas"][0]["canciones"]) == 12 and "canciones" not in props["cunas"][1]
    tabla = next(n for n in nodos if n["t"] == "table" and n["columns"][0] == "N.º")
    assert [f[2] for f in tabla["rows"]] == ["12 canciones (fórmula)", "Rock Anglo (fórmula)"]
    run(host, "parrilla.ver", entidad="slot", id=ids[0])
    textos = _textos(_tab(host, "Relojes"))
    assert "Una canción dura unos 4 minutos. Un espacio más largo es un bloque: la fórmula reparte sus canciones." in textos
    assert "50:00 ≈ 12 canciones: " + " · ".join(["Rock Anglo", "Rock en Castellano"] * 6).replace("Rock en Castellano", "Rock en Caste…") in textos
    run(host, "parrilla.ver", entidad="slot", id=ids[1])                                             # una canción: sin vista previa de bloque
    assert not any("≈" in t for t in _textos(_tab(host, "Relojes")))


def test_panel_formulas_agrega_el_ejemplo_del_bloque(host):
    _, _, _ = hacer(host, ("musica", 3000))
    f = parrilla.todas(host.entities, "formula")[0]["id"]
    run(host, "parrilla.ver", entidad="formula", id=f)
    textos = _textos(_tab(host, "Fórmulas"))
    assert any(t.startswith("Una hora de 12 canciones: Rock Anglo · ") for t in textos)
    assert any(t.startswith("Un bloque de música de 50:00 ≈ 12 canciones: Rock Anglo · ") for t in textos)


def test_reloj_js_sintaxis_y_bloque():
    node = shutil.which("node")
    if not node:
        pytest.skip("node no está instalado")
    fuente = (RAIZ / "ui" / "src" / "js" / "components" / "reloj.js").read_text(encoding="utf-8")
    assert "marcaBloque" in fuente and "canciones" in fuente
    copia = Path(__file__).parent / "_reloj_copia.mjs"
    try:
        copia.write_text(fuente, encoding="utf-8")
        out = subprocess.run([node, "--check", str(copia)], capture_output=True, text=True, timeout=30)       # argumentos en array, sin shell
    finally:
        copia.unlink(missing_ok=True)
    assert out.returncode == 0, out.stderr
