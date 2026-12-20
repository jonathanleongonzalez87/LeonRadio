"""A4b: generador de la cola desde la parrilla. `:memory:` o `tmp_path`, datos inventados, `Playout` sobre salida nula (nada suena)."""

import json
import sqlite3
import time
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from leonradio_core import builtin, db, estaciones, sdk
from leonradio_core.engine.output import NullOutput
from leonradio_core.estaciones.programacion import generador, parrilla
from leonradio_core.estaciones.programacion.panel_generador import GeneradorPanel
from leonradio_core.server import create_app
from leonradio_core.uischema import UI

BOG = timezone(timedelta(hours=-5))
LUNES = 7                                                      # 7 de diciembre de 2026 es lunes
AHORA = datetime(2026, 12, 7, 8, 20, tzinfo=BOG)


def run(host, name, **args):
    return host.run_command(name, args)


def err(host, name, **args) -> str:
    with pytest.raises(ValueError) as exc:
        run(host, name, **args)
    return str(exc.value)


def cuando(h, m=0, dia=LUNES):
    return datetime(2026, 12, dia, h, m, tzinfo=BOG)


@pytest.fixture(autouse=True)
def fijar(monkeypatch):
    monkeypatch.setattr(parrilla, "zona", lambda config: BOG)             # sin `tzdata` en Windows: zona fija y conocida
    monkeypatch.setattr(generador, "_ahora", lambda host: AHORA)


@pytest.fixture
def host():
    h = sdk.Host(":memory:")
    estaciones.register_all(h)
    return h


def pieza(host, titulo, seg, kind="music", decade=None, status="active", path=None, artist="Artista Uno"):
    with host.db_lock:
        cur = host.db.execute("INSERT INTO assets (path, kind, title, artist, duration_ms, decade, status) VALUES (?,?,?,?,?,?,?)",
                              (path or f"demo://{kind}/{titulo}", kind, titulo, artist, int(seg * 1000), decade, status))
        host.db.commit()
    return cur.lastrowid


def momento(host, nombre):
    return host.entities.list("momento", where={"nombre": nombre})["items"][0]["id"]


def parrilla_basica(host):
    """Franjas, semana vigente y las asignaciones de reloj se agregan con `asignar`."""
    d = {n: run(host, "daypart.crear", nombre=n, desde=a, hasta=b) for n, a, b in
         (("Mañana", "06:00", "12:00"), ("Tarde", "12:00", "19:00"))}
    run(host, "semana.crear", nombre="Parrilla 2026", vigente_desde="2026-12-01")
    return d


def reloj(host, nombre, *espacios, **kw):
    """Cada espacio: dict de `slot.crear` (sin `reloj_id`)."""
    r = run(host, "reloj.crear", nombre=nombre, **kw)
    ids = [run(host, "slot.crear", reloj_id=r, **e) for e in espacios]
    return r, ids


def asignar(host, d, reloj_id, franja="Mañana", dia=0):
    return run(host, "parrilla.crear", dias=[dia], daypart_id=d[franja], reloj_id=reloj_id)


def ids_de(p):
    return [i["id"] for i in p["items"] if i["file"] == "audio"]


def titulos(p):
    return [i["title"] for i in p["items"]]


def hora_de(p, n=0):
    return p["horas"][n]


# --- 1. pureza ----------------------------------------------------------------------------------------------------------------
def test_proponer_no_escribe_ni_toca_el_playout(host):
    d = parrilla_basica(host)
    r, _ = reloj(host, "Reloj Rock Uno", dict(tipo="musica", duracion_obj_s="10:00"), dict(tipo="jingle", duracion_obj_s=15))
    asignar(host, d, r)
    for n in range(8):
        pieza(host, f"Pieza {n:03d}", 200)
    pieza(host, "Jingle 001", 10, kind="jingle")

    class Espia:
        llamadas = []

        def __getattr__(self, nombre):
            def f(*a, **k):
                Espia.llamadas.append(nombre)
            return f

    host.playout = Espia()
    antes_db, antes_estado = host.db.total_changes, dict(host.state)
    p = generador.proponer(host, cuando(8, 15), 2, semilla=5)
    assert host.db.total_changes == antes_db and host.state == antes_estado and Espia.llamadas == []
    assert set(p) == {"semilla", "generado", "inicio", "fin", "horas", "avisos", "items", "planeado_s", "real_s", "reservado_s"}
    assert set(p["horas"][0]) == {"inicio", "fin", "celda", "planeado_s", "real_s", "reservado_s", "filas"}
    assert p["items"] and all(i["file"] in ("audio", "event", "other") for i in p["items"])


# --- 2. qué horas -------------------------------------------------------------------------------------------------------------
def test_redondeo_a_la_hora_en_punto_y_zona(host):
    assert generador.proponer(host, cuando(8, 15))["inicio"] == cuando(9).isoformat()
    assert generador.proponer(host, cuando(9, 0))["inicio"] == cuando(9).isoformat()
    assert generador.proponer(host, datetime(2026, 12, 7, 13, 15, tzinfo=timezone.utc))["inicio"] == cuando(9).isoformat()   # 08:15 Bogotá
    assert generador.proponer(host, datetime(2026, 12, 7, 8, 15))["inicio"] == cuando(9).isoformat()                          # naive = local
    assert generador.proponer(host, cuando(9, 0, ), 3)["fin"] == cuando(12).isoformat()


@pytest.mark.parametrize("malo", [0, 5, True, "2", 2.0, None])
def test_horas_fuera_de_rango(host, malo):
    with pytest.raises(ValueError, match="elige entre 1 y 4 horas"):
        generador.proponer(host, cuando(9), malo)


# --- 3. determinismo ----------------------------------------------------------------------------------------------------------
def test_misma_semilla_misma_lista(host):
    d = parrilla_basica(host)
    r, _ = reloj(host, "Reloj Rock Uno", *[dict(tipo="musica", duracion_obj_s=200)] * 8)
    asignar(host, d, r)
    for n in range(20):
        pieza(host, f"Pieza {n:03d}", 200)
    a = generador.proponer(host, cuando(9), 1, semilla=7)
    b = generador.proponer(host, cuando(9), 1, semilla=7)
    c = generador.proponer(host, cuando(9), 1, semilla=8)
    assert ids_de(a) == ids_de(b) and len(ids_de(a)) == 8 and ids_de(a) != ids_de(c)
    sin = generador.proponer(host, cuando(9))
    assert 0 <= sin["semilla"] < 2 ** 32
    assert ids_de(generador.proponer(host, cuando(9), 1, semilla=sin["semilla"])) == ids_de(sin)


# --- 4 y 9. comportamiento por espacio y protegidos ---------------------------------------------------------------------------
def test_comportamientos_y_orden(host):
    d = parrilla_basica(host)
    r, _ = reloj(host, "Reloj Rock Uno",
                 dict(tipo="musica", duracion_obj_s=200),
                 dict(momento_id=momento(host, "Cuña protegida")),
                 dict(tipo="jingle", duracion_obj_s=15),
                 dict(momento_id=momento(host, "Tanda")),
                 dict(momento_id=momento(host, "Mención"), etiqueta="Saludo"),
                 dict(momento_id=momento(host, "Apertura de programa")),
                 dict(momento_id=momento(host, "Cápsula")),
                 dict(tipo="musica", duracion_obj_s=200))
    asignar(host, d, r)
    for n in range(4):
        pieza(host, f"Pieza {n:03d}", 200)
    pieza(host, "Cuña 001", 30, kind="spot")
    pieza(host, "Jingle 001", 10, kind="jingle")
    pieza(host, "Cápsula 001", 40, kind="voice")
    p = generador.proponer(host, cuando(9), 1, semilla=1)
    tipos = [(i["file"], i["kind"]) for i in p["items"]]
    assert tipos == [("audio", "music"), ("audio", "spot"), ("audio", "jingle"), ("event", "marker"), ("other", "note"),
                     ("audio", "voice"), ("audio", "music")]                      # el marcador de programa no entra
    assert p["items"][1]["protegido"] is True and "protegido" not in p["items"][0]
    assert p["items"][3]["title"] == "Inicio de tanda comercial" and p["items"][3]["event"]["duracion_obj_s"] == 180
    assert p["items"][4]["title"] == "Saludo" and p["items"][4]["meta"]["momento_id"] == momento(host, "Mención")
    filas = hora_de(p)["filas"]
    assert [f["en_cola"] for f in filas] == [True, True, True, True, True, False, True, True]
    assert filas[5]["tipo"] == "Marcador" and hora_de(p)["planeado_s"] == 200 + 30 + 15 + 180 + 30 + 30 + 60 + 200


def test_hueco_de_otro_momento_y_comportamiento_manda_sobre_tipo(host):
    d = parrilla_basica(host)
    host.entities.writer("programacion").create("momento", {"nombre": "Hueco de patrocinio", "comportamiento": "hueco"}, who="local")
    r, _ = reloj(host, "Reloj Rock Uno", dict(momento_id=momento(host, "Hueco de patrocinio"), duracion_obj_s=60))
    asignar(host, d, r)
    p = generador.proponer(host, cuando(9), 1, semilla=1)
    assert titulos(p) == ["Hueco: Hueco de patrocinio"]
    # un espacio de tipo «mención» sin momento es una nota
    r2, _ = reloj(host, "Reloj Acústico", dict(tipo="mencion", duracion_obj_s=30, etiqueta="Clima"))
    asignar(host, d, r2, dia=1)
    p2 = generador.proponer(host, cuando(9, dia=LUNES + 1), 1, semilla=1)
    assert (p2["items"][0]["file"], p2["items"][0]["title"]) == ("other", "Clima")


def test_cuna_protegida_conserva_su_posicion(host):
    d = parrilla_basica(host)
    r, _ = reloj(host, "Reloj Rock Uno", dict(tipo="musica", duracion_obj_s=200), dict(momento_id=momento(host, "Cuña protegida")),
                 dict(tipo="musica", duracion_obj_s=200), dict(momento_id=momento(host, "Tanda")))
    asignar(host, d, r)
    for n in range(5):
        pieza(host, f"Pieza {n:03d}", 200)
    pieza(host, "Cuña 001", 30, kind="spot")
    p = generador.proponer(host, cuando(9), 1, semilla=3)
    assert [i["kind"] for i in p["items"]] == ["music", "spot", "music", "marker"]
    assert p["items"][1]["protegido"] is True


# --- 5. bloque con duración real ----------------------------------------------------------------------------------------------
def test_bloque_se_detiene_en_la_suma_mas_cercana(host):
    d = parrilla_basica(host)
    r, _ = reloj(host, "Reloj Rock Uno", dict(tipo="musica", duracion_obj_s="50:00"))
    asignar(host, d, r)
    for n in range(30):
        pieza(host, f"Pieza {n:03d}", 230)                                   # 3:50
    p = generador.proponer(host, cuando(9), 1, semilla=1)
    assert len(ids_de(p)) == 13 and hora_de(p)["real_s"] == 2990               # 49:50, no 12 ni 14
    assert len(set(ids_de(p))) == 13


def test_bloque_con_una_cancion_mas_larga_que_el_espacio(host):
    d = parrilla_basica(host)
    r, _ = reloj(host, "Reloj Rock Uno", dict(tipo="musica", duracion_obj_s="3:00"))
    asignar(host, d, r)
    for n in range(5):
        pieza(host, f"Pieza {n:03d}", 210)
    assert len(ids_de(generador.proponer(host, cuando(9), 1, semilla=1))) == 1


def test_bloque_de_duraciones_variadas_no_pasa_de_cuarenta(host):
    d = parrilla_basica(host)
    r, _ = reloj(host, "Reloj Rock Uno", dict(tipo="musica", duracion_obj_s="60:00"))
    asignar(host, d, r)
    for n in range(100):
        pieza(host, f"Pieza {n:03d}", 20 + (n % 7) * 5)
    p = generador.proponer(host, cuando(9), 1, semilla=1)
    assert len(ids_de(p)) == generador.MAX_CANCIONES_ESPACIO


# --- 6. fórmulas y Top ---------------------------------------------------------------------------------------------------------
def test_patron_uno_y_uno_alterna_con_los_criterios(host):
    d = parrilla_basica(host)
    a, b = run(host, "categoria.crear", nombre="Ochentas"), run(host, "categoria.crear", nombre="Noventas")
    run(host, "categoria.criterio_agregar", categoria_id=a, dimension="decada", valor="80s")
    run(host, "categoria.criterio_agregar", categoria_id=b, dimension="decada", valor="90s")
    f = run(host, "formula.crear", nombre="Alterna", tipo="patron")
    run(host, "formula.paso_agregar", formula_id=f, categoria_id=a, repeticiones=1)
    run(host, "formula.paso_agregar", formula_id=f, categoria_id=b, repeticiones=1)
    r, _ = reloj(host, "Reloj Rock Uno", dict(tipo="musica", duracion_obj_s="16:00"), formula_id=f)   # 4 canciones de 4:00
    asignar(host, d, r)
    for n in range(6):
        pieza(host, f"Ochentas {n}", 240, decade="80s")
        pieza(host, f"Noventas {n}", 240, decade="90s")
    pieza(host, "Sin década", 240)
    p = generador.proponer(host, cuando(9), 1, semilla=2)
    assert [t.split()[0] for t in titulos(p)] == ["Ochentas", "Noventas", "Ochentas", "Noventas"]
    # el bloque pide más canciones que la lista estimada (duraciones cortas): el patrón continúa en ciclo
    host.db.execute("UPDATE assets SET duration_ms = 120000 WHERE title != 'Sin década'")
    host.db.commit()
    p = generador.proponer(host, cuando(9), 1, semilla=2)
    nombres = [t.split()[0] for t in titulos(p)]
    assert len(nombres) == 8 and nombres == ["Ochentas", "Noventas"] * 4


def _top(host, tamano, posiciones, duracion="20:00"):
    d = parrilla_basica(host)
    rk = run(host, "ranking.crear", nombre="Top de prueba", tamano=tamano)
    piezas = {}
    for pos, activa in posiciones.items():
        piezas[pos] = pieza(host, f"Top {pos}", 240)
        run(host, "ranking.poner", ranking_id=rk, posicion=pos, pieza_id=piezas[pos])
        if not activa:                                                         # se retira de la biblioteca después de entrar al ranking
            host.db.execute("UPDATE assets SET status = 'retired' WHERE id = ?", (piezas[pos],))
            host.db.commit()
    pieza(host, "Otra canción", 240)
    f = run(host, "formula.crear", nombre="Cuenta regresiva", tipo="top", ranking_id=rk)
    r, _ = reloj(host, "Reloj Rock Uno", dict(tipo="musica", duracion_obj_s=duracion), formula_id=f)
    asignar(host, d, r)
    return piezas


def test_top_regresivo_usa_la_pieza_del_ranking(host):
    piezas = _top(host, 5, {n: True for n in range(1, 6)})
    p = generador.proponer(host, cuando(9), 1, semilla=1)
    assert ids_de(p) == [piezas[n] for n in (5, 4, 3, 2, 1)] and not [a for a in p["avisos"] if "Top" in a or "ranking" in a]


def test_top_con_pieza_archivada_omite_la_posicion(host):
    piezas = _top(host, 5, {1: True, 2: True, 3: True, 4: False, 5: True})
    p = generador.proponer(host, cuando(9), 1, semilla=1)
    assert ids_de(p) == [piezas[n] for n in (5, 3, 2, 1)]
    assert "la posición 4 del ranking «Top de prueba» no tiene una canción disponible" in p["avisos"]


def test_top_con_mas_canciones_que_posiciones_se_detiene(host):
    piezas = _top(host, 5, {n: True for n in range(1, 6)}, duracion="30:00")          # 8 canciones estimadas
    p = generador.proponer(host, cuando(9), 1, semilla=1)
    assert ids_de(p) == [piezas[n] for n in (5, 4, 3, 2, 1)]                              # nunca repite ni rellena
    assert any(a.startswith("el Top cubre solo 5 de las 8 canciones de este espacio") for a in p["avisos"])


# --- 7. sin candidatas ----------------------------------------------------------------------------------------------------------
def test_sin_candidatas_no_relaja_el_filtro(host):
    d = parrilla_basica(host)
    c = run(host, "categoria.crear", nombre="Clásicos")
    run(host, "categoria.criterio_agregar", categoria_id=c, dimension="decada", valor="90s")
    r, _ = reloj(host, "Reloj Rock Uno", dict(tipo="musica", duracion_obj_s=200), dict(tipo="musica", duracion_obj_s=200),
                 dict(tipo="musica", duracion_obj_s=200, categoria_id=c))
    asignar(host, d, r)
    for n in range(3):
        pieza(host, f"Pieza {n:03d}", 200, decade="80s")
    p = generador.proponer(host, cuando(9), 1, semilla=1)
    assert len(ids_de(p)) == 2
    assert "sin piezas para música «Clásicos» (espacio 3 del reloj «Reloj Rock Uno»)" in p["avisos"]


def test_protegido_sin_piezas_deja_marcador_y_aviso_primero(host):
    d = parrilla_basica(host)
    r, _ = reloj(host, "Reloj Rock Uno", dict(tipo="musica", duracion_obj_s=200), dict(momento_id=momento(host, "Cuña protegida")),
                 dict(tipo="jingle", duracion_obj_s=15))
    asignar(host, d, r)
    pieza(host, "Pieza 001", 200)
    p = generador.proponer(host, cuando(9), 1, semilla=1)
    assert [i["title"] for i in p["items"][:2]] == ["Pieza 001", "FALTA: Cuña protegida (sin piezas)"]
    assert p["items"][1]["protegido"] is True and p["items"][1]["event"]["type"] == "marker"
    assert p["avisos"][0].startswith("FALTA: Cuña protegida (sin piezas)")
    assert any(a.startswith("sin piezas para Jingle") for a in p["avisos"][1:])          # el no protegido solo avisa


# --- 8. sin repetir -------------------------------------------------------------------------------------------------------------
def test_no_repite_piezas_entre_espacios_ni_horas(host):
    d = parrilla_basica(host)
    r, _ = reloj(host, "Reloj Rock Uno", *[dict(tipo="musica", duracion_obj_s=200)] * 3)
    asignar(host, d, r)
    pieza(host, "Pieza 001", 200)
    pieza(host, "Pieza 002", 200)
    p = generador.proponer(host, cuando(9), 1, semilla=4)
    assert sorted(ids_de(p)) == [1, 2] and len(ids_de(p)) == len(set(ids_de(p)))
    assert any(a.startswith("las reglas de no repetir") for a in p["avisos"])
    for n in range(10):
        pieza(host, f"Pieza {n + 10}", 200)
    p = generador.proponer(host, cuando(9), 2, semilla=4)                                  # 6 espacios en 2 horas, 12 piezas
    assert len(ids_de(p)) == 6 == len(set(ids_de(p)))


# --- 10. casos raros -------------------------------------------------------------------------------------------------------------
def test_hora_sin_celda_y_reloj_sin_espacios_no_cortan(host):
    d = parrilla_basica(host)
    r, _ = reloj(host, "Reloj Rock Uno", dict(tipo="musica", duracion_obj_s=200))
    vacio, (slot,) = reloj(host, "Reloj Sin Espacios", dict(tipo="musica", duracion_obj_s=200))
    asignar(host, d, r)                                                       # lunes 06–12
    asignar(host, d, vacio, franja="Tarde", dia=0)
    run(host, "slot.archivar", id=slot)                                       # queda sin espacios activos
    pieza(host, "Pieza 001", 200)
    p = generador.proponer(host, cuando(11), 3, semilla=1)                      # 11:00 lunes, 12:00 vacío, 13:00 vacío
    assert len(ids_de(p)) == 1 and "el reloj «Reloj Sin Espacios» no tiene espacios" in p["avisos"]
    p = generador.proponer(host, cuando(9, dia=LUNES + 5), 1, semilla=1)           # sábado: sin celda
    assert hora_de(p)["filas"] == [] and "no hay reloj ni programa para sáb 09:00" in p["avisos"]
    assert p["items"] == [] and p["avisos"][-1] == "no hay nada que proponer"


def test_programa_sin_reloj_con_reloj_y_archivado(host):
    d = parrilla_basica(host)
    prog = host.entities.writer("direccion").create("programa", {"nombre": "Programa Prueba"}, who="local")
    r, _ = reloj(host, "Reloj Rock Uno", dict(tipo="musica", duracion_obj_s=200))
    pieza(host, "Pieza 001", 200)
    pieza(host, "Pieza 002", 200)
    fila = run(host, "parrilla.crear", dias=[0], daypart_id=d["Mañana"], programa_id=prog, hora_desde="08:00", hora_hasta="10:00")[0]
    p = generador.proponer(host, cuando(8), 2, semilla=1)
    marcadores = [i["title"] for i in p["items"] if i["kind"] == "marker"]
    assert marcadores == ["Programa: Programa Prueba (08:00–10:00)"]                 # una vez por bloque
    assert "el contenido de «Programa Prueba» lo pone su escaleta" in p["avisos"] and ids_de(p) == []
    p = generador.proponer(host, cuando(9), 1, semilla=1)                            # el bloque ya había empezado: marcador en la primera hora
    assert [i["title"] for i in p["items"]] == ["Programa: Programa Prueba (08:00–10:00)"]
    run(host, "parrilla.editar", id=fila, reloj_programa_id=r)
    p = generador.proponer(host, cuando(8), 2, semilla=1)
    assert [i["kind"] for i in p["items"]] == ["marker", "music", "music"] and "escaleta" not in " ".join(p["avisos"])
    host.entities.writer("direccion").archive("programa", prog, who="local")
    p = generador.proponer(host, cuando(8), 1, semilla=1)
    assert "el programa de las 08:00 está archivado" in p["avisos"] and not [i for i in p["items"] if i["kind"] == "marker"]


# --- 11. duraciones -------------------------------------------------------------------------------------------------------------
def test_avisos_de_duracion(host):
    d = parrilla_basica(host)
    r, _ = reloj(host, "Reloj Rock Uno", dict(tipo="musica", duracion_obj_s="30:00"), dict(tipo="musica", duracion_obj_s="25:00"))
    asignar(host, d, r)
    for n in range(40):
        pieza(host, f"Pieza {n:03d}", 100)
    p = generador.proponer(host, cuando(9), 1, semilla=1)
    h = hora_de(p)
    assert h["planeado_s"] == 3300 and abs(h["real_s"] - 3300) <= 100
    assert "el reloj «Reloj Rock Uno» de las 09:00 suma 55:00 y no 60:00" in p["avisos"]
    assert not any(a.startswith("la hora de las 09:00 queda en") for a in p["avisos"])        # dentro del 10 %
    r2, _ = reloj(host, "Reloj Acústico", dict(tipo="musica", duracion_obj_s="30:00"), dict(tipo="musica", duracion_obj_s="30:00"))
    asignar(host, d, r2, dia=1)
    host.db.execute("DELETE FROM assets WHERE id > 20")
    host.db.commit()
    p = generador.proponer(host, cuando(9, dia=LUNES + 1), 1, semilla=1)
    assert hora_de(p)["real_s"] == 2000 and "la hora de las 09:00 queda en 33:20 de 60:00" in p["avisos"]


# --- 12. privacidad ----------------------------------------------------------------------------------------------------------------
def test_el_estado_publico_no_trae_rutas(host):
    d = parrilla_basica(host)
    r, _ = reloj(host, "Reloj Rock Uno", dict(tipo="musica", duracion_obj_s="10:00"), dict(momento_id=momento(host, "Tanda")))
    asignar(host, d, r)
    for n in range(6):
        pieza(host, f"Pieza {n:03d}", 200, path=f"C:\\Musica\\Secreta\\cancion{n}.mp3")
    run(host, "generador.proponer", dia="2026-12-07", hora="09:00", horas=1)
    texto = json.dumps(host.state, ensure_ascii=False)
    assert "C:" not in texto and ".mp3" not in texto and "Secreta" not in texto and '"path"' not in texto
    fila = host.state["generador.propuesta"]["horas"][0]["filas"][0]
    assert set(fila) == {"tipo", "titulo", "artista", "duracion_s", "en_cola", "espacio", "hora"}


# --- 13. rendimiento ---------------------------------------------------------------------------------------------------------------
def test_diez_mil_piezas_cuatro_horas(host):
    d = parrilla_basica(host)
    a, b = run(host, "categoria.crear", nombre="Ochentas"), run(host, "categoria.crear", nombre="Noventas")
    run(host, "categoria.criterio_agregar", categoria_id=a, dimension="decada", valor="80s")
    run(host, "categoria.criterio_agregar", categoria_id=b, dimension="decada", valor="90s")
    f = run(host, "formula.crear", nombre="Alterna", tipo="patron")
    run(host, "formula.paso_agregar", formula_id=f, categoria_id=a, repeticiones=1)
    run(host, "formula.paso_agregar", formula_id=f, categoria_id=b, repeticiones=1)
    espacios = [dict(tipo="musica", duracion_obj_s=180) for _ in range(14)] + [dict(tipo="jingle", duracion_obj_s=15)] * 3 + \
        [dict(tipo="pisador", duracion_obj_s=8)] * 2 + [dict(momento_id=momento(host, "Tanda"))]
    r, _ = reloj(host, "Reloj Rock Uno", *espacios, formula_id=f)
    asignar(host, d, r)
    asignar(host, d, r, franja="Tarde")
    filas = [(f"demo://m/{n}", "music", f"Pieza {n:05d}", f"Artista {n % 500}", 200000, "80s" if n % 2 else "90s") for n in range(10000)]
    filas += [(f"demo://j/{n}", "jingle", f"Jingle {n}", None, 8000, None) for n in range(60)]
    filas += [(f"demo://p/{n}", "pisador", f"Pisador {n}", None, 5000, None) for n in range(60)]
    host.db.executemany("INSERT INTO assets (path, kind, title, artist, duration_ms, decade) VALUES (?,?,?,?,?,?)", filas)
    host.db.commit()

    consultas = []

    class Cuenta:
        def __init__(self, real):
            self._real = real

        def execute(self, sql, *a):
            consultas.append(sql)
            return self._real.execute(sql, *a)

        def __getattr__(self, n):
            return getattr(self._real, n)

    real = host.db
    host.db = Cuenta(real)
    generador.proponer(host, cuando(9), 4, semilla=1)                                   # calienta importaciones
    consultas.clear()
    t0 = time.perf_counter()
    p = generador.proponer(host, cuando(9), 4, semilla=1)
    ms = (time.perf_counter() - t0) * 1000
    host.db = real
    de_assets = [q for q in consultas if "FROM assets" in q]
    candidatas = [q for q in de_assets if "ORDER BY id" in q]
    assert len(candidatas) <= 4, candidatas                                            # música×2 categorías, jingle, pisador
    assert all(q.lstrip().startswith("SELECT id, duration_ms") for q in candidatas)
    assert sum("WHERE id IN" in q for q in de_assets) == 1                              # los datos completos, en una consulta
    assert not any("SELECT *" in q for q in de_assets)
    assert len(ids_de(p)) > 60 and ms < 200, ms


# --- 14–18. comandos -------------------------------------------------------------------------------------------------------------
def test_riesgo_de_los_comandos_generador(host):
    riesgos = {k: v for k, v in host.command_risk.items() if k.startswith("generador.")}
    assert riesgos == {"generador.campo": "normal", "generador.proponer": "normal", "generador.descartar": "normal",
                       "generador.cargar": "emision", "generador.reglas": "datos"}
    assert host.command_risk["generador.cargar"] == "emision"


def prop_basica(host, n_piezas=6):
    d = parrilla_basica(host)
    r, _ = reloj(host, "Reloj Rock Uno", dict(tipo="musica", duracion_obj_s="10:00"), dict(momento_id=momento(host, "Tanda")))
    asignar(host, d, r)
    for n in range(n_piezas):
        pieza(host, f"Pieza {n:03d}", 200)


def test_proponer_valida_y_deja_resumen(host):
    prop_basica(host)
    assert "esa hora ya pasó: elige la actual o una posterior" in err(host, "generador.proponer", dia="2026-12-07", hora="07:00")
    assert "próximos 7" in err(host, "generador.proponer", dia="2026-12-20", hora="09:00")
    assert "elige entre 1 y 4 horas" in err(host, "generador.proponer", dia="2026-12-07", hora="09:00", horas=5)
    assert "hora en punto" in err(host, "generador.proponer", dia="2026-12-07", hora="09:30")
    assert "propuesta" not in " ".join(k for k, v in host.state.items() if v)
    run(host, "generador.proponer", dia="2026-12-07", hora="08:00", horas="2")             # la hora actual es válida
    a = host.state["generador.propuesta"]
    run(host, "generador.proponer")                                                      # usa el borrador; otra semilla
    b = host.state["generador.propuesta"]
    assert a["semilla"] != b["semilla"] and len(b["horas"]) == 2 and b["ficheros"] > 0
    assert host.state["generador.borrador"] == {"dia": "2026-12-07", "hora": "08:00", "horas": 2}
    run(host, "generador.descartar")
    assert not host.state["generador.propuesta"]
    assert err(host, "generador.cargar") == "no hay propuesta: pulsa «Proponer»"


def test_campo_guarda_borrador(host):
    run(host, "generador.campo", dia="2026-12-09")
    run(host, "generador.campo", clave="horas", valor="3")
    run(host, "generador.campo", hora="10:00")
    assert host.state["generador.borrador"] == {"dia": "2026-12-09", "hora": "10:00", "horas": 3}
    assert "próximos 7" in err(host, "generador.campo", dia="2020-01-01")
    assert err(host, "generador.campo", nada="x") == "el generador no tiene ese campo"


def con_playout(host):
    playout = builtin.register(host, output=NullOutput(), autoplay=False)
    playout.clear("emision")
    return playout


def test_cargar_agrega_al_final_sin_tocar_lo_que_suena(host):
    playout = con_playout(host)
    prop_basica(host)
    previos = [pieza(host, f"Previa {n}", 200, kind="jingle") for n in range(3)]
    for aid in previos:
        playout.add_to("emision", aid)
    playout.transport("emision", "play")
    for _ in range(4):
        playout.tick(0.05)
    antes = [(q["uid"], q["title"]) for q in playout.deck("emision").queue]
    now_antes, playing_antes = host.state["playout.now"]["uid"], host.state["playout.playing"]
    assert playing_antes is True
    run(host, "generador.proponer", dia="2026-12-07", hora="09:00", horas=1)
    k = host.state["generador.propuesta"]["ficheros"]
    assert run(host, "generador.cargar") == {"agregados": k}
    cola = [(q["uid"], q["title"]) for q in playout.deck("emision").queue]
    assert len(cola) == len(antes) + k and cola[:len(antes)] == antes
    assert host.state["playout.now"]["uid"] == now_antes and host.state["playout.playing"] is True
    assert not host.state["generador.propuesta"]
    assert err(host, "generador.cargar") == "no hay propuesta: pulsa «Proponer»"                # doble clic: no duplica
    assert len(playout.deck("emision").queue) == len(antes) + k


def test_cargar_con_cola_vacia_y_en_pausa_sigue_en_pausa(host):
    playout = con_playout(host)
    prop_basica(host)
    run(host, "generador.proponer", dia="2026-12-07", hora="09:00", horas=1)
    k = host.state["generador.propuesta"]["ficheros"]
    run(host, "generador.cargar")
    assert len(playout.deck("emision").queue) == k and not host.state.get("playout.playing")


def test_cargar_rechaza_vieja_hora_pasada_y_sin_playout(host, monkeypatch):
    prop_basica(host)
    run(host, "generador.proponer", dia="2026-12-07", hora="09:00", horas=1)
    assert err(host, "generador.cargar") == "la emisión no está disponible"                  # host sin Playout
    con_playout(host)
    t0 = time.time()
    monkeypatch.setattr(generador, "_ts", lambda: t0 + generador.VENCE_S + 1)
    assert err(host, "generador.cargar") == "la propuesta es vieja (más de 30 min): pulsa «Proponer de nuevo»"
    monkeypatch.setattr(generador, "_ts", lambda: t0)
    assert not host.state["generador.propuesta"]                                              # al fallar por vieja se descartó
    run(host, "generador.proponer", dia="2026-12-07", hora="09:00", horas=1)
    monkeypatch.setattr(generador, "_ahora", lambda h: cuando(10, 30))                       # la hora 09–10 ya terminó
    assert err(host, "generador.cargar") == "esa hora ya pasó: pulsa «Proponer de nuevo» con una hora actual"


def test_generador_no_vacia_ni_quita(host):
    from pathlib import Path
    fuente = Path(generador.__file__).read_text(encoding="utf-8")
    llamadas = [m for m in ("playout.clear", ".clear(", ".remove(", ".move(", ".move_to(") if m in fuente]
    assert llamadas == []
    assert "add_many" in fuente


def test_http_cargar_sin_propuesta_es_400(tmp_path, monkeypatch):
    monkeypatch.setenv("LEONRADIO_CONFIG", str(tmp_path / "ajustes" / "config.json"))
    monkeypatch.setenv("LEONRADIO_DB", str(tmp_path / "ajustes" / "leonradio.db"))
    app = create_app(tick=False, ui_dir=tmp_path / "no-hay-ui", addon_dirs=[])
    with TestClient(app) as c:
        r = c.post("/api/commands/generador.cargar", json={}, headers={"Origin": "http://testserver"})
        assert r.status_code == 400 and "no hay propuesta: pulsa «Proponer»" in r.text
        assert "Traceback" not in r.text and ".py" not in r.text


# --- Playout.add_many -----------------------------------------------------------------------------------------------------------------
def test_add_many_todo_o_nada_y_copias(host):
    from leonradio_core.engine import files
    playout = con_playout(host)
    a = files.audio_file({"id": 1, "kind": "music", "title": "Pieza 001", "duration_ms": 1000, "path": "demo://x"})
    marca = files.event_file("marker", "Inicio de tanda comercial")
    nota = files.other_file("note", "Saludo")
    assert playout.add_many("emision", [a, marca, nota]) == 3
    cola = playout.deck("emision").queue
    assert [q["title"] for q in cola] == ["Pieza 001", "Inicio de tanda comercial", "Saludo"]
    assert {q["uid"] for q in cola}.isdisjoint({a["uid"], marca["uid"], nota["uid"]})
    malo = {**a, "path": None}
    with pytest.raises(ValueError):
        playout.add_many("emision", [a, malo])
    with pytest.raises(ValueError):
        playout.add_many("emision", [a, {"file": "audio"}])
    with pytest.raises(ValueError):
        playout.add_many("emision", [])
    with pytest.raises(ValueError):
        playout.add_many("emision", [a] * 401)
    with pytest.raises(ValueError):
        playout.add_many("no-existe", [a])
    assert len(playout.deck("emision").queue) == 3                                             # nada se insertó a medias


def test_marker_y_note_del_lote_atraviesan_el_motor(host):
    from leonradio_core.engine import files
    playout = con_playout(host)
    pieza(host, "Pieza 001", 0.5)
    playout.add_many("emision", [files.event_file("marker", "Inicio de tanda comercial"), files.other_file("note", "Saludo"),
                                 files.audio_file({"id": 1, "kind": "music", "title": "Pieza 001", "duration_ms": 500, "path": "demo://x"})])
    playout.transport("emision", "play")
    for _ in range(80):
        playout.tick(0.05)
    vistos = [r["title"] for r in host.db.execute("SELECT title FROM playlog ORDER BY id")]
    assert "Inicio de tanda comercial" in vistos and "Pieza 001" in vistos


# --- 19–20. panel ---------------------------------------------------------------------------------------------------------------------
def textos(arbol):
    out = []
    if isinstance(arbol, dict):
        if arbol.get("t") in ("label", "button"):
            out.append(arbol.get("text") or arbol.get("label"))
        for v in arbol.values():
            out += textos(v)
    elif isinstance(arbol, list):
        for v in arbol:
            out += textos(v)
    return out


def dibujar(host):
    ui = UI()
    GeneradorPanel().draw(ui, sdk.Context(host, "builtin", frozenset()))
    return ui.build()


def test_panel_sin_propuesta_y_con_propuestas(host):
    assert "programacion.generador" in host.editors
    arbol = dibujar(host)
    t = textos(arbol)
    assert "Elige el día y la hora y pulsa «Proponer»; verás la lista antes de agregar nada." in t
    assert any(x.startswith("Solo propone: no suena nada") for x in t) and "Agregar al final de Emisión" not in t
    form = next(n for n in arbol["children"] if n["t"] == "form")
    assert [f["label"] for f in form["fields"]] == ["Día", "Desde las", "Cuántas horas"]
    assert form["fields"][0]["options"][0]["label"] == "lun 07/12" and form["fields"][1]["value"] == "09:00"
    assert len(form["fields"][0]["options"]) == 7 and [o["value"] for o in form["fields"][2]["options"]] == ["1", "2", "3", "4"]
    d = parrilla_basica(host)
    r, _ = reloj(host, "Reloj Rock Uno", dict(tipo="musica", duracion_obj_s="10:00"), dict(momento_id=momento(host, "Cuña protegida")),
                 dict(momento_id=momento(host, "Apertura de programa")), dict(momento_id=momento(host, "Tanda")))
    asignar(host, d, r)
    for n in range(4):
        pieza(host, f"Pieza {n:03d}", 200, path=f"C:\\Musica\\Secreta\\cancion{n}.mp3")
    run(host, "generador.proponer", dia="2026-12-07", hora="09:00", horas=1)
    arbol = dibujar(host)
    t = textos(arbol)
    texto = json.dumps(arbol, ensure_ascii=False)
    assert "Agregar al final de Emisión" in t and "Proponer de nuevo" in t and "Descartar" in t
    assert any(x.startswith("Aviso: FALTA: Cuña protegida") for x in t)                                   # el aviso del protegido va primero
    assert any(x and x.startswith("Propuesto ") for x in t) and "no entra en la cola" in texto
    assert "Jonathan" not in texto and "C:" not in texto and ".mp3" not in texto and "path" not in texto
    run(host, "generador.proponer", dia="2026-12-12", hora="09:00", horas=4)                           # sábado: sin celda
    assert any("no hay reloj ni programa para sáb 09:00" in (x or "") for x in textos(dibujar(host)))


def test_panel_error_de_lectura_sin_texto_tecnico(host, monkeypatch):
    def roto(h):
        raise RuntimeError("SELECT * FROM secreto C:\\ruta")
    monkeypatch.setattr(generador, "dias", roto)
    t = textos(dibujar(host))
    assert any("No se pudo leer la parrilla" in x for x in t) and not any("SELECT" in x or "C:" in x for x in t)


def test_panel_sin_propuesta_con_ficheros_no_ofrece_agregar(host):
    d = parrilla_basica(host)
    r, _ = reloj(host, "Reloj Rock Uno", dict(momento_id=momento(host, "Apertura de programa")))
    asignar(host, d, r)
    run(host, "generador.proponer", dia="2026-12-07", hora="09:00", horas=1)
    t = textos(dibujar(host))
    assert "Aviso: no hay nada que proponer" in t and "Agregar al final de Emisión" not in t


def test_tiempo_reservado_cuenta_en_el_aviso_de_duracion(host):
    d = parrilla_basica(host)
    r, _ = reloj(host, "Reloj Rock Uno", dict(tipo="musica", duracion_obj_s="48:00"), dict(momento_id=momento(host, "Tanda"), duracion_obj_s="12:00"))
    asignar(host, d, r)
    for n in range(30):
        pieza(host, f"Pieza {n:03d}", 230)
    p = generador.proponer(host, cuando(9), 1, semilla=1)
    h = hora_de(p)
    assert h["reservado_s"] == 720 and h["planeado_s"] == 3600 and p["reservado_s"] == 720
    assert abs(h["real_s"] + 720 - 3600) < 240 and not any("queda en" in a for a in p["avisos"])


def test_cargar_rechaza_si_la_biblioteca_cambio_y_confirma(host):
    playout = con_playout(host)
    prop_basica(host)
    run(host, "generador.proponer", dia="2026-12-07", hora="09:00", horas=1)
    host.db.execute("UPDATE assets SET status = 'retired'")
    host.db.commit()
    assert "la biblioteca cambió" in err(host, "generador.cargar")
    assert not host.state["generador.propuesta"] and len(playout.deck("emision").queue) == 0
    host.db.execute("UPDATE assets SET status = 'active'")
    host.db.commit()
    run(host, "generador.proponer", dia="2026-12-07", hora="09:00", horas=1)
    k = run(host, "generador.cargar")["agregados"]
    assert host.state["generador.ultimo"] == f"Se agregaron {k} elementos al final de Emisión."
    assert any(x.startswith("Se agregaron") for x in textos(dibujar(host)))
    run(host, "generador.proponer", dia="2026-12-07", hora="09:00", horas=1)
    assert not host.state["generador.ultimo"]


# --- 9. pisadores y jingles se reutilizan cuando se acaban ---------------------------------------------------------------------
def test_pisadores_se_reutilizan_sin_avisar_y_sin_repetir_seguidos(host):
    d = parrilla_basica(host)
    r, _ = reloj(host, "Reloj Rock Uno", *[dict(tipo="pisador", duracion_obj_s=8)] * 5)
    asignar(host, d, r)
    for n in range(2):
        pieza(host, f"Pisa {n}", 8, kind="pisador")
    p = generador.proponer(host, cuando(9), 1, semilla=2)
    assert not [a for a in p["avisos"] if a.startswith("sin piezas")]
    seguidos = ids_de(p)
    assert len(seguidos) == 5 and all(a != b for a, b in zip(seguidos, seguidos[1:]))


def test_sin_ninguna_pieza_de_ese_tipo_sigue_avisando(host):
    d = parrilla_basica(host)
    r, _ = reloj(host, "Reloj Rock Uno", dict(tipo="pisador", duracion_obj_s=8))
    asignar(host, d, r)
    p = generador.proponer(host, cuando(9), 1, semilla=2)
    assert any(a.startswith("sin piezas para Pisador") for a in p["avisos"])


# --- 10. no repetir música: ventanas de canción y de artista -------------------------------------------------------------------
def reloj_musica(host, n_espacios, seg=1800):
    d = parrilla_basica(host)
    r, _ = reloj(host, "Reloj Rock Uno", *[dict(tipo="musica", duracion_obj_s=seg)] * n_espacios)
    asignar(host, d, r)


def musica(p):
    return [(f["titulo"], f["artista"]) for h in p["horas"] for f in h["filas"] if f["tipo"] == "Música"]


def regla(host, **kw):
    run(host, "generador.reglas", **kw)


def sonar_en(host, titulo, cuando_utc, artist="Artista Uno", status="completed"):
    aid = host.db.execute("SELECT id FROM assets WHERE title = ?", (titulo,)).fetchone()[0]
    host.db.execute("INSERT INTO playlog (station, started_at, asset_id, kind, title, artist, status) VALUES ('x',?,?,'music',?,?,?)",
                    (cuando_utc.strftime("%Y-%m-%dT%H:%M:%S.000Z"), aid, titulo, artist, status))
    host.db.commit()


def test_reglas_por_defecto_validacion_y_cero(host):
    assert generador.reglas_de(host) == {"cancion_min": 120, "artista_min": 60}
    assert run(host, "generador.reglas", cancion_min=90) == {"cancion_min": 90, "artista_min": 60}
    assert run(host, "generador.reglas", artista_min="30", cancion_min=0) == {"cancion_min": 0, "artista_min": 30}
    assert generador.reglas_de(host) == {"cancion_min": 0, "artista_min": 30}               # persistió en la base
    for malo in (-1, 1441, 2.5, "x", True, "9" * 5000, "²", "٣", None):
        if malo is None:
            assert err(host, "generador.reglas") == "no hay nada que guardar"
            continue
        assert "número entero de 0 a 1440" in err(host, "generador.reglas", cancion_min=malo)
    assert generador.reglas_de(host) == {"cancion_min": 0, "artista_min": 30}
    assert host.db.execute("SELECT COUNT(*) FROM ajuste_programacion").fetchone()[0] == 2


def test_ventana_de_cancion_en_la_propuesta(host):
    reloj_musica(host, 4)                                                       # 4 espacios de 30 min: el reloj dura 2 h
    for n in range(4):
        pieza(host, f"Pieza {n}", 1800, artist=f"Grupo {n}")
    regla(host, cancion_min=120, artista_min=0)
    p = generador.proponer(host, cuando(9), 1, semilla=3)
    ts = [t for t, _ in musica(p)]
    assert len(set(ts)) == 4 and not [a for a in p["avisos"] if "sin piezas" in a or "no hay más" in a or "las reglas de no repetir" in a]
    p = generador.proponer(host, cuando(9), 2, semilla=3)                       # la 2.ª hora empieza a las 11:00 (cuando acabó la 1.ª)
    ts2 = [t for t, _ in musica(p)]
    assert len(ts2) == 8 and ts2[4:] == ts2[:4]                                 # justo a las 2 h cada canción puede volver
    assert not [a for a in p["avisos"] if "sin piezas" in a or "no hay más" in a or "las reglas de no repetir" in a]
    regla(host, cancion_min=121)
    p = generador.proponer(host, cuando(9), 2, semilla=3)
    assert len(musica(p)) == 4 and any(a.startswith("las reglas de no repetir") for a in p["avisos"])      # a las 11:00 falta 1 min; el reloj real no avanza
    regla(host, cancion_min=0, artista_min=0)                                    # 0 = sin restricción
    host.db.execute("UPDATE assets SET status = 'retired' WHERE title <> 'Pieza 0'")
    host.db.commit()
    assert [t for t, _ in musica(generador.proponer(host, cuando(9), 1, semilla=3))] == ["Pieza 0"] * 4


def test_ventana_exacta_de_cancion(host):
    reloj_musica(host, 2)                                                       # 2 canciones de 30 min en la hora
    pieza(host, "Sola", 1800)
    regla(host, cancion_min=30, artista_min=0)
    assert [t for t, _ in musica(generador.proponer(host, cuando(9), 1, semilla=1))] == ["Sola", "Sola"]      # 30 min >= 30
    regla(host, cancion_min=31)
    p = generador.proponer(host, cuando(9), 1, semilla=1)
    assert [t for t, _ in musica(p)] == ["Sola"] and any(a.startswith("las reglas de no repetir") for a in p["avisos"])


def test_ventana_de_artista_y_colaboracion(host):
    reloj_musica(host, 4)                                                       # 4 canciones, una cada 30 min
    pieza(host, "A solo", 1800, artist="Los Aaa")
    pieza(host, "A con B", 1800, artist="Los Aaa / Los Bbb")
    pieza(host, "B solo", 1800, artist="  LOS   BBB ")
    pieza(host, "C solo", 1800, artist="Los Ccc")
    regla(host, cancion_min=0, artista_min=60)
    for semilla in range(15):
        p = generador.proponer(host, cuando(9), 1, semilla=semilla)
        m = musica(p)
        assert len(m) == 4 and not [a for a in p["avisos"] if "se repite un artista" in a], (semilla, p["avisos"])
        nombres = [{x.strip().casefold() for x in " ".join(a.split()).split("/")} for _, a in m]
        assert all(not (x & y) for x, y in zip(nombres, nombres[1:])), (semilla, m)       # a 30 min: dentro de los 60


def test_artista_se_relaja_con_aviso_pero_la_cancion_no(host):
    reloj_musica(host, 4)
    pieza(host, "Uno", 1800, artist="Mismo")
    pieza(host, "Dos", 1800, artist="Mismo")
    regla(host, cancion_min=120, artista_min=60)
    p = generador.proponer(host, cuando(9), 1, semilla=1)
    assert sorted(t for t, _ in musica(p)) == ["Dos", "Uno"]                    # nunca repite la canción dentro de las 2 h
    assert any(a.startswith("se repite un artista antes de 60 min por falta de piezas en espacio") for a in p["avisos"])
    assert any(a.startswith("las reglas de no repetir") for a in p["avisos"])


def test_historial_playlog_se_respeta(host):
    reloj_musica(host, 2)
    pieza(host, "Vieja", 1800, artist="Banda Vieja")
    pieza(host, "Hermana", 1800, artist="Banda Vieja")
    pieza(host, "Nueva", 1800, artist="Otra Banda")
    pieza(host, "Pasada", 1800, artist="Banda Remota")
    inicio_utc = cuando(9).astimezone(timezone.utc)                              # la propuesta empieza a las 09:00 locales
    sonar_en(host, "Vieja", inicio_utc - timedelta(minutes=30))
    sonar_en(host, "Pasada", inicio_utc - timedelta(minutes=60))                  # artista libre (60 min), pero la canción aún no
    sonar_en(host, "Hermana", inicio_utc - timedelta(minutes=10), status="skipped")   # no sonó: no cuenta
    regla(host, cancion_min=120, artista_min=60)
    for semilla in range(8):
        t = [x for x, _ in musica(generador.proponer(host, cuando(9), 1, semilla=semilla))]
        # 09:00: «Vieja» sonó hace 30 min (canción y artista bloqueados, también su hermana), «Pasada» hace 60 (canción bloqueada)
        # 09:30: la hermana ya puede (60 min de la artista); «Pasada» sigue bloqueada
        assert t[0] == "Nueva" and "Vieja" not in t and "Pasada" not in t, t
    regla(host, cancion_min=0, artista_min=0)
    todo = {x for s in range(30) for x, _ in musica(generador.proponer(host, cuando(9), 1, semilla=s))}
    assert {"Vieja", "Pasada"} <= todo                                           # sin reglas, el historial no pesa


def test_historial_ilegible_no_rompe(host, monkeypatch):
    reloj_musica(host, 1)
    pieza(host, "Una", 1800)
    host.db.execute("DROP TABLE playlog")
    host.db.commit()
    p = generador.proponer(host, cuando(9), 1, semilla=1)
    assert [t for t, _ in musica(p)] == ["Una"]


def test_top_respeta_la_ventana_de_cancion(host):
    piezas = _top(host, 5, {n: True for n in range(1, 6)})
    sonar_en(host, "Top 5", cuando(9).astimezone(timezone.utc) - timedelta(minutes=30))
    regla(host, cancion_min=120)
    p = generador.proponer(host, cuando(9), 1, semilla=1)
    assert ids_de(p) == [piezas[n] for n in (4, 3, 2, 1)]
    assert "la posición 5 del ranking «Top de prueba» ya sonó hace menos de 120 min: se omite" in p["avisos"]
    regla(host, cancion_min=0)
    assert ids_de(generador.proponer(host, cuando(9), 1, semilla=1)) == [piezas[n] for n in (5, 4, 3, 2, 1)]


def test_panel_dibuja_las_reglas_de_repeticion(host):
    arbol = dibujar(host)
    forms = [n for n in arbol["children"] if n["t"] == "form"]
    reglas = next(f for f in forms if f["command"] == "generador.reglas")
    assert [(f["key"], f["kind"], f["value"]) for f in reglas["fields"]] == [("cancion_min", "text", 120), ("artista_min", "text", 60)]
    t = textos(arbol)
    assert "Reglas de repetición" in t and any(x and "hasta pasados 120 min" in x and "60 min" in x for x in t)
    regla(host, cancion_min=0)
    assert next(f for f in [n for n in dibujar(host)["children"] if n["t"] == "form"] if f["command"] == "generador.reglas")["fields"][0]["value"] == 0


def test_migracion24_de_la_version_anterior(tmp_path):
    ruta = tmp_path / "m23.db"
    conn = sqlite3.connect(str(ruta))
    conn.row_factory = sqlite3.Row
    assert len(db.MIGRATIONS) >= 24 and db.MIGRATIONS[23] is generador_migracion()
    for fn in db.MIGRATIONS[:23]:
        fn(conn)
    conn.execute("PRAGMA user_version = 23")
    conn.commit()
    conn.close()
    copia = tmp_path / "copia.db"                                                  # la base real se copia antes de migrar
    with sqlite3.connect(str(ruta)) as origen, sqlite3.connect(str(copia)) as destino:
        origen.backup(destino)
    nueva = db.connect(ruta)
    assert db.version(nueva) == len(db.MIGRATIONS) >= 24
    assert {r["name"] for r in nueva.execute("PRAGMA table_info(ajuste_programacion)")} == {"clave", "valor", "updated_at"}
    assert nueva.execute("SELECT COUNT(*) FROM ajuste_programacion").fetchone()[0] == 0
    nueva.close()
    vieja = sqlite3.connect(str(copia))
    assert vieja.execute("PRAGMA user_version").fetchone()[0] == 23
    assert "ajuste_programacion" not in {r[0] for r in vieja.execute("SELECT name FROM sqlite_master")}
    vieja.close()


def generador_migracion():
    from leonradio_core.estaciones.programacion import migraciones
    return migraciones.m24_ajustes_programacion


def test_hora_corta_adelanta_la_siguiente_en_el_reloj_real(host):
    reloj_musica(host, 1)                                                        # el reloj dura 30 min: la cola sigue sin esperar la hora en punto
    pieza(host, "Uno", 1800, artist="Mismo")
    pieza(host, "Dos", 1800, artist="Mismo")
    regla(host, cancion_min=0, artista_min=45)
    p = generador.proponer(host, cuando(9), 2, semilla=1)
    assert len(musica(p)) == 2 and any(a.startswith("se repite un artista antes de 45 min") for a in p["avisos"])   # 30 min reales, aunque 60 en el reloj
    regla(host, artista_min=30)
    p = generador.proponer(host, cuando(9), 2, semilla=1)
    assert len(musica(p)) == 2 and not any("se repite un artista" in a for a in p["avisos"])


def test_campo_vacio_no_guarda_cero_y_un_solo_aviso_de_reglas(host):
    regla(host, cancion_min=45)
    for vacio in ("", "   "):
        assert err(host, "generador.reglas", cancion_min=vacio) == "escribe 0 si quieres desactivar la regla"
    assert generador.reglas_de(host)["cancion_min"] == 45
    run(host, "generador.reglas", cancion_min=" 0 ")
    assert generador.reglas_de(host)["cancion_min"] == 0
    reloj_musica(host, 4)
    pieza(host, "Sola", 1800)
    regla(host, cancion_min=120)
    p = generador.proponer(host, cuando(9), 2, semilla=1)
    avisos = [a for a in p["avisos"] if a.startswith("las reglas de no repetir")]
    assert avisos == ["las reglas de no repetir (canción 120 min, artista 60 min) dejan espacios sin piezas: baja los minutos o agrega música"]
    assert not any(a.startswith("sin piezas para música") for a in p["avisos"])
