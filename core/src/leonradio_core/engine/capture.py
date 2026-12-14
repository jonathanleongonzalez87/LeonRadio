"""Captura de una entrada de audio (interfaz, consola) para el streaming (S4b).

`InputCapture` es el único dueño del dispositivo: un hilo supervisor lo abre, lo vigila y lo reabre solo si falta o
está ocupado (nunca lanza hacia afuera). El callback de PortAudio solo hace NumPy corto: mapea canales, mono/estéreo,
ganancia, mide el pico y entrega el bloque al `sink` (la cola del StreamService). El único reloj es el de la captura.
"""

from __future__ import annotations

import threading
import time
from typing import Any, Callable

import numpy as np

from .sources import SAMPLE_RATE as SR

BLOCK = 1024
FLOOR_DB = -90.0
SILENT_DB = -60.0                    # por debajo de esto no hay señal
BUSY_WORDS = ("unavailable", "in use", "busy", "exclusive", "-9985")
RATE_WORDS = ("sample rate", "-9997")

SIM_ID = "simulada|LeonRadio"
SIM_INPUTS = [{"id": SIM_ID, "name": "Entrada simulada (tono)", "hostapi": "LeonRadio", "channels": 2, "index": -1,
               "default_samplerate": SR}]


def simulated_inputs() -> list[dict]:
    return [dict(d) for d in SIM_INPUTS]


# --------------------------------------------------------------------------- procesamiento puro
def process_block(block: np.ndarray, left: int, right: int, mode: str, gain_db: float) -> np.ndarray:
    """(n, canales) -> (n, 2) float32. `left`/`right`: canal 1..N (si no existe, se toma el último). Mono = (L+R)/2."""
    ch = block.shape[1]
    lo = block[:, min(max(left, 1), ch) - 1]
    ro = block[:, min(max(right, 1), ch) - 1]
    if mode == "mono":
        lo = ro = (lo + ro) * 0.5
    out = np.stack([lo, ro], axis=1).astype(np.float32, copy=False)
    if gain_db:
        out = out * np.float32(10 ** (gain_db / 20))
    return out


class Resampler:
    """Remuestreo lineal con continuidad entre bloques: suficiente para voz y emisión (mejorable)."""

    def __init__(self, src: float, dst: float = SR) -> None:
        self.step = float(src) / float(dst)
        self.phase = 0.0                              # posición del próximo punto, en índices de [muestra previa, bloque]
        self.prev: np.ndarray | None = None

    def __call__(self, block: np.ndarray) -> np.ndarray:
        n = len(block)
        if self.prev is None:
            self.prev = np.zeros((1, block.shape[1]), block.dtype)
        ext = np.concatenate([self.prev, block])      # ext[0] = última muestra del bloque anterior
        count = max(0, int(np.ceil((n - self.phase) / self.step)))
        q = self.phase + np.arange(count) * self.step
        idx = np.arange(n + 1)
        out = np.stack([np.interp(q, idx, ext[:, c]) for c in range(block.shape[1])], axis=1).astype(np.float32)
        self.phase = self.phase + count * self.step - n
        self.prev = block[-1:].copy()
        return out


def to_db(peak: float) -> float:
    return FLOOR_DB if peak <= 1e-5 else max(FLOOR_DB, 20 * float(np.log10(peak)))


# --------------------------------------------------------------------------- dispositivos
def open_sounddevice(device_id: str, channels: int, samplerate: float, callback: Callable) -> Any:
    """Abre un `sounddevice.InputStream` por id «nombre|interfaz» (WASAPI con conversión automática, como la salida)."""
    import sounddevice as sd

    from .output import list_inputs

    idx = next((d["index"] for d in list_inputs() if d["id"] == device_id), None)
    if idx is None:
        raise LookupError("dispositivo no encontrado")
    api = sd.query_hostapis(sd.query_devices(idx)["hostapi"])["name"]
    extra = sd.WasapiSettings(auto_convert=True) if "WASAPI" in api else None
    return sd.InputStream(samplerate=samplerate, channels=channels, dtype="float32", blocksize=BLOCK, device=idx,
                          extra_settings=extra, callback=callback)


class SimulatedInput:
    """Entrada simulada para `--audio null`: tono de 440 Hz a -20 dBFS con su propio reloj. Mismo trío start/stop/close."""

    def __init__(self, channels: int, samplerate: float, callback: Callable) -> None:
        self.channels, self.sr, self.callback = max(1, channels), float(samplerate), callback
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="leonradio-input-sim", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        n, t0, pos = BLOCK, time.monotonic(), 0
        while not self._stop.is_set():
            t = (np.arange(n) + pos) / self.sr
            tone = (0.1 * np.sin(2 * np.pi * 440 * t)).astype(np.float32)          # 0,1 = -20 dBFS
            try:
                self.callback(np.repeat(tone[:, None], self.channels, axis=1), n, None, None)
            except Exception:  # noqa: BLE001
                pass
            pos += n
            self._stop.wait(max(0.0, t0 + pos / self.sr - time.monotonic()))

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)

    def close(self) -> None:
        self.stop()


def simulated_opener(device_id: str, channels: int, samplerate: float, callback: Callable) -> SimulatedInput:
    if device_id != SIM_ID:
        raise LookupError("dispositivo no encontrado")
    return SimulatedInput(channels, samplerate, callback)


# --------------------------------------------------------------------------- captura
class InputCapture:
    def __init__(self, sink: Callable[[np.ndarray], None], opener: Callable | None = None,
                 clock: Callable[[], float] = time.monotonic, *, lister: Callable[[], list[dict]] | None = None,
                 retry_s: float = 3.0, silent_after_s: float = 10.0, stall_s: float = 3.0) -> None:
        self.sink = sink
        self.opener = opener or open_sounddevice
        self.lister = lister or (lambda: [])
        self._clock = clock
        self.retry_s, self.silent_after_s, self.stall_s = retry_s, silent_after_s, stall_s
        self._lock = threading.Lock()
        self._poke = threading.Event()
        self._thread: threading.Thread | None = None
        self._want = False
        self._quit = False
        self._device = ""
        self._left, self._right, self._mode, self._gain_db = 1, 2, "estereo", 0.0
        self._params: tuple = (1, 2, "estereo", 0.0)
        self._state, self._message = "closed", ""
        self._peak_db = FLOOR_DB
        self._last_loud = self._last_cb = 0.0

    # -- control (hilo de control)
    @property
    def active(self) -> bool:
        return self._want

    def start(self, device: str, left: int = 1, right: int = 2, mode: str = "estereo", gain_db: float = 0.0) -> None:
        """Pide la captura de `device`; si ya está pedida, solo actualiza canales/modo/ganancia (reabre si hace falta)."""
        with self._lock:
            self._device = device
            self._left, self._right, self._mode, self._gain_db = int(left), int(right), mode, float(gain_db)
            self._params = (self._left, self._right, mode, float(gain_db))
            self._want, self._quit = True, False
            if not (self._thread and self._thread.is_alive()):
                self._thread = threading.Thread(target=self._run, name="leonradio-input", daemon=True)
                self._thread.start()
        self._poke.set()

    def stop(self) -> None:
        """Deja de capturar y cierra el dispositivo (espera al hilo)."""
        with self._lock:
            self._want, self._quit = False, True
            t = self._thread
        self._poke.set()
        if t and t is not threading.current_thread():
            t.join(timeout=5)
        with self._lock:
            self._peak_db = FLOOR_DB

    def state(self) -> dict[str, Any]:
        with self._lock:
            st, msg, dev = self._state, self._message, self._device
            peak = self._peak_db
        if st == "ok" and self._clock() - self._last_loud >= self.silent_after_s:
            st, msg = "silent", "Sin señal en la entrada"
        return {"state": st, "message": msg, "peak_db": round(peak, 1), "device": dev.split("|")[0]}

    def _set(self, state: str, message: str = "") -> None:
        with self._lock:
            self._state, self._message = state, message

    # -- callback (hilo de audio: corto, sin bloquear ni lanzar)
    def _make_callback(self, resample: Resampler | None) -> Callable:
        def callback(indata: np.ndarray, frames: int, time_info: Any, status: Any) -> None:
            try:
                x = resample(indata) if resample else indata
                out = process_block(x, *self._params)
                peak = float(np.max(np.abs(out))) if out.size else 0.0
            except Exception:  # noqa: BLE001 - el hilo de audio nunca lanza: el bloque queda en silencio
                out, peak = np.zeros((len(indata), 2), np.float32), 0.0
            now = self._clock()
            self._last_cb = now
            db = to_db(peak)
            if db >= SILENT_DB:
                self._last_loud = now
            dt = len(out) / SR
            self._peak_db = max(db, self._peak_db - 20.0 * dt)       # sube de golpe, cae despacio
            try:
                self.sink(out)
            except Exception:  # noqa: BLE001
                pass
        return callback

    # -- hilo supervisor
    def _classify(self, exc: Exception, device: str) -> tuple[str, str]:
        text = str(exc).lower()
        try:
            present = any(d.get("id") == device for d in self.lister())
        except Exception:  # noqa: BLE001
            present = True
        if not present:
            return "absent", f"Entrada «{device.split('|')[0]}» no encontrada"
        if any(w in text for w in BUSY_WORDS):
            return "busy", "Entrada ocupada por otro programa"
        return "error", f"No se pudo abrir la entrada: {str(exc)[:80] or type(exc).__name__}"

    def _open(self, device: str, channels: int) -> Any:
        """Abre a 44,1 kHz; si el dispositivo no admite esa frecuencia, a la suya con remuestreo lineal."""
        try:
            stream = self.opener(device, channels, SR, self._make_callback(None))
        except Exception as exc:  # noqa: BLE001
            if not any(w in str(exc).lower() for w in RATE_WORDS):
                raise
            entry = next((d for d in self.lister() if d.get("id") == device), None)
            rate = float((entry or {}).get("default_samplerate") or 0)
            if not rate or rate == SR:
                raise
            stream = self.opener(device, channels, rate, self._make_callback(Resampler(rate)))
        stream.start()
        return stream

    @staticmethod
    def _close(stream: Any) -> None:
        for fn in ("stop", "close"):
            try:
                getattr(stream, fn)()
            except Exception:  # noqa: BLE001
                pass

    def _channels(self, device: str, left: int, right: int) -> int:
        n = max(left, right, 1)
        try:
            entry = next((d for d in self.lister() if d.get("id") == device), None)
        except Exception:  # noqa: BLE001
            entry = None
        return min(n, int(entry["channels"])) if entry and entry.get("channels") else n

    def _run(self) -> None:
        stream: Any = None
        key: tuple | None = None
        crashed = ""
        try:
            while True:
                self._poke.clear()
                with self._lock:
                    want, quit_, device, left, right = self._want, self._quit, self._device, self._left, self._right
                if quit_ and not want:
                    break
                wait, skip_open = 0.5, False
                if stream is not None and (not want or key != (device, self._channels(device, left, right))):
                    self._close(stream)
                    stream = None
                    self._set("closed")
                if stream is not None and self._clock() - self._last_cb > self.stall_s:   # el dispositivo dejó de entregar
                    self._close(stream)
                    stream = None
                    state, msg = self._classify(RuntimeError("sin datos"), device)
                    self._set(state if state == "absent" else "error",
                              msg if state == "absent" else "La entrada dejó de responder")
                    wait, skip_open = self.retry_s, True
                if want and stream is None and not skip_open:
                    ch = self._channels(device, left, right)
                    if self._state == "closed":
                        self._set("opening", "Abriendo la entrada…")
                    try:
                        stream = self._open(device, ch)
                    except Exception as exc:  # noqa: BLE001 - nunca hacia afuera: queda el estado y se reintenta
                        stream = None
                        self._set(*self._classify(exc, device))
                        wait = self.retry_s
                    else:
                        key = (device, ch)
                        self._last_cb = self._last_loud = self._clock()
                        self._set("ok")
                self._poke.wait(wait)
        except Exception as exc:  # noqa: BLE001
            crashed = f"La captura falló: {type(exc).__name__}"
        finally:
            if stream is not None:
                self._close(stream)
            self._set("error", crashed) if crashed else self._set("closed")
