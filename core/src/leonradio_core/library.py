"""Escáner de biblioteca: lee una carpeta de emisora y llena `assets`.

Convención de carpetas (la de Rockland Radio):
    Música/<década>/…                 -> music
    Vestido General/Jingles/…         -> jingle
    Vestido General/Pisadores/…       -> pisador
    Vestido General/Separadores/…     -> separador
Detecta duplicados por hash de contenido (p. ej. «Copia de …»).
"""

from __future__ import annotations

import hashlib
import logging
import re
import sqlite3
import stat
from pathlib import Path

log = logging.getLogger("leonradio.library")
AUDIO_EXT = {".mp3", ".wav", ".flac", ".m4a", ".ogg"}
CARPETA_RESPALDOS = "_Respaldos LeonRadio"   # respaldos de «Editar Metadatos» (A11): no son biblioteca
_FOLDER_KIND = {"jingles": "jingle", "pisadores": "pisador", "separadores": "separador",
                "spots": "spot", "música": "music", "musica": "music"}
_DECADE = re.compile(r"^(\d{2})s$", re.I)


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def classify(rel_parts: tuple[str, ...]) -> tuple[str, str | None]:
    kind, decade = "other", None
    for part in rel_parts[:-1]:
        low = part.lower()
        if low in _FOLDER_KIND:
            kind = _FOLDER_KIND[low]
        if _DECADE.match(low):
            decade = low
    return kind, decade


def _tags(path: Path) -> dict:
    """Metadatos vía mutagen; tolerante a archivos sin etiquetas."""
    out: dict = {"duration_ms": None, "title": None, "artist": None, "album": None}
    try:
        import mutagen
        f = mutagen.File(path, easy=True)
        if f is not None:
            if f.info is not None and getattr(f.info, "length", None):
                out["duration_ms"] = int(f.info.length * 1000)
            for key in ("title", "artist", "album"):
                if f.tags and f.tags.get(key):
                    out[key] = str(f.tags[key][0])
    except Exception:
        pass
    return out


ISRC_RE = re.compile(r"^[A-Z]{2}[A-Z0-9]{3}\d{7}$")       # formato oficial ISRC: país(2) + registrante(3) + año(2) + código(5)
_CONTROLES = re.compile(r"[\x00-\x1f\x7f-\x9f]")


def _texto(v) -> str | None:
    v = v[:1000] if isinstance(v, (bytes, bytearray, str)) else str(v)[:1000]     # primero se corta: una etiqueta enorme no infla la memoria
    s = _CONTROLES.sub("", v.decode("utf-8", "replace") if isinstance(v, (bytes, bytearray)) else v).strip()[:200]
    return s or None


def _primero_de(valores) -> str | None:
    for v in valores or ():
        t = _texto(v)
        if t:
            return t
    return None


def rights_from_tags(path: str | Path) -> dict:
    """Derechos desde las etiquetas del archivo: {composer, isrc, label, publisher} (None = no viene). Nunca lanza.

    Mapeo verificado con archivos generados con mutagen 2026-12-14 (prueba `test_derechos.py::test_rights_from_tags_*`):
      ID3 (mp3/wav): TCOM -> composer, TSRC -> isrc, TPUB -> label (en la práctica guarda el SELLO, no la editorial),
                     TXXX:LABEL -> label, TXXX:PUBLISHER -> publisher (editorial: no hay marco estándar).
      Vorbis (flac/ogg/opus): composer, isrc, label/organization -> label, publisher -> publisher.
      MP4 (m4a): ©wrt -> composer, freeform ISRC / LABEL / PUBLISHER (com.apple.iTunes u otro) -> isrc / label / publisher.
    Recorta a 200 caracteres y quita controles. El ISRC se normaliza (mayúsculas, sin guiones) y solo se acepta si es válido.
    """
    out: dict = {"composer": None, "isrc": None, "label": None, "publisher": None}
    try:
        import mutagen
        from mutagen.id3 import ID3
        from mutagen.mp4 import MP4Tags

        tags = getattr(mutagen.File(path), "tags", None)
        if not tags:
            return out
        if isinstance(tags, ID3):
            def txt(frame: str) -> str | None:
                return _primero_de(t for f in tags.getall(frame) for t in f.text)

            def txxx(desc: str) -> str | None:
                return _primero_de(t for f in tags.getall("TXXX") if f.desc.upper() == desc for t in f.text)
            out.update(composer=txt("TCOM"), isrc=txt("TSRC"), label=txt("TPUB") or txxx("LABEL"), publisher=txxx("PUBLISHER"))
        elif isinstance(tags, MP4Tags):
            def libre(nombre: str) -> str | None:
                return _primero_de(v for k, vals in tags.items() if k.startswith("----:") and k.rsplit(":", 1)[-1].upper() == nombre
                                   for v in vals)
            out.update(composer=_primero_de(tags.get("\xa9wrt")), isrc=libre("ISRC"),
                       label=libre("LABEL"), publisher=libre("PUBLISHER"))
        else:
            def vorbis(clave: str) -> str | None:
                return _primero_de(tags.get(clave))
            out.update(composer=vorbis("composer"), isrc=vorbis("isrc"),
                       label=vorbis("label") or vorbis("organization"), publisher=vorbis("publisher"))
        if out["isrc"]:
            isrc = re.sub(r"[\s-]", "", out["isrc"]).upper()
            out["isrc"] = isrc if ISRC_RE.match(isrc) else None
    except Exception:
        pass
    return out


def title_artist_from_name(stem: str) -> tuple[str, str | None]:
    """«Título - Artista» (convención de los archivos de Rockland)."""
    stem = re.sub(r"^Copia de\s+", "", stem)
    if " - " in stem:
        title, artist = stem.rsplit(" - ", 1)
        return title.strip(), artist.strip()
    return stem.strip(), None


def scan(conn: sqlite3.Connection, root: str | Path, *, lock=None, progress=None, cancel=None) -> dict:
    """Escaneo incremental: solo lee lo nuevo o cambiado (tamaño/mtime); lo que desapareció pasa a `retired`, nunca se borra."""
    import contextlib
    import os

    root = Path(root)
    out = {"added": 0, "duplicates": 0, "updated": 0, "retired": 0, "reactivated": 0, "unchanged": 0, "cancelled": False}
    if not root.is_dir():
        log.warning("La carpeta de la biblioteca no existe o no está disponible: %s (no se retira nada)", root)
        return out
    files = []
    for p in sorted(root.rglob("*")):
        if p.suffix.lower() in AUDIO_EXT and CARPETA_RESPALDOS not in p.relative_to(root).parts[:-1]:
            try:
                st = p.stat()                      # un solo stat por archivo
            except OSError:
                continue
            if stat.S_ISREG(st.st_mode):
                files.append((p, st))
    seen: set[str] = set()
    for i, (p, st) in enumerate(files, 1):
        if cancel and cancel():
            out["cancelled"] = True
            break
        key = str(p)
        seen.add(key)
        with lock or contextlib.nullcontext():
            row = conn.execute("SELECT id, status, size_bytes, mtime_ns, artist, album FROM assets WHERE path = ?", (key,)).fetchone()
        if row and row["size_bytes"] is None:      # fila previa a la migración 2: solo se anotan tamaño y fecha
            with lock or contextlib.nullcontext():
                conn.execute("UPDATE assets SET size_bytes = ?, mtime_ns = ? WHERE id = ?", (st.st_size, st.st_mtime_ns, row["id"]))
        if row and row["size_bytes"] in (None, st.st_size) and row["mtime_ns"] in (None, st.st_mtime_ns):
            out["unchanged"] += 1
            if row["status"] == "retired":
                with lock or contextlib.nullcontext():
                    conn.execute("UPDATE assets SET status = 'active' WHERE id = ?", (row["id"],))
                out["reactivated"] += 1
        else:
            kind, decade = classify(p.relative_to(root).parts)
            digest = sha256_of(p)
            tags = _tags(p)
            rights = rights_from_tags(p)
            name_title, name_artist = (title_artist_from_name(p.stem) if kind == "music"
                                       else (re.sub(r"^Copia de\s+", "", p.stem).strip(), None))
            title, artist = tags["title"] or name_title, tags["artist"] or name_artist
            with lock or contextlib.nullcontext():
                if row:
                    conn.execute(
                        """UPDATE assets SET sha256 = ?, kind = ?, title = ?, artist = ?, album = ?, decade = ?,
                                  duration_ms = ?, size_bytes = ?, mtime_ns = ?,
                                  artista_id = CASE WHEN ? THEN NULL ELSE artista_id END,
                                  album_id = CASE WHEN ? OR ? THEN NULL ELSE album_id END,
                                  composer = COALESCE(NULLIF(composer, ''), ?), isrc = COALESCE(NULLIF(isrc, ''), ?),
                                  label = COALESCE(NULLIF(label, ''), ?), publisher = COALESCE(NULLIF(publisher, ''), ?),
                                  status = CASE WHEN status = 'retired' THEN 'active' ELSE status END WHERE id = ?""",
                        (digest, kind, title, artist, tags["album"], decade, tags["duration_ms"],
                         st.st_size, st.st_mtime_ns, row["artist"] != artist,    # etiqueta nueva: el próximo sync la re-vincula
                         row["artist"] != artist, row["album"] != tags["album"],
                         rights["composer"], rights["isrc"], rights["label"], rights["publisher"], row["id"]))   # solo rellena vacíos
                    out["updated"] += 1
                else:
                    original = conn.execute(
                        "SELECT id FROM assets WHERE sha256 = ? AND status = 'active'", (digest,)).fetchone()
                    conn.execute(
                        """INSERT INTO assets (path, sha256, kind, title, artist, album, decade,
                                               duration_ms, status, duplicate_of, size_bytes, mtime_ns,
                                               composer, isrc, label, publisher)
                           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (key, digest, kind, title, artist, tags["album"], decade, tags["duration_ms"],
                         "duplicate" if original else "active", original["id"] if original else None,
                         st.st_size, st.st_mtime_ns,
                         rights["composer"], rights["isrc"], rights["label"], rights["publisher"]))
                    out["duplicates"] += bool(original)
                    out["added"] += 1
        if i % 200 == 0:
            with lock or contextlib.nullcontext():
                conn.commit()
        if progress:
            progress(i, len(files))
    with lock or contextlib.nullcontext():
        conn.commit()
        if not out["cancelled"]:
            prefix = str(root).rstrip("\\/") + os.sep
            rows = conn.execute("SELECT id, path FROM assets WHERE status IN ('active','duplicate') AND substr(path, 1, ?) = ?",
                                (len(prefix), prefix)).fetchall()
            if not seen and rows:
                log.warning("No se encontró ningún audio en %s pero la base tenía %d: no se retira nada (¿disco desconectado?)",
                            root, len(rows))
            else:
                gone = [(r["id"],) for r in rows if r["path"] not in seen]
                conn.executemany("UPDATE assets SET status = 'retired' WHERE id = ?", gone)
                out["retired"] = len(gone)
                conn.commit()
    return out


def add_file(conn: sqlite3.Connection, path: str | Path, lock=None, kind: str = "music") -> int:
    """Agrega un archivo suelto (de cualquier carpeta) a la biblioteca y devuelve su id. Si ya estaba, devuelve el existente."""
    import contextlib

    p = Path(path)
    if p.suffix.lower() not in AUDIO_EXT or not p.is_file():
        raise ValueError("no es un archivo de audio compatible")
    if CARPETA_RESPALDOS in p.parts:
        raise ValueError("esa carpeta es de respaldos, no de la biblioteca")
    with lock or contextlib.nullcontext():
        row = conn.execute("SELECT id FROM assets WHERE path = ? AND status = 'active'", (str(p),)).fetchone()
        if row:
            return row["id"]
    digest = sha256_of(p)
    tags = _tags(p)
    rights = rights_from_tags(p)
    name_title, name_artist = title_artist_from_name(p.stem)
    with lock or contextlib.nullcontext():
        row = conn.execute("SELECT id FROM assets WHERE sha256 = ? AND status = 'active'", (digest,)).fetchone()
        if row:
            return row["id"]
        cur = conn.execute(
            """INSERT INTO assets (path, sha256, kind, title, artist, album, decade, duration_ms, status,
                                   composer, isrc, label, publisher)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (str(p), digest, kind, tags["title"] or name_title, tags["artist"] or name_artist, tags["album"],
             None, tags["duration_ms"], "active",
             rights["composer"], rights["isrc"], rights["label"], rights["publisher"]))
        conn.commit()
        return int(cur.lastrowid)


def refresh_asset(conn: sqlite3.Connection, asset_id: int, lock=None) -> None:
    """Vuelve a leer UN archivo ya conocido (tras editar sus etiquetas) y actualiza su fila como lo hace el escáner:
    si cambió el artista o el álbum, los vínculos quedan en NULL para que `catalogo.sync` los re-vincule."""
    import contextlib

    with lock or contextlib.nullcontext():
        row = conn.execute("SELECT id, path, kind, artist, album FROM assets WHERE id = ?", (asset_id,)).fetchone()
    if row is None:
        raise ValueError("pieza desconocida")
    p = Path(row["path"])
    st = p.stat()
    digest = sha256_of(p)
    tags = _tags(p)
    rights = rights_from_tags(p)
    name_title, name_artist = (title_artist_from_name(p.stem) if row["kind"] == "music"
                               else (re.sub(r"^Copia de\s+", "", p.stem).strip(), None))
    title, artist = tags["title"] or name_title, tags["artist"] or name_artist
    with lock or contextlib.nullcontext():
        conn.execute(
            """UPDATE assets SET sha256 = ?, title = ?, artist = ?, album = ?, duration_ms = ?, size_bytes = ?, mtime_ns = ?,
                      artista_id = CASE WHEN ? THEN NULL ELSE artista_id END,
                      album_id = CASE WHEN ? OR ? THEN NULL ELSE album_id END,
                      composer = COALESCE(NULLIF(composer, ''), ?), isrc = COALESCE(NULLIF(isrc, ''), ?),
                      label = COALESCE(NULLIF(label, ''), ?), publisher = COALESCE(NULLIF(publisher, ''), ?) WHERE id = ?""",
            (digest, title, artist, tags["album"], tags["duration_ms"], st.st_size, st.st_mtime_ns,
             row["artist"] != artist, row["artist"] != artist, row["album"] != tags["album"],
             rights["composer"], rights["isrc"], rights["label"], rights["publisher"], asset_id))
        conn.commit()


def import_m3u(conn: sqlite3.Connection, m3u: str | Path) -> list[int]:
    """Importa un .m3u cuyas rutas vienen de OTRA máquina: resuelve por nombre de archivo."""
    ids: list[int] = []
    for line in Path(m3u).read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        name = re.split(r"[\\/]", line)[-1]
        row = conn.execute(
            "SELECT id FROM assets WHERE path LIKE ? AND status = 'active' LIMIT 1",
            (f"%{name}",),
        ).fetchone()
        if row:
            ids.append(row["id"])
    return ids
