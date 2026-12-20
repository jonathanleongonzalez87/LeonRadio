"""Grabación del streaming a archivos MP3, con límite opcional: sin límite, cada hora en punto o cada N minutos.

El corte se hace contando MUESTRAS del flujo (no mirando el reloj de la CPU en cada bloque): cada archivo sabe cuántas
muestras le tocan; el bloque que cruza el límite se parte en dos y cada mitad va a su archivo, así no se pierde ni se repite
audio. El reloj solo se consulta al abrir el primer archivo (para saber cuánto falta hasta la hora en punto).
Todo corre en el hilo que escribe: no bloquea el bucle de audio.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable
from zoneinfo import ZoneInfo

import numpy as np

SPLITS = ("none", "hora", "minutos")
MIN_MINUTES, MAX_MINUTES = 1, 720
REALIGN_SECONDS = 2.0        # desfase tolerado entre las muestras y el reloj antes de realinear el corte


def _secs(a: datetime, b: datetime) -> float:
    """a - b en segundos reales (en UTC: la resta con la misma zona usaría la hora de pared y falla con el cambio de horario)."""
    return (a.astimezone(timezone.utc) - b.astimezone(timezone.utc)).total_seconds()


def next_top_of_hour(dt: datetime, tz: Any) -> datetime:
    """Próxima hora en punto (estrictamente posterior a `dt`) en la zona `tz`."""
    local = dt.astimezone(tz)
    floor = local.replace(minute=0, second=0, microsecond=0)
    return (floor.astimezone(timezone.utc) + timedelta(hours=1)).astimezone(tz)


def file_name(prefix: str, start: datetime) -> str:
    """`RRC 2026-12-21 15h` o, si empezó a mitad de hora, `RRC 2026-12-21 14h25`."""
    hour = f"{start:%H}h" if start.minute == 0 else f"{start:%H}h{start:%M}"
    return f"{prefix} {start:%Y-%m-%d} {hour}"


class Recorder:
    def __init__(self, folder: Path, split: str, minutes: int, tz: Any, clock: Callable[[], datetime],
                 encoder_factory: Callable[[], Any], sample_rate: int, prefix: str = "LeonRadio") -> None:
        self.folder, self.split, self.minutes = Path(folder), split, int(minutes)
        self.tz, self.clock, self.encoder_factory, self.sr, self.prefix = tz, clock, encoder_factory, sample_rate, prefix
        self.path = ""
        self.files: list[str] = []
        self._f: Any = None
        self._enc: Any = None
        self._done = 0                                   # muestras ya escritas en el archivo actual
        self._limit: int | None = None                   # muestras que le tocan al archivo actual (None: sin límite)
        self._start: datetime = clock().astimezone(tz)
        self._closes: datetime | None = None
        self.folder.mkdir(parents=True, exist_ok=True)
        self._open(self._start)

    # ------------------------------------------------------------- estado
    @property
    def seconds(self) -> float:
        return self._done / self.sr

    @property
    def closes_at(self) -> datetime | None:
        return self._closes

    # ------------------------------------------------------------- archivos
    def _unique(self, stem: str) -> Path:
        p = self.folder / f"{stem}.mp3"
        n = 2
        while p.exists():                                # nunca se pisa un archivo existente
            p = self.folder / f"{stem} ({n}).mp3"
            n += 1
        return p

    def _open(self, start: datetime) -> None:
        if self.split == "none":
            stem = f"{self.prefix} {start:%Y-%m-%d %H-%M-%S}"
            self._limit, self._closes = None, None
        else:
            stem = file_name(self.prefix, start)
            if self.split == "hora":
                end = next_top_of_hour(start, self.tz)
            else:
                end = (start.astimezone(timezone.utc) + timedelta(minutes=self.minutes)).astimezone(self.tz)
            # lo que falta hasta el límite (en el primer archivo puede ser parcial; los siguientes empiezan justo en él)
            self._limit = round(_secs(end, start) * self.sr)
            self._closes = end.astimezone(self.tz)
        path = self._unique(stem)
        enc = self.encoder_factory()                     # antes de abrir: si falla, no queda un archivo vacío
        f = open(path, "xb")
        self._f, self._enc, self._done, self._start = f, enc, 0, start
        self.path = str(path)
        self.files.append(self.path)

    def _finish_file(self) -> None:
        f, enc = self._f, self._enc
        self._f = self._enc = None
        if f is None:
            return
        try:
            try:
                tail = enc.flush()
            except RuntimeError:                         # no llegó a codificar nada: no hay cola que escribir
                tail = b""
            if tail:
                f.write(tail)
        finally:
            f.close()

    # ------------------------------------------------------------- audio
    def write(self, pcm: np.ndarray) -> None:
        """`pcm`: (n, 2) int16. Si falla (disco lleno), lanza OSError y el archivo queda cerrado."""
        pos, n = 0, len(pcm)
        if self.split == "hora" and self._limit is not None and _secs(self.clock(), self._closes) > REALIGN_SECONDS:
            self._limit = self._done                     # las muestras van atrasadas: se cierra ya, en la hora real
        try:
            while pos < n:
                take = n - pos if self._limit is None else min(n - pos, self._limit - self._done)
                if take > 0:
                    data = self._enc.encode(pcm[pos:pos + take].tobytes())
                    if data:
                        self._f.write(data)
                        self._f.flush()                  # si el programa se cierra mal, lo grabado queda en disco
                    self._done += take
                    pos += take
                if self._limit is not None and self._done >= self._limit:
                    nxt = self._closes
                    self._finish_file()
                    if self.split == "hora":             # se realinea con el reloj: la deriva no se acumula
                        now = self.clock().astimezone(self.tz)
                        if abs(_secs(now, nxt)) > REALIGN_SECONDS:
                            nxt = now
                    self._open(nxt)
        except Exception:
            self.close()
            raise

    def close(self) -> None:
        try:
            self._finish_file()
        except OSError:
            pass


def station_zone(name: str | None) -> Any:
    """Zona horaria de la emisora; si el sistema no trae la base de zonas, la del equipo."""
    try:
        return ZoneInfo(name or "")
    except Exception:  # noqa: BLE001
        return datetime.now().astimezone().tzinfo
