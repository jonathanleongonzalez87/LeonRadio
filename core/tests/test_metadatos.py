"""A11: «Editar Metadatos». Audio INVENTADO en carpetas temporales y `Host(":memory:")`: nunca la base ni la biblioteca reales.

Fixtures (sin binarios en el repo, todo se arma aquí):
- mp3: 6 tramas MPEG1 Layer III de 417 bytes. flac: `fLaC` + STREAMINFO armado con struct.
- m4a: cajas `ftyp`/`moov`/`mdat` mínimas armadas con `_box` (la entrada `mp4a` lleva una caja hija: mutagen la exige).
- ogg Vorbis / Opus: no se arman a mano; son literales base64 (< 4 KB) de 0,1 s de silencio generados UNA vez con
  `ffmpeg -f lavfi -i anullsrc=r=8000:cl=mono -t 0.1 -c:a libvorbis -q:a -1 -map_metadata -1 -fflags +bitexact` (y `-c:a libopus`).
"""

import base64
import hashlib
import json
import struct
import zlib
from pathlib import Path

import mutagen
import pytest

from leonradio_core import estaciones, library, sdk
from leonradio_core.estaciones.programacion import catalogo, metadatos

# ---- fixtures de audio -----------------------------------------------------------------------------------------------------
FORMATOS = ["mp3", "flac", "m4a", "ogg", "opus"]
EXT = {"mp3": ".mp3", "flac": ".flac", "m4a": ".m4a", "ogg": ".ogg", "opus": ".ogg"}
TRAMA = b"\xff\xfb\x90\x00" + b"\x00" * 413


def _box(tipo: bytes, datos: bytes = b"") -> bytes:
    return struct.pack(">I4s", 8 + len(datos), tipo) + datos


def _full(tipo: bytes, datos: bytes = b"") -> bytes:
    return _box(tipo, struct.pack(">I", 0) + datos)


def _m4a() -> bytes:
    mvhd = _full(b"mvhd", struct.pack(">IIII", 0, 0, 1000, 1000) + struct.pack(">IH", 0x10000, 0x100) + bytes(10)
                 + struct.pack(">9I", 0x10000, 0, 0, 0, 0x10000, 0, 0, 0, 0x40000000) + bytes(24) + struct.pack(">I", 2))
    mdhd = _full(b"mdhd", struct.pack(">IIIIHH", 0, 0, 44100, 4410, 0x55C4, 0))
    hdlr = _full(b"hdlr", struct.pack(">I4s", 0, b"soun") + bytes(13))
    mp4a = _box(b"mp4a", bytes(6) + struct.pack(">H", 1) + bytes(8) + struct.pack(">HHHH", 2, 16, 0, 0)
                + struct.pack(">I", 44100 << 16) + _box(b"btrt", bytes(12)))
    stbl = _box(b"stbl", _full(b"stsd", struct.pack(">I", 1) + mp4a) + _full(b"stts", struct.pack(">I", 0))
                + _full(b"stsc", struct.pack(">I", 0)) + _full(b"stsz", struct.pack(">II", 0, 0)) + _full(b"stco", struct.pack(">I", 0)))
    trak = _box(b"trak", _box(b"mdia", mdhd + hdlr + _box(b"minf", stbl)))
    return _box(b"ftyp", b"M4A " + bytes(4) + b"M4A mp42isom") + _box(b"moov", mvhd + trak) + _box(b"mdat", bytes(range(64)))


def _flac() -> bytes:
    info = struct.pack(">HH", 4096, 4096) + bytes(6) + ((44100 << 44) | (1 << 41) | (15 << 36)).to_bytes(8, "big") + bytes(16)
    return b"fLaC" + bytes([0x80, 0, 0, 34]) + info


def audio_bytes(fmt: str) -> bytes:
    return {"mp3": TRAMA * 6, "flac": _flac(), "m4a": _m4a(),
            "ogg": base64.b64decode(OGG_B64), "opus": base64.b64decode(OPUS_B64)}[fmt]


def cola(path: Path) -> bytes:
    """El audio tras las etiquetas (comparable entre original y copia)."""
    data = path.read_bytes()
    ext = path.suffix.lower()
    if ext == ".mp3":
        return data[-6 * 417:]
    if ext == ".m4a":
        return data[data.index(b"mdat") + 4:]
    return data[-64:] if ext == ".ogg" else data[-34:]


def hacer(carpeta: Path, fmt: str, nombre: str = "tema", **tags) -> Path:
    carpeta.mkdir(parents=True, exist_ok=True)
    p = carpeta / f"{nombre}{EXT[fmt]}"
    p.write_bytes(audio_bytes(fmt))
    if tags:
        f = mutagen.File(p, easy=True)
        if f.tags is None:
            f.add_tags()
        for k, v in tags.items():
            f.tags[k] = [v]
        f.save()
    return p


def jpeg(n: int = 120) -> bytes:
    return b"\xff\xd8\xff\xe0" + b"J" * n + b"\xff\xd9"


def png() -> bytes:
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"\x00\xff\x00\x00")) + chunk(b"IEND", b""))


def b64(b: bytes) -> str:
    return base64.b64encode(b).decode()


def sha(p) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


TAGS = {"title": "Canción de prueba", "artist": "Artista de prueba", "album": "Álbum de prueba", "genre": "Rock",
        "date": "1985", "tracknumber": "3/12"}
NUEVOS = {"titulo": "Otra canción", "artista": "Otro artista", "album": "Otro álbum", "genero": "Pop", "anio": "1999", "pista": "5/10"}


# ---- entorno -----------------------------------------------------------------------------------------------------------------
@pytest.fixture
def env(tmp_path):
    lib = tmp_path / "Biblioteca"
    lib.mkdir()
    host = sdk.Host(":memory:")
    host.library_dir = str(lib)
    host.home = tmp_path / "home"
    estaciones.register_all(host)
    assert "meta.guardar" in host.commands                      # register_all traga errores: que de verdad se registró
    yield host, lib
    host.db.close()


def pieza(host, lib, fmt="mp3", nombre="tema", sub=("Música", "80s"), **tags) -> tuple[int, Path]:
    p = hacer(lib.joinpath(*sub), fmt, nombre, **(tags or TAGS))
    library.scan(host.db, lib)
    catalogo.sync(host)                                          # el arranque vincula artista/álbum; aquí se hace a mano
    row = host.db.execute("SELECT id FROM assets WHERE path = ?", (str(p),)).fetchone()
    return row["id"], p


def guardar(host, asset_id, campos=None, caratula=None, modo="copia", confirmar=False):
    args = {"asset_id": asset_id, "campos": NUEVOS if campos is None else campos, "modo": modo, "confirmar": confirmar}
    if caratula is not None:
        args["caratula"] = caratula
    return host.run_command("meta.guardar", args)


# ---- 2. lectura ------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("fmt", FORMATOS)
def test_leer_formatos(tmp_path, fmt):
    r = metadatos.leer(hacer(tmp_path, fmt, **TAGS))
    assert (r["titulo"], r["artista"], r["album"], r["genero"], r["anio"], r["pista"]) == (
        "Canción de prueba", "Artista de prueba", "Álbum de prueba", "Rock", "1985", "3/12")
    assert r["editable"] and r["tiene_caratula"] is False


@pytest.mark.parametrize("fmt", FORMATOS)
def test_leer_sin_etiquetas(tmp_path, fmt):
    r = metadatos.leer(hacer(tmp_path, fmt))
    assert all(r[c] == "" for c in metadatos.CAMPOS) and r["editable"] and not r["tiene_caratula"]


def test_leer_wav_no_editable(tmp_path):
    p = tmp_path / "x.wav"
    p.write_bytes(b"RIFF....WAVE")
    r = metadatos.leer(p)
    assert r["editable"] is False and r["motivo"] == "WAV no admite etiquetas editables en esta versión"


def test_leer_archivo_roto_no_lanza(tmp_path):
    p = tmp_path / "x.flac"
    p.write_bytes(b"no es audio")
    assert metadatos.leer(p)["editable"] is False


def test_leer_ogg_que_no_es_vorbis_no_editable(tmp_path):
    p = tmp_path / "x.ogg"
    p.write_bytes(b"OggS" + bytes(60))
    assert metadatos.leer(p)["editable"] is False


# ---- 8. validadores ----------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("campos", [{"anio": "99"}, {"anio": "999"}, {"anio": "2101"}, {"anio": "20x5"}, {"anio": "19999"},
                                    {"pista": "0"}, {"pista": "1/0"}, {"pista": "10000"}, {"pista": "a"}, {"pista": "1/2/3"},
                                    {"titulo": "x" * 201}, {"album": "y" * 201}, {"nope": "x"}, {"titulo": 5}, "texto"])
def test_validar_campos_rechaza(campos):
    with pytest.raises(ValueError):
        metadatos.validar_campos(campos)


def test_validar_campos_acepta_y_limpia():
    out = metadatos.validar_campos({"titulo": " Hola\x00\n\tmundo\x1b ", "anio": "", "pista": "7", "genero": "x" * 200})
    assert out == {"titulo": "Holamundo", "anio": "", "pista": "7", "genero": "x" * 200}
    assert metadatos.validar_campos({"anio": "1000", "pista": "9999/9999"}) == {"anio": "1000", "pista": "9999/9999"}
    assert metadatos.validar_campos({"anio": "2100"}) == {"anio": "2100"}


def test_validar_caratula():
    assert metadatos.validar_caratula(None) == {"accion": "mantener"}
    assert metadatos.validar_caratula({"accion": "quitar"}) == {"accion": "quitar"}
    assert metadatos.validar_caratula({"accion": "nueva", "datos_b64": b64(jpeg())})["mime"] == "image/jpeg"
    assert metadatos.validar_caratula({"accion": "nueva", "datos_b64": b64(png())})["mime"] == "image/png"
    ok = jpeg(metadatos.MAX_CARATULA - 6)                                  # el tope exacto sirve; 181 000 no
    assert len(ok) == metadatos.MAX_CARATULA
    assert metadatos.validar_caratula({"accion": "nueva", "datos_b64": b64(ok)})["datos"] == ok
    for malo in (b64(b"GIF89a" + bytes(50)), b64(b"RIFF\x00\x00\x00\x00WEBPVP8 "), b64(b"hola mundo"), "", "###no-base64###",
                 b64(jpeg(181_000)), "A" * 300_000, b64(jpeg())[:-2]):
        with pytest.raises(ValueError):
            metadatos.validar_caratula({"accion": "nueva", "datos_b64": malo})
    for malo in ({"accion": "otra"}, {"accion": "nueva"}, {"accion": "nueva", "datos_b64": 5}, "x"):
        with pytest.raises(ValueError):
            metadatos.validar_caratula(malo)


# ---- 3. copia ---------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("fmt", FORMATOS)
def test_copia_deja_el_original_intacto(env, fmt):
    host, lib = env
    aid, p = pieza(host, lib, fmt)
    antes, mtime = sha(p), p.stat().st_mtime_ns
    out = guardar(host, aid)
    assert out["modo"] == "copia" and out["archivo"] == f"tema (editado){EXT[fmt]}" and "respaldo" not in out
    copia = p.with_name(out["archivo"])
    assert sha(p) == antes and p.stat().st_mtime_ns == mtime           # el original ni se tocó
    r = metadatos.leer(copia)
    assert {c: r[c] for c in metadatos.CAMPOS} == NUEVOS
    assert cola(copia) == cola(p)                                       # el audio es el mismo
    assert not list(p.parent.glob("*.lrtmp"))


def test_copia_numera_y_nunca_pisa(env):
    host, lib = env
    aid, p = pieza(host, lib)
    nombres = [guardar(host, aid, {"titulo": f"V{i}"})["archivo"] for i in range(3)]
    assert nombres == ["tema (editado).mp3", "tema (editado 2).mp3", "tema (editado 3).mp3"]
    assert metadatos.leer(p.with_name("tema (editado 2).mp3"))["titulo"] == "V1"


def test_copia_con_99_ocupados(env):
    host, lib = env
    aid, p = pieza(host, lib)
    for n in range(1, 100):
        metadatos.nombre_copia(p.parent, p.name, n).write_bytes(b"x")
    with pytest.raises(ValueError, match="99 copias"):
        guardar(host, aid)
    assert not list(p.parent.glob("*.lrtmp"))


# ---- 4. sobrescribir ---------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("confirmar", [False, None, "true", 1, "sí"])
def test_sobrescribir_exige_confirmar_literal(env, confirmar):
    host, lib = env
    aid, p = pieza(host, lib)
    antes = sha(p)
    with pytest.raises(ValueError, match="Confirma que quieres sobrescribir el original"):
        guardar(host, aid, modo="sobrescribir", confirmar=confirmar)
    assert sha(p) == antes and not (lib / library.CARPETA_RESPALDOS).exists()


@pytest.mark.parametrize("fmt", FORMATOS)
def test_sobrescribir_con_respaldo_y_registro(env, fmt):
    host, lib = env
    aid, p = pieza(host, lib, fmt)
    antes, audio = sha(p), cola(p)
    out = guardar(host, aid, modo="sobrescribir", confirmar=True)
    carpeta = lib / "_Respaldos LeonRadio"
    resp = carpeta / out["respaldo"]
    assert out["archivo"] == p.name and resp.name.endswith(f"_tema{EXT[fmt]}") and "\\" not in out["respaldo"]
    assert sha(resp) == antes                                           # el respaldo es el original previo
    assert {c: metadatos.leer(p)[c] for c in metadatos.CAMPOS} == NUEVOS and cola(p) == audio
    lineas = (carpeta / "registro.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lineas) == 1
    e = json.loads(lineas[0])
    assert (e["modo"], e["resultado"], e["asset_id"], e["archivo"], e["respaldo"]) == ("sobrescribir", "ok", aid, p.name, resp.name)
    assert e["sha256_antes"] == antes and e["sha256_despues"] == sha(p) != antes
    assert e["cambios"]["titulo"] == ["Canción de prueba", "Otra canción"] and e["cambios"]["pista"] == ["3/12", "5/10"]
    assert str(lib) not in lineas[0] and "fecha" in e
    assert not list(p.parent.glob("*.lrtmp"))


def test_respaldo_de_archivo_fuera_de_la_biblioteca(env, tmp_path):
    host, lib = env
    host.extra_roots.append(tmp_path / "otra")
    p = hacer(tmp_path / "otra", "mp3", **TAGS)
    aid = library.add_file(host.db, p, host.db_lock)
    guardar(host, aid, modo="sobrescribir", confirmar=True)
    assert (p.parent / "_Respaldos LeonRadio" / "registro.jsonl").is_file()


def test_registro_se_acumula(env):
    host, lib = env
    aid, _p = pieza(host, lib)
    guardar(host, aid, {"titulo": "Uno"}, modo="sobrescribir", confirmar=True)
    guardar(host, aid, {"titulo": "Dos"}, modo="sobrescribir", confirmar=True)
    carpeta = lib / "_Respaldos LeonRadio"
    assert len((carpeta / "registro.jsonl").read_text(encoding="utf-8").splitlines()) == 2
    assert len(list(carpeta.glob("*_tema.mp3"))) == 2


# ---- 5/6. orden, atomicidad, archivo en uso ---------------------------------------------------------------------------------
def test_fallo_a_mitad_deja_el_original_intacto(env, monkeypatch):
    host, lib = env
    aid, p = pieza(host, lib)
    antes = sha(p)

    def roto(self, *a, **k):
        raise RuntimeError("disco lleno C:\\secreto")
    monkeypatch.setattr("mutagen.mp3.EasyMP3.save", roto)
    with pytest.raises(ValueError, match="no se modificó") as ei:
        guardar(host, aid, modo="sobrescribir", confirmar=True)
    assert "secreto" not in str(ei.value) and "C:" not in str(ei.value)
    assert sha(p) == antes and not list(p.parent.glob("*.lrtmp"))
    carpeta = lib / "_Respaldos LeonRadio"
    assert json.loads((carpeta / "registro.jsonl").read_text(encoding="utf-8"))["resultado"] == "fallo"
    assert sha(next(carpeta.glob("*_tema.mp3"))) == antes               # el respaldo ya estaba hecho y verificado


def test_la_copia_con_fallo_no_deja_residuos(env, monkeypatch):
    host, lib = env
    aid, p = pieza(host, lib)
    monkeypatch.setattr(metadatos, "_escribir", lambda *a: (_ for _ in ()).throw(RuntimeError("x")))
    with pytest.raises(ValueError):
        guardar(host, aid)
    assert sorted(x.name for x in p.parent.iterdir()) == ["tema.mp3"]


def test_se_relee_antes_de_reemplazar(env, monkeypatch):
    host, lib = env
    aid, p = pieza(host, lib)
    antes = sha(p)
    monkeypatch.setattr(metadatos, "_escribir", lambda *a: None)         # «escribe» pero no cambia nada: la relectura lo detecta
    with pytest.raises(ValueError, match="no se modificó"):
        guardar(host, aid, modo="sobrescribir", confirmar=True)
    assert sha(p) == antes and not list(p.parent.glob("*.lrtmp"))


def test_respaldo_se_verifica_antes_de_tocar_el_original(env, monkeypatch):
    host, lib = env
    aid, p = pieza(host, lib)
    antes = sha(p)
    monkeypatch.setattr(metadatos.shutil, "copy2", lambda s, d: Path(d).write_bytes(b"corrupto"))
    with pytest.raises(ValueError, match="respaldo"):
        guardar(host, aid, modo="sobrescribir", confirmar=True)
    assert sha(p) == antes


def test_archivo_en_uso(env, monkeypatch):
    host, lib = env
    aid, p = pieza(host, lib)
    antes = sha(p)

    def bloqueado(a, b):
        raise PermissionError(13, "Acceso denegado", str(b))
    monkeypatch.setattr(metadatos.os, "replace", bloqueado)
    with pytest.raises(ValueError) as ei:
        guardar(host, aid, modo="sobrescribir", confirmar=True)
    assert str(ei.value) == "El archivo está en uso (¿suena o está en la Emisión?). Quítalo de las listas y vuelve a intentar."
    assert sha(p) == antes and not list(p.parent.glob("*.lrtmp"))
    e = json.loads((lib / "_Respaldos LeonRadio" / "registro.jsonl").read_text(encoding="utf-8"))
    assert e["resultado"] == "fallo" and e["sha256_despues"] is None


def test_lo_que_suena_no_se_sobrescribe_pero_si_se_copia(env):
    host, lib = env
    aid, p = pieza(host, lib)
    host.state["playout.now"] = {"id": aid, "title": "x", "file": "audio", "kind": "music"}
    antes = sha(p)
    with pytest.raises(ValueError, match="suena"):
        guardar(host, aid, modo="sobrescribir", confirmar=True)
    assert sha(p) == antes and not (lib / "_Respaldos LeonRadio").exists()
    assert guardar(host, aid)["archivo"] == "tema (editado).mp3"
    host.state["playout.now"] = None
    host.state["aux.2"] = {"now": {"id": aid}}
    with pytest.raises(ValueError, match="suena"):
        guardar(host, aid, modo="sobrescribir", confirmar=True)


# ---- 7. carátula -------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("fmt", FORMATOS)
@pytest.mark.parametrize("imagen", ["jpeg", "png"])
def test_caratula_nueva_ida_y_vuelta(env, fmt, imagen):
    host, lib = env
    aid, p = pieza(host, lib, fmt)
    datos = jpeg() if imagen == "jpeg" else png()
    out = guardar(host, aid, {}, {"accion": "nueva", "datos_b64": b64(datos)})
    copia = p.with_name(out["archivo"])
    assert metadatos._caratula_bytes(copia, copia.suffix) == datos and metadatos.leer(copia)["tiene_caratula"]
    assert metadatos._caratula_bytes(p, p.suffix) is None


@pytest.mark.parametrize("fmt", FORMATOS)
def test_caratula_quitar_y_mantener(env, fmt):
    host, lib = env
    aid, p = pieza(host, lib, fmt)
    c1 = p.with_name(guardar(host, aid, {}, {"accion": "nueva", "datos_b64": b64(jpeg())})["archivo"])
    id1 = host.db.execute("SELECT id FROM assets WHERE path = ?", (str(c1),)).fetchone()["id"]
    mantenida = p.with_name(guardar(host, id1, {"titulo": "Solo texto"})["archivo"])           # mantener (por omisión)
    assert metadatos._caratula_bytes(mantenida, mantenida.suffix) == jpeg() and metadatos.leer(mantenida)["titulo"] == "Solo texto"
    quitada = p.with_name(guardar(host, id1, {}, {"accion": "quitar"})["archivo"])
    assert metadatos._caratula_bytes(quitada, quitada.suffix) is None and not metadatos.leer(quitada)["tiene_caratula"]


def test_caratula_reemplaza_la_anterior_en_mp3(env):
    host, lib = env
    aid, p = pieza(host, lib)
    c1 = p.with_name(guardar(host, aid, {}, {"accion": "nueva", "datos_b64": b64(jpeg())})["archivo"])
    id1 = host.db.execute("SELECT id FROM assets WHERE path = ?", (str(c1),)).fetchone()["id"]
    c2 = p.with_name(guardar(host, id1, {}, {"accion": "nueva", "datos_b64": b64(png())})["archivo"])
    from mutagen.id3 import ID3
    apic = ID3(c2).getall("APIC")
    assert len(apic) == 1 and apic[0].data == png() and apic[0].type == 3


def test_caratula_invalida_no_cambia_nada(env):
    host, lib = env
    aid, p = pieza(host, lib)
    for malo in (b64(b"GIF89a" + bytes(40)), "###", "", b64(jpeg(181_000))):
        with pytest.raises(ValueError):
            guardar(host, aid, {}, {"accion": "nueva", "datos_b64": malo})
    assert sorted(x.name for x in p.parent.iterdir()) == ["tema.mp3"]


# ---- formato de etiquetas ---------------------------------------------------------------------------------------------------
def test_mp3_conserva_id3v23(env):
    host, lib = env
    aid, p = pieza(host, lib)
    from mutagen.id3 import ID3
    ID3(p).save(p, v2_version=3)
    library.refresh_asset(host.db, aid)
    copia = p.with_name(guardar(host, aid)["archivo"])
    assert ID3(copia).version[:2] == (2, 3)
    assert metadatos.leer(copia)["titulo"] == "Otra canción"
    raw = copia.read_bytes()
    assert raw[:3] == b"ID3" and raw[3] == 3                              # cabecera: versión 2.3


def test_mp3_v24_sigue_en_v24(env):
    host, lib = env
    aid, p = pieza(host, lib)
    from mutagen.id3 import ID3
    ID3(p).save(p, v2_version=4)
    assert ID3(p.with_name(guardar(host, aid)["archivo"])).version[:2] == (2, 4)


def test_conserva_etiquetas_ajenas_y_solo_cambia_lo_pedido(env):
    host, lib = env
    aid, p = pieza(host, lib, "flac", **TAGS)
    f = mutagen.File(p)
    f["replaygain_track_gain"] = ["-3.2 dB"]
    f["composer"] = ["Alguien"]
    f.save()
    library.refresh_asset(host.db, aid)
    copia = p.with_name(guardar(host, aid, {"titulo": "Nuevo"})["archivo"])
    g = mutagen.File(copia)
    assert g["title"] == ["Nuevo"] and g["artist"] == ["Artista de prueba"] and g["replaygain_track_gain"] == ["-3.2 dB"]
    assert g["composer"] == ["Alguien"]


def test_vacio_quita_la_etiqueta_y_fecha_completa_no_se_toca(env):
    host, lib = env
    aid, p = pieza(host, lib, "flac", **{**TAGS, "date": "1985-06-01"})
    copia = p.with_name(guardar(host, aid, {"genero": "", "anio": "1985", "titulo": "T"})["archivo"])
    g = mutagen.File(copia)
    assert "genre" not in g and g["date"] == ["1985-06-01"] and g["title"] == ["T"]


# ---- 8. sin cambios, 9. ruta ---------------------------------------------------------------------------------------------------
def test_sin_cambios(env):
    host, lib = env
    aid, p = pieza(host, lib)
    igual = {"titulo": "Canción de prueba", "artista": "Artista de prueba", "album": "Álbum de prueba", "genero": "Rock",
             "anio": "1985", "pista": "3/12"}
    for modo in ("copia", "sobrescribir"):
        with pytest.raises(ValueError, match="No hay cambios que guardar"):
            guardar(host, aid, igual, modo=modo, confirmar=True)
    with pytest.raises(ValueError, match="No hay cambios"):
        guardar(host, aid, {}, {"accion": "quitar"})                     # ya no tenía carátula
    assert sorted(x.name for x in p.parent.iterdir()) == ["tema.mp3"] and not (lib / "_Respaldos LeonRadio").exists()


def test_quitar_todo_con_vacios(env):
    host, lib = env
    aid, p = pieza(host, lib)
    copia = p.with_name(guardar(host, aid, {c: "" for c in metadatos.CAMPOS})["archivo"])
    assert all(metadatos.leer(copia)[c] == "" for c in metadatos.CAMPOS)


def test_pieza_no_valida(env, tmp_path):
    host, lib = env
    aid, p = pieza(host, lib)
    host.db.execute("INSERT INTO assets (id, path, kind, title) VALUES (900, 'demo://uno', 'music', 'Demo')")
    p.with_name("otra.mp3").write_bytes(TRAMA * 6)                                    # existe, pero la pieza está retirada
    host.db.execute("INSERT INTO assets (id, path, kind, title, status) VALUES (901, ?, 'music', 'Retirada', 'retired')", (str(p.with_name("otra.mp3")),))
    fuera = tmp_path / "fuera.mp3"
    fuera.write_bytes(TRAMA * 6)
    host.db.execute("INSERT INTO assets (id, path, kind, title) VALUES (902, ?, 'music', 'Fuera')", (str(fuera),))
    host.db.execute("INSERT INTO assets (id, path, kind, title) VALUES (903, ?, 'music', 'Borrada')", (str(lib / "no_existe.mp3"),))
    host.db.commit()
    for malo in (12345, 900, 901, 902, 903, "1", True, None):
        with pytest.raises(ValueError):
            guardar(host, malo)
    assert sha(fuera) == hashlib.sha256(TRAMA * 6).hexdigest()


def test_archivo_muy_grande(env, monkeypatch):
    host, lib = env
    aid, p = pieza(host, lib)
    monkeypatch.setattr(metadatos, "MAX_ARCHIVO", 100)
    with pytest.raises(ValueError, match="300 MB"):
        guardar(host, aid)


def test_wav_no_se_edita(env):
    host, lib = env
    p = lib / "Música" / "80s" / "x.wav"
    p.parent.mkdir(parents=True)
    p.write_bytes(b"RIFF....WAVE")
    aid = library.add_file(host.db, p, host.db_lock)
    with pytest.raises(ValueError, match="WAV"):
        guardar(host, aid)


# ---- 10. sincronía con la base, 11. exclusión de respaldos ------------------------------------------------------------------------
def fila(host, aid):
    return dict(host.db.execute("SELECT * FROM assets WHERE id = ?", (aid,)).fetchone())


def test_sobrescribir_actualiza_la_base_y_revincula(env):
    host, lib = env
    aid, p = pieza(host, lib)
    antes = fila(host, aid)
    assert antes["artista_id"] is not None
    guardar(host, aid, modo="sobrescribir", confirmar=True)
    ahora = fila(host, aid)
    assert (ahora["title"], ahora["artist"], ahora["album"]) == ("Otra canción", "Otro artista", "Otro álbum")
    assert ahora["sha256"] == sha(p) != antes["sha256"]
    assert ahora["size_bytes"] == p.stat().st_size and ahora["mtime_ns"] == p.stat().st_mtime_ns
    assert ahora["kind"] == "music" and ahora["decade"] == "80s" and ahora["status"] == "active"
    nombre = host.db.execute("SELECT nombre FROM artista WHERE id = ?", (ahora["artista_id"],)).fetchone()["nombre"]
    alb = host.db.execute("SELECT titulo FROM album WHERE id = ?", (ahora["album_id"],)).fetchone()["titulo"]
    assert (nombre, alb) == ("Otro artista", "Otro álbum") and ahora["artista_id"] != antes["artista_id"]
    assert library.scan(host.db, lib)["unchanged"] == 1                   # el escáner ve «sin cambios»: base y disco coinciden


def test_copia_es_pieza_nueva_y_el_original_no_cambia(env):
    host, lib = env
    aid, p = pieza(host, lib)
    antes = fila(host, aid)
    out = guardar(host, aid)
    assert fila(host, aid) == antes
    nueva = fila(host, out["asset_id"])
    assert out["asset_id"] != aid and nueva["path"] == str(p.with_name(out["archivo"]))
    assert (nueva["kind"], nueva["decade"], nueva["status"]) == ("music", "80s", "active")
    assert (nueva["title"], nueva["artist"]) == ("Otra canción", "Otro artista") and nueva["artista_id"] is not None
    assert library.scan(host.db, lib)["added"] == 0                       # ya estaba: el escáner no la duplica


def test_el_escaner_y_add_file_ignoran_los_respaldos(env):
    host, lib = env
    aid, p = pieza(host, lib)
    guardar(host, aid, modo="sobrescribir", confirmar=True)
    res = library.scan(host.db, lib)
    assert res["added"] == 0 and res["retired"] == 0
    rutas = [r["path"] for r in host.db.execute("SELECT path FROM assets")]
    assert rutas and not any("_Respaldos LeonRadio" in r for r in rutas)
    resp = next((lib / "_Respaldos LeonRadio").glob("*.mp3"))
    with pytest.raises(ValueError, match="respaldos"):
        library.add_file(host.db, resp, host.db_lock)
    assert not any("_Respaldos" in r["path"] for r in host.db.execute("SELECT path FROM assets"))


def test_refresh_asset_pieza_desconocida(env):
    host, _lib = env
    with pytest.raises(ValueError):
        library.refresh_asset(host.db, 424242)


# ---- 12. riesgo y HTTP -----------------------------------------------------------------------------------------------------
def test_riesgos(env):
    host, _ = env
    assert host.command_risk["meta.guardar"] == "datos"
    assert all(host.command_risk[c] == "normal" for c in ("meta.leer", "meta.buscar", "meta.elegir"))


@pytest.fixture
def web(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from leonradio_core.server import create_app

    monkeypatch.setenv("LEONRADIO_CONFIG", str(tmp_path / "ajustes" / "config.json"))
    monkeypatch.setenv("LEONRADIO_DB", str(tmp_path / "ajustes" / "leonradio.db"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "localappdata"))
    lib = tmp_path / "Biblioteca"
    p = hacer(lib / "Música" / "80s", "mp3", **TAGS)
    app = create_app(tick=False, ui_dir=Path("/nonexistent"), addon_dirs=[], library_dir=str(lib))
    with TestClient(app) as c:
        aid = app.state.host.db.execute("SELECT id FROM assets WHERE path = ?", (str(p),)).fetchone()["id"]
        yield c, aid, p, tmp_path


def post(c, **args):
    return c.post("/api/commands/meta.guardar", json={"args": args})


def test_http_errores_son_400_sin_rutas(web):
    c, aid, p, tmp = web
    for args in ({"asset_id": aid, "campos": {"anio": "xx"}}, {"asset_id": aid, "campos": NUEVOS, "modo": "sobrescribir"},
                 {"asset_id": 999, "campos": NUEVOS}, {"asset_id": aid, "campos": {"nope": "x"}},
                 {"asset_id": aid, "campos": {}, "caratula": {"accion": "nueva", "datos_b64": b64(b"GIF89a....")}}):
        r = post(c, **args)
        assert r.status_code == 400, r.text
        assert str(tmp) not in r.text and "Traceback" not in r.text and r.json()["detail"]
    assert post(c, asset_id=aid, campos={}, modo="copia").status_code == 400            # sin cambios
    r = post(c, asset_id=aid, campos=NUEVOS)
    assert r.status_code == 200 and r.json()["result"]["archivo"] == "tema (editado).mp3"
    assert c.get("/api/editors/programacion.metadatos/draw").status_code == 200


def test_http_cuerpo_grande_sigue_rechazado(web):
    c, aid, _p, _t = web
    r = post(c, asset_id=aid, campos={}, caratula={"accion": "nueva", "datos_b64": "A" * 270_000})
    assert r.status_code == 413


def test_http_caratula_maxima_cabe_en_el_cuerpo(web):
    c, aid, p, _t = web
    datos = jpeg(metadatos.MAX_CARATULA - 6)
    r = post(c, asset_id=aid, campos={}, caratula={"accion": "nueva", "datos_b64": b64(datos)})
    assert r.status_code == 200, r.text
    assert metadatos._caratula_bytes(p.with_name(r.json()["result"]["archivo"]), ".mp3") == datos


def test_http_en_modo_red_pide_sesion(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from leonradio_core import auth
    from leonradio_core.server import create_app

    monkeypatch.setenv("LEONRADIO_CONFIG", str(tmp_path / "ajustes" / "config.json"))
    monkeypatch.setenv("LEONRADIO_DB", str(tmp_path / "ajustes" / "leonradio.db"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "localappdata"))
    auth.ensure_key()
    app = create_app(tick=False, ui_dir=Path("/nonexistent"), addon_dirs=[], require_auth=True)
    with TestClient(app, client=("192.168.1.50", 40000)) as c:
        assert post(c, asset_id=1, campos=NUEVOS).status_code == 401


# ---- 13. panel ---------------------------------------------------------------------------------------------------------------
def _nodos(n):
    yield n
    for h in n.get("children", []):
        yield from _nodos(h)
    for t in n.get("tabs", []):
        yield from _nodos(t)


def test_panel_lista_y_editor(env):
    host, lib = env
    aid, p = pieza(host, lib)
    ed = host.editors["programacion.metadatos"][0]
    assert (ed.label, ed.station) == ("Editar Metadatos", "programacion")
    arbol = host.draw_editor("programacion.metadatos")
    lista = next(n for n in _nodos(arbol) if n["t"] == "custom" and n["component"] == "meta-lista")["props"]
    fila = lista["filas"][0]
    assert (fila["titulo"], fila["artista"], fila["album"], fila["genero"], fila["anio"], fila["pista"]) == (
        "Canción de prueba", "Artista de prueba", "Álbum de prueba", "Rock", "1985", "3/12")
    assert fila["tiene_caratula"] is False and fila["id"] == aid and "path" not in fila and "path" not in json.dumps(lista)
    host.run_command("meta.elegir", {"asset_id": aid})
    arbol = host.draw_editor("programacion.metadatos")
    editor = next(n for n in _nodos(arbol) if n["t"] == "custom")
    pr = editor["props"]
    assert editor["component"] == "meta-editor" and pr["asset_id"] == aid and pr["editable"] and pr["tiene_caratula"] is False
    assert pr["campos"]["titulo"] == "Canción de prueba" and pr["campos"]["pista"] == "3/12" and pr["nombre"] == "tema.mp3"
    for a in (arbol, host.draw_editor("programacion.metadatos")):
        txt = json.dumps(a, ensure_ascii=False)
        assert "Jonathan" not in txt and str(lib) not in txt and str(lib.parent) not in txt
    host.run_command("meta.elegir", {"asset_id": None})
    assert not any(n["t"] == "custom" and n["component"] == "meta-editor" for n in _nodos(host.draw_editor("programacion.metadatos")))


def test_panel_busqueda_y_paginas(env):
    host, lib = env
    for i in range(60):
        host.db.execute("INSERT INTO assets (path, kind, title, artist, album) VALUES (?, 'music', ?, 'Banda_100%', NULL)",
                        (str(lib / f"t{i:02}.mp3"), f"Tema {i:02}"))
    host.db.execute("INSERT INTO assets (path, kind, title, artist) VALUES (?, 'music', 'Otra', 'Otra banda')", (str(lib / "o.mp3"),))
    host.db.commit()
    filas, total = metadatos.listar(host, "", 0)
    assert (len(filas), total) == (50, 61)
    assert metadatos.listar(host, "", 50)[1] == 61 and len(metadatos.listar(host, "", 50)[0]) == 11
    assert metadatos.listar(host, "100%", 0)[1] == 60          # % y _ se buscan literalmente
    assert metadatos.listar(host, "Banda_", 0)[1] == 60 and metadatos.listar(host, "Banda__", 0)[1] == 0
    assert metadatos.listar(host, "x' OR 1=1 --", 0)[1] == 0
    host.run_command("meta.buscar", {"q": "otra"})
    host.run_command("meta.buscar", {"offset": 0})
    lista = next(n for n in _nodos(host.draw_editor("programacion.metadatos")) if n["t"] == "custom")["props"]
    assert len(lista["filas"]) == 1 and lista["q"] == "otra" and lista["total"] == 1
    host.run_command("meta.buscar", {"q": "", "offset": 0})                       # «Limpiar»: vuelve a la lista general
    lista = next(n for n in _nodos(host.draw_editor("programacion.metadatos")) if n["t"] == "custom")["props"]
    assert lista["q"] == "" and lista["offset"] == 0 and lista["total"] == 61 and len(lista["filas"]) == 50
    with pytest.raises(ValueError):
        host.run_command("meta.buscar", {"offset": -1})
    with pytest.raises(ValueError):
        host.run_command("meta.elegir", {"asset_id": 99999})


def test_meta_leer_comando(env):
    host, lib = env
    aid, _p = pieza(host, lib)
    r = host.run_command("meta.leer", {"asset_id": aid})
    assert r["titulo"] == "Canción de prueba" and str(lib) not in json.dumps(r)


OGG_B64 = (
    "T2dnUwACAAAAAAAAAACnPAPcAAAAAOKCfw0BHgF2b3JiaXMAAAAAAUAfAAAAAAAAgFcAAAAAAACZAU9nZ1MAAAAAAAAAAAAA"
    "pzwD3AEAAACxqNDqCzD///////////+1A3ZvcmJpcwYAAABmZm1wZWcBAAAAFgAAAGVuY29kZXI9TGF2YyBsaWJ2b3JiaXMB"
    "BXZvcmJpcxJCQ1YBAAABAAxSFCElGVNKYwiVUlIpBR1jUFtHHWPUOUYhZBBTiEkZpXtPKpVYSsgRUlgpRR1TTFNJlVKWKUUd"
    "YxRTSCFT1jFloXMUS4ZJCSVsTa50FkvomWOWMUYdY85aSp1j1jFFHWNSUkmhcxg6ZiVkFDpGxehifDA6laJCKL7H3lLpLYWK"
    "W4q91xpT6y2EGEtpwQhhc+211dxKasUYY4wxxsXiUyiC0JBVAAABAABABAFCQ1YBAAoAAMJQDEVRgNCQVQBABgCAABRFcRTH"
    "cRxHkiTLAkJDVgEAQAAAAgAAKI7hKJIjSZJkWZZlWZameZaouaov+64u667t6roOhIasBADIAAAYhiGH3knMkFOQSSYpVcw5"
    "CKH1DjnlFGTSUsaYYoxRzpBTDDEFMYbQKYUQ1E45pQwiCENInWTOIEs96OBi5zgQGrIiAIgCAACMQYwhxpBzDEoGIXKOScgg"
    "RM45KZ2UTEoorbSWSQktldYi55yUTkompbQWUsuklNZCKwUAAAQ4AAAEWAiFhqwIAKIAABCDkFJIKcSUYk4xh5RSjinHkFLM"
    "OcWYcowx6CBUzDHIHIRIKcUYc0455iBkDCrmHIQMMgEAAAEOAAABFkKhISsCgDgBAIMkaZqlaaJoaZooeqaoqqIoqqrleabp"
    "maaqeqKpqqaquq6pqq5seZ5peqaoqp4pqqqpqq5rqqrriqpqy6ar2rbpqrbsyrJuu7Ks256qyrapurJuqq5tu7Js664s27rk"
    "earqmabreqbpuqrr2rLqurLtmabriqor26bryrLryratyrKua6bpuqKr2q6purLtyq5tu7Ks+6br6rbqyrquyrLu27au+7Kt"
    "C7vourauyq6uq7Ks67It67Zs20LJ81TVM03X9UzTdVXXtW3VdW1bM03XNV1XlkXVdWXVlXVddWVb90zTdU1XlWXTVWVZlWXd"
    "dmVXl0XXtW1Vln1ddWVfl23d92VZ133TdXVblWXbV2VZ92Vd94VZt33dU1VbN11X103X1X1b131htm3fF11X11XZ1oVVlnXf"
    "1n1lmHWdMLqurqu27OuqLOu+ruvGMOu6MKy6bfyurQvDq+vGseu+rty+j2rbvvDqtjG8um4cu7Abv+37xrGpqm2brqvrpivr"
    "umzrvm/runGMrqvrqiz7uurKvm/ruvDrvi8Mo+vquirLurDasq/Lui4Mu64bw2rbwu7aunDMsi4Mt+8rx68LQ9W2heHVdaOr"
    "28ZvC8PSN3a+AACAAQcAgAATykChISsCgDgBAAYhCBVjECrGIIQQUgohpFQxBiFjDkrGHJQQSkkhlNIqxiBkjknIHJMQSmip"
    "lNBKKKWlUEpLoZTWUmotptRaDKG0FEpprZTSWmopttRSbBVjEDLnpGSOSSiltFZKaSlzTErGoKQOQiqlpNJKSa1lzknJoKPS"
    "OUippNJSSam1UEproZTWSkqxpdJKba3FGkppLaTSWkmptdRSba21WiPGIGSMQcmck1JKSamU0lrmnJQOOiqZg5JKKamVklKs"
    "mJPSQSglg4xKSaW1kkoroZTWSkqxhVJaa63VmFJLNZSSWkmpxVBKa621GlMrNYVQUgultBZKaa21VmtqLbZQQmuhpBZLKjG1"
    "FmNtrcUYSmmtpBJbKanFFluNrbVYU0s1lpJibK3V2EotOdZaa0ot1tJSjK21mFtMucVYaw0ltBZKaa2U0lpKrcXWWq2hlNZK"
    "KrGVklpsrdXYWow1lNJiKSm1kEpsrbVYW2w1ppZibLHVWFKLMcZYc0u11ZRai621WEsrNcYYa2415VIAAMCAAwBAgAlloNCQ"
    "lQBAFAAAYAxjjEFoFHLMOSmNUs45JyVzDkIIKWXOQQghpc45CKW01DkHoZSUQikppRRbKCWl1losAACgwAEAIMAGTYnFAQoN"
    "WQkARAEAIMYoxRiExiClGIPQGKMUYxAqpRhzDkKlFGPOQcgYc85BKRljzkEnJYQQQimlhBBCKKWUAgAAChwAAAJs0JRYHKDQ"
    "kBUBQBQAAGAMYgwxhiB0UjopEYRMSielkRJaCylllkqKJcbMWomtxNhICa2F1jJrJcbSYkatxFhiKgAA7MABAOzAQig0ZCUA"
    "kAcAQBijFGPOOWcQYsw5CCE0CDHmHIQQKsaccw5CCBVjzjkHIYTOOecghBBC55xzEEIIoYMQQgillNJBCCGEUkrpIIQQQiml"
    "dBBCCKGUUgoAACpwAAAIsFFkc4KRoEJDVgIAeQAAgDFKOSclpUYpxiCkFFujFGMQUmqtYgxCSq3FWDEGIaXWYuwgpNRajLV2"
    "EFJqLcZaQ0qtxVhrziGl1mKsNdfUWoy15tx7ai3GWnPOuQAA3AUHALADG0U2JxgJKjRkJQCQBwBAIKQUY4w5h5RijDHnnENK"
    "McaYc84pxhhzzjnnFGOMOeecc4wx55xzzjnGmHPOOeecc84556CDkDnnnHPQQeicc845CCF0zjnnHIQQCgAAKnAAAAiwUWRz"
    "gpGgQkNWAgDhAACAMZRSSimllFJKqKOUUkoppZRSAiGllFJKKaWUUkoppZRSSimllFJKKaWUUkoppZRSSimllFJKKaWUUkop"
    "pZRSSimllFJKKaWUUkoppZRSSimllFJKKaWUUkoppZRSSimllFJKKaWUUkoppZRSSimllFJKKaWUUkoppZRSSimVUkoppZRS"
    "SimllFJKKaUAIN8KBwD/BxtnWEk6KxwNLjRkJQAQDgAAGMMYhIw5JyWlhjEIpXROSkklNYxBKKVzElJKKYPQWmqlpNJSShmE"
    "lGILIZWUWgqltFZrKam1lFIoKcUaS0qppdYy5ySkklpLrbaYOQelpNZaaq3FEEJKsbXWUmuxdVJSSa211lptLaSUWmstxtZi"
    "bCWlllprqcXWWkyptRZbSy3G1mJLrcXYYosxxhoLAOBucACASLBxhpWks8LR4EJDVgIAIQEABDJKOeecgxBCCCFSijHnoIMQ"
    "QgghREox5pyDEEIIIYSMMecghBBCCKGUkDHmHIQQQgghhFI65yCEUEoJpZRSSucchBBCCKWUUkoJIYQQQiillFJKKSGEEEop"
    "pZRSSiklhBBCKKWUUkoppYQQQiillFJKKaWUEEIopZRSSimllBJCCKGUUkoppZRSQgillFJKKaWUUkooIYRSSimllFJKCSWU"
    "UkoppZRSSikhlFJKKaWUUkoppQAAgAMHAIAAI+gko8oibDThwgMQAAAAAgACTACBAYKCUQgChBEIAAAAAAAIAPgAAEgKgIiI"
    "aOYMDhASFBYYGhweICIkAAAAAAAAAAAAAAAABE9nZ1MABCADAAAAAAAApzwD3AIAAADPmOqtBQEBAQEBAAAAAAA="
)
OPUS_B64 = (
    "T2dnUwACAAAAAAAAAABPI2JkAAAAAD+BdXYBE09wdXNIZWFkAQE4AUAfAAAAAABPZ2dTAAAAAAAAAAAAAE8jYmQBAAAAswn0"
    "+AE+T3B1c1RhZ3MNAAAATGF2ZjYzLjE2LjEwMAEAAAAdAAAAZW5jb2Rlcj1MYXZjNjMuMjQuMTAwIGxpYm9wdXNPZ2dTAAT4"
    "EwAAAAAAAE8jYmQCAAAAXPuUTQYDAwMDAwOY//6Y//6Y//6Y//6Y//6Y//4="
)


# ---- ronda de correcciones --------------------------------------------------------------------------------------------------
def test_sobrescribir_aborta_si_el_original_cambia_durante_la_edicion(env, monkeypatch):
    host, lib = env
    aid, p = pieza(host, lib)
    real = metadatos._verificar

    def y_cambia(*a, **k):
        real(*a, **k)
        p.write_bytes(p.read_bytes() + b"\x00")             # otro proceso toca el original a mitad
    monkeypatch.setattr(metadatos, "_verificar", y_cambia)
    cambiado = None
    with pytest.raises(ValueError, match="cambió mientras se editaba"):
        guardar(host, aid, modo="sobrescribir", confirmar=True)
    assert not list(p.parent.glob("*.lrtmp")) and p.read_bytes().endswith(b"\x00") and sha(p) != cambiado


def test_temporales_con_sufijo_unico(tmp_path):
    a = metadatos._temporal(tmp_path / "x.mp3")
    assert a != metadatos._temporal(tmp_path / "x.mp3") and a.name.endswith(".lrtmp")


def test_registro_que_falla_se_informa(env, monkeypatch):
    host, lib = env
    aid, p = pieza(host, lib)
    monkeypatch.setattr(metadatos, "_registro", lambda *a: False)
    out = guardar(host, aid, modo="sobrescribir", confirmar=True)
    assert "registro" in out["aviso"] and metadatos.leer(p)["titulo"] == "Otra canción"


@pytest.mark.parametrize("fmt", ["ogg", "opus"])
def test_read_cover_ogg_y_opus(tmp_path, fmt):
    from leonradio_core import meta
    p = hacer(tmp_path, fmt, **TAGS)
    metadatos._escribir(p, ".ogg", {}, {"accion": "nueva", "datos": jpeg(), "mime": "image/jpeg"})
    assert meta.read_cover(p) == (jpeg(), "image/jpeg")


def test_http_cover_mime_por_magic_bytes(web):
    c, aid, p, _t = web
    r = post(c, asset_id=aid, campos={}, caratula={"accion": "nueva", "datos_b64": b64(png())})
    nid = r.json()["result"]["asset_id"]
    g = c.get(f"/api/cover/{nid}")
    assert g.status_code == 200 and g.headers["content-type"] == "image/png" and g.content == png()
    # una «carátula» que no es imagen, aunque el archivo la declare image/jpeg, no se sirve
    from mutagen.id3 import APIC, ID3
    copia = p.with_name("tema (editado).mp3")
    t = ID3(copia)
    t.delall("APIC")
    t.add(APIC(encoding=0, mime="image/jpeg", type=3, desc="", data=b"<script>alert(1)</script>"))
    t.save(copia)
    assert c.get(f"/api/cover/{nid}").status_code == 404


def test_panel_pieza_ya_no_disponible(env):
    host, lib = env
    aid, _p = pieza(host, lib)
    host.run_command("meta.elegir", {"asset_id": aid})
    host.db.execute("UPDATE assets SET status = 'retired' WHERE id = ?", (aid,))
    host.db.commit()
    nodos = list(_nodos(host.draw_editor("programacion.metadatos")))
    assert any(n["t"] == "label" and n["text"] == "Esta pieza ya no está disponible." for n in nodos)
    assert any(n["t"] == "button" and n["label"] == "← Volver a la lista" for n in nodos)


def test_lista_con_miniatura_y_archivos_ilegibles(env):
    host, lib = env
    aid, p = pieza(host, lib)
    c = p.with_name(guardar(host, aid, {}, {"accion": "nueva", "datos_b64": b64(jpeg())})["archivo"])
    roto = lib / "roto.mp3"
    roto.write_bytes(b"no es audio")
    host.db.execute("INSERT INTO assets (path, kind, title) VALUES (?, 'music', 'Zeta rota')", (str(roto),))
    host.db.execute("INSERT INTO assets (path, kind, title) VALUES ('demo://x', 'music', 'Demo')")
    host.db.commit()
    lista = next(n for n in _nodos(host.draw_editor("programacion.metadatos")) if n["t"] == "custom")["props"]
    por_titulo = {f["titulo"]: f for f in lista["filas"]}
    con = [f for f in lista["filas"] if f["tiene_caratula"]]
    assert len(con) == 1 and con[0]["v"] == c.stat().st_mtime_ns and con[0]["titulo"] == "Canción de prueba"
    assert por_titulo["Zeta rota"]["genero"] == "" and por_titulo["Zeta rota"]["tiene_caratula"] is False
    assert "demo://" not in json.dumps(lista) and str(lib) not in json.dumps(lista)
