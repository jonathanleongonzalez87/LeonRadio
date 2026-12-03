"""S4b: fuente elegible del streaming (mezcla o entrada de audio). Sin audio real: dispositivos y servidor falsos."""

import threading
import time

import numpy as np
import pytest

from leonradio_core.engine import capture
from leonradio_core.engine.capture import InputCapture, Resampler, process_block

from test_playout import FakeIcecast, insert, plain_host, run, wav

SR = 44100
DEV = "Interfaz|MME"
LISTED = [{"id": DEV, "name": "Interfaz", "hostapi": "MME", "channels": 4, "default_samplerate": 44100.0, "index": 3}]


def wait_for(cond, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.02)
    return cond()


class FakeStream:
    """InputStream falso: entrega una senoide a ritmo real desde su propio hilo."""

    def __init__(self, owner, channels, samplerate, callback):
        self.owner, self.channels, self.samplerate, self.callback = owner, channels, samplerate, callback
        self._stop, self._closed, self._t = threading.Event(), False, None

    def start(self):
        self.owner.open_now += 1
        self._t = threading.Thread(target=self._run, daemon=True)
        self._t.start()

    def _run(self):
        n, pos, t0 = 1024, 0, time.monotonic()
        while not self._stop.is_set():
            t = (np.arange(n) + pos) / self.samplerate
            x = (self.owner.amp * np.sin(2 * np.pi * self.owner.freq * t)).astype(np.float32)
            block = np.repeat(x[:, None], self.channels, axis=1)
            self.callback(block, n, None, None)
            pos += n
            self._stop.wait(max(0.0, t0 + pos / self.samplerate - time.monotonic()))

    def stop(self):
        self._stop.set()

    def close(self):
        self._stop.set()
        if not self._closed:
            self._closed = True
            self.owner.open_now -= 1


class FakeOpener:
    def __init__(self, freq=1000.0, amp=0.5):
        self.freq, self.amp = freq, amp
        self.fail: Exception | None = None
        self.opened = self.open_now = 0
        self.calls: list[tuple] = []

    def __call__(self, device, channels, samplerate, callback):
        self.calls.append((device, channels, samplerate))
        if self.fail:
            raise self.fail
        self.opened += 1
        return FakeStream(self, channels, samplerate, callback)


class PortAudioError(Exception):
    pass


def new_playout(tmp_path, opener=None, devices=None):
    host, playout = plain_host()
    host.extra_roots = [tmp_path]
    playout.input_opener = opener or FakeOpener()
    playout.input_lister = lambda: list(LISTED if devices is None else devices)
    playout.stream.capture.retry_s = 0.05
    playout.refresh_inputs()
    return host, playout


def dominant_freq(samples, sr=SR):
    spec = np.abs(np.fft.rfft(samples * np.hanning(len(samples))))
    return np.argmax(spec) * sr / len(samples)


# ------------------------------------------------------------------ puro: mapeo, mono, ganancia, remuestreo
def test_process_block_maps_the_chosen_channels_of_a_4_channel_input():
    block = np.tile(np.array([0.1, 0.2, 0.3, 0.4], np.float32), (8, 1))
    out = process_block(block, 3, 4, "estereo", 0)
    assert out.shape == (8, 2) and np.allclose(out[:, 0], 0.3) and np.allclose(out[:, 1], 0.4)


def test_process_block_mono_averages_both_sides_and_gain_scales_the_amplitude():
    block = np.tile(np.array([0.2, 0.6, 0.0, 0.0], np.float32), (8, 1))
    mono = process_block(block, 1, 2, "mono", 0)
    assert np.allclose(mono[:, 0], 0.4) and np.allclose(mono[:, 1], 0.4)
    up = process_block(block, 1, 2, "estereo", 6.0)
    assert up[0, 0] / 0.2 == pytest.approx(2.0, rel=0.01)
    down = process_block(block, 1, 2, "estereo", -6.0)
    assert down[0, 0] / 0.2 == pytest.approx(0.5, rel=0.01)


def test_process_block_survives_channels_beyond_the_device():
    out = process_block(np.ones((4, 2), np.float32) * 0.5, 7, 9, "estereo", 0)
    assert out.shape == (4, 2) and np.allclose(out, 0.5)


def test_resampler_48k_to_44k_keeps_the_length_and_the_frequency():
    rate, freq = 48000, 1000
    t = np.arange(rate) / rate
    x = (0.5 * np.sin(2 * np.pi * freq * t)).astype(np.float32)[:, None]
    rs = Resampler(rate)
    out = np.concatenate([rs(x[i:i + 1024]) for i in range(0, len(x), 1024)])
    assert abs(len(out) - 44100) <= 2
    assert dominant_freq(out[:, 0]) == pytest.approx(freq, abs=2.0)
    assert np.max(np.abs(np.diff(out[:, 0]))) < 0.5                    # sin saltos entre bloques


# ------------------------------------------------------------------ InputCapture con opener falso
def test_capture_absent_then_ok_and_closes_cleanly():
    got = []
    op = FakeOpener()
    op.fail = LookupError("no hay")
    cap = InputCapture(got.append, opener=op, lister=lambda: [], retry_s=0.05)
    cap.start(DEV, 1, 2)
    assert wait_for(lambda: cap.state()["state"] == "absent")
    st = cap.state()
    assert st["message"] == "Entrada «Interfaz» no encontrada" and st["device"] == "Interfaz"
    op.fail, cap.lister = None, lambda: list(LISTED)                   # el dispositivo «aparece»
    assert wait_for(lambda: cap.state()["state"] == "ok")
    assert wait_for(lambda: len(got) > 3)
    cap.stop()
    assert op.open_now == 0 and cap.state()["state"] == "closed"


def test_capture_busy_is_told_apart_from_absent_and_retries():
    op = FakeOpener()
    op.fail = PortAudioError("Error opening InputStream: Device unavailable [PaErrorCode -9985]")
    cap = InputCapture(lambda b: None, opener=op, lister=lambda: list(LISTED), retry_s=0.05)
    cap.start(DEV)
    assert wait_for(lambda: cap.state()["state"] == "busy")
    assert cap.state()["message"] == "Entrada ocupada por otro programa"
    assert wait_for(lambda: len(op.calls) >= 3)                        # reintenta
    op.fail = None
    assert wait_for(lambda: cap.state()["state"] == "ok")
    cap.stop()


def test_capture_other_errors_are_short_and_never_raise():
    op = FakeOpener()
    op.fail = RuntimeError("algo raro " * 30)
    cap = InputCapture(lambda b: None, opener=op, lister=lambda: list(LISTED), retry_s=0.05)
    cap.start(DEV)
    assert wait_for(lambda: cap.state()["state"] == "error")
    assert len(cap.state()["message"]) < 120
    cap.stop()


def test_capture_silent_after_ten_seconds_below_minus_60_dbfs():
    clock = [100.0]
    cbs = []

    def opener(device, channels, samplerate, callback):
        cbs.append(callback)
        return type("S", (), {"start": lambda s: None, "stop": lambda s: None, "close": lambda s: None})()

    cap = InputCapture(lambda b: None, opener=opener, clock=lambda: clock[0], lister=lambda: list(LISTED), silent_after_s=10)
    cap.start(DEV)
    assert wait_for(lambda: cap.state()["state"] == "ok")
    quiet = np.full((1024, 2), 0.0001, np.float32)                     # -80 dBFS
    for _ in range(5):
        clock[0] += 1
        cbs[0](quiet, 1024, None, None)
    assert cap.state()["state"] == "ok"
    clock[0] += 6
    cbs[0](quiet, 1024, None, None)
    assert cap.state()["state"] == "silent"
    cbs[0](np.full((1024, 2), 0.3, np.float32), 1024, None, None)
    assert cap.state()["state"] == "ok" and cap.state()["peak_db"] > -15
    cap.stop()


def test_capture_callback_failures_do_not_propagate():
    cbs = []

    def sink(block):
        raise RuntimeError("cola rota")

    def opener(device, channels, samplerate, callback):
        cbs.append(callback)
        return type("S", (), {"start": lambda s: None, "stop": lambda s: None, "close": lambda s: None})()

    cap = InputCapture(sink, opener=opener, lister=lambda: list(LISTED))
    cap.start(DEV)
    assert wait_for(lambda: bool(cbs))
    cbs[0](np.zeros((1024, 2), np.float32), 1024, None, None)          # el sink lanza: no sale
    cbs[0](np.zeros((0, 0), np.float32), 0, None, None)                # bloque inservible: queda en silencio
    cap.stop()


def test_capture_reopens_at_the_device_rate_when_44k_is_not_supported():
    calls = []

    def opener(device, channels, samplerate, callback):
        calls.append(samplerate)
        if samplerate == SR:
            raise PortAudioError("Invalid sample rate [PaErrorCode -9997]")
        return FakeStream(FakeOpener(), channels, samplerate, callback)

    lst = [dict(LISTED[0], default_samplerate=48000.0)]
    got = []
    cap = InputCapture(got.append, opener=opener, lister=lambda: lst)
    cap.start(DEV)
    assert wait_for(lambda: cap.state()["state"] == "ok" and len(got) > 3)
    assert calls == [44100, 48000.0]
    assert all(b.shape[1] == 2 for b in got)
    cap.stop()


def test_one_stream_for_repeated_starts_and_zero_after_stop():
    op = FakeOpener()
    cap = InputCapture(lambda b: None, opener=op, lister=lambda: list(LISTED))
    cap.start(DEV, 1, 2)
    cap.start(DEV, 1, 2, "mono", 3.0)                                  # solo cambia ganancia/modo: no reabre
    assert wait_for(lambda: cap.state()["state"] == "ok")
    time.sleep(0.2)
    assert op.opened == 1 and op.open_now == 1
    cap.stop()
    assert op.open_now == 0


# ------------------------------------------------------------------ configuración
def test_config_validation_rejects_bad_values(tmp_path):
    _host, playout = new_playout(tmp_path)
    for bad in ({"input_gain_db": 24.5}, {"input_gain_db": -25}, {"input_gain_db": "mucho"}, {"source": "radio"},
                {"input_mode": "quad"}, {"input_left": 0}, {"input_right": 99}, {"input_left": 1.5}):
        with pytest.raises(ValueError):
            playout.stream_set(**bad)
    playout.stream_set(input_gain_db=24, source="mezcla", input_mode="mono")
    assert playout.stream.config()["input_gain_db"] == 24.0
    assert playout.host.state["stream.config"]["input_mode"] == "mono"


def test_input_device_must_be_in_the_list_never_a_path_or_free_index(tmp_path):
    _host, playout = new_playout(tmp_path)
    for bad in ("..\\..\\Windows\\sonido", "C:\\x.wav", "0", 3, "Otra|MME", ["x"]):
        with pytest.raises(ValueError, match="no está disponible"):
            playout.stream_set(input_device=bad)
    playout.stream_set(input_device=DEV)
    assert playout.stream.config()["input_device"] == DEV
    with pytest.raises(ValueError, match="canales"):
        playout.stream_set(input_left=5)


def test_connect_or_monitor_without_a_device_says_what_to_do(tmp_path):
    _host, playout = new_playout(tmp_path)
    playout.stream_set(source="entrada", host="127.0.0.1", password="x")
    for call in (lambda: playout.stream_do("connect"), lambda: playout.stream_monitor(True), lambda: playout.stream_do("record")):
        with pytest.raises(ValueError, match="Elige la entrada"):
            call()


def test_default_source_is_the_mix_and_the_status_has_the_input_block(tmp_path):
    host, playout = new_playout(tmp_path)
    assert playout.stream.config()["source"] == "mezcla"
    st = playout.stream.status()["input"]
    assert set(st) == {"state", "message", "peak_db", "device"} and st["state"] == "closed"


# ------------------------------------------------------------------ integración: grabar la entrada a archivo
def test_recording_the_input_contains_its_signal_and_not_the_engine_mix(tmp_path):
    miniaudio = pytest.importorskip("miniaudio")
    pytest.importorskip("lameenc")
    host, playout = new_playout(tmp_path, FakeOpener(freq=1000.0, amp=0.5))
    wav(tmp_path / "mezcla.wav", 5.0)                                  # la mezcla del motor: 330 Hz
    playout.add_to("emision", insert(host, "music", "Tema", 5, path=str(tmp_path / "mezcla.wav")))
    playout.transport("emision", "play")
    playout.stream_set(record_dir=str(tmp_path / "rec"), source="entrada", input_device=DEV, input_left=1, input_right=2)
    playout.stream_do("record")
    for _ in range(12):
        run(playout, 0.2)
        time.sleep(0.2)
    assert playout.stream.status()["input"]["state"] == "ok"
    playout.stream_do("record")
    assert wait_for(lambda: not playout.stream.status()["recording"])
    playout.stream.shutdown()
    (mp3,) = list((tmp_path / "rec").glob("*.mp3"))
    dec = miniaudio.decode(mp3.read_bytes(), nchannels=2, sample_rate=SR)
    pcm = np.asarray(dec.samples, np.float32).reshape(-1, 2) / 32768
    body = pcm[SR // 2:]                                               # sin el arranque del codificador
    assert dominant_freq(body[:SR, 0]) == pytest.approx(1000, abs=15)
    assert 0.4 < np.max(np.abs(body)) < 0.6
    assert playout.stream.capture.state()["state"] == "closed"


def test_ganancia_se_aplica_en_el_archivo_grabado(tmp_path):
    miniaudio = pytest.importorskip("miniaudio")
    pytest.importorskip("lameenc")
    op = FakeOpener(freq=1000.0, amp=0.25)
    _host, playout = new_playout(tmp_path, op)
    playout.stream_set(record_dir=str(tmp_path / "rec"), source="entrada", input_device=DEV, input_gain_db=6)
    playout.stream_do("record")
    time.sleep(1.6)
    playout.stream_do("record")
    assert wait_for(lambda: not playout.stream.status()["recording"])
    playout.stream.shutdown()
    (mp3,) = list((tmp_path / "rec").glob("*.mp3"))
    pcm = np.asarray(miniaudio.decode(mp3.read_bytes(), nchannels=2, sample_rate=SR).samples, np.float32) / 32768
    assert np.max(np.abs(pcm[SR:])) == pytest.approx(0.5, rel=0.05)    # 0,25 x 2 (+6 dB)


# ------------------------------------------------------------------ integración: Icecast falso
def test_absent_input_keeps_the_stream_live_with_silence_then_recovers_without_reconnecting(tmp_path):
    pytest.importorskip("lameenc")
    op = FakeOpener()
    op.fail = LookupError("sin dispositivo")
    present = {"v": False}
    host, playout = new_playout(tmp_path, op)
    playout.input_lister = lambda: list(LISTED) if present["v"] else []
    ice = FakeIcecast()
    # el dispositivo está en la lista al configurarlo y «desaparece» antes de conectar
    present["v"] = True
    playout.stream_set(host="127.0.0.1", port=ice.port, mount="radio", password="hackme", bitrate=128,
                       source="entrada", input_device=DEV)
    present["v"] = False
    playout.stream_do("connect")
    assert wait_for(lambda: playout.stream.status()["state"] == "live")
    assert wait_for(lambda: playout.stream.status()["input"]["state"] == "absent")
    assert playout.stream.status()["input"]["message"] == "Entrada «Interfaz» no encontrada"
    since = playout.stream._since
    r0, t0 = ice.received, time.time()
    time.sleep(3.0)
    secs = (ice.received - r0) / (128 * 1000 / 8) / (time.time() - t0) * 3.0     # segundos de audio enviados en ~3 s
    assert 2.4 <= secs <= 3.6, secs
    assert playout.stream.status()["state"] == "live"
    op.fail, present["v"] = None, True                                   # «aparece»
    assert wait_for(lambda: playout.stream.status()["input"]["state"] == "ok")
    assert playout.stream._since == since and len(ice.heads) == 1        # sin reconectar con Icecast
    playout.stream_set(source="mezcla")                                  # cambiar de fuente en vivo tampoco reconecta
    playout.stream_set(source="entrada", input_gain_db=3)
    assert playout.stream._since == since and len(ice.heads) == 1
    st = str(playout.stream.status()) + str(host.state["stream.status"]) + str(host.state["stream.inputs"])
    assert "hackme" not in st and "\\" not in st
    playout.stream.shutdown()


def test_one_stream_two_connects_and_zero_after_disconnect(tmp_path):
    pytest.importorskip("lameenc")
    op = FakeOpener()
    _host, playout = new_playout(tmp_path, op)
    ice = FakeIcecast()
    playout.stream_set(host="127.0.0.1", port=ice.port, mount="radio", password="hackme", source="entrada", input_device=DEV)
    playout.stream_do("connect")
    playout.stream_do("connect")
    assert wait_for(lambda: playout.stream.status()["input"]["state"] == "ok")
    time.sleep(0.2)
    assert op.opened == 1 and op.open_now == 1
    playout.stream_do("disconnect")
    assert wait_for(lambda: op.open_now == 0)
    assert playout.stream.status()["input"]["state"] == "closed"
    playout.stream.shutdown()


def test_a_capture_crash_does_not_take_down_the_sender_thread(tmp_path):
    pytest.importorskip("lameenc")
    op = FakeOpener()
    _host, playout = new_playout(tmp_path, op)
    ice = FakeIcecast()
    playout.stream_set(host="127.0.0.1", port=ice.port, mount="radio", password="hackme", source="entrada", input_device=DEV)
    playout.stream_do("connect")
    assert wait_for(lambda: playout.stream.status()["state"] == "live" and ice.received > 1000)
    playout.stream.capture.sink = lambda b: (_ for _ in ()).throw(RuntimeError("falla en la captura"))
    time.sleep(0.5)
    assert playout.stream.status()["state"] == "live"
    assert playout.stream._thread.is_alive()
    playout.stream.shutdown()


# ------------------------------------------------------------------ medidor y --audio null
def test_simulated_input_with_null_audio_is_listed_selectable_and_moves_the_meter():
    host, playout = plain_host()                                         # NullOutput: como `serve --audio null`
    inputs = host.state["stream.inputs"]
    assert [d["name"] for d in inputs] == ["Entrada simulada (tono)"]
    playout.stream.capture.retry_s = 0.05
    playout.stream_set(source="entrada", input_device=capture.SIM_ID)
    playout.stream_monitor(True)
    assert wait_for(lambda: playout.stream.status()["input"]["state"] == "ok")
    assert wait_for(lambda: playout.stream.status()["input"]["peak_db"] > -30)
    assert -25 < playout.stream.status()["input"]["peak_db"] < -15       # tono a -20 dBFS
    assert playout.stream.status()["monitor"] is True
    playout.tick(0.05)
    assert host.state["stream.status"]["input"]["state"] == "ok"
    playout.stream_monitor(False)
    assert playout.stream.status()["input"]["state"] == "closed"
    playout.stream.shutdown()


def test_the_level_meter_turns_itself_off_after_120_seconds(tmp_path, monkeypatch):
    op = FakeOpener()
    _host, playout = new_playout(tmp_path, op)
    playout.stream_set(source="entrada", input_device=DEV)
    playout.stream_monitor(True)
    assert wait_for(lambda: op.open_now == 1)
    playout.stream._monitor_until = time.monotonic() - 1                 # vencido
    playout.tick(0.05)
    assert wait_for(lambda: op.open_now == 0)
    assert playout.stream.status()["monitor"] is False


def test_the_input_is_only_opened_when_something_needs_it(tmp_path):
    op = FakeOpener()
    _host, playout = new_playout(tmp_path, op)
    playout.stream_set(source="entrada", input_device=DEV)
    time.sleep(0.2)
    assert op.opened == 0                                               # privacidad: nada abre el micrófono por configurar
    playout.stream.shutdown()


# ------------------------------------------------------------------ ronda de correcciones
def test_input_is_closed_after_the_sender_thread_dies_with_a_401(tmp_path):
    pytest.importorskip("lameenc")
    op = FakeOpener()
    _host, playout = new_playout(tmp_path, op)
    ice = FakeIcecast()
    playout.stream_set(host="127.0.0.1", port=ice.port, mount="radio", password="incorrecta", source="entrada", input_device=DEV)
    playout.stream_do("connect")                                         # el servidor responde 401: el hilo termina
    assert wait_for(lambda: playout.stream.status()["state"] == "error")
    assert wait_for(lambda: op.open_now == 0)
    assert playout.stream.status()["input"]["state"] == "closed"
    playout.stream.shutdown()


def test_housekeeping_closes_an_input_nobody_needs_without_blocking_the_clock(tmp_path):
    op = FakeOpener()
    _host, playout = new_playout(tmp_path, op)
    playout.stream_set(source="entrada", input_device=DEV)
    playout.stream.capture.start(DEV)                                    # abierta «por error», sin emitir ni medir
    assert wait_for(lambda: op.open_now == 1)
    t0 = time.time()
    playout.tick(0.05)
    assert time.time() - t0 < 0.5
    assert wait_for(lambda: op.open_now == 0)


def test_channels_from_the_select_are_checked_as_numbers_and_a_new_device_resets_them(tmp_path):
    two = [{"id": "Dos|MME", "name": "Dos", "hostapi": "MME", "channels": 2, "default_samplerate": 44100.0, "index": 1}]
    _host, playout = new_playout(tmp_path, devices=LISTED + two)
    playout.stream_set(input_device=DEV, input_left="3", input_right="4")      # el select envía texto
    with pytest.raises(ValueError, match="canales"):
        playout.stream_set(input_left="5")
    playout.stream_set(input_device="Dos|MME")                                   # 3 y 4 no caben en un dispositivo de 2
    cfg = playout.stream.config()
    assert (cfg["input_left"], cfg["input_right"]) == (1, 2)
    assert "volvieron a 1 y 2" in playout.host.state["playout.message"]


def test_an_empty_gain_is_rejected_with_a_clear_message(tmp_path):
    _host, playout = new_playout(tmp_path)
    for empty in ("", "  ", None):
        with pytest.raises(ValueError, match="Escribe la ganancia"):
            playout.stream_set(input_gain_db=empty)


def test_pressing_probar_nivel_refreshes_the_input_list(tmp_path):
    host, playout = new_playout(tmp_path, devices=[])
    assert host.state["stream.inputs"] == []
    playout.input_lister = lambda: list(LISTED)
    playout.stream_set(source="entrada", input_device=DEV)
    playout.stream_monitor(False)
    playout.stream_monitor(True)
    assert [d["id"] for d in host.state["stream.inputs"]] == [DEV]
    playout.stream_monitor(False)


def _texts(tree):
    out = []
    if isinstance(tree, dict):
        if tree.get("t") == "label":
            out.append(tree["text"])
        if tree.get("t") == "progress":
            out.append("progress:" + str(tree.get("text")))
        for v in tree.values():
            out += _texts(v)
    elif isinstance(tree, list):
        for v in tree:
            out += _texts(v)
    return out


def test_ui_tells_the_operator_what_is_happening_on_air_without_signal(tmp_path):
    from leonradio_core import sdk

    host, playout = new_playout(tmp_path)
    ctx = sdk.Context(host, "builtin", frozenset())
    editor = next(e for e, _o, _p in host.editors.values() if e.id == "streaming")
    from leonradio_core.uischema import UI

    def draw():
        ui = UI()
        editor.draw(ui, ctx)
        return _texts(ui.build())

    playout.stream_set(source="entrada", input_device=DEV)
    host.state["stream.status"] = {**playout.stream.status(), "state": "live", "seconds": 3,
                                   "input": {"state": "absent", "message": "", "peak_db": -90.0, "device": "Interfaz"}}
    text = draw()
    assert "● EN EL AIRE · SIN SEÑAL" in text
    assert any("no encontrada. Se emite silencio" in t and "Revisa el cable" in t for t in text)
    assert any("Estás al aire" in t for t in text)
    host.state["stream.status"] = {**host.state["stream.status"], "state": "stopped",
                                   "input": {"state": "closed", "message": "", "peak_db": -90.0, "device": ""}}
    text = draw()
    assert any("La entrada está cerrada" in t for t in text)
    host.state["stream.inputs"] = []
    assert any("No se encontró ninguna entrada" in t for t in draw())
