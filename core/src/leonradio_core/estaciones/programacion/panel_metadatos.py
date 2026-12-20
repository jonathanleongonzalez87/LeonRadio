"""Panel «Editar Metadatos» (A11): buscador de piezas + el componente `meta-editor`. Nunca muestra rutas ni hashes."""

from __future__ import annotations

from ... import sdk
from ...library import CARPETA_RESPALDOS
from ...uischema import UI
from . import derechos, metadatos

_CACHE: dict = {}      # (ruta, mtime_ns, tamaño) -> lectura; el panel se redibuja seguido y mutagen no debe releer cada vez
_CACHE_MAX = 400


def _leer_cacheado(ruta, st) -> dict:
    clave = (str(ruta), st.st_mtime_ns, st.st_size)
    if clave not in _CACHE:
        if len(_CACHE) >= _CACHE_MAX:
            _CACHE.clear()
        _CACHE[clave] = metadatos.leer(ruta)
    return _CACHE[clave]


def _fila(ctx, f: dict) -> dict:
    """Una fila de la lista: lo de la base más género/año/pista/carátula leídos del archivo (vacío si no se puede). Sin rutas."""
    fila = {"id": f["id"], "titulo": f["title"], "artista": f["artist"] or "", "album": f["album"] or "",
            "genero": "", "anio": "", "pista": "", "tiene_caratula": False, "v": 0}
    try:
        ruta = ctx.safe_path(f["path"], "file")
        st = ruta.stat()
        info = _leer_cacheado(ruta, st)
        fila.update(genero=info["genero"], anio=info["anio"], pista=info["pista"],
                    tiene_caratula=info["tiene_caratula"], v=st.st_mtime_ns)
    except (ValueError, OSError):
        pass                                                   # ilegible o fuera de las carpetas permitidas: columnas vacías
    return fila


class MetadatosPanel(sdk.Editor):
    id, label, icon, station = "programacion.metadatos", "Editar Metadatos", "✎", "programacion"

    def draw(self, ui: UI, ctx: sdk.Context) -> None:
        host = ctx._host
        sel = ctx.state.get("programacion.meta_sel")
        if sel is not None:
            try:
                pieza = metadatos._pieza(host, sel)
                ruta = metadatos._ruta(ctx, pieza)
            except ValueError:
                ui.label("Esta pieza ya no está disponible.", "warn")
                ui.button("← Volver a la lista", "meta.elegir", {"asset_id": None}, size="sm")
                return
            info = _leer_cacheado(ruta, ruta.stat())
            ui.button("← Volver a la lista", "meta.elegir", {"asset_id": None}, size="sm")
            ui.custom("meta-editor", asset_id=sel, version=int(ctx.state.get("programacion.meta_ver") or 0),
                      nombre=ruta.name, cover_v=ruta.stat().st_mtime_ns, carpeta_respaldos=CARPETA_RESPALDOS,
                      editable=info["editable"], motivo=info["motivo"], tiene_caratula=info["tiene_caratula"],
                      campos={c: info[c] for c in metadatos.CAMPOS},
                      derechos={c: p[c] for c in derechos.CAMPOS} if (p := derechos.leer(host, sel)) else {})
            return
        q = ctx.state.get("programacion.meta_q") or ""
        off = int(ctx.state.get("programacion.meta_offset") or 0)
        filas, total = metadatos.listar(host, q, off)
        ui.label("EDITAR METADATOS", "accent")
        ui.label("Elige una pieza para corregir sus datos y su carátula.", "muted")
        ui.custom("meta-lista", q=q, offset=off, total=total, pagina=metadatos.PAGINA, filas=[_fila(ctx, f) for f in filas])
