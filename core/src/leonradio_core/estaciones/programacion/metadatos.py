"""Editar los metadatos REALES de un archivo de la biblioteca (A11): título, artista, álbum, género, año, pista y carátula.

Dos caminos al guardar: una COPIA (`<nombre> (editado).<ext>`, el original no se toca) o SOBRESCRIBIR el original, que antes
guarda un respaldo verificado en `_Respaldos LeonRadio` y deja una línea en `registro.jsonl`. Todo se escribe primero en un
temporal `*.lrtmp` de la misma carpeta, se relee y recién entonces reemplaza al destino. El navegador solo manda un `asset_id`:
la ruta sale de la base y pasa por `ctx.safe_path`. Solo mutagen (sin dependencias nuevas).
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import logging
import os
import re
import shutil
import sqlite3
import unicodedata
import uuid
from datetime import datetime, timezone
from pathlib import Path

from ... import library, sdk
from ...library import CARPETA_RESPALDOS, sha256_of
from . import derechos

log = logging.getLogger("leonradio.metadatos")

CAMPOS = ("titulo", "artista", "album", "genero", "anio", "pista")
_EASY = {"titulo": "title", "artista": "artist", "album": "album", "genero": "genre", "anio": "date", "pista": "tracknumber"}
EDITABLES = {".mp3", ".flac", ".m4a", ".ogg"}
MAX_TEXTO = 200
MAX_ARCHIVO = 300 * 1024 * 1024          # más grande que esto no se edita (el respaldo duplicaría el disco)
MAX_CARATULA = 180_000                   # bytes ya decodificados: 240 000 de base64 caben en MAX_BODY (256 KiB, S6)
MAX_B64 = (MAX_CARATULA + 2) // 3 * 4
MAX_COPIAS = 99
PAGINA = 50
JPEG, PNG = b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n"
MSG_WAV = "WAV no admite etiquetas editables en esta versión"
MSG_USO = "El archivo está en uso (¿suena o está en la Emisión?). Quítalo de las listas y vuelve a intentar."
MSG_CONFIRMA = "Confirma que quieres sobrescribir el original"
MSG_SIN_CAMBIOS = "No hay cambios que guardar"
MSG_FALLO = "No se pudieron escribir las etiquetas. El archivo original no se modificó."


# -- lectura --------------------------------------------------------------------------------------------------------------
def _abrir(p: Path, ext: str):
    """Objeto mutagen con claves «fáciles» (title, artist…) según el tipo REAL del archivo."""
    import mutagen
    from mutagen.easymp4 import EasyMP4
    from mutagen.flac import FLAC
    from mutagen.mp3 import EasyMP3
    from mutagen.oggopus import OggOpus
    from mutagen.oggvorbis import OggVorbis

    try:
        if ext == ".mp3":
            return EasyMP3(p)
        if ext == ".flac":
            return FLAC(p)
        if ext == ".m4a":
            return EasyMP4(p)
        f = mutagen.File(p, easy=True)
    except Exception:  # noqa: BLE001 - mutagen lanza muchas clases según el formato
        raise ValueError("No se pudo leer el archivo (¿está dañado?)") from None
    if not isinstance(f, (OggVorbis, OggOpus)):
        raise ValueError("Formato no editable")
    return f


def _caratula_bytes(p: Path, ext: str) -> bytes | None:
    """Bytes de la carátula incrustada o None (tolerante)."""
    try:
        if ext == ".mp3":
            from mutagen.id3 import ID3
            apic = ID3(p).getall("APIC")
            return bytes(apic[0].data) if apic else None
        if ext == ".m4a":
            from mutagen.mp4 import MP4
            covr = (MP4(p).tags or {}).get("covr")
            return bytes(covr[0]) if covr else None
        if ext == ".flac":
            from mutagen.flac import FLAC
            pics = FLAC(p).pictures
            return bytes(pics[0].data) if pics else None
        from mutagen.flac import Picture
        import mutagen
        tags = mutagen.File(p).tags or {}
        blocks = tags.get("metadata_block_picture")
        return bytes(Picture(base64.b64decode(blocks[0])).data) if blocks else None
    except Exception:  # noqa: BLE001
        return None


def _primero(tags, clave: str) -> str:
    try:
        v = tags.get(clave)
        return str(v[0]).strip() if v else ""
    except Exception:  # noqa: BLE001
        return ""


def _leer(p: Path, ext: str) -> dict:
    out: dict = {c: "" for c in CAMPOS}
    out.update(editable=False, motivo="", tiene_caratula=False, formato=ext.lstrip("."))
    if ext == ".wav":
        out["motivo"] = MSG_WAV
        return out
    if ext not in EDITABLES:
        out["motivo"] = "Formato no editable"
        return out
    try:
        f = _abrir(p, ext)
    except ValueError as exc:
        out["motivo"] = str(exc)
        return out
    out["editable"] = True
    for campo, clave in _EASY.items():
        out[campo] = _primero(f.tags, clave) if f.tags else ""
    m = re.match(r"\d{4}", out["anio"])
    out["anio"] = m.group(0) if m else ""
    out["tiene_caratula"] = _caratula_bytes(p, ext) is not None
    return out


def leer(ruta: str | Path) -> dict:
    """Etiquetas de un archivo: `{titulo, artista, album, genero, anio, pista, tiene_caratula, editable, motivo, formato}`.
    Un archivo sin etiquetas da campos vacíos; nunca lanza."""
    p = Path(ruta)
    return _leer(p, p.suffix.lower())


# -- validación (pura) ----------------------------------------------------------------------------------------------------
def _limpiar(valor: str) -> str:
    return "".join(c for c in valor if unicodedata.category(c) not in ("Cc", "Zl", "Zp")).strip()


def validar_campos(campos) -> dict[str, str]:
    """Solo las claves recibidas (las que faltan no se tocan). Vacío = quitar esa etiqueta."""
    if not isinstance(campos, dict):
        raise ValueError("Faltan los campos a guardar")
    out: dict[str, str] = {}
    for k, v in campos.items():
        if k not in CAMPOS:
            raise ValueError(f"Campo desconocido: {str(k)[:40]}")
        if v is None:
            v = ""
        if not isinstance(v, str):
            raise ValueError(f"El campo «{k}» debe ser texto")
        v = _limpiar(v)
        if k in ("titulo", "artista", "album", "genero"):
            if len(v) > MAX_TEXTO:
                raise ValueError(f"«{k}» es demasiado largo (máximo {MAX_TEXTO} caracteres)")
        elif k == "anio" and v:
            if not re.fullmatch(r"\d{4}", v) or not 1000 <= int(v) <= 2100:
                raise ValueError("El año debe tener 4 cifras (entre 1000 y 2100)")
        elif k == "pista" and v:
            m = re.fullmatch(r"(\d{1,4})(?:/(\d{1,4}))?", v)
            if not m or int(m.group(1)) < 1 or (m.group(2) is not None and int(m.group(2)) < 1):
                raise ValueError("La pista debe ser un número o «N/M» (entre 1 y 9999)")
        out[k] = v
    return out


def validar_caratula(caratula) -> dict:
    """`{accion, datos?, mime?}`. La imagen se reconoce por sus bytes (JPEG/PNG), no por lo que declare el cliente."""
    if caratula is None:
        return {"accion": "mantener"}
    if not isinstance(caratula, dict) or caratula.get("accion") not in ("mantener", "quitar", "nueva"):
        raise ValueError("Acción de carátula desconocida")
    accion = caratula["accion"]
    if accion != "nueva":
        return {"accion": accion}
    b64 = caratula.get("datos_b64")
    if not isinstance(b64, str) or not b64.strip():
        raise ValueError("La imagen está vacía")
    if len(b64) > MAX_B64:
        raise ValueError(f"La imagen es demasiado grande (máximo {MAX_CARATULA // 1000} KB)")
    try:
        datos = base64.b64decode(b64, validate=True)
    except (binascii.Error, ValueError):
        raise ValueError("La imagen no es válida") from None
    if not datos:
        raise ValueError("La imagen está vacía")
    if len(datos) > MAX_CARATULA:
        raise ValueError(f"La imagen es demasiado grande (máximo {MAX_CARATULA // 1000} KB)")
    if datos.startswith(JPEG):
        mime = "image/jpeg"
    elif datos.startswith(PNG):
        mime = "image/png"
    else:
        raise ValueError("La imagen debe ser JPEG o PNG")
    return {"accion": "nueva", "datos": datos, "mime": mime}


def nombre_copia(carpeta: Path, nombre: str, n: int) -> Path:
    """`<stem> (editado).<ext>` y, si ya existe, `(editado 2)`… (n de 1 a 99)."""
    p = Path(nombre)
    sufijo = " (editado)" if n == 1 else f" (editado {n})"
    return carpeta / f"{p.stem}{sufijo}{p.suffix}"


# -- escritura sobre un temporal --------------------------------------------------------------------------------------------
def _version_id3(p: Path) -> int:
    """2.3 o 2.4: se conserva la del archivo (los reproductores viejos y Windows prefieren la 2.3)."""
    try:
        from mutagen.id3 import ID3
        return 3 if ID3(p).version[1] == 3 else 4
    except Exception:  # noqa: BLE001 - sin etiqueta previa: 2.4
        return 4


def _escribir(tmp: Path, ext: str, cambios: dict[str, str], car: dict) -> None:
    ver = _version_id3(tmp) if ext == ".mp3" else 4
    if cambios:
        f = _abrir(tmp, ext)
        if f.tags is None:
            f.add_tags()
        for campo, valor in cambios.items():
            clave = _EASY[campo]
            if valor:
                f.tags[clave] = [valor]
            else:
                try:
                    del f.tags[clave]
                except KeyError:
                    pass
        if ext == ".mp3":
            f.save(v2_version=ver)
        else:
            f.save()
    if car["accion"] == "mantener":
        return
    nueva = car["accion"] == "nueva"
    if ext == ".mp3":
        from mutagen.id3 import APIC, ID3, ID3NoHeaderError
        try:
            tags = ID3(tmp)
        except ID3NoHeaderError:
            tags = ID3()
        tags.delall("APIC")
        if nueva:
            tags.add(APIC(encoding=0, mime=car["mime"], type=3, desc="", data=car["datos"]))
        tags.save(tmp, v2_version=ver)
    elif ext == ".m4a":
        from mutagen.mp4 import MP4, MP4Cover
        f = MP4(tmp)
        if f.tags is None:
            f.add_tags()
        if nueva:
            fmt = MP4Cover.FORMAT_PNG if car["mime"] == "image/png" else MP4Cover.FORMAT_JPEG
            f.tags["covr"] = [MP4Cover(car["datos"], imageformat=fmt)]
        elif "covr" in f.tags:
            del f.tags["covr"]
        f.save()
    elif ext == ".flac":
        from mutagen.flac import FLAC, Picture
        f = FLAC(tmp)
        f.clear_pictures()
        if nueva:
            f.add_picture(_imagen(car, Picture))
        f.save()
    else:                                                          # .ogg (Vorbis u Opus)
        import mutagen
        from mutagen.flac import Picture
        f = mutagen.File(tmp)
        if f.tags is None:
            f.add_tags()
        for clave in ("metadata_block_picture", "coverart", "coverartmime"):
            if clave in f.tags:
                del f.tags[clave]
        if nueva:
            f.tags["metadata_block_picture"] = [base64.b64encode(_imagen(car, Picture).write()).decode("ascii")]
        f.save()


def _imagen(car: dict, Picture):
    pic = Picture()
    pic.type, pic.mime, pic.data = 3, car["mime"], car["datos"]
    return pic


def _verificar(tmp: Path, ext: str, esperado: dict, car: dict) -> None:
    """Relee el temporal: lo que se pidió está y nada más cambió. Si no, lanza (y el original no se toca)."""
    leido = _leer(tmp, ext)
    for campo in CAMPOS:
        if leido[campo] != esperado[campo]:
            raise ValueError(MSG_FALLO)
    datos = _caratula_bytes(tmp, ext)
    if car["accion"] == "nueva" and (datos is None or hashlib.sha256(datos).digest() != hashlib.sha256(car["datos"]).digest()):
        raise ValueError(MSG_FALLO)
    if car["accion"] == "quitar" and datos is not None:
        raise ValueError(MSG_FALLO)
    if car["accion"] == "mantener" and (datos is not None) != esperado["tiene_caratula"]:
        raise ValueError(MSG_FALLO)


def _preparar_temporal(origen: Path, tmp: Path, ext: str, cambios: dict, car: dict, esperado: dict) -> None:
    """Copia el original a `tmp` (solo se lee el original), escribe las etiquetas y las verifica. Limpia `tmp` si algo falla."""
    try:
        shutil.copyfile(origen, tmp)
        _escribir(tmp, ext, cambios, car)
        _verificar(tmp, ext, esperado, car)
    except Exception as exc:  # noqa: BLE001
        tmp.unlink(missing_ok=True)                                # temporal propio: lo único que la app borra aquí
        if isinstance(exc, ValueError):
            raise
        log.warning("no se pudieron escribir las etiquetas: %s", type(exc).__name__)
        raise ValueError(MSG_FALLO) from None


# -- pieza, ruta y estado ---------------------------------------------------------------------------------------------------
def _pieza(host: sdk.Host, asset_id) -> sqlite3.Row:
    if isinstance(asset_id, bool) or not isinstance(asset_id, int):
        raise ValueError("Pieza desconocida")
    with host.db_lock:
        row = host.db.execute("SELECT id, path, kind, decade, status FROM assets WHERE id = ?", (asset_id,)).fetchone()
    if row is None or row["status"] != "active" or not row["path"] or str(row["path"]).startswith("demo://"):
        raise ValueError("Esa pieza no está disponible en la biblioteca")
    return row


def _ruta(ctx: sdk.Context, pieza) -> Path:
    try:
        return ctx.safe_path(pieza["path"], "file")
    except ValueError:
        raise ValueError("El archivo de esa pieza no está en una carpeta permitida o ya no existe") from None


def _suena(ctx: sdk.Context, asset_id: int, ruta: Path) -> bool:
    """¿La pieza suena ahora en la Emisión o en un reproductor auxiliar? (por id; y por ruta si el estado la trae)."""
    estados = [ctx.state.get("playout.now")] + [(ctx.state.get(f"aux.{n}") or {}).get("now") for n in range(1, 5)]
    for now in estados:
        if not isinstance(now, dict):
            continue
        if now.get("id") == asset_id:
            return True
        if now.get("path") and Path(str(now["path"])) == ruta:
            return True
    return False


def _cambios_reales(actual: dict, nuevos: dict, car: dict, ruta: Path, ext: str) -> tuple[dict, dict]:
    cambios = {c: v for c, v in nuevos.items() if v != actual[c]}
    caratula = None
    if car["accion"] == "quitar" and actual["tiene_caratula"]:
        caratula = "quitada"
    elif car["accion"] == "nueva":
        previa = _caratula_bytes(ruta, ext)
        if previa is None or hashlib.sha256(previa).digest() != hashlib.sha256(car["datos"]).digest():
            caratula = "nueva"
    if not cambios and caratula is None:
        raise ValueError(MSG_SIN_CAMBIOS)
    esperado = dict(actual, **cambios)
    esperado["tiene_caratula"] = {"nueva": True, "quitada": False}.get(caratula, actual["tiene_caratula"])
    return cambios, {"caratula": caratula, "esperado": esperado, "actual": actual}


def _registro(carpeta: Path, entrada: dict) -> bool:
    """Añade una línea a registro.jsonl. False si no se pudo (el llamador lo avisa; el archivo ya está guardado)."""
    try:
        with open(carpeta / "registro.jsonl", "a", encoding="utf-8") as fh:
            fh.write(json.dumps(entrada, ensure_ascii=False) + "\n")
        return True
    except OSError:
        log.warning("no se pudo escribir registro.jsonl")
        return False


def _temporal(destino: Path) -> Path:
    """Temporal propio de esta operación (sufijo único: dos guardados a la vez no se pisan)."""
    return destino.with_name(f"{destino.name}.{uuid.uuid4().hex[:8]}.lrtmp")


def _sincronizar(host: sdk.Host) -> None:
    from . import catalogo
    try:
        catalogo.sync(host)
    except Exception:  # noqa: BLE001 - el archivo ya está guardado; el próximo arranque o «catalogo.sincronizar» re-vincula
        log.exception("no se pudo sincronizar el catálogo musical")


def _subir_version(ctx: sdk.Context) -> None:
    ctx.set_state("programacion.meta_ver", int(ctx.state.get("programacion.meta_ver") or 0) + 1)


# -- guardar --------------------------------------------------------------------------------------------------------------
def guardar(ctx: sdk.Context, asset_id, campos, caratula=None, modo="copia", confirmar=False) -> dict:
    host = ctx._host
    if modo not in ("copia", "sobrescribir"):
        raise ValueError("Elige guardar como copia o sobrescribir")
    if modo == "sobrescribir" and confirmar is not True:
        raise ValueError(MSG_CONFIRMA)
    nuevos = validar_campos(campos)
    car = validar_caratula(caratula)
    pieza = _pieza(host, asset_id)
    ruta = _ruta(ctx, pieza)
    ext = ruta.suffix.lower()
    if ruta.stat().st_size > MAX_ARCHIVO:
        raise ValueError("El archivo es demasiado grande para editarlo (máximo 300 MB)")
    actual = _leer(ruta, ext)
    if not actual["editable"]:
        raise ValueError(actual["motivo"])
    cambios, extra = _cambios_reales(actual, nuevos, car, ruta, ext)
    if modo == "sobrescribir" and _suena(ctx, asset_id, ruta):
        raise ValueError("Esa pieza suena ahora en la Emisión: no se puede sobrescribir. Guarda una copia.")
    if modo == "copia":
        out = _guardar_copia(host, pieza, ruta, ext, cambios, car, extra["esperado"])
    else:
        out = _guardar_sobrescribir(ctx, pieza, ruta, ext, cambios, car, extra)
    _subir_version(ctx)
    return out


def _guardar_copia(host, pieza, ruta: Path, ext: str, cambios: dict, car: dict, esperado: dict) -> dict:
    for n in range(1, MAX_COPIAS + 1):
        destino = nombre_copia(ruta.parent, ruta.name, n)
        if destino.exists():
            continue
        tmp = _temporal(destino)
        _preparar_temporal(ruta, tmp, ext, cambios, car, esperado)
        try:
            if destino.exists():                                   # alguien la creó mientras tanto
                raise FileExistsError
            os.rename(tmp, destino)                                # en Windows falla si ya existe: nunca pisa
        except FileExistsError:
            tmp.unlink(missing_ok=True)
            continue
        except OSError:
            tmp.unlink(missing_ok=True)
            raise ValueError("No se pudo crear la copia junto al original (¿carpeta de solo lectura?)") from None
        try:
            nuevo = library.add_file(host.db, destino, host.db_lock, kind=pieza["kind"])
            st = destino.stat()
            with host.db_lock:
                host.db.execute("UPDATE assets SET decade = ?, size_bytes = ?, mtime_ns = ? WHERE id = ?",
                                (pieza["decade"], st.st_size, st.st_mtime_ns, nuevo))
                host.db.execute(                                   # derechos (A3): la copia hereda lo cargado en la base; lo vacío no pisa
                    "UPDATE assets SET " + ", ".join(f"{c} = COALESCE(NULLIF((SELECT {c} FROM assets WHERE id = ?), ''), {c})"
                                                     for c in derechos.CAMPOS) + " WHERE id = ?",
                    (*[pieza["id"]] * len(derechos.CAMPOS), nuevo))
                host.db.commit()
        except (ValueError, OSError, sqlite3.Error):
            raise ValueError("La copia se creó pero no se pudo agregar a la biblioteca. Vuelve a escanearla.") from None
        _sincronizar(host)
        return {"modo": "copia", "asset_id": nuevo, "archivo": destino.name}
    raise ValueError(f"Ya hay {MAX_COPIAS} copias editadas de este archivo. Borra o renombra alguna y vuelve a intentar.")


def _guardar_sobrescribir(ctx, pieza, ruta: Path, ext: str, cambios: dict, car: dict, extra: dict) -> dict:
    host = ctx._host
    lib = Path(host.library_dir).resolve() if host.library_dir else None
    base = lib if lib and ruta.is_relative_to(lib) else ruta.parent
    carpeta = ctx.safe_path(str(base / CARPETA_RESPALDOS), "any", create_ok=True)
    try:
        carpeta.mkdir(exist_ok=True)
    except OSError:
        raise ValueError("No se pudo crear la carpeta de respaldos") from None
    if not carpeta.is_dir():
        raise ValueError("No se pudo crear la carpeta de respaldos")
    st0 = ruta.stat()
    sha_antes = sha256_of(ruta)
    sello = datetime.now().strftime("%Y%m%d-%H%M%S")
    respaldo = carpeta / f"{sello}_{ruta.name}"
    n = 2
    while respaldo.exists():
        respaldo = carpeta / f"{sello}-{n}_{ruta.name}"
        n += 1
    entrada = {"fecha": datetime.now(timezone.utc).isoformat(timespec="seconds"), "modo": "sobrescribir",
               "asset_id": pieza["id"], "archivo": ruta.name, "respaldo": respaldo.name, "sha256_antes": sha_antes,
               "sha256_despues": None, "cambios": {c: [extra["actual"][c], v] for c, v in cambios.items()}}
    if extra["caratula"]:
        entrada["cambios"]["caratula"] = ["con carátula" if extra["actual"]["tiene_caratula"] else "sin carátula", extra["caratula"]]
    try:
        shutil.copy2(ruta, respaldo)
        if respaldo.stat().st_size != ruta.stat().st_size or sha256_of(respaldo) != sha_antes:
            raise OSError("respaldo distinto al original")
    except OSError:
        entrada["resultado"] = "fallo"
        _registro(carpeta, entrada)
        raise ValueError("No se pudo guardar el respaldo, así que no se tocó el original. Revisa el espacio en disco.") from None
    tmp = _temporal(ruta)
    try:
        _preparar_temporal(ruta, tmp, ext, cambios, car, extra["esperado"])
        st1 = ruta.stat()
        if (st1.st_size, st1.st_mtime_ns) != (st0.st_size, st0.st_mtime_ns):
            raise ValueError("El archivo cambió mientras se editaba. No se modificó; vuelve a intentar.")
        os.replace(tmp, ruta)
    except Exception as exc:  # noqa: BLE001
        tmp.unlink(missing_ok=True)
        entrada["resultado"] = "fallo"
        _registro(carpeta, entrada)
        if isinstance(exc, PermissionError):
            raise ValueError(MSG_USO) from None
        if isinstance(exc, ValueError):
            raise
        raise ValueError(MSG_FALLO) from None
    entrada["sha256_despues"] = sha256_of(ruta)
    entrada["resultado"] = "ok"
    registrado = _registro(carpeta, entrada)
    try:
        library.refresh_asset(host.db, pieza["id"], host.db_lock)
    except (OSError, sqlite3.Error):
        log.warning("no se pudo actualizar la base tras sobrescribir")
    _sincronizar(host)
    out = {"modo": "sobrescribir", "asset_id": pieza["id"], "archivo": ruta.name, "respaldo": respaldo.name}
    if not registrado:
        out["aviso"] = "El archivo y el respaldo están guardados, pero no se pudo anotar el registro (registro.jsonl)."
    return out


# -- búsqueda y selección (el panel dibuja desde el estado) ------------------------------------------------------------------
def _donde(q: str) -> tuple[str, tuple]:
    like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    donde = "status = 'active' AND path NOT LIKE 'demo://%'"
    params: tuple = ()
    if q:
        donde += " AND (title LIKE ? ESCAPE '\\' OR artist LIKE ? ESCAPE '\\' OR album LIKE ? ESCAPE '\\')"
        params = (like, like, like)
    return donde, params


def listar(host: sdk.Host, q: str, offset: int) -> tuple[list[dict], int]:
    """Piezas activas cuyo título/artista/álbum contiene `q` (LIKE escapado). Incluye `path` solo para uso interno del panel: nunca va al cliente."""
    donde, params = _donde(q)
    with host.db_lock:
        total = host.db.execute(f"SELECT COUNT(*) AS n FROM assets WHERE {donde}", params).fetchone()["n"]
        rows = host.db.execute(f"SELECT id, title, artist, album, path FROM assets WHERE {donde} ORDER BY title COLLATE NOCASE, id LIMIT ? OFFSET ?",
                               (*params, PAGINA, offset)).fetchall()
    return [dict(r) for r in rows], int(total)


def buscar(ctx: sdk.Context, q=None, offset=None) -> dict:
    if q is not None:
        if not isinstance(q, str):
            raise ValueError("La búsqueda debe ser texto")
        ctx.set_state("programacion.meta_q", _limpiar(q)[:100])
        ctx.set_state("programacion.meta_offset", 0)
    if offset is not None:
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            raise ValueError("Página no válida")
        ctx.set_state("programacion.meta_offset", offset)
    return {"q": ctx.state.get("programacion.meta_q") or "", "offset": ctx.state.get("programacion.meta_offset") or 0}


def elegir(ctx: sdk.Context, asset_id=None) -> dict:
    if asset_id is not None:
        _pieza(ctx._host, asset_id)
    ctx.set_state("programacion.meta_sel", asset_id)
    return {"asset_id": asset_id}


def ids_resultado(ctx: sdk.Context, q=None) -> dict:
    """Solo lectura: hasta `derechos.MAX_LOTE` ids de la búsqueda (para «marcar todo el resultado») y el total. Nunca rutas."""
    if q is None:
        q = ctx.state.get("programacion.meta_q") or ""
    if not isinstance(q, str):
        raise ValueError("La búsqueda debe ser texto")
    donde, params = _donde(_limpiar(q)[:100])
    host = ctx._host
    with host.db_lock:
        total = host.db.execute(f"SELECT COUNT(*) AS n FROM assets WHERE {donde}", params).fetchone()["n"]
        rows = host.db.execute(f"SELECT id FROM assets WHERE {donde} ORDER BY title COLLATE NOCASE, id LIMIT ?",
                               (*params, derechos.MAX_LOTE)).fetchall()
    return {"ids": [r["id"] for r in rows], "total": int(total)}


def leer_pieza(ctx: sdk.Context, asset_id=None) -> dict:
    """Etiquetas de una pieza por id (sin rutas)."""
    return leer(_ruta(ctx, _pieza(ctx._host, asset_id)))


def register(host: sdk.Host) -> None:
    host.register_command("meta.leer", leer_pieza)
    host.register_command("meta.buscar", buscar)
    host.register_command("meta.elegir", elegir)
    host.register_command("meta.ids_resultado", ids_resultado)
    host.register_command("meta.guardar", guardar, risk="datos")
