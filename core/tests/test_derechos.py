"""A3a: base interna de derechos (núcleo, sin pantallas). Todo con datos INVENTADOS, `:memory:` y `tmp_path`.

Los ISRC son de la forma `QZXX126000NN` (código de país `QZ`: no corresponde a ningún país). Los audios de prueba salen de
`test_metadatos` (mp3/flac/m4a/ogg/opus mínimos armados en memoria).
"""

import sqlite3
import time
from datetime import datetime, timezone

import mutagen
import pytest
from test_metadatos import EXT, FORMATOS, audio_bytes

from leonradio_core import backup, db, estaciones, library, playlog, sdk
from leonradio_core.estaciones.programacion import derechos, metadatos

ISRC = "QZXX12600001"


# ---- utilidades ------------------------------------------------------------------------------------------------------------
def etiquetar(p, fmt, composer=None, isrc=None, label=None, publisher=None):
    """Escribe etiquetas de derechos con mutagen «crudo» (no easy), como lo harían Picard o Mp3tag."""
    if fmt == "mp3":
        from mutagen.id3 import ID3, TCOM, TPUB, TSRC, TXXX
        t = ID3()
        if composer:
            t.add(TCOM(encoding=3, text=composer))
        if isrc:
            t.add(TSRC(encoding=3, text=isrc))
        if label:
            t.add(TPUB(encoding=3, text=label))
        if publisher:
            t.add(TXXX(encoding=3, desc="PUBLISHER", text=publisher))
        t.save(p)
        return
    f = mutagen.File(p)
    if f.tags is None:
        f.add_tags()
    if fmt == "m4a":
        from mutagen.mp4 import MP4FreeForm
        libre = lambda v: [MP4FreeForm(v.encode())]          # noqa: E731
        if composer:
            f.tags["\xa9wrt"] = [composer]
        if isrc:
            f.tags["----:com.apple.iTunes:ISRC"] = libre(isrc)
        if label:
            f.tags["----:com.apple.iTunes:LABEL"] = libre(label)
        if publisher:
            f.tags["----:com.apple.iTunes:PUBLISHER"] = libre(publisher)
    else:
        for k, v in (("composer", composer), ("isrc", isrc), ("label", label), ("publisher", publisher)):
            if v:
                f.tags[k] = [v]
    f.save()


def archivo(carpeta, fmt, nombre="tema", **tags):
    carpeta.mkdir(parents=True, exist_ok=True)
    p = carpeta / f"{nombre}{EXT[fmt]}"
    p.write_bytes(audio_bytes(fmt))
    if tags:
        etiquetar(p, fmt, **tags)
    return p


def ctx_de(host):
    return sdk.Context(host, "programacion", frozenset(sdk.PERMISSIONS))


@pytest.fixture
def env(tmp_path):
    lib = tmp_path / "Biblioteca"
    lib.mkdir()
    host = sdk.Host(":memory:")
    host.library_dir = str(lib)
    host.home = tmp_path / "home"
    estaciones.register_all(host)
    assert "derechos.guardar" in host.commands
    yield host, lib
    host.db.close()


def fila(host, asset_id):
    return dict(host.db.execute("SELECT * FROM assets WHERE id = ?", (asset_id,)).fetchone())


def nueva(host, titulo="Tema", kind="music", status="active", **cols):
    cur = host.db.execute(
        f"INSERT INTO assets (path, kind, title, status{''.join(', ' + c for c in cols)}) VALUES (?,?,?,?{',?' * len(cols)})",
        (f"x/{titulo}.mp3", kind, titulo, status, *cols.values()))
    host.db.commit()
    return cur.lastrowid


# ---- 1. validar ------------------------------------------------------------------------------------------------------------
def test_validar_normaliza_isrc_y_recorta():
    out = derechos.validar({"isrc": " qz-xx1-26-00001 ", "label": "  Sello Uno  ", "composer": "", "rights_notes": "a\nb"})
    assert out == {"isrc": ISRC, "label": "Sello Uno", "composer": "", "rights_notes": "a\nb"}
    assert derechos.validar({"isrc": ""}) == {"isrc": ""}
    assert derechos.validar({"isrc": None}) == {"isrc": ""}


@pytest.mark.parametrize("campos", [
    {"isrc": "QZXX1260000"}, {"isrc": "QZXX126000011"}, {"isrc": "1ZXX12600001"}, {"isrc": "QZXX1260000A"},
    {"nada": "x"}, {"label": "x" * 201}, {"rights_notes": "x" * 2001}, {"label": 5}, {"label": ["a"]}, {"label": True},
    {"label": "a\x00b"}, {"composer": "a\nb"}, {"rights_notes": "a\x07b"}, "texto", None, [],
])
def test_validar_rechaza(campos):
    with pytest.raises(ValueError):
        derechos.validar(campos)


def test_validar_limites_exactos():
    assert len(derechos.validar({"label": "x" * 200})["label"]) == 200
    assert len(derechos.validar({"rights_notes": "x" * 2000})["rights_notes"]) == 2000


# ---- 2. migración 21 -------------------------------------------------------------------------------------------------------
def base_v20(path):
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    for fn in db.MIGRATIONS[:20]:
        fn(conn)
    conn.execute("PRAGMA user_version = 20")
    conn.execute("INSERT INTO assets (id, path, kind, title, artist, composer, isrc) VALUES (7, 'a.mp3', 'music', 'Tema Uno', 'Artista Uno', 'Comp Uno', ?)",
                 (ISRC,))
    conn.execute("INSERT INTO assets (id, path, kind, title) VALUES (8, 'b.mp3', 'jingle', 'Jingle Dos')")
    conn.execute("INSERT INTO playlog (station, started_at, asset_id, kind, title, composer, source, output, status, file_type) "
                 "VALUES ('RRC', '2026-01-01T10:00:00Z', 7, 'music', 'Tema Uno', 'Comp Uno', 'auto', 'all', 'completed', 'audio')")
    conn.commit()
    return conn


def test_migracion21_desde_v20_conserva_todo(tmp_path):
    base_v20(tmp_path / "v20.db").close()
    antes = sqlite3.connect(str(tmp_path / "v20.db"))
    a_assets = antes.execute("SELECT id, title, artist, composer, isrc FROM assets ORDER BY id").fetchall()
    a_log = antes.execute("SELECT id, title, composer FROM playlog").fetchall()
    antes.close()
    conn = db.connect(tmp_path / "v20.db")
    assert db.version(conn) == len(db.MIGRATIONS) >= 21
    assert [tuple(r) for r in conn.execute("SELECT id, title, artist, composer, isrc FROM assets ORDER BY id")] == a_assets
    assert [tuple(r) for r in conn.execute("SELECT id, title, composer FROM playlog")] == a_log
    assert {"label", "rights_notes"} <= {r["name"] for r in conn.execute("PRAGMA table_info(assets)")}
    assert "label" in {r["name"] for r in conn.execute("PRAGMA table_info(playlog)")}
    assert conn.execute("SELECT label, rights_notes FROM assets WHERE id = 7").fetchone()[:] == (None, None)
    assert conn.execute("SELECT label FROM playlog").fetchone()[0] is None            # el pasado no se inventa
    conn.close()


def test_migracion21_es_idempotente(tmp_path):
    conn = db.connect(tmp_path / "x.db")
    nueva_pieza = conn.execute("INSERT INTO assets (path, kind, title, label) VALUES ('p.mp3', 'music', 'T', 'Sello')").lastrowid
    conn.commit()
    from leonradio_core.estaciones.programacion import migraciones
    migraciones.m21_derechos(conn)
    migraciones.m21_derechos(conn)
    assert conn.execute("SELECT label FROM assets WHERE id = ?", (nueva_pieza,)).fetchone()[0] == "Sello"
    conn.close()


def test_migracion21_hace_copia_previa(tmp_path):
    base_v20(tmp_path / "v20.db").close()
    copia = backup.make_backup(tmp_path / "v20.db")
    assert copia is not None and copia.parent.name == "copias"
    viejo = sqlite3.connect(str(copia))
    assert db.version(viejo) == 20
    viejo.close()


# ---- 3. record_play --------------------------------------------------------------------------------------------------------
def test_record_play_copia_los_derechos_y_el_historial_no_cambia(env):
    host, _ = env
    a = nueva(host, label="Sello Uno", composer="Comp Uno", publisher="Edit Uno", isrc=ISRC)
    rid = host.record_play(asset_id=a)
    host.db.execute("UPDATE assets SET label = 'Sello Dos', composer = 'Comp Dos', publisher = NULL, isrc = NULL WHERE id = ?", (a,))
    host.db.commit()
    r = host.db.execute("SELECT label, composer, publisher, isrc FROM playlog WHERE id = ?", (rid,)).fetchone()
    assert tuple(r) == ("Sello Uno", "Comp Uno", "Edit Uno", ISRC)
    r2 = host.db.execute("SELECT label FROM playlog WHERE id = ?", (host.record_play(asset_id=a),)).fetchone()
    assert r2[0] == "Sello Dos"


def test_record_play_override_sin_asset_y_columna_en_csv(env, tmp_path):
    host, _ = env
    rid = host.record_play(kind="music", title="Sin pieza", label="Sello Libre", composer="Comp")
    assert host.db.execute("SELECT label, composer FROM playlog WHERE id = ?", (rid,)).fetchone()[:] == ("Sello Libre", "Comp")
    assert host.db.execute("SELECT label FROM playlog WHERE id = ?", (host.record_play(kind="jingle", title="J"),)).fetchone()[0] is None
    dest = tmp_path / "r.csv"
    assert playlog.export_csv(host.db, dest, "2000-01-01", "2999-01-01") == 2
    cab = dest.read_text(encoding="utf-8-sig").splitlines()[0].split(",")
    assert "label" in cab and cab.index("isrc") + 1 == cab.index("label")


# ---- 4. etiquetas del archivo ----------------------------------------------------------------------------------------------
@pytest.mark.parametrize("fmt", FORMATOS)
def test_rights_from_tags_por_formato(tmp_path, fmt):
    p = archivo(tmp_path, fmt, composer="Comp Uno", isrc="qz-xx1-26-00001", label="Sello Uno", publisher="Edit Uno")
    assert library.rights_from_tags(p) == {"composer": "Comp Uno", "isrc": ISRC, "label": "Sello Uno", "publisher": "Edit Uno"}


@pytest.mark.parametrize("fmt", FORMATOS)
def test_rights_from_tags_sin_etiquetas_o_archivo_roto(tmp_path, fmt):
    vacio = {"composer": None, "isrc": None, "label": None, "publisher": None}
    assert library.rights_from_tags(archivo(tmp_path, fmt)) == vacio
    roto = tmp_path / "roto.mp3"
    roto.write_bytes(b"no es audio")
    assert library.rights_from_tags(roto) == vacio
    assert library.rights_from_tags(tmp_path / "no_existe.mp3") == vacio


def test_rights_from_tags_limpia_y_descarta_isrc_malo(tmp_path):
    p = archivo(tmp_path, "flac", composer="Comp\x00 Uno " + "z" * 300, isrc="no-es-un-isrc")
    r = library.rights_from_tags(p)
    assert "\x00" not in r["composer"] and len(r["composer"]) == 200 and r["isrc"] is None


def test_tpub_es_sello_y_la_editorial_solo_sale_de_txxx(tmp_path):
    p = archivo(tmp_path, "mp3", label="Solo TPUB")
    assert library.rights_from_tags(p)["label"] == "Solo TPUB" and library.rights_from_tags(p)["publisher"] is None


def test_scan_llena_derechos_de_archivos_nuevos(env):
    host, lib = env
    for fmt in FORMATOS:
        archivo(lib / "Música" / "80s", fmt, nombre=f"t_{fmt}", composer="Comp", isrc=ISRC, label="Sello", publisher="Edit")
    res = library.scan(host.db, lib)
    assert res["added"] == 5
    filas = host.db.execute("SELECT composer, isrc, label, publisher FROM assets WHERE status = 'active'").fetchall()
    assert filas and all(tuple(f) == ("Comp", ISRC, "Sello", "Edit") for f in filas)


def test_scan_solo_rellena_vacios_y_no_relee_lo_que_no_cambio(env):
    host, lib = env
    p = archivo(lib / "Música" / "80s", "mp3", composer="Comp Archivo", isrc=ISRC)
    library.scan(host.db, lib)
    aid = host.db.execute("SELECT id FROM assets").fetchone()[0]
    host.db.execute("UPDATE assets SET composer = 'Comp Manual', label = NULL WHERE id = ?", (aid,))
    host.db.commit()
    assert library.scan(host.db, lib)["unchanged"] == 1                      # sin cambios: ni se relee
    assert fila(host, aid)["composer"] == "Comp Manual"
    etiquetar(p, "mp3", composer="Comp Cambiado", isrc="QZXX12600002", label="Sello Nuevo", publisher="Edit Nueva")   # el archivo cambia
    time.sleep(0.01)
    p.write_bytes(p.read_bytes() + b"\x00" * 3)                                                                        # y cambia de tamaño
    r = library.scan(host.db, lib)
    assert r["updated"] == 1 and r["unchanged"] == 0
    f = fila(host, aid)
    assert (f["id"], f["composer"], f["isrc"]) == (aid, "Comp Manual", ISRC)    # lo cargado no se pisa
    assert (f["label"], f["publisher"]) == ("Sello Nuevo", "Edit Nueva")          # lo vacío sí se rellena
    assert library.scan(host.db, lib)["unchanged"] == 1


def test_reescaneo_sin_cambios_no_toca_ids_ni_textos(env):
    host, lib = env
    archivo(lib / "Música" / "80s", "flac", nombre="a - Artista", composer="C")
    archivo(lib / "Música" / "90s", "ogg", nombre="b - Artista", label="S")
    library.scan(host.db, lib)
    antes = [tuple(r) for r in host.db.execute("SELECT * FROM assets ORDER BY id")]
    r = library.scan(host.db, lib)
    assert r["unchanged"] == 2 and r["updated"] == 0 and r["added"] == 0
    assert [tuple(x) for x in host.db.execute("SELECT * FROM assets ORDER BY id")] == antes


def test_add_y_refresh_rellenan_vacios(env):
    host, lib = env
    p = archivo(lib, "mp3", composer="Comp A", label="Sello A")
    aid = library.add_file(host.db, p)
    assert (fila(host, aid)["composer"], fila(host, aid)["label"]) == ("Comp A", "Sello A")
    host.db.execute("UPDATE assets SET composer = NULL, label = 'Manual' WHERE id = ?", (aid,))
    host.db.commit()
    etiquetar(p, "mp3", composer="Comp B", label="Sello B", isrc=ISRC)
    library.refresh_asset(host.db, aid)
    f = fila(host, aid)
    assert (f["composer"], f["label"], f["isrc"]) == ("Comp B", "Manual", ISRC)


# ---- 5. guardar y guardar_lote ---------------------------------------------------------------------------------------------
def cmd(host, nombre, **args):
    return host.run_command(nombre, args)


def test_guardar_una_pieza(env):
    host, _ = env
    a = nueva(host, label="Vieja")
    assert cmd(host, "derechos.guardar", asset_id=a, campos={"label": "Sello Nuevo", "isrc": "qzxx12600001"}) == {"actualizadas": 1}
    f = fila(host, a)
    assert (f["label"], f["isrc"], f["composer"]) == ("Sello Nuevo", ISRC, None)
    cmd(host, "derechos.guardar", asset_id=a, campos={"label": ""})                  # vacío = vaciar (una pieza)
    assert fila(host, a)["label"] is None
    assert host.state["programacion.derechos_ver"] == 2


@pytest.mark.parametrize("args", [
    {"asset_id": 999, "campos": {"label": "X"}}, {"asset_id": True, "campos": {"label": "X"}}, {"asset_id": "1", "campos": {"label": "X"}},
    {"asset_id": 1, "campos": {}}, {"asset_id": 1, "campos": {"isrc": "mal"}}, {"asset_id": 1, "campos": {"path": "x"}},
])
def test_guardar_rechaza(env, args):
    host, _ = env
    nueva(host)
    with pytest.raises(ValueError):
        cmd(host, "derechos.guardar", **args)


def test_guardar_no_toca_piezas_no_activas(env):
    host, _ = env
    a = nueva(host, status="retired")
    with pytest.raises(ValueError):
        cmd(host, "derechos.guardar", asset_id=a, campos={"label": "X"})
    assert fila(host, a)["label"] is None


def test_lote_vacio_no_toca_y_vaciar_es_explicito(env):
    host, _ = env
    a, b, c = (nueva(host, t, label="Sello Viejo", composer="Comp") for t in ("A", "B", "C"))
    arch = nueva(host, "Arch", status="retired", label="Sello Viejo")
    inexistente = 99999
    r = cmd(host, "derechos.guardar_lote", ids=[a, b, arch, inexistente], campos={"label": "", "publisher": "Edit Nueva"})
    assert r == {"actualizadas": 2}                                                   # el archivado y el inexistente no cuentan
    assert (fila(host, a)["label"], fila(host, a)["publisher"]) == ("Sello Viejo", "Edit Nueva")   # label vacío = no tocar
    assert fila(host, c)["publisher"] is None and fila(host, arch)["publisher"] is None
    cmd(host, "derechos.guardar_lote", ids=[a], campos={}, vaciar=["label"])
    assert fila(host, a)["label"] is None and fila(host, b)["label"] == "Sello Viejo"
    with pytest.raises(ValueError, match="a la vez"):
        cmd(host, "derechos.guardar_lote", ids=[a], campos={"label": "X"}, vaciar=["label"])


@pytest.mark.parametrize("args", [
    {"ids": [], "campos": {"label": "X"}}, {"ids": list(range(1, 502)), "campos": {"label": "X"}},
    {"ids": [True], "campos": {"label": "X"}}, {"ids": ["1"], "campos": {"label": "X"}}, {"ids": 1, "campos": {"label": "X"}},
    {"ids": [1], "campos": {}}, {"ids": [1], "campos": {"isrc": "mal"}}, {"ids": [1], "campos": {}, "vaciar": ["path"]},
    {"ids": [1], "campos": {"label": ""}},
])
def test_lote_rechaza(env, args):
    host, _ = env
    nueva(host)
    with pytest.raises(ValueError):
        cmd(host, "derechos.guardar_lote", **args)


def test_lote_de_500_es_atomico_y_acepta_el_tope(env):
    host, _ = env
    ids = [nueva(host, f"T{i}") for i in range(500)]
    assert cmd(host, "derechos.guardar_lote", ids=ids, campos={"label": "Sello Album"}) == {"actualizadas": 500}
    assert host.db.execute("SELECT COUNT(*) FROM assets WHERE label = 'Sello Album'").fetchone()[0] == 500


def test_guardar_no_toca_archivos(env):
    host, lib = env
    p = archivo(lib / "Música" / "80s", "mp3", composer="Comp")
    library.scan(host.db, lib)
    antes = p.read_bytes()
    aid = host.db.execute("SELECT id FROM assets").fetchone()[0]
    cmd(host, "derechos.guardar", asset_id=aid, campos={"label": "Solo en la base"})
    assert p.read_bytes() == antes


def test_riesgos(env):
    host, _ = env
    for n in ("derechos.guardar", "derechos.guardar_lote", "derechos.rellenar_desde_etiquetas", "derechos.cancelar_relleno"):
        assert host.command_risk[n] == "datos"
    assert host.command_risk["derechos.completitud"] == "normal"


# ---- 6. relleno retroactivo ------------------------------------------------------------------------------------------------
def biblioteca_sin_derechos(host, lib, n=3):
    """n piezas escaneadas SIN etiquetas de derechos; después los archivos las reciben (como las bases de antes de A3)."""
    ps = [archivo(lib / "Música" / "80s", "mp3", nombre=f"t{i} - Artista") for i in range(n)]
    for i, p in enumerate(ps):                      # contenido distinto: el escáner marca «duplicada» a la de hash repetido
        p.write_bytes(p.read_bytes() + bytes([i + 1]) * 4)
    library.scan(host.db, lib)
    for p in ps:
        etiquetar(p, "mp3", composer="Comp Archivo", isrc=ISRC, label="Sello Archivo")
    return ps


def test_rellenar_dry_run_no_escribe(env):
    host, lib = env
    biblioteca_sin_derechos(host, lib)
    antes = [tuple(r) for r in host.db.execute("SELECT * FROM assets ORDER BY id")]
    res = derechos.rellenar(host, ctx_de(host), dry_run=True)
    assert (res["revisadas"], res["rellenadas"], res["cancelado"]) == (3, 3, False)
    assert res["campos"] == {"label": 3, "composer": 3, "publisher": 0, "isrc": 3}
    assert [tuple(r) for r in host.db.execute("SELECT * FROM assets ORDER BY id")] == antes


def test_rellenar_escribe_solo_vacios_y_conserva_ids_y_titulos(env):
    host, lib = env
    biblioteca_sin_derechos(host, lib)
    ids_titulos = host.db.execute("SELECT id, title, artist FROM assets ORDER BY id").fetchall()
    primero = ids_titulos[0]["id"]
    host.db.execute("UPDATE assets SET composer = 'Comp Manual' WHERE id = ?", (primero,))
    host.db.commit()
    res = derechos.rellenar(host, ctx_de(host), dry_run=False)
    assert res["rellenadas"] == 3
    assert fila(host, primero)["composer"] == "Comp Manual"
    assert fila(host, primero)["label"] == "Sello Archivo"
    assert host.db.execute("SELECT COUNT(*) FROM assets WHERE composer = 'Comp Archivo'").fetchone()[0] == 2
    assert host.db.execute("SELECT id, title, artist FROM assets ORDER BY id").fetchall() == ids_titulos
    assert derechos.rellenar(host, ctx_de(host), dry_run=False)["rellenadas"] == 0        # idempotente (publisher sigue vacío)


def test_rellenar_cancelacion_y_progreso(env):
    host, lib = env
    biblioteca_sin_derechos(host, lib, 4)

    class Cancela:                                    # cancela a la tercera consulta (antes de la pieza 3)
        n = 0

        def is_set(self):
            self.n += 1
            return self.n > 2
    vistos = []
    res = derechos.rellenar(host, ctx_de(host), dry_run=False, cancel=Cancela(), progreso=lambda h, t, r: vistos.append((h, t)))
    assert res["cancelado"] and res["revisadas"] == 2 and res["rellenadas"] == 2
    assert host.db.execute("SELECT COUNT(*) FROM assets WHERE label = 'Sello Archivo'").fetchone()[0] == 2
    res = derechos.rellenar(host, ctx_de(host), dry_run=False, progreso=lambda h, t, r: vistos.append((h, t)))   # reanuda: solo faltan 2
    assert (res["revisadas"], res["rellenadas"], res["cancelado"]) == (4, 2, False)
    assert vistos[-1] == (res["revisadas"], res["revisadas"])


def test_rellenar_omite_archivos_fuera_de_las_carpetas_o_inexistentes(env):
    host, lib = env
    nueva(host, "Fantasma")                                    # su ruta (x/Fantasma.mp3) no existe
    res = derechos.rellenar(host, ctx_de(host), dry_run=False)
    assert (res["revisadas"], res["rellenadas"], res["omitidas"]) == (1, 0, 1)


def test_comando_rellenar_en_segundo_plano(env):
    host, lib = env
    biblioteca_sin_derechos(host, lib)
    assert cmd(host, "derechos.rellenar_desde_etiquetas", dry_run=True) == {"iniciado": True, "dry_run": True}
    host._derechos_job["hilo"].join(10)
    est = host.state["programacion.derechos_relleno"]
    assert est["corriendo"] is False and est["rellenadas"] == 3 and est["dry_run"] is True
    assert host.db.execute("SELECT COUNT(*) FROM assets WHERE label IS NOT NULL").fetchone()[0] == 0
    cmd(host, "derechos.rellenar_desde_etiquetas", dry_run=False)
    host._derechos_job["hilo"].join(10)
    assert host.db.execute("SELECT COUNT(*) FROM assets WHERE label = 'Sello Archivo'").fetchone()[0] == 3
    assert cmd(host, "derechos.cancelar_relleno") == {"cancelado": False}
    with pytest.raises(ValueError):
        cmd(host, "derechos.rellenar_desde_etiquetas", dry_run="si")


# ---- 7. copia de A11 -------------------------------------------------------------------------------------------------------
def test_guardar_como_copia_hereda_los_derechos_de_la_base(env):
    host, lib = env
    archivo(lib / "Música" / "80s", "mp3", nombre="orig - Artista")
    library.scan(host.db, lib)
    aid = host.db.execute("SELECT id FROM assets").fetchone()[0]
    cmd(host, "derechos.guardar", asset_id=aid, campos={"label": "Sello Uno", "composer": "Comp Uno", "publisher": "Edit Uno",
                                                        "isrc": ISRC, "rights_notes": "Licencia anual"})
    out = host.run_command("meta.guardar", {"asset_id": aid, "campos": {"titulo": "Otro título"}, "modo": "copia"})
    f = fila(host, out["asset_id"])
    assert out["asset_id"] != aid
    assert (f["label"], f["composer"], f["publisher"], f["isrc"], f["rights_notes"]) == \
        ("Sello Uno", "Comp Uno", "Edit Uno", ISRC, "Licencia anual")


# ---- 8. entidad pieza ------------------------------------------------------------------------------------------------------
def test_entidad_pieza_expone_derechos_sin_path_ni_sha(env):
    host, _ = env
    a = nueva(host, label="Sello Uno", composer="C", publisher="E", isrc=ISRC, rights_notes="n")
    host.db.execute("UPDATE assets SET sha256 = 'abc123secreto' WHERE id = ?", (a,))
    host.db.commit()
    item = host.entities.get("pieza", a)
    assert {"label", "composer", "publisher", "isrc", "rights_notes"} <= set(item)
    assert item["label"] == "Sello Uno" and item["rights_notes"] == "n"
    assert "path" not in item and "sha256" not in item and "abc123secreto" not in str(item)
    nombres = {f.name for f in host.entities.get_entity("pieza").fields}
    assert not ({"path", "sha256"} & nombres)


# ---- 9. completitud --------------------------------------------------------------------------------------------------------
def emitir(host, asset_id, cuando, **kw):
    return playlog.record_play(host.db, station="RRC", asset_id=asset_id, started_at=cuando, **kw)


@pytest.fixture
def datos(env):
    host, _ = env
    a1 = nueva(host, "Uno", label="Sello Uno", composer="Comp Uno", isrc=ISRC)
    a2 = nueva(host, "Dos")
    a3 = nueva(host, "Tres", label="S", composer="C", publisher="E", isrc="QZXX12600003")
    nueva(host, "Jingle", kind="jingle", label="Sello Jingle")
    nueva(host, "Repetida", status="duplicate", label="Sello Dup")
    for cuando in ("2026-03-01T05:00:00.000000Z",     # 00:00 del 1 de marzo en Bogotá: entra
                   "2026-04-01T04:30:00.000000Z",     # 23:30 del 31 de marzo en Bogotá (UTC ya es abril): entra
                   "2026-04-01T04:59:59Z"):           # 23:59:59 del 31: entra (formato sin fracción)
        emitir(host, a1, cuando)
    emitir(host, a1, "2026-04-01T05:00:00.000000Z")   # 00:00 del 1 de abril en Bogotá: no entra
    emitir(host, a1, "2026-03-01T04:59:59.999999Z")   # 23:59:59 del 28 de febrero: no entra
    emitir(host, a2, "2026-03-10T12:00:00.000000Z")
    emitir(host, a2, "2026-03-11T12:00:00.000000Z")
    emitir(host, a2, "2026-03-12T12:00:00.000000Z", status="skipped")
    emitir(host, a3, "2026-03-15T12:00:00.000000Z")
    emitir(host, a3, "2026-03-16T12:00:00.000000Z", file_type="other")
    emitir(host, nueva(host, "Jingle2", kind="jingle"), "2026-03-17T12:00:00.000000Z")
    return host, (a1, a2, a3)


def test_completitud_cifras_exactas(datos):
    host, (a1, a2, a3) = datos
    host.db.execute("UPDATE assets SET label = NULL WHERE id = ?", (a1,))       # se corrige DESPUÉS de emitir: el historial no cambia
    host.db.commit()
    r = host.run_command("derechos.completitud", {"mes": "2026-03"})
    assert r["biblioteca"]["total"] == 3                                        # solo música activa (no jingles ni duplicadas)
    assert r["biblioteca"]["campos"] == {"label": 1, "composer": 2, "publisher": 1, "isrc": 2}
    assert r["biblioteca"]["pct"] == {"label": 33.3, "composer": 66.7, "publisher": 33.3, "isrc": 66.7}
    m = r["mes"]
    assert (m["periodo"], m["sonadas"], m["obras"]) == ("2026-03", 6, 3)
    assert m["campos"] == {"label": 4, "composer": 4, "publisher": 1, "isrc": 4}   # lo copiado al emitir (a1 sí tenía sello entonces)
    assert m["pct"] == {"label": 66.7, "composer": 66.7, "publisher": 16.7, "isrc": 66.7}
    assert [(f["id"], f["sonadas"], f["faltan"]) for f in r["faltantes"]] == [
        (a1, 3, ["label", "publisher"]), (a2, 2, ["label", "composer", "publisher", "isrc"])]
    assert r["faltantes"][0]["titulo"] == "Uno"


def test_completitud_otros_meses(datos):
    host, _ = datos
    abril = host.run_command("derechos.completitud", {"mes": "2026-04"})["mes"]
    assert (abril["sonadas"], abril["obras"]) == (1, 1)                         # la de las 00:00 del 1 de abril en Bogotá
    feb = host.run_command("derechos.completitud", {"mes": "2026-02"})["mes"]
    assert feb["sonadas"] == 1
    dic = host.run_command("derechos.completitud", {"mes": "2026-12"})
    assert dic["mes"]["sonadas"] == 0 and dic["faltantes"] == []


def test_completitud_vacia_sin_division_por_cero(env):
    host, _ = env
    r = host.run_command("derechos.completitud", {})
    assert r["biblioteca"] == {"total": 0, "campos": dict.fromkeys(derechos.COMPLETABLES, 0),
                               "pct": dict.fromkeys(derechos.COMPLETABLES, 0.0)}
    assert r["mes"]["sonadas"] == 0 and set(r["mes"]["pct"].values()) == {0.0} and r["faltantes"] == []
    assert len(r["mes"]["periodo"]) == 7


@pytest.mark.parametrize("mes", ["2026-13", "2026-00", "26-03", "2026-3", "x", 5, "1999-12", "2026-03-01"])
def test_completitud_mes_invalido(env, mes):
    host, _ = env
    with pytest.raises(ValueError):
        host.run_command("derechos.completitud", {"mes": mes})


def test_completitud_diciembre_cruza_el_anio(env):
    host, _ = env
    a = nueva(host, "Uno", label="S")
    emitir(host, a, "2027-01-01T04:59:59.000000Z")                              # 23:59:59 del 31 de diciembre en Bogotá
    emitir(host, a, "2027-01-01T05:00:00.000000Z")
    assert host.run_command("derechos.completitud", {"mes": "2026-12"})["mes"]["sonadas"] == 1


def test_completitud_faltantes_maximo_50(env):
    host, _ = env
    for i in range(60):
        emitir(host, nueva(host, f"T{i}"), "2026-03-10T12:00:00.000000Z")
    assert len(host.run_command("derechos.completitud", {"mes": "2026-03"})["faltantes"]) == 50


def test_completitud_rapida_con_5000_piezas_y_20000_emisiones(env):
    host, _ = env
    host.db.executemany("INSERT INTO assets (path, kind, title, label, composer) VALUES (?,?,?,?,?)",
                        [(f"x/{i}.mp3", "music", f"T{i}", "S" if i % 3 else None, "C" if i % 2 else "") for i in range(5000)])
    host.db.executemany(
        "INSERT INTO playlog (station, started_at, asset_id, kind, title, source, output, status, file_type) "
        "VALUES ('RRC', ?, ?, 'music', 'T', 'auto', 'all', 'completed', 'audio')",
        [(datetime(2026, 3, 1 + i % 28, 6, 0, tzinfo=timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000000Z"), 1 + i % 5000)
         for i in range(20000)])
    host.db.commit()
    t0 = time.perf_counter()
    r = derechos.completitud(host, "2026-03")
    dt = time.perf_counter() - t0
    assert r["biblioteca"]["total"] == 5000 and r["mes"]["sonadas"] == 20000 and len(r["faltantes"]) == 50
    assert dt < 1.0, f"completitud tardó {dt:.2f} s"


# ---- 10. HTTP --------------------------------------------------------------------------------------------------------------
def test_http_pieza_con_derechos_sin_path_ni_sha_y_errores_400(tmp_path, monkeypatch):
    from pathlib import Path

    from fastapi.testclient import TestClient

    from leonradio_core.server import create_app

    monkeypatch.setenv("LEONRADIO_CONFIG", str(tmp_path / "ajustes" / "config.json"))
    monkeypatch.setenv("LEONRADIO_DB", str(tmp_path / "ajustes" / "leonradio.db"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "localappdata"))
    app = create_app(tick=False, ui_dir=Path("/nonexistent"), addon_dirs=[])
    host = app.state.host
    aid = host.db.execute("INSERT INTO assets (path, sha256, kind, title) VALUES ('C:/secreto/x.wav','abc123','music','Tema Uno')").lastrowid
    host.db.commit()
    with TestClient(app) as c:
        r = c.post("/api/commands/derechos.guardar", json={"args": {"asset_id": aid, "campos": {"label": "Sello Uno", "isrc": ISRC}}})
        assert r.status_code == 200 and r.json()["result"] == {"actualizadas": 1}
        item = c.get(f"/api/entities/pieza/{aid}")
        assert item.json()["label"] == "Sello Uno" and item.json()["isrc"] == ISRC
        texto = item.text + c.get("/api/entities/pieza").text
        assert '"path"' not in texto and "sha256" not in texto and "secreto" not in texto and "abc123" not in texto
        mal = c.post("/api/commands/derechos.guardar", json={"args": {"asset_id": aid, "campos": {"isrc": "mal"}}})
        assert mal.status_code == 400 and "ISRC" in mal.json()["detail"]
        lote = c.post("/api/commands/derechos.guardar_lote", json={"args": {"ids": list(range(501)), "campos": {"label": "X"}}})
        assert lote.status_code == 400 and "500" in lote.json()["detail"]
        ok = c.post("/api/commands/derechos.completitud", json={"args": {"mes": "2026-03"}})
        assert ok.status_code == 200 and ok.json()["result"]["biblioteca"]["total"] == 1


# ---- 11. ronda de correcciones ---------------------------------------------------------------------------------------------
@pytest.mark.parametrize("peligroso", ['=HYPERLINK("http://x","clic")', "+1+1", "-2+3", "@SUM(A1)", "\t=1", "\r=1", "  =1+1", "-Título con guion"])
def test_csv_antepone_comilla_a_formulas_y_la_base_no_cambia(env, tmp_path, peligroso):
    host, _ = env
    a = nueva(host, "Normal", label=peligroso, composer=peligroso, publisher=peligroso)
    host.db.execute("UPDATE assets SET artist = ? WHERE id = ?", (peligroso, a))
    host.db.commit()
    playlog.record_play(host.db, station="RRC", asset_id=a, started_at="2026-03-01T10:00:00.000000Z", played_ms=1234)
    dest = tmp_path / "r.csv"
    playlog.export_csv(host.db, dest, "2026-01-01", "2026-12-31")
    import csv
    with open(dest, newline="", encoding="utf-8-sig") as fh:
        fila_csv = next(csv.DictReader(fh))
    for col in ("label", "composer", "publisher", "artist"):
        assert fila_csv[col] == "'" + peligroso
    assert fila_csv["title"] == "Normal" and fila_csv["played_ms"] == "1234"         # texto normal y números, sin cambios
    assert fila(host, a)["label"] == peligroso                                     # la base conserva el original
    assert host.db.execute("SELECT label FROM playlog").fetchone()[0] == peligroso


def test_rellenar_que_falla_hace_rollback_y_deja_el_estado(env, monkeypatch):
    host, lib = env
    biblioteca_sin_derechos(host, lib, 2)

    def falla(*a, **k):
        host.db.execute("UPDATE assets SET label = 'a medias'")
        raise RuntimeError("fallo inventado")
    monkeypatch.setattr(derechos, "rellenar", falla)
    cmd(host, "derechos.rellenar_desde_etiquetas", dry_run=False)
    host._derechos_job["hilo"].join(10)
    assert host.state["programacion.derechos_relleno"]["corriendo"] is False and "error" in host.state["programacion.derechos_relleno"]
    assert not host.db.in_transaction
    assert host.db.execute("SELECT COUNT(*) FROM assets WHERE label = 'a medias'").fetchone()[0] == 0


def test_dos_arranques_simultaneos_lanzan_un_solo_hilo(env, monkeypatch):
    import threading
    host, _ = env
    lanzados = []

    def lento(*a, **k):
        lanzados.append(1)
        time.sleep(0.4)
        return {"revisadas": 0, "rellenadas": 0}
    monkeypatch.setattr(derechos, "rellenar", lento)
    barrera, resultados = threading.Barrier(2), []

    def llamar():
        barrera.wait()
        try:
            resultados.append(cmd(host, "derechos.rellenar_desde_etiquetas", dry_run=True))
        except ValueError as exc:
            resultados.append(str(exc))
    hilos = [threading.Thread(target=llamar) for _ in range(2)]
    [h.start() for h in hilos]
    [h.join(5) for h in hilos]
    host._derechos_job["hilo"].join(5)
    assert len(lanzados) == 1 and sum(isinstance(r, dict) for r in resultados) == 1


def test_etiqueta_de_5_mb_se_corta_antes_de_convertir(tmp_path):
    assert library._texto("x" * 5_000_000) == "x" * 200
    assert library._texto(b"y" * 5_000_000) == "y" * 200
    p = archivo(tmp_path, "flac", composer="z" * 5_000_000, label="Sello")
    r = library.rights_from_tags(p)
    assert r["composer"] == "z" * 200 and r["label"] == "Sello"
