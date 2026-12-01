"""A1: loudness EBU R128 (LUFS integrado) y marcas de intro/salida propuestas por energía, en segundo plano.

Solo NumPy (sin SciPy). Nunca pisa una marca puesta a mano: solo rellena `intro_ms`/`outro_ms` vacíos. Las marcas solo
se proponen para `kind = 'music'`; el loudness se mide en todo. Un archivo que falla se anota y no se reintenta hasta
que cambie `VERSION`.
"""

from __future__ import annotations

import logging
import math
import threading
import time
from pathlib import Path

import numpy as np

log = logging.getLogger("leonradio.analisis")

VERSION = 1            # al cambiar el algoritmo se sube: las piezas se reanalizan
SR = 44100
MIN_INTRO_MS, MAX_INTRO_MS = 4000, 60000
MIN_OUTRO_MS = 1500
MAX_MINUTOS = 20       # más largo (sets, podcasts): no se analiza (la memoria crece con la duración)
DESCANSO = 0.5         # fracción del tiempo de análisis que el hilo descansa, para no competir con el audio en vivo
FALLA = -1             # `analisis_v` = -1: no se pudo analizar (ilegible, vacío…)


# --- K-weighting (BS.1770) ------------------------------------------------------------------------------------------
# Coeficientes de la BS.1770-4 a 48 kHz (realce de agudos y paso alto). Para otra frecuencia de muestreo se evalúa la misma
# respuesta analógica (transformada bilineal), así la calibración de -0,691 LUFS a 1 kHz se mantiene.
_B48 = [(np.array([1.53512485958697, -2.69169618940638, 1.19839281085285]), np.array([1.0, -1.69065929318241, 0.73248077421585])),
        (np.array([1.0, -2.0, 1.0]), np.array([1.0, -1.99004745483398, 0.99007225036621]))]


def _respuesta(fs: int, n: int) -> np.ndarray:
    w = np.linspace(0, math.pi, n // 2 + 1)
    w48 = 2 * np.arctan(np.tan(w / 2) * fs / 48000)
    z = np.exp(-1j * w48)
    h = np.ones(len(w), dtype=complex)
    for b, a in _B48:
        h *= (b[0] + b[1] * z + b[2] * z ** 2) / (a[0] + a[1] * z + a[2] * z ** 2)
    return h


def _k_weight(x: np.ndarray, fs: int, bloque: int = 1 << 17, margen: int = 1 << 13) -> np.ndarray:
    """Aplica el filtro K por bloques en el dominio de la frecuencia (overlap-save): memoria constante."""
    n_fft = bloque + 2 * margen
    h = _respuesta(fs, n_fft)
    out = np.empty(len(x), dtype=np.float32)
    for i in range(0, len(x), bloque):
        a, b = max(0, i - margen), min(len(x), i + bloque + margen)
        seg = np.zeros(n_fft)
        seg[:b - a] = x[a:b]
        y = np.fft.irfft(np.fft.rfft(seg) * h, n_fft)
        n = min(bloque, len(x) - i)
        out[i:i + n] = y[i - a:i - a + n]
    return out


def lufs(x: np.ndarray, fs: int = SR) -> float | None:
    """LUFS integrado (BS.1770-4: bloques de 400 ms cada 100 ms, puertas -70 LUFS y -10 LU). `x`: (n, canales) float.

    La memoria extra es de un solo canal filtrado en float32; de ahí solo se guarda la energía de cada paso de 100 ms.
    """
    if x.ndim == 1:
        x = x[:, None]
    paso = fs // 10
    bloque = 4 * paso
    n = len(x)
    m = n // paso
    if m < 4:
        return None
    e = np.zeros(m, dtype=np.float64)
    for ch in range(min(x.shape[1], 2)):
        y = _k_weight(x[:, ch], fs)[:m * paso].reshape(m, paso)
        e += np.einsum("ij,ij->i", y, y, dtype=np.float64)
    z = np.convolve(e, np.ones(4), "valid") / bloque
    with np.errstate(divide="ignore"):
        nivel = -0.691 + 10 * np.log10(z)
    z = z[nivel > -70]
    if not len(z):
        return None
    rel = -0.691 + 10 * math.log10(z.mean()) - 10
    z = z[(-0.691 + 10 * np.log10(z)) > rel]
    return round(-0.691 + 10 * math.log10(z.mean()), 1) if len(z) else None


# --- marcas por energía ---------------------------------------------------------------------------------------------
def marcas(x: np.ndarray, fs: int = SR) -> tuple[int | None, int | None]:
    """(intro_ms, outro_ms) propuestos, o None si no hay una marca clara.

    Nivel: RMS cada 100 ms; referencia = percentil 75. `intro_ms`: primer instante en que el nivel se sostiene 1 s a
    menos de 6 dB de la referencia (el fin de una entrada suave), solo si pasan más de 4 s y menos de 60 s (y de 40 %
    de la pieza). `outro_ms`: último instante a menos de 12 dB de la referencia (donde empieza el desvanecimiento o
    el silencio final), solo si quedan más de 1,5 s y está pasada la mitad.
    """
    mono = x.mean(axis=1) if x.ndim > 1 else x
    win = fs // 10
    n = len(mono) // win
    if n < 100:
        return None, None
    rms = np.sqrt((mono[:n * win].reshape(n, win).astype(np.float64) ** 2).mean(axis=1))
    with np.errstate(divide="ignore"):
        db = 20 * np.log10(np.maximum(rms, 1e-9))
    ref = float(np.percentile(db, 75))
    if ref < -50:
        return None, None
    dur_ms = n * 100
    intro = None
    fuerte = (db >= ref - 6).astype(int)
    sostenido = np.convolve(fuerte, np.ones(10, dtype=int), "valid") == 10
    if sostenido.any():
        ms = int(np.argmax(sostenido)) * 100
        if MIN_INTRO_MS < ms < min(MAX_INTRO_MS, dur_ms * 0.4):
            intro = ms
    audible = np.nonzero(db >= ref - 12)[0]
    outro = None
    if len(audible):
        ms = (int(audible[-1]) + 1) * 100
        if dur_ms - ms > MIN_OUTRO_MS and ms > dur_ms * 0.5:
            outro = ms
    return intro, outro


def decodificar(path: str | Path) -> np.ndarray:
    import miniaudio

    data = Path(path).read_bytes()          # miniaudio no abre bien rutas con tildes en Windows
    dec = miniaudio.decode(data, output_format=miniaudio.SampleFormat.SIGNED16, nchannels=2, sample_rate=SR)
    return np.frombuffer(dec.samples, dtype=np.int16).reshape(-1, 2).astype(np.float32) / 32768.0


def analizar(path: str | Path, kind: str) -> dict:
    if Path(path).stat().st_size > MAX_MINUTOS * 60 * 40_000:      # ~320 kbps: más de MAX_MINUTOS minutos
        raise ValueError(f"pieza de más de {MAX_MINUTOS} minutos")
    x = decodificar(path)
    if len(x) < SR:
        raise ValueError("audio demasiado corto")
    out = {"loudness_lufs": lufs(x), "intro_ms": None, "outro_ms": None}
    if kind == "music":
        out["intro_ms"], out["outro_ms"] = marcas(x)
    return out


# --- pasada en segundo plano ----------------------------------------------------------------------------------------
def pendientes(host) -> list:
    with host.db_lock:
        return host.db.execute(
            "SELECT id, path, kind FROM assets WHERE status = 'active' AND (analisis_v IS NULL OR "
            "(analisis_v >= 0 AND analisis_v < ?)) ORDER BY id", (VERSION,)).fetchall()


def correr(host, cancel: threading.Event | None = None) -> dict:
    """Analiza las piezas pendientes una a una (el bloqueo de la base solo se toma para escribir)."""
    res = {"analizadas": 0, "fallidas": 0}
    filas = pendientes(host)
    for i, r in enumerate(filas, 1):
        if cancel and cancel.is_set():
            break
        t0 = time.perf_counter()
        try:
            a = analizar(r["path"], r["kind"])
            v = VERSION
        except Exception as exc:  # noqa: BLE001 - un archivo malo no frena a los demás
            log.warning("análisis de %s: %s", r["path"], exc)
            a, v = {"loudness_lufs": None, "intro_ms": None, "outro_ms": None}, FALLA
        with host.db_lock:
            host.db.execute(
                "UPDATE assets SET analisis_v = ?, loudness_lufs = COALESCE(loudness_lufs, ?), "
                "intro_ms = COALESCE(intro_ms, ?), outro_ms = COALESCE(outro_ms, ?) WHERE id = ?",
                (v, a["loudness_lufs"], a["intro_ms"], a["outro_ms"], r["id"]))
            host.db.commit()
        res["fallidas" if v == FALLA else "analizadas"] += 1
        if DESCANSO:
            time.sleep((time.perf_counter() - t0) * DESCANSO)
        if i % 25 == 0:
            host.set_state("analisis.estado", {"hechas": i, "total": len(filas)})
    host.set_state("analisis.estado", {"hechas": len(filas), "total": len(filas), "listo": True})
    return res


def _baja_prioridad() -> None:
    """Windows: el hilo de análisis cede el paso al audio y al resto (BELOW_NORMAL). En otros sistemas no hace nada."""
    try:
        import ctypes

        k = ctypes.windll.kernel32
        k.SetThreadPriority(k.GetCurrentThread(), -1)
    except Exception:  # noqa: BLE001
        pass


def iniciar(host) -> threading.Thread:
    """Lanza la pasada en un hilo aparte y devuelve el hilo (el servidor no espera: arranca ya)."""
    def trabajo() -> None:
        _baja_prioridad()
        try:
            r = correr(host)
            if r["analizadas"] or r["fallidas"]:
                log.info("Análisis de la biblioteca: %d piezas, %d fallidas", r["analizadas"], r["fallidas"])
        except Exception:  # noqa: BLE001
            log.exception("el análisis de la biblioteca se detuvo")

    t = threading.Thread(target=trabajo, name="leonradio-analisis", daemon=True)
    t.start()
    return t
