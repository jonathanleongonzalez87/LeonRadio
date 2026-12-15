"""Cumplimiento de pauta (A6b): contratado vs emitido, leído del historial (`playlog`).

Solo lectura: no escribe nada (la prueba `test_panel_cumplimiento_no_escribe` lo comprueba). El cálculo es una única
consulta por rango sobre `playlog` (índice `idx_playlog_started`) más agregados pequeños de las entidades, con caché en
memoria por `host` para no recalcular en cada redibujo (el panel se repinta ~1 vez por segundo con la emisión en marcha).
"""

from __future__ import annotations

import math
from datetime import datetime, time, timezone
from weakref import WeakKeyDictionary

from . import comercial as C

ESTADO_VIGENTES = {"por empezar", "en curso", "atrasado", "cumplido"}   # los que siguen abiertos (window sin terminar)
_cache: "WeakKeyDictionary[object, tuple]" = WeakKeyDictionary()


def _utc(stamp: str) -> datetime:
    dt = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _hhmm(s: str) -> time:
    h, m = s.split(":")
    return time(int(h), int(m))


def _franja_ok(ds: str | None, de: str | None, t: time) -> bool:
    """`t` (hora local de la emisora) dentro de [ds, de); si cruza la medianoche (ds > de), fuera de [de, ds)."""
    if not ds or not de:
        return True
    a, b = _hhmm(ds), _hhmm(de)
    return a <= t < b if a < b else (t >= a or t < b)


def _clave(host, ahora_min: str, solo_vigentes: bool) -> tuple:
    """Huella barata (5 agregados indexados) que cambia si cambia algo que afecta al cálculo."""
    db = host.db
    with host.db_lock:
        pl = db.execute("SELECT MAX(id) FROM playlog").fetchone()[0]
        com = db.execute("SELECT MAX(updated_at), COUNT(*) FROM commitments").fetchone()
        con = db.execute("SELECT MAX(updated_at) FROM contrato").fetchone()[0]
        cli = db.execute("SELECT MAX(updated_at) FROM cliente").fetchone()[0]
    return (pl, com[0], com[1], con, cli, ahora_min, solo_vigentes)


def calcular(host, ahora: datetime | None = None, solo_vigentes: bool = True) -> list[dict]:
    """[{compromiso_id, contrato, cliente, cuna, franja, contratado, emitido, faltan, estado, vigente, compartida}].

    `ahora` se trunca al minuto para la caché; con `solo_vigentes` solo devuelve los compromisos sin terminar."""
    ahora = ahora or datetime.now(timezone.utc)
    if ahora.tzinfo is None:
        ahora = ahora.replace(tzinfo=timezone.utc)
    ahora = ahora.astimezone(timezone.utc)
    ahora_min = ahora.replace(second=0, microsecond=0)
    clave = _clave(host, ahora_min.isoformat(), solo_vigentes)
    hit = _cache.get(host)
    if hit is not None and hit[0] == clave:
        return hit[1]
    salida = _computar(host, ahora, solo_vigentes)
    _cache[host] = (clave, salida)
    return salida


def emitido_en_rango(host, coms: list[dict], lo: str, hi: str, tz) -> dict[int, int]:
    """Emisiones `completed` atribuidas a cada compromiso de `coms`, consultando el `playlog` acotado a [lo, hi).

    Es la atribución de A6b, extraída para que la use tanto `_computar` (con el rango de toda la vigencia) como B2d
    (con el rango de un mes). `lo`/`hi` son marcas de tiempo del `playlog` que solo **acotan la consulta** (rendimiento);
    la pertenencia real la decide la ventana y la franja de cada compromiso. La emisión etiquetada (`commitment_id`)
    cuenta solo para ese compromiso; la no etiquetada, para cada compromiso de esa cuña cuya vigencia y franja la
    contienen. Devuelve `{compromiso_id: conteo}` (0 para los que no suman en el rango). `tz`: zona de la emisora."""
    conteo = {c["id"]: 0 for c in coms}
    if not coms:
        return conteo
    ventanas = {c["id"]: (_utc(c["window_start"]), _utc(c["window_end"])) for c in coms}
    por_cuna: dict[int, list[dict]] = {}
    for c in coms:
        if c["asset_id"] is not None:
            por_cuna.setdefault(c["asset_id"], []).append(c)

    ids = [c["id"] for c in coms]
    cunas = sorted(por_cuna)
    clausula = [f"commitment_id IN ({','.join('?' * len(ids))})"]
    params: list = [lo, hi, *ids]
    if cunas:
        clausula.append(f"(commitment_id IS NULL AND asset_id IN ({','.join('?' * len(cunas))}))")
        params += cunas
    sql = ("SELECT started_at, asset_id, commitment_id FROM playlog "
           "WHERE status = 'completed' AND started_at >= ? AND started_at < ? AND (" + " OR ".join(clausula) + ")")
    with host.db_lock:
        filas = host.db.execute(sql, params).fetchall()

    for r in filas:
        cid = r["commitment_id"]
        if cid is not None:                                 # A7: la emisión etiquetada cuenta solo para ese compromiso
            if cid in conteo:
                conteo[cid] += 1
            continue
        candidatos = por_cuna.get(r["asset_id"])
        if not candidatos:
            continue
        sa = _utc(r["started_at"])
        t = (sa.astimezone(tz) if tz else sa.astimezone()).time()
        for c in candidatos:                                # sin etiqueta: cuenta para cada compromiso vigente de esa cuña
            ws, we = ventanas[c["id"]]
            if ws <= sa < we and _franja_ok(c["daypart_start"], c["daypart_end"], t):
                conteo[c["id"]] += 1
    return conteo


def _computar(host, ahora: datetime, solo_vigentes: bool) -> list[dict]:
    reg = host.entities
    tz = C.zona(host.config)
    coms = C.todas(reg, "compromiso")                       # no archivados, todas las páginas
    if not coms:
        return []
    contratos = {c["id"]: c for c in C.todas(reg, "contrato", include_archived=True)}
    clientes = {c["id"]: c for c in C.todas(reg, "cliente", include_archived=True)}

    # ventanas y franjas parseadas una vez
    for c in coms:
        c["_ws"], c["_we"] = _utc(c["window_start"]), _utc(c["window_end"])
    lo = min(c["window_start"] for c in coms)
    hi = max(c["window_end"] for c in coms)
    por_cuna: dict[int, list[dict]] = {}
    for c in coms:
        if c["asset_id"] is not None:
            por_cuna.setdefault(c["asset_id"], []).append(c)

    # «emitido» sobre toda la vigencia: el mismo helper que usa B2d, aquí con el rango [min ventana, max ventana].
    emitido = emitido_en_rango(host, coms, lo, hi, tz)
    for c in coms:
        c["_emitido"] = emitido[c["id"]]

    # «cuña compartida»: dos compromisos con la misma cuña y vigencias que se cruzan (ambigüedad hasta A7)
    compartida = set()
    for grupo in por_cuna.values():
        for i, a in enumerate(grupo):
            for b in grupo[i + 1:]:
                if a["_ws"] < b["_we"] and b["_ws"] < a["_we"]:
                    compartida.add(a["id"]); compartida.add(b["id"])

    titulos = _titulos(host, sorted(por_cuna))
    salida = []
    for c in coms:
        contratado = c["plays_required"]
        emitido = c["_emitido"]
        estado, ended = _estado(c, emitido, contratado, ahora)
        if solo_vigentes and ended:
            continue
        con = contratos.get(c["contrato_id"]) if c["contrato_id"] else None
        if con:
            cli = clientes.get(con["cliente_id"])
            contrato, cliente = con["codigo"], (cli["nombre"] if cli else "—")
        else:
            contrato, cliente = "(sin contrato)", (c["client"] or "—")
        franja = (f"{c['daypart_start']} – {c['daypart_end']}" if c["daypart_start"] and c["daypart_end"]
                  else "Todo el día")
        salida.append({"compromiso_id": c["id"], "contrato": contrato, "cliente": cliente,
                       "cuna": _cuna(c["asset_id"], titulos), "franja": franja,
                       "contratado": contratado, "emitido": emitido, "faltan": max(contratado - emitido, 0),
                       "estado": estado, "vigente": not ended, "compartida": c["id"] in compartida})
    salida.sort(key=lambda r: (r["estado"] != "atrasado", r["estado"] != "vencido", r["contrato"], r["compromiso_id"]))
    return salida


def _estado(c: dict, emitido: int, contratado: int, ahora: datetime) -> tuple[str, bool]:
    ws, we = c["_ws"], c["_we"]
    ended = ahora >= we
    if ahora < ws:
        return "por empezar", ended
    if emitido >= contratado:
        return "cumplido", ended
    if ended:
        return "vencido", ended
    duracion = (we - ws).total_seconds()
    transcurrido = (ahora - ws).total_seconds()
    esperado = math.floor(contratado * transcurrido / duracion) if duracion > 0 else contratado
    return ("atrasado" if emitido < esperado else "en curso"), ended


def _titulos(host, asset_ids: list[int]) -> dict[int, str]:
    if not asset_ids:
        return {}
    marcas = ",".join("?" * len(asset_ids))
    with host.db_lock:
        rows = host.db.execute(f"SELECT id, title FROM assets WHERE id IN ({marcas})", asset_ids).fetchall()
    return {r["id"]: r["title"] for r in rows}


def _cuna(asset_id: int | None, titulos: dict[int, str]) -> str:
    if asset_id is None:
        return "—"
    return titulos.get(asset_id) or "(cuña no disponible)"


def register(host) -> None:
    def filtro(ctx, vigentes: bool) -> None:
        ctx.set_state("produccion.cumplimiento.vigentes", bool(vigentes))

    host.register_command("produccion.cumplimiento_filtro", filtro, risk="normal")
