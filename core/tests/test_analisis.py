"""A1: loudness y marcas por energía con señales sintéticas (sin audio real)."""

import time

import numpy as np
import pytest

from leonradio_core import sdk
from leonradio_core.estaciones.programacion import analisis

SR = analisis.SR


def seno(seg, amp, f=1000.0):
    t = np.arange(int(seg * SR)) / SR
    x = (amp * np.sin(2 * np.pi * f * t)).astype(np.float32)
    return np.stack([x, x], axis=1)


def test_loudness_de_un_seno_de_referencia():
    # BS.1770: seno de 1 kHz a -20 dBFS en los dos canales mide -20.0 LUFS
    assert analisis.lufs(seno(10, 0.1)) == pytest.approx(-20.0, abs=0.3)
    assert analisis.lufs(seno(10, 0.05)) == pytest.approx(-26.0, abs=0.3)      # la mitad de amplitud = -6 dB


def test_silencio_no_tiene_loudness():
    assert analisis.lufs(np.zeros((SR * 5, 2), dtype=np.float32)) is None


def test_puerta_relativa_ignora_pasajes_muy_bajos():
    x = np.concatenate([seno(8, 0.1), seno(8, 0.0001)])
    assert analisis.lufs(x) == pytest.approx(-20.0, abs=0.5)


def test_marcas_intro_suave_y_salida_con_desvanecimiento():
    intro = seno(8, 0.01)                         # entrada suave de 8 s
    cuerpo = seno(40, 0.2)
    cola = seno(10, 1.0) * np.linspace(0.2, 0.0, 10 * SR, dtype=np.float32)[:, None]
    i, o = analisis.marcas(np.concatenate([intro, cuerpo, cola]))
    assert i == pytest.approx(8000, abs=300)
    assert o is not None and 53000 < o < 58000


def test_sin_intro_ni_salida_claras():
    assert analisis.marcas(seno(30, 0.2)) == (None, None)


def test_pieza_corta_o_silenciosa_no_propone_nada():
    assert analisis.marcas(seno(5, 0.2)) == (None, None)
    assert analisis.marcas(np.zeros((SR * 30, 2), dtype=np.float32)) == (None, None)


def test_pasada_no_pisa_marcas_manuales_y_anota_fallos(tmp_path, monkeypatch):
    host = sdk.Host(":memory:")
    cur = host.db.execute("INSERT INTO assets (path, kind, title, status, outro_ms) VALUES ('a.mp3','music','A','active',123456)")
    host.db.execute("INSERT INTO assets (path, kind, title, status) VALUES ('rota.mp3','music','B','active')")
    host.db.commit()
    monkeypatch.setattr(analisis, "decodificar", lambda p: seno(60, 0.1) if p == "a.mp3" else (_ for _ in ()).throw(OSError("x")))
    monkeypatch.setattr(analisis, "DESCANSO", 0)
    monkeypatch.setattr(analisis.Path, "stat", lambda self: type("S", (), {"st_size": 1000})())
    r = analisis.correr(host)
    assert r == {"analizadas": 1, "fallidas": 1}
    a = host.db.execute("SELECT * FROM assets WHERE path='a.mp3'").fetchone()
    assert a["outro_ms"] == 123456 and a["loudness_lufs"] == pytest.approx(-20.0, abs=0.3) and a["analisis_v"] == analisis.VERSION
    assert host.db.execute("SELECT analisis_v FROM assets WHERE path='rota.mp3'").fetchone()[0] == analisis.FALLA
    assert analisis.correr(host) == {"analizadas": 0, "fallidas": 0}          # nada pendiente: no se repite


def test_rendimiento_pieza_de_cuatro_minutos():
    x = seno(240, 0.1)
    t = time.perf_counter()
    analisis.lufs(x)
    analisis.marcas(x)
    assert time.perf_counter() - t < 8


def test_memoria_de_lufs_no_escala_con_la_duracion():
    import tracemalloc

    x = seno(120, 0.1)
    tracemalloc.start()
    analisis.lufs(x)
    pico = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    assert pico < x.nbytes * 1.2            # antes: ~3x el tamaño de la pieza


def test_pieza_muy_larga_se_salta(tmp_path):
    f = tmp_path / "set.mp3"
    f.write_bytes(b"\0" * (analisis.MAX_MINUTOS * 60 * 40_000 + 1))
    with pytest.raises(ValueError):
        analisis.analizar(f, "music")
