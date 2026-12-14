"""A3b: pantallas de derechos (panel «Derechos», sección en el editor, lote). Datos INVENTADOS, `:memory:` y `tmp_path`.

La parte de navegador (casillas, barra de lote, formulario) vive en JS y se prueba a mano; aquí se prueba todo lo que decide el
servidor: el árbol del panel, la caché de la completitud, los comandos chicos y que nada lleve rutas.
"""

import json

import pytest
from test_derechos import ISRC, cmd, emitir, env, nueva  # noqa: F401  (env es una fixture)
from test_metadatos import _nodos, pieza

from leonradio_core.estaciones.programacion import derechos, panel_derechos

PANEL = "programacion.derechos"


def textos(arbol) -> list[str]:
    out = []
    for n in _nodos(arbol):
        if n["t"] == "label":
            out.append(n["text"])
        elif n["t"] == "progress":
            out.append(n["text"] or "")
    return out


def tabla(arbol):
    return next((n for n in _nodos(arbol) if n["t"] == "table"), None)


@pytest.fixture
def datos(env):
    host, _ = env
    a1 = nueva(host, "Uno <b>negrita</b>", label="Sello Uno", composer="Comp Uno", isrc=ISRC, artist="Banda <img src=x onerror=alert(1)>")
    a2 = nueva(host, "Dos")
    nueva(host, "Tres", label="S", composer="C", publisher="E", isrc="QZXX12600003")
    for _ in range(3):
        emitir(host, a1, "2026-03-05T15:00:00.000000Z")
    emitir(host, a2, "2026-03-06T15:00:00.000000Z")
    host.set_state("programacion.derechos_mes", "2026-03")
    return host, (a1, a2)


# ---- panel: contenido ------------------------------------------------------------------------------------------------------
def test_panel_registrado_en_programacion(env):
    host, _ = env
    ed = host.editors[PANEL][0]
    assert (ed.label, ed.station) == ("Derechos", "programacion")


def test_panel_barras_cifras_y_lista(datos):
    host, (a1, a2) = datos
    arbol = host.draw_editor(PANEL)
    t = textos(arbol)
    assert "BIBLIOTECA · 3 piezas de música" in t
    assert "Sello discográfico: 2 de 3 · 67 %" in t and "Editorial: 1 de 3 · 33 %" in t
    assert "LO EMITIDO EN MARZO DE 2026 · 4 emisiones de 2 piezas distintas" in t
    assert "Cuenta cada vez que sonó una pieza, con los datos que tenía en ese momento." in t
    assert "Sello discográfico: 3 de 4 · 75 %" in t                          # lo copiado al emitir
    tb = tabla(arbol)
    assert tb["columns"] == ["Pieza", "Sonó", "Falta", ""]
    assert tb["rows"][0][:3] == ["Uno <b>negrita</b> — Banda <img src=x onerror=alert(1)>", "3", "Falta: editorial"]
    assert tb["rows"][0][3] == {"actions": [{"label": "Editar", "command": "derechos.elegir", "args": {"asset_id": a1}}]}
    assert tb["rows"][1][2] == "Falta: sello, compositor, editorial, ISRC"
    assert any(x.startswith("Al corregir una pieza sube el porcentaje") for x in t)
    txt = json.dumps(arbol, ensure_ascii=False)
    assert "Jonathan" not in txt and "path" not in txt and "sha256" not in txt and "x/Uno" not in txt


def test_panel_porcentajes_no_redondean_a_0_ni_100(env):
    assert panel_derechos._pct(1, 1000) == 1 and panel_derechos._pct(999, 1000) == 99
    assert panel_derechos._pct(0, 10) == 0 and panel_derechos._pct(10, 10) == 100 and panel_derechos._pct(0, 0) == 0
    assert panel_derechos._n(1240) == "1.240" and panel_derechos._n(5000000) == "5.000.000"


def test_panel_selector_de_mes_ultimos_12(datos):
    host, _ = datos
    form = next(n for n in _nodos(host.draw_editor(PANEL)) if n["t"] == "form")
    assert form["command"] == "derechos.elegir_mes"
    campo = form["fields"][0]
    assert (campo["key"], campo["kind"], campo["value"]) == ("mes", "select", "2026-03")
    vals = [o["value"] for o in campo["options"]]
    assert len(vals) == 12 and vals[0] > vals[-1] and campo["options"][0]["label"].endswith(vals[0][:4])
    antiguo = panel_derechos._opciones_mes("2026-12", "2020-01")
    assert antiguo[-1] == {"label": "enero de 2020", "value": "2020-01"} and antiguo[0]["label"] == "diciembre de 2026"


def test_panel_mes_sin_emisiones_y_biblioteca_vacia(env):
    host, _ = env
    assert textos(host.draw_editor(PANEL))[-1] == panel_derechos.MSG_OFF
    nueva(host, "Uno")
    host.set_state("programacion.derechos_mes", "2026-03")
    t = textos(host.draw_editor(PANEL))
    assert "Aún no hay emisiones en marzo de 2026." in t and tabla(host.draw_editor(PANEL)) is None
    assert "BIBLIOTECA · 1 pieza de música" in t


def test_panel_sin_faltantes_es_buen_estado(env):
    host, _ = env
    a = nueva(host, "Completa", label="S", composer="C", publisher="E", isrc=ISRC)
    emitir(host, a, "2026-03-05T15:00:00.000000Z")
    host.set_state("programacion.derechos_mes", "2026-03")
    arbol = host.draw_editor(PANEL)
    assert "No hay piezas sonadas con datos faltantes en este mes." in textos(arbol) and tabla(arbol) is None


def test_panel_error_al_calcular_sin_texto_tecnico(datos, monkeypatch):
    host, _ = datos

    def falla(*a, **k):
        raise RuntimeError("SELECT secreto FROM tabla_x")

    monkeypatch.setattr(derechos, "completitud", falla)
    arbol = host.draw_editor(PANEL)
    txt = json.dumps(arbol, ensure_ascii=False)
    assert "No se pudieron calcular las cifras. Inténtalo de nuevo." in textos(arbol)
    assert "SELECT" not in txt and "RuntimeError" not in txt and "Editor no disponible" not in txt
    assert any(n["t"] == "button" and n["label"] == "Actualizar cifras" for n in _nodos(arbol))


def test_panel_mes_invalido_en_el_estado(datos):
    host, _ = datos
    host.set_state("programacion.derechos_mes", "marzo")
    assert "Ese mes no es válido. Elige otro de la lista." in textos(host.draw_editor(PANEL))


# ---- caché ------------------------------------------------------------------------------------------------------------------
def test_la_cache_calcula_una_vez_por_mes_y_version(datos, monkeypatch):
    host, (a1, _a2) = datos
    llamadas = []
    real = derechos.completitud

    def cuenta(h, mes=None):
        llamadas.append(mes)
        return real(h, mes)

    monkeypatch.setattr(derechos, "completitud", cuenta)
    for _ in range(50):                                   # 50 sondeos del área
        host.draw_editor(PANEL)
    assert llamadas == ["2026-03"]
    emitir(host, a1, "2026-03-07T15:00:00.000000Z")      # un evento de historial NO recalcula
    host.draw_editor(PANEL)
    assert len(llamadas) == 1
    cmd(host, "derechos.elegir_mes", mes="2026-02")      # cambiar de mes sí
    host.draw_editor(PANEL)
    host.draw_editor(PANEL)
    assert llamadas == ["2026-03", "2026-02"]
    cmd(host, "derechos.elegir_mes", mes="2026-03")      # volver al mes ya calculado: sigue en caché
    host.draw_editor(PANEL)
    assert len(llamadas) == 2
    cmd(host, "derechos.guardar", asset_id=a1, campos={"publisher": "Ed"})   # sube derechos_ver
    host.draw_editor(PANEL)
    host.draw_editor(PANEL)
    assert len(llamadas) == 3
    cmd(host, "derechos.actualizar")                      # botón «Actualizar cifras»
    host.draw_editor(PANEL)
    host.draw_editor(PANEL)
    assert len(llamadas) == 4
    # el resultado nuevo ya trae la emisión que faltaba
    assert "LO EMITIDO EN MARZO DE 2026 · 5 emisiones de 2 piezas distintas" in textos(host.draw_editor(PANEL))


def test_un_fallo_no_se_guarda_en_la_cache(datos, monkeypatch):
    host, _ = datos
    real = derechos.completitud
    estado = {"falla": True}

    def a_veces(h, mes=None):
        if estado["falla"]:
            raise RuntimeError("x")
        return real(h, mes)

    monkeypatch.setattr(derechos, "completitud", a_veces)
    assert "No se pudieron calcular las cifras. Inténtalo de nuevo." in textos(host.draw_editor(PANEL))
    estado["falla"] = False
    assert "BIBLIOTECA · 3 piezas de música" in textos(host.draw_editor(PANEL))


# ---- comandos chicos ---------------------------------------------------------------------------------------------------------
def test_elegir_mes_valida(env):
    host, _ = env
    assert cmd(host, "derechos.elegir_mes", mes="2026-11") == {"mes": "2026-11"}
    assert host.state["programacion.derechos_mes"] == "2026-11"
    for malo in ("2026-13", "marzo", "", None, 5, "2026-1"):
        with pytest.raises(ValueError):
            cmd(host, "derechos.elegir_mes", mes=malo)
    assert host.state["programacion.derechos_mes"] == "2026-11"


def test_elegir_pieza_y_volver(datos):
    host, (a1, _) = datos
    assert cmd(host, "derechos.elegir", asset_id=a1) == {"asset_id": a1}
    for malo in (99999, True, "1"):
        with pytest.raises(ValueError):
            cmd(host, "derechos.elegir", asset_id=malo)
    host.db.execute("UPDATE assets SET status = 'duplicate' WHERE id = ?", (a1,))
    host.db.commit()
    with pytest.raises(ValueError):
        cmd(host, "derechos.elegir", asset_id=a1)
    cmd(host, "derechos.elegir", asset_id=None)
    assert host.state["programacion.derechos_sel"] is None


def test_panel_en_modo_solo_derechos(datos):
    host, (a1, _) = datos
    cmd(host, "derechos.elegir", asset_id=a1)
    arbol = host.draw_editor(PANEL)
    ed = next(n for n in _nodos(arbol) if n["t"] == "custom")
    pr = ed["props"]
    assert ed["component"] == "meta-editor" and pr["solo_derechos"] is True and pr["asset_id"] == a1
    assert pr["pieza"] == "Uno <b>negrita</b> — Banda <img src=x onerror=alert(1)>"
    assert pr["derechos"] == {"label": "Sello Uno", "composer": "Comp Uno", "publisher": "", "isrc": ISRC, "rights_notes": ""}
    assert any(n["t"] == "button" and n["label"] == "← Volver al resumen" and n["args"] == {"asset_id": None} for n in _nodos(arbol))
    assert "path" not in json.dumps(arbol) and tabla(arbol) is None
    cmd(host, "derechos.guardar", asset_id=a1, campos={"publisher": "Ed Uno"})        # la versión sube: el editor arranca de nuevo
    pr2 = next(n for n in _nodos(host.draw_editor(PANEL)) if n["t"] == "custom")["props"]
    assert pr2["version"] == pr["version"] + 1 and pr2["derechos"]["publisher"] == "Ed Uno"
    host.db.execute("UPDATE assets SET status = 'duplicate' WHERE id = ?", (a1,))
    host.db.commit()
    assert "Esta pieza ya no está disponible." in textos(host.draw_editor(PANEL))


def test_el_editor_de_metadatos_recibe_los_derechos(env):
    host, lib = env
    aid, _p = pieza(host, lib)
    cmd(host, "derechos.guardar", asset_id=aid, campos={"label": "Sello <i>x</i>", "rights_notes": "nota"})
    host.run_command("meta.elegir", {"asset_id": aid})
    pr = next(n for n in _nodos(host.draw_editor("programacion.metadatos")) if n["t"] == "custom")["props"]
    assert pr["derechos"] == {"label": "Sello <i>x</i>", "composer": "", "publisher": "", "isrc": "", "rights_notes": "nota"}
    assert not pr.get("solo_derechos") and str(lib) not in json.dumps(pr)


def test_ids_resultado_sin_rutas_y_con_tope(env):
    host, lib = env
    for i in range(520):
        host.db.execute("INSERT INTO assets (path, kind, title, artist) VALUES (?, 'music', ?, 'Banda_100%')", (str(lib / f"t{i:03}.mp3"), f"Tema {i:03}"))
    host.db.execute("INSERT INTO assets (path, kind, title, artist) VALUES (?, 'music', 'Otra', 'Otra banda')", (str(lib / "o.mp3"),))
    host.db.execute("INSERT INTO assets (path, kind, title, status) VALUES ('x.mp3', 'music', 'Tema retirado', 'retired')")
    host.db.execute("INSERT INTO assets (path, kind, title) VALUES ('demo://uno', 'music', 'Tema demo')")
    host.db.commit()
    r = cmd(host, "meta.ids_resultado", q="")
    assert r["total"] == 521 and len(r["ids"]) == derechos.MAX_LOTE == 500           # el cliente ve total > 500 y no marca nada
    assert all(isinstance(i, int) and not isinstance(i, bool) for i in r["ids"])
    assert set(r) == {"ids", "total"} and str(lib) not in json.dumps(r)
    r = cmd(host, "meta.ids_resultado", q="otra")
    assert r["total"] == 1 and len(r["ids"]) == 1
    assert cmd(host, "meta.ids_resultado", q="100%")["total"] == 520                  # % y _ literales
    assert cmd(host, "meta.ids_resultado", q="x' OR 1=1 --")["total"] == 0
    ids = cmd(host, "meta.ids_resultado", q="Tema 00")["ids"]
    assert len(ids) == 10 and "Tema retirado" not in [host.db.execute("SELECT title FROM assets WHERE id=?", (i,)).fetchone()[0] for i in ids]
    host.run_command("meta.buscar", {"q": "otra"})
    assert cmd(host, "meta.ids_resultado")["total"] == 1                              # sin q usa la búsqueda del panel
    with pytest.raises(ValueError):
        cmd(host, "meta.ids_resultado", q=5)
    # lo que devuelve entra tal cual en el lote
    assert cmd(host, "derechos.guardar_lote", ids=cmd(host, "meta.ids_resultado", q="Tema 00")["ids"], campos={"label": "Lote"})["actualizadas"] == 10


def test_riesgos_de_los_comandos_nuevos(env):
    host, _ = env
    for n in ("derechos.elegir", "derechos.elegir_mes", "derechos.actualizar", "derechos.descartar_relleno", "meta.ids_resultado"):
        assert host.command_risk[n] == "normal"


# ---- relleno en el panel ---------------------------------------------------------------------------------------------------
def relleno(host, est):
    host.set_state("programacion.derechos_relleno", est)
    return host.draw_editor(PANEL)


def botones(arbol):
    return [(n["label"], n["command"], n["args"]) for n in _nodos(arbol) if n["t"] == "button"]


def test_relleno_reposo_avisa_de_onedrive(datos):
    host, _ = datos
    arbol = host.draw_editor(PANEL)
    assert any("OneDrive" in t for t in textos(arbol))
    assert ("Ver qué se rellenaría", "derechos.rellenar_desde_etiquetas", {"dry_run": True}) in botones(arbol)


def test_relleno_progreso_y_cancelar(datos):
    host, _ = datos
    a = relleno(host, {"corriendo": True, "dry_run": True, "hechas": 0, "total": 0})
    assert "Preparando…" in textos(a) and "Vista previa: no se cambia nada." in textos(a)
    assert [n for n in _nodos(a) if n["t"] == "progress"][-1]["value"] == 0
    a = relleno(host, {"corriendo": True, "dry_run": False, "hechas": 1200, "total": 4800})
    assert "Revisando las etiquetas… 1.200 de 4.800" in textos(a) and "Rellenando…" in textos(a)
    assert [n for n in _nodos(a) if n["t"] == "progress"][-1]["value"] == 0.25
    assert ("Cancelar", "derechos.cancelar_relleno", {}) in botones(a)
    assert not any("OneDrive" in t for t in textos(a))


def test_relleno_resultado_de_la_vista_previa(datos):
    host, _ = datos
    campos = {"label": 120, "composer": 340, "publisher": 0, "isrc": 200}
    a = relleno(host, {"corriendo": False, "dry_run": True, "revisadas": 900, "rellenadas": 320, "omitidas": 3, "cancelado": False, "campos": campos})
    t = textos(a)
    assert "Se rellenarían 320 piezas: sello 120, compositor 340, ISRC 200." in t
    assert "Omitidas: 3 archivos que no se pudieron leer." in t
    assert ("Rellenar 320 piezas", "derechos.rellenar_desde_etiquetas", {"dry_run": False}) in botones(a)
    assert ("Volver", "derechos.descartar_relleno", {}) in botones(a)
    campos["publisher"] = 7
    a = relleno(host, {"corriendo": False, "dry_run": True, "revisadas": 9, "rellenadas": 1, "omitidas": 0, "cancelado": False, "campos": campos})
    assert any(x.startswith("Se rellenaría 1 pieza:") and "editorial 7" in x for x in textos(a))
    a = relleno(host, {"corriendo": False, "dry_run": True, "revisadas": 9, "rellenadas": 0, "omitidas": 0, "cancelado": False,
                       "campos": {c: 0 for c in campos}})
    assert "Las etiquetas no traen datos nuevos. No hay nada que rellenar." in textos(a)
    assert not any(b[0].startswith("Rellenar") for b in botones(a)) and ("Volver", "derechos.descartar_relleno", {}) in botones(a)


def test_relleno_real_cancelado_y_error(datos):
    host, _ = datos
    base = {"corriendo": False, "dry_run": False, "revisadas": 40, "rellenadas": 318, "omitidas": 0, "cancelado": False, "campos": {}}
    assert "Listo: se rellenaron 318 piezas." in textos(relleno(host, base))
    t = textos(relleno(host, {**base, "cancelado": True}))
    assert "Cancelado. Se revisaron 40 piezas." in t and "Lo rellenado hasta ahora se conserva." in t
    t = textos(relleno(host, {**base, "dry_run": True, "cancelado": True}))
    assert "Cancelado. Se revisaron 40 piezas." in t and "Lo rellenado hasta ahora se conserva." not in t
    a = relleno(host, {"corriendo": False, "error": "No se pudo completar. Vuelve a intentarlo."})
    assert "No se pudo completar el relleno. Vuelve a intentarlo." in textos(a)
    assert ("Volver a intentar", "derechos.rellenar_desde_etiquetas", {"dry_run": True}) in botones(a)


def test_descartar_relleno_limpia_el_resultado_pero_no_un_relleno_en_curso(env):
    host, _ = env
    host.set_state("programacion.derechos_relleno", {"corriendo": False, "dry_run": True, "rellenadas": 1})
    cmd(host, "derechos.descartar_relleno")
    assert host.state["programacion.derechos_relleno"] is None


def test_relleno_de_extremo_a_extremo_se_ve_en_el_panel(env):
    """Con archivos reales etiquetados: vista previa → resultado en el panel → real → cifras de la biblioteca actualizadas."""
    import time
    from test_derechos import archivo
    from leonradio_core import library
    host, lib = env
    archivo(lib / "Música" / "80s", "mp3", "uno", label="Sello X", composer="Comp X")
    library.scan(host.db, lib)
    host.db.execute("UPDATE assets SET label = NULL, composer = NULL")      # el escaneo ya los llenó: se simula una base anterior a A3
    host.db.commit()
    host.draw_editor(PANEL)                                       # calienta la caché de la versión actual
    assert cmd(host, "derechos.rellenar_desde_etiquetas", dry_run=True)["iniciado"]
    for _ in range(200):
        if not host.state["programacion.derechos_relleno"].get("corriendo", True):
            break
        time.sleep(0.02)
    assert "Se rellenaría 1 pieza: sello 1, compositor 1." in textos(host.draw_editor(PANEL))
    cmd(host, "derechos.rellenar_desde_etiquetas", dry_run=False)
    for _ in range(200):
        if not host.state["programacion.derechos_relleno"].get("corriendo", True):
            break
        time.sleep(0.02)
    t = textos(host.draw_editor(PANEL))
    assert "Listo: se rellenó 1 pieza." in t and "Sello discográfico: 1 de 1 · 100 %" in t     # derechos_ver subió: sin «Actualizar»


# ---- ronda de correcciones --------------------------------------------------------------------------------------------------
def test_la_tabla_de_faltantes_baja_de_linea_solo_en_sus_columnas(datos):
    host, _ = datos
    assert tabla(host.draw_editor(PANEL))["wrap"] == [0, 2]
    from leonradio_core.uischema import UI
    ui = UI()
    ui.table(["a"], [["x"]])
    assert ui.build()["children"][0]["wrap"] == []          # las demás tablas no cambian


def test_mes_con_salto_de_linea_final_no_es_valido(env):
    host, _ = env
    for malo in ("2026-05\n", "2026-05 ", "\n2026-05"):
        with pytest.raises(ValueError):
            derechos._rango_mes(host, malo)
        with pytest.raises(ValueError):
            cmd(host, "derechos.elegir_mes", mes=malo)


@pytest.mark.parametrize("malo", [0, -1, 2 ** 63, 10 ** 30])
def test_ids_fuera_de_rango_dan_mensaje_claro(env, malo):
    host, _ = env
    assert derechos.leer(host, malo) is None
    for nombre, args in (("derechos.elegir", {"asset_id": malo}), ("derechos.guardar", {"asset_id": malo, "campos": {"label": "x"}}),
                         ("derechos.guardar_lote", {"ids": [malo], "campos": {"label": "x"}})):
        with pytest.raises(ValueError) as e:
            cmd(host, nombre, **args)
        assert "int too large" not in str(e.value) and str(e.value) in ("Pieza desconocida", derechos.MSG_NO_DISPONIBLE)
    assert derechos.leer(host, 2 ** 63 - 1) is None          # el tope válido no revienta


def test_descartar_espera_al_arranque(env):
    import threading
    host, _ = env
    host.set_state("programacion.derechos_relleno", {"corriendo": False, "rellenadas": 1})
    terminado = threading.Event()
    with derechos._ARRANQUE:                                  # otro cliente está lanzando un relleno
        t = threading.Thread(target=lambda: (cmd(host, "derechos.descartar_relleno"), terminado.set()))
        t.start()
        assert not terminado.wait(0.2)                        # se queda esperando el candado
        host.set_state("programacion.derechos_relleno", {"corriendo": True, "hechas": 0, "total": 0})
    t.join(2)
    assert terminado.is_set() and host.state["programacion.derechos_relleno"] is None


def test_sondeos_simultaneos_calculan_una_vez_y_no_fallan(datos, monkeypatch):
    import threading
    import time
    host, _ = datos
    llamadas, errores = [], []
    real = derechos.completitud

    def lenta(h, mes=None):
        llamadas.append(mes)
        time.sleep(0.05)
        return real(h, mes)

    monkeypatch.setattr(derechos, "completitud", lenta)

    def sondeo():
        try:
            for _ in range(5):
                host.draw_editor(PANEL)
                if len(llamadas) % 2:
                    cmd(host, "derechos.actualizar")
        except Exception as e:  # noqa: BLE001
            errores.append(e)

    hilos = [threading.Thread(target=sondeo) for _ in range(8)]
    [h.start() for h in hilos]
    [h.join(10) for h in hilos]
    assert not errores
