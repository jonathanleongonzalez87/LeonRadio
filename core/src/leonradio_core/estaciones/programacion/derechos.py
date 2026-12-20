"""A3: base interna de derechos en la Pieza (sello/productor fonográfico, compositor, editorial, ISRC y notas).

Viven en columnas de `assets` (no en las etiquetas del archivo: los archivos del usuario se leen, no se pisan). Programación las
escribe con `host.db` bajo `host.db_lock`, como `meta.guardar`, porque `pieza` es de solo lectura para el marco de entidades.
Cada emisión copia sello, compositor, editorial e ISRC al historial en `playlog.record_play`.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from datetime import datetime, timedelta, timezone

from ... import library, sdk
from .parrilla import zona

log = logging.getLogger("leonradio.derechos")

CAMPOS = ("label", "composer", "publisher", "isrc", "rights_notes")
COMPLETABLES = ("label", "composer", "publisher", "isrc")      # los que cuentan en la completitud (las notas no)
MAX_TEXTO = 200
MAX_NOTAS = 2000
MAX_LOTE = 500
MAX_FALTANTES = 50
# Qué es «sonó» para los reportes de derechos. B2b debe importar esta constante en vez de redefinirla.
SONADA = "file_type = 'audio' AND kind = 'music' AND status = 'completed'"
ISRC_RE = library.ISRC_RE            # ISO 3901: país (2 letras) + registrante (3) + año (2 dígitos) + código (5 dígitos)
_CONTROLES = re.compile(r"[\x00-\x1f\x7f-\x9f]")
_CONTROLES_NOTAS = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")      # las notas admiten saltos de línea y tabulaciones
_CACHE = threading.Lock()
_ARRANQUE = threading.Lock()      # la comprobación «¿hay relleno en curso?» y el arranque del hilo van juntos
_MES = re.compile(r"(\d{4})-(0[1-9]|1[0-2])")
MSG_NO_DISPONIBLE = "Esa pieza no está disponible en la biblioteca"
MSG_ISRC = "El ISRC debe tener 12 caracteres: 2 letras, 3 letras o números y 7 dígitos (por ejemplo QZXX12600001)"


def _vacio_sql(col: str) -> str:
    return f"TRIM(COALESCE({col}, '')) = ''"


# -- validación -------------------------------------------------------------------------------------------------------------
def validar(campos) -> dict:
    """Campos de derechos limpios: {clave: texto} (texto vacío = vaciar). Lanza ValueError con un mensaje para el usuario."""
    if not isinstance(campos, dict):
        raise ValueError("Faltan los datos de derechos")
    desconocidos = [k for k in campos if k not in CAMPOS]
    if desconocidos:
        raise ValueError("Campo de derechos desconocido")
    out: dict = {}
    for k, v in campos.items():
        if v is None:
            v = ""
        if not isinstance(v, str):
            raise ValueError(f"El campo «{k}» debe ser texto")
        limite = MAX_NOTAS if k == "rights_notes" else MAX_TEXTO
        if (_CONTROLES_NOTAS if k == "rights_notes" else _CONTROLES).search(v):
            raise ValueError(f"El campo «{k}» tiene caracteres no permitidos")
        v = v.strip()
        if len(v) > limite:
            raise ValueError(f"El campo «{k}» admite hasta {limite} caracteres")
        if k == "isrc" and v:
            v = re.sub(r"[\s-]", "", v).upper()
            if not ISRC_RE.match(v):
                raise ValueError(MSG_ISRC)
        out[k] = v
    return out


MAX_ID = 2 ** 63 - 1                     # SQLite guarda enteros de 64 bits con signo
MSG_PIEZA = "Pieza desconocida"


def _id_ok(i) -> bool:
    return isinstance(i, int) and not isinstance(i, bool) and 0 < i <= MAX_ID


def _ids(ids) -> list[int]:
    if not isinstance(ids, (list, tuple)) or not ids:
        raise ValueError("Marca al menos una pieza")
    if len(ids) > MAX_LOTE:
        raise ValueError(f"Se pueden cambiar hasta {MAX_LOTE} piezas a la vez")
    if not all(_id_ok(i) for i in ids):
        raise ValueError(MSG_PIEZA)
    return list(dict.fromkeys(ids))


def _subir_version(host: sdk.Host) -> None:
    host.set_state("programacion.derechos_ver", int(host.state.get("programacion.derechos_ver") or 0) + 1)


# -- escritura --------------------------------------------------------------------------------------------------------------
def _aplicar(host: sdk.Host, ids: list[int], valores: dict) -> int:
    """UPDATE en una sola transacción de las piezas activas; `valores` {campo: texto|None}. Devuelve cuántas cambió."""
    sets = ", ".join(f"{k} = ?" for k in valores)
    with host.db_lock:
        try:
            cur = host.db.execute(
                f"UPDATE assets SET {sets} WHERE status = 'active' AND id IN ({','.join('?' * len(ids))})",
                [*valores.values(), *ids])
            host.db.commit()
        except Exception:
            host.db.rollback()
            raise
    return cur.rowcount


def guardar(ctx: sdk.Context, asset_id, campos) -> dict:
    """Guarda los derechos de UNA pieza; los campos que vengan (aunque vacíos) se escriben, los demás no se tocan."""
    host = ctx._host
    if not _id_ok(asset_id):
        raise ValueError(MSG_PIEZA)
    nuevos = validar(campos)
    if not nuevos:
        raise ValueError("No hay cambios que guardar")
    n = _aplicar(host, [asset_id], {k: v or None for k, v in nuevos.items()})
    if not n:
        raise ValueError(MSG_NO_DISPONIBLE)
    _subir_version(host)
    log.info("derechos guardados: 1 pieza, %d campos", len(nuevos))
    return {"actualizadas": n}


def guardar_lote(ctx: sdk.Context, ids, campos, vaciar=()) -> dict:
    """Mismo valor en varias piezas (hasta 500). Un campo vacío en `campos` significa «no tocar»; vaciar es explícito (`vaciar`)."""
    host = ctx._host
    ids = _ids(ids)
    if not isinstance(vaciar, (list, tuple)) or any(v not in CAMPOS for v in vaciar):
        raise ValueError("Campo de derechos desconocido")
    valores: dict = {k: v for k, v in validar(campos).items() if v}
    if set(valores) & set(vaciar):
        raise ValueError("Un campo no puede ponerse y vaciarse a la vez")
    valores.update({k: None for k in vaciar})
    if not valores:
        raise ValueError("No hay cambios que guardar")
    n = _aplicar(host, ids, valores)
    _subir_version(host)
    log.info("derechos guardados en lote: %d de %d piezas, %d campos", n, len(ids), len(valores))
    return {"actualizadas": n}


# -- relleno retroactivo desde las etiquetas ---------------------------------------------------------------------------------
def rellenar(host: sdk.Host, ctx: sdk.Context, dry_run: bool = True, cancel: threading.Event | None = None, progreso=None) -> dict:
    """Lee las etiquetas de las piezas con algún campo vacío y rellena SOLO los vacíos. Con `dry_run` no escribe."""
    cond = " OR ".join(_vacio_sql(c) for c in COMPLETABLES)
    with host.db_lock:
        filas = host.db.execute(
            f"SELECT id, path FROM assets WHERE status = 'active' AND path NOT LIKE 'demo://%' AND ({cond}) ORDER BY id").fetchall()
    res = {"dry_run": bool(dry_run), "revisadas": 0, "rellenadas": 0, "omitidas": 0, "cancelado": False,
           "campos": {c: 0 for c in COMPLETABLES}}
    for i, fila in enumerate(filas, 1):
        if cancel is not None and cancel.is_set():
            res["cancelado"] = True
            break
        res["revisadas"] = i
        try:
            etiquetas = library.rights_from_tags(ctx.safe_path(fila["path"], "file"))
        except ValueError:                                   # fuera de las carpetas permitidas o archivo que ya no está
            res["omitidas"] += 1
            etiquetas = {}
        with host.db_lock:
            actual = host.db.execute("SELECT label, composer, publisher, isrc FROM assets WHERE id = ?", (fila["id"],)).fetchone()
            nuevos = {c: etiquetas[c] for c in COMPLETABLES if etiquetas.get(c) and not (actual[c] or "").strip()}
            if nuevos:
                res["rellenadas"] += 1
                for c in nuevos:
                    res["campos"][c] += 1
                if not dry_run:                              # se re-chequea al escribir: lo cargado a mano mientras tanto no se pisa
                    host.db.execute(
                        f"UPDATE assets SET {', '.join(f'{c} = CASE WHEN {_vacio_sql(c)} THEN ? ELSE {c} END' for c in nuevos)} WHERE id = ?",
                        [*nuevos.values(), fila["id"]])
            if i % 25 == 0:
                host.db.commit()                             # se confirma por tandas, bajo el mismo bloqueo
        if i % 25 == 0:
            time.sleep(0.001)                                # cede el turno al hilo de audio y a la interfaz
        if progreso and (i % 25 == 0 or i == len(filas)):
            progreso(i, len(filas), res)
    with host.db_lock:
        host.db.commit()
    if not dry_run and res["rellenadas"]:
        _subir_version(host)
    log.info("relleno de derechos%s: %d revisadas, %d rellenadas, %d omitidas",
             " (simulado)" if dry_run else "", res["revisadas"], res["rellenadas"], res["omitidas"])
    return res


def _lanzar_relleno(ctx: sdk.Context, dry_run=True) -> dict:
    host = ctx._host
    if not isinstance(dry_run, bool):
        raise ValueError("«dry_run» debe ser verdadero o falso")
    with _ARRANQUE:
        return _arrancar_relleno(ctx, host, dry_run)


def _arrancar_relleno(ctx: sdk.Context, host: sdk.Host, dry_run: bool) -> dict:
    job = getattr(host, "_derechos_job", None)
    if job and job["hilo"].is_alive():
        raise ValueError("Ya hay un relleno en curso. Espera a que termine o cancélalo.")
    cancel = threading.Event()
    estado = "programacion.derechos_relleno"
    host.set_state(estado, {"corriendo": True, "dry_run": dry_run, "hechas": 0, "total": 0})

    def avanza(hechas: int, total: int, res: dict) -> None:
        host.set_state(estado, {"corriendo": True, "dry_run": dry_run, "hechas": hechas, "total": total, "rellenadas": res["rellenadas"]})

    def trabajo() -> None:
        try:
            from .analisis import _baja_prioridad
            _baja_prioridad()
            res = rellenar(host, ctx, dry_run, cancel, avanza)
            host.set_state(estado, {"corriendo": False, **res})
        except Exception:  # noqa: BLE001 - el hilo no debe morir en silencio: el panel muestra que falló
            log.exception("el relleno de derechos falló")
            with host.db_lock:
                host.db.rollback()                           # nada a medias en la conexión compartida
            host.set_state(estado, {"corriendo": False, "error": "No se pudo completar. Vuelve a intentarlo."})

    hilo = threading.Thread(target=trabajo, name="leonradio-derechos", daemon=True)
    host._derechos_job = {"hilo": hilo, "cancel": cancel}
    hilo.start()
    return {"iniciado": True, "dry_run": dry_run}


def _cancelar_relleno(ctx: sdk.Context) -> dict:
    job = getattr(ctx._host, "_derechos_job", None)
    activo = bool(job and job["hilo"].is_alive())
    if activo:
        job["cancel"].set()
    return {"cancelado": activo}


def _descartar_relleno(ctx: sdk.Context) -> dict:
    """«Volver»: quita de la pantalla el resultado del último relleno (no toca uno que esté corriendo)."""
    with _ARRANQUE:                                      # no pisar el avance de un relleno que otro cliente acaba de lanzar
        job = getattr(ctx._host, "_derechos_job", None)
        if not (job and job["hilo"].is_alive()):
            ctx.set_state("programacion.derechos_relleno", None)
    return {}


# -- pantalla «Derechos» (A3b): selección, mes y caché -----------------------------------------------------------------------
def leer(host: sdk.Host, asset_id) -> dict | None:
    """Título, artista y los cinco datos de derechos de una pieza activa (texto, «» si falta), o None. Sin rutas."""
    if not _id_ok(asset_id):
        return None
    with host.db_lock:
        r = host.db.execute(f"SELECT title, artist, {', '.join(CAMPOS)} FROM assets WHERE id = ? AND status = 'active'", (asset_id,)).fetchone()
    if r is None:
        return None
    return {"titulo": r["title"] or "", "artista": r["artist"] or "", **{c: r[c] or "" for c in CAMPOS}}


def _elegir(ctx: sdk.Context, asset_id=None) -> dict:
    if asset_id is not None and leer(ctx._host, asset_id) is None:
        raise ValueError(MSG_NO_DISPONIBLE)
    ctx.set_state("programacion.derechos_sel", asset_id)
    return {"asset_id": asset_id}


def _elegir_mes(ctx: sdk.Context, mes=None) -> dict:
    mes = _rango_mes(ctx._host, mes if mes is not None else "")[0]       # valida; el error es un mensaje para el usuario
    ctx.set_state("programacion.derechos_mes", mes)
    return {"mes": mes}


def _actualizar(ctx: sdk.Context) -> dict:
    with _CACHE:
        ctx._host._derechos_cache = {}
    return {}


def completitud_cacheada(host: sdk.Host, mes: str | None = None) -> dict:
    """`completitud` guardada por (mes, `programacion.derechos_ver`): el panel se dibuja en cada sondeo y no debe recalcularla."""
    mes = _rango_mes(host, mes)[0]
    ver = int(host.state.get("programacion.derechos_ver") or 0)
    with _CACHE:                                         # dos sondeos a la vez no mutan el dict al mismo tiempo (y calculan una vez)
        cache = getattr(host, "_derechos_cache", None)
        if cache is None:
            cache = host._derechos_cache = {}
        if (mes, ver) not in cache:
            datos = completitud(host, mes)               # si falla, no se guarda nada
            for k in [k for k in cache if k[1] != ver]:  # la versión vieja ya no sirve
                del cache[k]
            cache[(mes, ver)] = datos
        return cache[(mes, ver)]


# -- completitud --------------------------------------------------------------------------------------------------------------
def _rango_mes(host: sdk.Host, mes: str | None) -> tuple[str, str, str]:
    """(mes 'AAAA-MM', inicio UTC, fin UTC exclusivo) del mes en hora de la emisora (America/Bogota)."""
    tz = zona(host.config) or timezone(timedelta(hours=-5))        # sin base de zonas: Bogotá no tiene horario de verano (UTC-5)
    if mes is None:
        ahora = datetime.now(tz)
        mes = f"{ahora.year:04d}-{ahora.month:02d}"
    m = _MES.fullmatch(mes) if isinstance(mes, str) else None
    if not m or not 2000 <= int(m[1]) <= 2100:
        raise ValueError("Elige un mes válido (AAAA-MM)")
    y, mm = int(m[1]), int(m[2])
    inicio = datetime(y, mm, 1, tzinfo=tz)
    fin = datetime(y + (mm == 12), mm % 12 + 1, 1, tzinfo=tz)
    f = "%Y-%m-%dT%H:%M:%S"      # sin sufijo: ordena bien contra «…:05Z» y «…:05.123456Z»
    return mes, inicio.astimezone(timezone.utc).strftime(f), fin.astimezone(timezone.utc).strftime(f)


def _llenos(prefijo: str = "") -> str:
    return ", ".join(f"COALESCE(SUM(CASE WHEN {_vacio_sql(prefijo + c)} THEN 0 ELSE 1 END), 0) AS {c}" for c in COMPLETABLES)


def _pct(n: int, total: int) -> float:
    return round(100 * n / total, 1) if total else 0.0


def completitud(host: sdk.Host, mes: str | None = None) -> dict:
    """Qué porcentaje de la biblioteca (música activa) y de lo emitido en un mes trae sello, compositor, editorial e ISRC.

    El % del mes es sobre emisiones (filas del historial) con los datos copiados al emitir; `obras` cuenta piezas distintas.
    `faltantes`: las más sonadas del mes a las que hoy les falta algún dato (con los datos actuales de la pieza).
    """
    mes, ini, fin = _rango_mes(host, mes)
    with host.db_lock:
        b = host.db.execute(f"SELECT COUNT(*) AS total, {_llenos()} FROM assets WHERE kind = 'music' AND status = 'active'").fetchone()
        m = host.db.execute(
            f"SELECT COUNT(*) AS sonadas, COUNT(DISTINCT asset_id) AS obras, {_llenos()} FROM playlog "
            f"WHERE {SONADA} AND started_at >= ? AND started_at < ?", (ini, fin)).fetchone()
        falta = " OR ".join(_vacio_sql("a." + c) for c in COMPLETABLES)
        filas = host.db.execute(
            f"SELECT a.id, a.title, a.artist, s.sonadas, {', '.join('a.' + c for c in COMPLETABLES)} "
            f"FROM (SELECT asset_id, COUNT(*) AS sonadas FROM playlog WHERE {SONADA} AND asset_id IS NOT NULL "
            f"AND started_at >= ? AND started_at < ? GROUP BY asset_id) s JOIN assets a ON a.id = s.asset_id "
            f"WHERE a.status = 'active' AND ({falta}) ORDER BY s.sonadas DESC, a.id LIMIT ?", (ini, fin, MAX_FALTANTES)).fetchall()
    return {
        "biblioteca": {"total": b["total"], "campos": {c: b[c] for c in COMPLETABLES},
                       "pct": {c: _pct(b[c], b["total"]) for c in COMPLETABLES}},
        "mes": {"periodo": mes, "sonadas": m["sonadas"], "obras": m["obras"], "campos": {c: m[c] for c in COMPLETABLES},
                      "pct": {c: _pct(m[c], m["sonadas"]) for c in COMPLETABLES}},
        "faltantes": [{"id": r["id"], "titulo": r["title"], "artista": r["artist"], "sonadas": r["sonadas"],
                       "faltan": [c for c in COMPLETABLES if not (r[c] or "").strip()]} for r in filas],
    }


def register(host: sdk.Host) -> None:
    host.register_command("derechos.guardar", guardar, risk="datos")
    host.register_command("derechos.guardar_lote", guardar_lote, risk="datos")
    host.register_command("derechos.rellenar_desde_etiquetas", _lanzar_relleno, risk="datos")
    host.register_command("derechos.cancelar_relleno", _cancelar_relleno, risk="datos")
    host.register_command("derechos.completitud", lambda ctx, mes=None: completitud(ctx._host, mes))
    host.register_command("derechos.elegir", _elegir)
    host.register_command("derechos.elegir_mes", _elegir_mes)
    host.register_command("derechos.actualizar", _actualizar)
    host.register_command("derechos.descartar_relleno", _descartar_relleno)
