"""Rankings Top N (A4d-2): poner, quitar y mover canciones por posición, buscar canciones y leerlas SIN rutas.

El ranking guarda solo `pieza_id`. Todo SQL a mano va parametrizado y con columnas explícitas (`id`, `title`, `artist`, `year`):
nunca todas las columnas ni la ruta del archivo (una prueba vigila el código fuente). Quitar archiva (no borra).
"""

from __future__ import annotations

from ... import entities
from . import dimensiones

MIN_BUSQUEDA, MAX_BUSQUEDA, MAX_RESULTADOS = 2, 80, 20


# -- lecturas (sin rutas) -----------------------------------------------------------------------------------------------------------
def _escapar(texto: str) -> str:
    """Para `LIKE ? ESCAPE '\\'`: `%`, `_` y `\\` valen como texto literal."""
    return texto.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def buscar_piezas(host, texto) -> list[dict]:
    """Hasta 20 canciones activas de música cuyo título o artista contiene el texto: `[{id, titulo, artista, anio}]`. Solo lectura."""
    if not isinstance(texto, str):
        raise ValueError("escribe qué buscar")
    t = " ".join(texto.split())
    if len(t) < MIN_BUSQUEDA:
        raise ValueError(f"escribe al menos {MIN_BUSQUEDA} letras del título o del artista")
    if len(t) > MAX_BUSQUEDA:
        raise ValueError(f"la búsqueda admite hasta {MAX_BUSQUEDA} caracteres")
    patron = f"%{_escapar(t)}%"
    with host.db_lock:
        filas = host.db.execute(
            "SELECT id, title, artist, year FROM assets WHERE status = 'active' AND kind = 'music' "
            "AND (title LIKE ? ESCAPE '\\' OR artist LIKE ? ESCAPE '\\') ORDER BY title, id LIMIT ?",
            (patron, patron, MAX_RESULTADOS)).fetchall()
    return [{"id": f["id"], "titulo": f["title"], "artista": f["artist"] or "", "anio": f["year"]} for f in filas]


def piezas_de(host, ids) -> dict[int, dict]:
    """Título, artista y año de esas piezas en UNA consulta (hasta 200 ids): `{id: {titulo, artista, anio, activa}}`."""
    ids = sorted({entities.check_id(i) for i in ids})[:200]
    if not ids:
        return {}
    with host.db_lock:
        filas = host.db.execute(
            f"SELECT id, title, artist, year, status, kind FROM assets WHERE id IN ({', '.join('?' * len(ids))})", ids).fetchall()
    return {f["id"]: {"titulo": f["title"], "artista": f["artist"] or "", "anio": f["year"],
                      "activa": f["status"] == "active" and f["kind"] == "music"} for f in filas}


def contar_musica(host, criterios: list[dict]) -> int:
    """Cuántas canciones activas cumplen los criterios de una categoría (sin criterios: toda la música)."""
    cond, params = dimensiones.condicion_sql(criterios)
    with host.db_lock:
        return host.db.execute("SELECT COUNT(*) FROM assets WHERE status = 'active' AND kind = 'music'"
                               + (f" AND {cond}" if cond else ""), params).fetchone()[0]


# -- escritura ------------------------------------------------------------------------------------------------------------------------
def _ranking_activo(reg, id) -> dict:
    from .parrilla import _activa
    return _activa(reg, "ranking", id, "elige un ranking activo")


def _posicion(r: dict, posicion) -> int:
    from .parrilla import _entero
    p = _entero(posicion, "la posición debe ser un número entero desde 1", 1, 10 ** 9)
    if p > r["tamano"]:
        raise ValueError(f"«{r['nombre']}» solo tiene {r['tamano']} posiciones: la posición {p} no existe")
    return p


def _items(reg, ranking_id: int) -> dict[int, dict]:
    from .parrilla import todas
    return {i["posicion"]: i for i in todas(reg, "ranking_item", where={"ranking_id": ranking_id})}


def poner(host, ranking_id, posicion, pieza_id, who: str) -> int:
    """Pone la canción en esa posición (crea o cambia la que había). La canción debe estar activa, ser música y no repetirse."""
    from . import parrilla as P

    def run() -> int:
        reg = host.entities
        r = _ranking_activo(reg, ranking_id)
        p = _posicion(r, posicion)
        try:
            pieza = reg.get("pieza", entities.check_id(pieza_id))
        except ValueError:
            raise ValueError("elige una canción de la biblioteca") from None
        if pieza["status"] != "active" or pieza["kind"] != "music":
            raise ValueError("esa pieza no está disponible: elige una canción de música de la biblioteca")
        items = _items(reg, r["id"])
        for pos, it in items.items():
            if it["pieza_id"] == pieza["id"] and pos != p:
                raise ValueError(f"Esa canción ya está en la posición {pos} de este ranking. Quítala de ahí primero")
        w = P._escritor(host)
        with reg.transaction():
            if p in items:
                if items[p]["pieza_id"] != pieza["id"]:
                    w.update("ranking_item", items[p]["id"], {"pieza_id": pieza["id"]}, who=who)
                return items[p]["id"]
            return w.create("ranking_item", {"ranking_id": r["id"], "posicion": p, "pieza_id": pieza["id"]}, who=who)
    return P._seguro("ranking", run)


def quitar(host, ranking_id, posicion, who: str) -> None:
    """Quita la canción de esa posición (archiva el renglón: nada se borra)."""
    from . import parrilla as P

    def run() -> None:
        reg = host.entities
        r = _ranking_activo(reg, ranking_id)
        p = _posicion(r, posicion)
        it = _items(reg, r["id"]).get(p)
        if it is None:
            raise ValueError(f"la posición {p} ya está vacía")
        P._escritor(host).archive("ranking_item", it["id"], who=who)
    P._seguro("ranking", run)


def mover(host, ranking_id, posicion, delta, who: str) -> None:
    """Sube (-1) o baja (1) la canción de esa posición: si la vecina tiene canción se intercambian, si está vacía se mueve ahí.
    En los extremos no hace nada."""
    from . import parrilla as P

    def run() -> None:
        reg = host.entities
        if isinstance(delta, bool) or delta not in (-1, 1):
            raise ValueError("elige subir o bajar")
        r = _ranking_activo(reg, ranking_id)
        p = _posicion(r, posicion)
        items = _items(reg, r["id"])
        if p not in items:
            raise ValueError(f"la posición {p} está vacía: no hay canción que mover")
        q = p + delta
        if not 1 <= q <= r["tamano"]:
            return
        w = P._escritor(host)
        with reg.transaction():
            if q in items:
                w.update("ranking_item", items[p]["id"], {"pieza_id": items[q]["pieza_id"]}, who=who)
                w.update("ranking_item", items[q]["id"], {"pieza_id": items[p]["pieza_id"]}, who=who)
            else:
                w.update("ranking_item", items[p]["id"], {"posicion": q}, who=who)
    P._seguro("ranking", run)


def register(host) -> None:
    """Comandos propios de los rankings (`ranking.crear|editar|archivar|restaurar` los genera `parrilla.register`)."""
    from . import parrilla as P

    def accion(ctx, fn, listo: str) -> None:
        try:
            fn()
        except ValueError as exc:
            P.avisar(ctx, "ranking", aviso=f"No se pudo: {str(exc).rstrip('.')}.")
            raise
        P.avisar(ctx, "ranking", listo=listo)

    def cmd_poner(ctx, ranking_id, posicion, pieza_id):
        out = []
        accion(ctx, lambda: out.append(poner(host, ranking_id, posicion, pieza_id, ctx.principal)), "Canción puesta en el ranking.")
        ctx.set_state("parrilla.posicion", None)
        return out[0]

    def cmd_quitar(ctx, ranking_id, posicion) -> None:
        accion(ctx, lambda: quitar(host, ranking_id, posicion, ctx.principal), "Canción quitada del ranking.")

    def cmd_mover(ctx, ranking_id, posicion, delta) -> None:
        accion(ctx, lambda: mover(host, ranking_id, posicion, delta, ctx.principal), "Canción movida.")

    def elegir(ctx, posicion=None) -> None:
        """Marca la posición que recibirá la canción buscada (`None`: la primera vacía)."""
        if posicion is not None:
            posicion = P._entero(posicion, "la posición debe ser un número entero desde 1", 1, 200)
        ctx.set_state("parrilla.posicion", posicion)
        P.avisar(ctx, None)

    def buscar_campo(ctx, texto="") -> None:
        if not isinstance(texto, str) or len(texto) > 200:
            raise ValueError("la búsqueda admite hasta 80 caracteres")
        ctx.set_state("parrilla.busqueda_texto", texto)
        P.avisar(ctx, None)

    def buscar(ctx, texto=None):
        """Solo lectura: guarda en `parrilla.busqueda` hasta 20 canciones `{id, titulo, artista, anio}` (nunca rutas)."""
        t = ctx.state.get("parrilla.busqueda_texto") if texto is None else texto
        try:
            res = buscar_piezas(host, t or "")
        except ValueError as exc:
            ctx.set_state("parrilla.busqueda", None)
            P.avisar(ctx, "ranking", aviso=f"No se buscó: {str(exc).rstrip('.')}.")
            raise
        ctx.set_state("parrilla.busqueda_texto", " ".join(t.split()))
        ctx.set_state("parrilla.busqueda", {"texto": " ".join(t.split()), "resultados": res})
        P.avisar(ctx, None)
        return res

    host.register_command("ranking.poner", cmd_poner, risk="datos")
    host.register_command("ranking.quitar", cmd_quitar, risk="datos")
    host.register_command("ranking.mover", cmd_mover, risk="datos")
    host.register_command("ranking.elegir", elegir, risk="normal")
    host.register_command("ranking.buscar_campo", buscar_campo, risk="normal")
    host.register_command("ranking.buscar", buscar, risk="normal")       # solo lectura (guarda el resultado en el estado, como `parrilla.ver`)
