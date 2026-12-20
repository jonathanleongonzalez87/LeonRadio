"""Streaming a Icecast 2 (como BUTT): toma la mezcla principal, la codifica a MP3 y la envía; también graba a archivo.

Hilos: el hilo de audio solo copia bloques a una cola (`feed`); un hilo propio codifica y envía, y reconecta solo.
La contraseña del servidor vive solo en la configuración local; nunca se publica en el estado que ve la interfaz.
"""

from __future__ import annotations

import base64
import http.client
import queue
import socket
import ssl
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.parse import quote

import numpy as np

from .capture import InputCapture
from .recorder import MAX_MINUTES, MIN_MINUTES, SPLITS, Recorder, station_zone
from .sources import SAMPLE_RATE as SR

DEFAULTS: dict[str, Any] = {
    "host": "", "port": 8000, "mount": "/stream", "user": "source", "password": "",
    "name": "", "description": "", "genre": "", "url": "", "bitrate": 128, "public": False,
    "tls": False, "reconnect": True, "record_dir": "", "record_split": "none", "record_minutes": 60,
    "source": "mezcla", "input_device": "", "input_mode": "estereo", "input_left": 1, "input_right": 2,
    "input_gain_db": 0.0,
}
SOURCES = ("mezcla", "entrada")
INPUT_MODES = ("estereo", "mono")
MAX_INPUT_CHANNEL = 64
GAIN_RANGE = (-24.0, 24.0)
MONITOR_SECONDS = 120.0
BITRATES = (64, 96, 128, 160, 192, 256, 320)
USER_AGENT = "LeonRadio/0.1"


class StreamError(Exception):
    pass


def _num(value: Any, default: float, what: str, strict: bool) -> float:
    try:
        if isinstance(value, bool):
            raise ValueError
        return float(value)
    except (TypeError, ValueError):
        if strict:
            raise ValueError(f"{what} no es un número") from None
        return default


def _clean_input(c: dict[str, Any], strict: bool) -> None:
    """Campos de la fuente elegible. En `strict` (al guardar) un valor malo es un error; al leer, vuelve al valor por defecto."""
    if c["source"] not in SOURCES:
        if strict:
            raise ValueError("La fuente debe ser «mezcla» o «entrada»")
        c["source"] = DEFAULTS["source"]
    if c["input_mode"] not in INPUT_MODES:
        if strict:
            raise ValueError("El modo debe ser «estereo» o «mono»")
        c["input_mode"] = DEFAULTS["input_mode"]
    if not isinstance(c["input_device"], str):
        if strict:
            raise ValueError("Dispositivo de entrada no válido")
        c["input_device"] = ""
    for key, label in (("input_left", "El canal izquierdo"), ("input_right", "El canal derecho")):
        n = _num(c[key], DEFAULTS[key], label, strict)
        if not n.is_integer() or not 1 <= n <= MAX_INPUT_CHANNEL:
            if strict:
                raise ValueError(f"{label} debe ser un número entre 1 y {MAX_INPUT_CHANNEL}")
            n = DEFAULTS[key]
        c[key] = int(n)
    if strict and (c["input_gain_db"] is None or str(c["input_gain_db"]).strip() == ""):
        raise ValueError("Escribe la ganancia en dB (un número entre -24 y +24)")
    g = _num(c["input_gain_db"], 0.0, "La ganancia", strict)
    if not GAIN_RANGE[0] <= g <= GAIN_RANGE[1]:               # también descarta NaN
        if strict:
            raise ValueError("La ganancia debe estar entre -24 y +24 dB")
        g = 0.0
    c["input_gain_db"] = g


def _clean_record(c: dict[str, Any], strict: bool) -> None:
    if c["record_split"] not in SPLITS:
        if strict:
            raise ValueError("Dividir la grabación: elige «Sin límite», «Cada hora en punto» o «Cada N minutos»")
        c["record_split"] = "none"
    n = _num(c["record_minutes"], DEFAULTS["record_minutes"], "Los minutos", strict)
    if not n.is_integer() or not MIN_MINUTES <= n <= MAX_MINUTES:
        if strict:
            raise ValueError(f"Los minutos de cada archivo deben ser un número entero entre {MIN_MINUTES} y {MAX_MINUTES}")
        n = DEFAULTS["record_minutes"]
    c["record_minutes"] = int(n)


def _clean(cfg: dict[str, Any], strict: bool = False) -> dict[str, Any]:
    c = {**DEFAULTS, **{k: v for k, v in cfg.items() if k in DEFAULTS}}
    _clean_input(c, strict)
    _clean_record(c, strict)
    c["port"] = int(c["port"] or 8000)
    c["bitrate"] = int(c["bitrate"]) if int(c["bitrate"] or 0) in BITRATES else 128
    mount = str(c["mount"] or "/stream").strip()
    c["mount"] = mount if mount.startswith("/") else "/" + mount
    c["host"] = str(c["host"]).strip()
    return c


def _why(exc: Exception) -> str:
    """Motivo corto y sin rutas para el operador."""
    if isinstance(exc, OSError):
        return exc.strerror or "error de disco"
    return str(exc) if isinstance(exc, StreamError) else "error al grabar"


def header_value(text: object) -> str:
    """Valor seguro para una cabecera HTTP (sin saltos de línea)."""
    return " ".join(str(text).split())[:200]


class StreamService:
    def __init__(self, load_config: Callable[[], dict], save_config: Callable[[dict], None], *,
                 input_opener: Callable | None = None, input_lister: Callable[[], list] | None = None) -> None:
        self._load, self._save = load_config, save_config
        self._source = "mezcla"                       # copia de la fuente para el hilo de audio (sin leer el disco)
        self._monitor_until = 0.0
        self._closing = False
        self.capture = InputCapture(self._on_input, opener=input_opener, lister=input_lister)
        self.frames: queue.Queue = queue.Queue(maxsize=400)
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._want_live = False
        self._want_record = False
        self._state = "stopped"
        self._message = ""
        self._since = 0.0
        self._bytes = 0
        self._record_path = ""
        self._song = ""
        self._pending_song = False
        self._rec_info: dict[str, Any] = {}
        self.station: Callable[[], tuple[str, str]] = lambda: ("", "")   # (zona horaria, siglas) de la emisora; la fija quien lo crea
        self.clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc)   # reloj (se inyecta en las pruebas)
        self.record_check: Callable[[str], Path] | None = None   # valida la carpeta de grabación (la fija quien lo crea)

    # ------------------------------------------------------------- configuración
    def config(self) -> dict[str, Any]:
        return _clean(self._load() or {})

    def public_config(self) -> dict[str, Any]:
        c = self.config()
        pw = bool(c.pop("password"))
        return {**c, "has_password": pw}

    def set_config(self, **fields: Any) -> None:
        cur = self._load() or {}
        for k, v in fields.items():
            if k not in DEFAULTS:
                raise ValueError(f"campo desconocido: {k}")
            if k == "password" and not str(v):
                continue                              # un campo vacío no borra la contraseña guardada
            cur[k] = v
        _clean(cur, strict=True)                      # valida
        self._save(cur)
        self._sync_capture()

    # ------------------------------------------------------------- audio (hilo de audio: rápido y sin bloquear)
    def feed(self, mix: np.ndarray) -> None:
        if self._source == "mezcla":
            self._put(mix)

    def _on_input(self, block: np.ndarray) -> None:
        """Bloque ya procesado de la entrada (hilo de audio de la captura)."""
        if self._source == "entrada":
            self._put(block)

    def _put(self, mix: np.ndarray) -> None:
        if not (self._want_live or self._want_record):
            return
        try:
            self.frames.put_nowait(mix.copy())
        except queue.Full:                            # el envío va atrasado: se descarta lo más viejo
            try:
                self.frames.get_nowait()
                self.frames.put_nowait(mix.copy())
            except (queue.Empty, queue.Full):
                pass

    # ------------------------------------------------------------- control
    def connect(self) -> None:
        c = self.config()
        if not c["host"]:
            raise ValueError("Falta la dirección del servidor (en la pestaña Servidor)")
        if not c["password"]:
            raise ValueError("Falta la contraseña del servidor")
        self._check_source(c)
        self._monitor_until = 0.0
        self._want_live = True
        self._sync_capture()
        self._ensure_thread()

    def disconnect(self) -> None:
        self._want_live = False
        self._monitor_until = 0.0
        self._wake()
        self._sync_capture()

    def record(self, on: bool) -> None:
        if on:
            self._check_source(self.config())
            self._want_record = True
            self._sync_capture()
            self._ensure_thread()
        else:
            self._want_record = False
            self._wake()
            self._sync_capture()

    @staticmethod
    def _check_source(c: dict[str, Any]) -> None:
        if c["source"] == "entrada" and not c["input_device"]:
            raise ValueError("Elige la entrada de audio en la pestaña Fuente")

    def input_monitor(self, on: bool) -> None:
        """Abre la entrada solo para ver el nivel (sin transmitir); se apaga sola a los 120 s."""
        if on:
            self._check_source(self.config())
        self._monitor_until = time.monotonic() + MONITOR_SECONDS if on and self.config()["source"] == "entrada" else 0.0
        self._sync_capture()

    def housekeeping(self) -> None:
        """Lo llama el reloj del Playout: apaga el medidor vencido y cierra la entrada si ya nada la necesita
        (p. ej. tras un error del hilo de envío). El cierre espera al hilo de captura: va en un hilo aparte."""
        if self._monitor_until and time.monotonic() >= self._monitor_until:
            self._monitor_until = 0.0
        if self.capture.active and not self._capture_needed() and not self._closing:
            self._closing = True

            def close() -> None:
                try:
                    self._sync_capture()
                finally:
                    self._closing = False

            threading.Thread(target=close, name="leonradio-input-close", daemon=True).start()

    def _capture_needed(self, c: dict[str, Any] | None = None) -> bool:
        c = c or self.config()
        return bool(c["source"] == "entrada" and c["input_device"]
                    and (self._want_live or self._want_record or self._monitor_until > time.monotonic()))

    def _sync_capture(self) -> None:
        """Abre, reconfigura o cierra la captura según la fuente y lo que se necesite (emitir, grabar o medir)."""
        c = self.config()
        self._source = c["source"]
        need = self._capture_needed(c)
        if need:
            self.capture.start(c["input_device"], c["input_left"], c["input_right"], c["input_mode"], c["input_gain_db"])
        else:
            self.capture.stop()

    def set_song(self, artist: str | None, title: str | None) -> None:
        song = " - ".join(x for x in (artist, title) if x)
        if not song or song == self._song:
            return
        self._song = song
        self._pending_song = True

    def shutdown(self) -> None:
        self._want_live = self._want_record = False
        self._monitor_until = 0.0
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=3)
        self.capture.stop()

    def status(self) -> dict[str, Any]:
        secs = int(time.time() - self._since) if self._state == "live" and self._since else 0
        return {"state": self._state, "message": self._message, "seconds": secs, "kb": self._bytes // 1024,
                "recording": self._want_record and bool(self._record_path), "record_path": self._record_path,
                **self._rec_info,
                "song": self._song, "input": self.capture.state(),
                "monitor": self._monitor_until > time.monotonic()}

    # ------------------------------------------------------------- hilo de envío
    def _wake(self) -> None:
        try:
            self.frames.put_nowait(None)              # despierta al hilo si espera datos
        except queue.Full:
            pass

    def _ensure_thread(self) -> None:
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            self._stop.clear()
            self._thread = threading.Thread(target=self._run, name="leonradio-stream", daemon=True)
            self._thread.start()

    def _set(self, state: str, message: str = "") -> None:
        self._state, self._message = state, message

    def _encoder(self, bitrate: int) -> Any:
        try:
            import lameenc
        except ImportError as exc:
            raise StreamError("Falta el codificador MP3: ejecuta  pip install lameenc  (o reinicia con iniciar-leonradio.bat)") from exc
        enc = lameenc.Encoder()
        enc.set_bit_rate(bitrate)
        enc.set_in_sample_rate(SR)
        enc.set_channels(2)
        enc.set_quality(2)
        return enc

    def _run(self) -> None:
        sock: socket.socket | None = None
        rec = None
        enc = None
        backoff = 2.0
        retry_at = 0.0
        last_audio = time.monotonic()
        try:
            while not self._stop.is_set() and (self._want_live or self._want_record or sock or rec):
                c = self.config()
                if enc is None:
                    enc = self._encoder(c["bitrate"])
                # --- conexión / desconexión
                if self._want_live and sock is None and time.time() >= retry_at:
                    self._set("connecting", f"Conectando con {c['host']}:{c['port']}…")
                    try:
                        sock = self._open(c)
                        self._since, self._bytes = time.time(), 0
                        self._set("live", f"En el aire · {c['host']}{c['mount']}")
                        self._pending_song = bool(self._song)
                        backoff = 2.0
                    except StreamError as exc:
                        sock = None
                        if not c["reconnect"] or "contraseña" in str(exc).lower():
                            self._want_live = False
                            self._set("error", str(exc))
                        else:
                            self._set("reconnecting", f"{exc} · reintentando en {int(backoff)} s")
                            retry_at = time.time() + backoff
                            backoff = min(30.0, backoff * 2)
                if not self._want_live and sock is not None:
                    self._close(sock)
                    sock = None
                    self._set("stopped", "Desconectado")
                # --- grabación
                if self._want_record and rec is None:
                    rec = self._open_record(c)
                    if rec is None:                       # no se pudo abrir: se sigue transmitiendo sin grabar
                        self._want_record = False
                if not self._want_record and rec is not None:
                    rec.close()
                    rec = None
                    self._rec_done()
                # --- audio
                try:
                    mix = self.frames.get(timeout=0.25)
                    last_audio = time.monotonic()
                except queue.Empty:
                    mix = None
                    now = time.monotonic()
                    if c["source"] == "entrada" and (sock is not None or rec is not None):
                        # falta la fuente (entrada ausente u ocupada): silencio a ritmo real, para no cortar a los oyentes
                        mix = np.zeros((round(min(now - last_audio, 1.0) * SR), 2), np.float32)
                    last_audio = now
                if mix is None or not len(mix):
                    continue
                pcm = (np.clip(mix, -1.0, 1.0) * 32767).astype("<i2")
                data = enc.encode(pcm.tobytes()) if sock is not None else b""     # la grabación lleva su propio codificador
                if rec is not None:
                    try:
                        rec.write(pcm)
                        self._rec_progress(rec)
                    except Exception as exc:              # disco lleno, archivo nuevo imposible…: la transmisión sigue
                        rec = None
                        self._want_record = False
                        self._rec_done()
                        self._set(self._state, f"La grabación se detuvo: {_why(exc)}. Revisa el disco y vuelve a grabar.")
                if sock is not None and data:
                    try:
                        sock.sendall(data)
                        self._bytes += len(data)
                        if self._pending_song:
                            self._pending_song = False
                            threading.Thread(target=self._send_song, args=(c, self._song), daemon=True).start()
                    except OSError as exc:
                        self._close(sock)
                        sock = None
                        if c["reconnect"] and self._want_live:
                            self._set("reconnecting", f"Se cortó la conexión ({exc.strerror or exc}) · reintentando…")
                            retry_at = time.time() + 2.0
                        else:
                            self._want_live = False
                            self._set("error", f"Se cortó la conexión: {exc.strerror or exc}")
        except StreamError as exc:
            self._want_live = self._want_record = False
            self._set("error", str(exc))
        except Exception as exc:  # noqa: BLE001 - un fallo de red/codec no debe tumbar el programa
            self._want_live = self._want_record = False
            self._set("error", f"{type(exc).__name__}: {exc}")
        finally:
            if sock is not None:
                self._close(sock)
            if rec is not None:
                rec.close()
            self._rec_done()
            if self._state in ("live", "connecting", "reconnecting"):
                self._set("stopped", "Desconectado")
            self._sync_capture()                      # el hilo termina (error, 401…): la entrada no queda abierta
            while not self.frames.empty():
                try:
                    self.frames.get_nowait()
                except queue.Empty:
                    break

    @staticmethod
    def _close(sock: socket.socket) -> None:
        try:
            sock.close()
        except OSError:
            pass

    def _rec_progress(self, rec: Recorder) -> None:
        end = rec.closes_at
        tz, _ = self.station()
        self._record_path = rec.path
        self._rec_info = {"record_seconds": int(rec.seconds), "record_split": rec.split,
                          "record_closes_at": f"{end.astimezone(station_zone(tz)):%H:%M}" if end else ""}

    def _rec_done(self) -> None:
        self._record_path = ""
        self._rec_info = {}

    def _open_record(self, c: dict[str, Any]) -> Recorder | None:
        folder = Path.home() / "Music" / "LeonRadio grabaciones"
        if c["record_dir"]:
            try:                                  # la config podría venir de un config.json editado a mano: se revalida
                folder = self.record_check(c["record_dir"]) if self.record_check else Path(c["record_dir"])
            except ValueError:                    # no se graba en otro lado en silencio: un reloj completo no se puede perder
                self._set(self._state, "La carpeta de grabaciones no está permitida: elige otra en Emisora.")
                return None
        tz_name, prefix = self.station()
        try:
            rec = Recorder(folder, c["record_split"], c["record_minutes"], station_zone(tz_name), self.clock,
                           lambda: self._encoder(c["bitrate"]), SR, prefix or "LeonRadio")
        except Exception as exc:  # noqa: BLE001 - un problema de grabación no corta la transmisión
            self._set(self._state, f"No se pudo empezar a grabar: {_why(exc)}. Revisa la carpeta de grabaciones.")
            return None
        self._rec_progress(rec)
        return rec

    def _open(self, c: dict[str, Any]) -> socket.socket:
        """Conecta y se presenta al servidor (PUT de Icecast 2; si no lo admite, SOURCE de Icecast 1)."""
        auth = base64.b64encode(f"{c['user'] or 'source'}:{c['password']}".encode("utf-8")).decode()
        head = [
            f"Authorization: Basic {auth}", f"User-Agent: {USER_AGENT}", "Content-Type: audio/mpeg",
            f"ice-name: {header_value(c['name'] or 'LeonRadio')}", f"ice-description: {header_value(c['description'])}",
            f"ice-genre: {header_value(c['genre'])}", f"ice-url: {header_value(c['url'])}",
            f"ice-public: {1 if c['public'] else 0}", f"ice-bitrate: {c['bitrate']}",
            f"ice-audio-info: ice-samplerate={SR};ice-bitrate={c['bitrate']};ice-channels=2",
        ]
        last = ""
        for method, extra in (("PUT", ["Expect: 100-continue"]), ("SOURCE", [])):
            try:
                raw = socket.create_connection((c["host"], c["port"]), timeout=8)
                sock: socket.socket = (ssl.create_default_context().wrap_socket(raw, server_hostname=c["host"])
                                       if c["tls"] else raw)
            except (OSError, ssl.SSLError) as exc:
                raise StreamError(f"No se pudo conectar con {c['host']}:{c['port']} ({getattr(exc, 'strerror', None) or exc})") from exc
            req = [f"{method} {c['mount']} HTTP/1.1", f"Host: {c['host']}:{c['port']}", *head, *extra, "", ""]
            try:
                sock.sendall("\r\n".join(req).encode("utf-8"))
                sock.settimeout(8)
                reply = sock.recv(1024).decode("latin-1", "replace")
            except OSError as exc:
                self._close(sock)
                raise StreamError(f"El servidor no respondió ({exc})") from exc
            line = reply.split("\r\n", 1)[0]
            code = line.split(" ")[1] if line.count(" ") >= 1 else ""
            if code in ("100", "200"):
                sock.settimeout(10)
                return sock
            self._close(sock)
            last = line
            if code in ("401", "403"):
                raise StreamError("El servidor rechazó la contraseña o el usuario (Icecast usa «source» por defecto)")
            if code not in ("400", "405", "501"):
                break
        raise StreamError(f"El servidor respondió: {last or 'sin respuesta'}")

    def _send_song(self, c: dict[str, Any], song: str) -> None:
        """Título y artista de lo que suena (admin/metadata de Icecast); fallar aquí no corta la transmisión."""
        try:
            conn_cls = http.client.HTTPSConnection if c["tls"] else http.client.HTTPConnection
            conn = conn_cls(c["host"], c["port"], timeout=6)
            auth = base64.b64encode(f"{c['user'] or 'source'}:{c['password']}".encode("utf-8")).decode()
            conn.request("GET", f"/admin/metadata?mode=updinfo&mount={quote(c['mount'])}&song={quote(song)}",
                         headers={"Authorization": f"Basic {auth}", "User-Agent": USER_AGENT})
            conn.getresponse().read()
            conn.close()
        except Exception:  # noqa: BLE001
            pass
