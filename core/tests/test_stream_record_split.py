"""Grabación del streaming dividida por reloj completo o por minutos. Sin dispositivos ni sonido: reloj y muestras simulados."""

from datetime import datetime, timedelta, timezone, tzinfo

from pathlib import Path

import numpy as np
import pytest

from leonradio_core.engine.recorder import Recorder, file_name, next_top_of_hour
from leonradio_core.engine.stream import StreamService, _clean

lameenc = pytest.importorskip("lameenc")
mutagen_mp3 = pytest.importorskip("mutagen.mp3")
miniaudio = pytest.importorskip("miniaudio")

SR = 44100
TZ = timezone(timedelta(hours=-5))            # sin depender de tzdata (Bogotá, sin horario de verano)


def enc_factory():
    def make():
        e = lameenc.Encoder()
        e.set_bit_rate(128)
        e.set_in_sample_rate(SR)
        e.set_channels(2)
        e.set_quality(7)
        return e
    return make


def ramp(start: int, n: int) -> np.ndarray:
    """Senoide continua desde la muestra `start` (para comprobar que nada se repite ni falta)."""
    t = (np.arange(start, start + n) / SR)
    x = (np.sin(2 * np.pi * 440 * t) * 12000).astype("<i2")
    return np.stack([x, x], axis=1)


class Clock:
    """Reloj simulado que avanza solo cuando `feed` entrega audio (o a mano con `skip`)."""

    def __init__(self, start):
        self.now = start

    def __call__(self):
        return self.now

    def skip(self, seconds):
        self.now += timedelta(seconds=seconds)


def feed(rec, seconds, chunk=1000, clock=None, advance=True):
    total, pos = round(seconds * SR), 0
    while pos < total:
        n = min(chunk, total - pos)
        rec.write(ramp(pos, n))
        if clock is not None and advance:
            clock.skip(n / SR)
        pos += n


def dur(path):
    return mutagen_mp3.MP3(path).info.length


def make(tmp_path, split, minutes=60, start=datetime(2026, 12, 21, 14, 25, 0, tzinfo=TZ), clock=None, tz=TZ):
    return Recorder(tmp_path, split, minutes, tz, clock or (lambda: start), enc_factory(), SR, "RRC")


def test_next_top_of_hour_and_names():
    assert next_top_of_hour(datetime(2026, 12, 21, 14, 25, tzinfo=TZ), TZ).hour == 15
    assert next_top_of_hour(datetime(2026, 12, 21, 15, 0, tzinfo=TZ), TZ).hour == 16
    assert file_name("RRC", datetime(2026, 12, 21, 15, 0, tzinfo=TZ)) == "RRC 2026-12-21 15h"
    assert file_name("RRC", datetime(2026, 12, 21, 14, 25, tzinfo=TZ)) == "RRC 2026-12-21 14h25"


def test_hora_en_punto_corta_en_la_hora_y_el_siguiente_dura_una_hora(tmp_path):
    # Empieza 14:25: el primer archivo cubre hasta las 15:00 (35 min), el siguiente una hora completa
    rec = make(tmp_path, "hora")
    assert rec.closes_at.hour == 15 and rec.closes_at.minute == 0 and rec._limit == 35 * 60 * SR
    # empezando a las 14:59:30 se prueba el cruce real con audio
    rec.close()
    clk = Clock(datetime(2026, 12, 21, 14, 59, 30, tzinfo=TZ))
    rec = make(tmp_path / "b", "hora", clock=clk)
    feed(rec, 30 + 5, clock=clk)
    assert rec.closes_at.hour == 16 and rec._limit == 3600 * SR
    rec.close()
    names = sorted(p.name for p in (tmp_path / "b").glob("*.mp3"))
    assert names == ["RRC 2026-12-21 14h59.mp3", "RRC 2026-12-21 15h.mp3"]
    assert dur(tmp_path / "b" / names[0]) == pytest.approx(30, abs=0.2)
    assert dur(tmp_path / "b" / names[1]) == pytest.approx(5, abs=0.2)


def test_cada_n_minutos_y_suma_de_duraciones(tmp_path):
    rec = make(tmp_path, "minutos", 2)
    feed(rec, 2 * 60 * 2 + 30)                      # 4 min 30 s -> 2 + 2 + 0:30
    rec.close()
    files = sorted(tmp_path.glob("*.mp3"))
    assert [p.name for p in files] == ["RRC 2026-12-21 14h25.mp3", "RRC 2026-12-21 14h27.mp3", "RRC 2026-12-21 14h29.mp3"]
    ds = [dur(p) for p in files]
    assert ds[0] == pytest.approx(120, abs=0.2) and ds[1] == pytest.approx(120, abs=0.2) and ds[2] == pytest.approx(30, abs=0.2)
    assert sum(ds) == pytest.approx(270, abs=0.5)


def test_el_corte_no_repite_ni_pierde_audio(tmp_path):
    rec = make(tmp_path, "minutos", 1)
    feed(rec, 150, chunk=7777)                      # los bloques cruzan el límite a mitad de bloque
    rec.close()
    pcm = []
    for p in sorted(tmp_path.glob("*.mp3")):
        d = miniaudio.decode(p.read_bytes(), nchannels=2, sample_rate=SR)
        pcm.append(np.asarray(d.samples, np.int16).reshape(-1, 2))
    assert len(pcm) == 3
    assert sum(len(x) for x in pcm) == pytest.approx(150 * SR, abs=6000)   # relleno del codificador por archivo
    assert rec.files and len(rec.files) == 3


def test_sin_limite_un_solo_archivo_con_el_nombre_de_siempre(tmp_path):
    rec = make(tmp_path, "none")
    assert rec.closes_at is None
    feed(rec, 5)
    rec.close()
    (p,) = tmp_path.glob("*.mp3")
    assert p.name == "RRC 2026-12-21 14-25-00.mp3" and dur(p) == pytest.approx(5, abs=0.2)


def test_nunca_pisa_un_archivo_existente(tmp_path):
    (tmp_path / "RRC 2026-12-21 14h25.mp3").write_bytes(b"datos del usuario")
    rec = make(tmp_path, "minutos", 5)
    feed(rec, 1)
    rec.close()
    assert (tmp_path / "RRC 2026-12-21 14h25.mp3").read_bytes() == b"datos del usuario"
    assert (tmp_path / "RRC 2026-12-21 14h25 (2).mp3").exists()


def test_disco_lleno_en_el_cambio_de_archivo_avisa_y_cierra(tmp_path, monkeypatch):
    rec = make(tmp_path, "minutos", 1)
    feed(rec, 59)
    import builtins
    real = builtins.open
    monkeypatch.setattr(builtins, "open", lambda *a, **k: (_ for _ in ()).throw(OSError(28, "No space left on device")))
    with pytest.raises(OSError):
        feed(rec, 3)
    monkeypatch.setattr(builtins, "open", real)
    (first,) = tmp_path.glob("*.mp3")
    assert dur(first) == pytest.approx(60, abs=0.3)               # el primero quedó cerrado y legible


def test_config_valida_el_modo_y_los_minutos():
    assert _clean({})["record_split"] == "none" and _clean({})["record_minutes"] == 60
    for bad in ({"record_split": "x"}, {"record_minutes": 0}, {"record_minutes": 721}, {"record_minutes": 2.5}):
        with pytest.raises(ValueError):
            _clean(bad, strict=True)
        _clean(bad)                                              # al leer, vuelve al valor por defecto
    assert _clean({"record_split": "hora", "record_minutes": "30"}, strict=True)["record_minutes"] == 30


def _service(tmp_path, clock, **cfg):
    store = {"record_dir": str(tmp_path), **cfg}
    s = StreamService(lambda: store, lambda c: store.update(c))
    s.station = lambda: ("", "RRC")                # sin zona conocida: la del equipo
    s.clock = clock
    return s


def test_servicio_graba_y_cambia_de_archivo_en_el_hilo_sin_cortar(tmp_path):
    import time
    t0 = datetime(2026, 12, 21, 14, 59, 59, tzinfo=datetime.now().astimezone().tzinfo)           # falta 1 s para las 15:00
    s = _service(tmp_path, lambda: t0, record_split="hora")
    s.record(True)
    for i in range(4):
        s.feed(ramp(i * SR, SR).astype(np.float32) / 32768)
    end = time.time() + 5
    while time.time() < end and len(list(tmp_path.glob("*.mp3"))) < 2:
        time.sleep(0.05)
    time.sleep(0.3)
    st = s.status()
    assert st["recording"] and st["record_closes_at"] == "16:00" and st["record_split"] == "hora"
    s.record(False)
    s.shutdown()
    names = sorted(p.name for p in tmp_path.glob("*.mp3"))
    assert names == ["RRC 2026-12-21 14h59.mp3", "RRC 2026-12-21 15h.mp3"]
    assert dur(tmp_path / names[0]) == pytest.approx(1, abs=0.15)
    assert dur(tmp_path / names[1]) == pytest.approx(3, abs=0.2)


def test_carpeta_imposible_no_corta_la_transmision(tmp_path):
    f = tmp_path / "archivo"
    f.write_text("x")
    s = _service(f / "sub", lambda: datetime.now(timezone.utc))
    s.record(True)
    s.feed(np.zeros((SR, 2), np.float32))
    import time
    time.sleep(0.8)
    st = s.status()
    assert not st["recording"] and "No se pudo empezar a grabar" in st["message"]
    s.shutdown()


def test_deriva_bloques_descartados_se_realinea_con_la_hora_en_punto(tmp_path):
    # 14:59:00: se pierden 3 s de audio (cola llena) -> las muestras van atrasadas respecto del reloj
    clk = Clock(datetime(2026, 12, 21, 14, 59, 0, tzinfo=TZ))
    rec = make(tmp_path, "hora", clock=clk)
    feed(rec, 30, clock=clk)
    clk.skip(3)                                     # el reloj avanza sin audio
    feed(rec, 40, clock=clk)                        # ya pasó la hora real: debe cortar en 15:00 real, no 3 s después
    assert [Path(f).name for f in rec.files] == ["RRC 2026-12-21 14h59.mp3", "RRC 2026-12-21 15h.mp3"]
    rec.close()
    assert dur(rec.files[0]) == pytest.approx(59, abs=1.2)          # corta cuando el reloj pasa las 15:00 (+2 s de tolerancia), no 3 s después con la cuenta de muestras
    assert rec.closes_at.hour == 16                                  # el siguiente límite es la próxima hora en punto


def test_deriva_con_atraso_largo_el_siguiente_archivo_arranca_en_la_hora_real(tmp_path):
    clk = Clock(datetime(2026, 12, 21, 14, 59, 50, tzinfo=TZ))
    rec = make(tmp_path, "hora", clock=clk)
    feed(rec, 5, clock=clk)                         # 14:59:55
    clk.skip(180)                                   # captura atascada 3 min: 15:02:55
    feed(rec, 2, clock=clk)                         # vuelve el audio: corta ya y abre uno en la hora real
    assert len(rec.files) == 2
    assert rec.files[1].endswith("RRC 2026-12-21 15h02.mp3")
    assert rec.closes_at.hour == 16 and rec.closes_at.minute == 0
    rec.close()


class _DST(tzinfo):
    """Zona de prueba: salta de -5 a -4 el 2026-03-08 a las 02:00 de pared (como EE. UU.)."""

    def utcoffset(self, dt):
        return timedelta(hours=-5) if dt.replace(tzinfo=None) < datetime(2026, 3, 8, 2) else timedelta(hours=-4)

    def dst(self, dt):
        return timedelta(0)

    def tzname(self, dt):
        return "TEST"

    def fromutc(self, dt):
        naive = dt.replace(tzinfo=None)
        return (naive + timedelta(hours=-5 if naive < datetime(2026, 3, 8, 7) else -4)).replace(tzinfo=self)


def test_cambio_de_horario_usa_segundos_reales(tmp_path):
    tz = _DST()
    start = datetime(2026, 3, 8, 1, 30, tzinfo=tz)
    a = make(tmp_path / "a", "minutos", 60, start=start, tz=tz)
    assert a._limit == 3600 * SR and a.closes_at.hour == 3 and a.closes_at.minute == 30     # 01:30 -> 03:30 de pared
    a.close()
    b = make(tmp_path / "b", "hora", start=start, tz=tz)
    assert b._limit == 1800 * SR and b.closes_at.hour == 3                                   # 01:30 -> 03:00 son 30 min reales
    b.close()


def test_si_el_codificador_falla_no_queda_un_archivo_vacio(tmp_path):
    def boom():
        raise RuntimeError("sin codificador")
    with pytest.raises(RuntimeError):
        Recorder(tmp_path, "hora", 60, TZ, lambda: datetime(2026, 12, 21, 14, 25, tzinfo=TZ), boom, SR, "RRC")
    assert list(tmp_path.glob("*")) == []


def test_error_inesperado_al_grabar_no_corta_la_transmision_y_no_muestra_rutas(tmp_path):
    import time
    s = _service(tmp_path, lambda: datetime(2026, 12, 21, 14, 59, 59, tzinfo=datetime.now().astimezone().tzinfo), record_split="hora")
    calls = {"n": 0}
    real = s._encoder

    def flaky(bitrate):
        calls["n"] += 1
        if calls["n"] >= 3:                         # el 1.º es el de la transmisión; el 2.º, el primer archivo; el del cambio de hora falla
            raise RuntimeError(f"fallo en {tmp_path}")
        return real(bitrate)
    s._encoder = flaky
    s.record(True)
    for i in range(3):
        s.feed(ramp(i * SR, SR).astype(np.float32) / 32768)
    time.sleep(1.0)
    st = s.status()
    assert not st["recording"] and "La grabación se detuvo" in st["message"] and str(tmp_path) not in st["message"]
    s.shutdown()
    (only,) = tmp_path.glob("*.mp3")
    assert dur(only) == pytest.approx(1, abs=0.2)


def test_carpeta_no_permitida_no_graba_en_otro_lado(tmp_path):
    import time
    s = _service(tmp_path, lambda: datetime.now(timezone.utc))
    def deny(folder):
        raise ValueError("no")
    s.record_check = deny
    s.record(True)
    s.feed(np.zeros((SR, 2), np.float32))
    time.sleep(0.8)
    st = s.status()
    assert not st["recording"] and "no está permitida" in st["message"] and "Emisora" in st["message"]
    assert list(tmp_path.glob("*")) == []
    s.shutdown()
