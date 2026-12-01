#!/usr/bin/env python
"""Verificación de A6 (Producción) con datos reales — SOLO LECTURA.

Compara, para cada compromiso, el «Emitido» que muestra el panel «Cumplimiento de pauta» (código de producción,
`cumplimiento.calcular`) contra un recuento directo e independiente del historial. Si todas las filas dan ✓, el cálculo
del panel coincide con lo que de verdad sonó.

NO toca tu base: hace primero una copia temporal y trabaja sobre ella; al terminar la borra. Igual, apúntalo a una
COPIA de la base real, no a la original.

Uso (dentro del entorno donde está instalado LeonRadio):
    python tools/verificar_a6.py "C:\\ruta\\a\\una-copia-de\\leonradio.db"

Si no le pasas ruta, usa %LOCALAPPDATA%\\LeonRadio\\leonradio.db (la base real); la copia igual la hace él.
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from leonradio_core import estaciones, sdk
from leonradio_core.estaciones.produccion import comercial as C
from leonradio_core.estaciones.produccion import cumplimiento as CU


# -- recuento independiente del código del panel -----------------------------------------------------------------------
def _utc(stamp: str) -> datetime:
    dt = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _hhmm(s: str) -> tuple[int, int]:
    h, m = s.split(":")
    return int(h), int(m)


def _en_franja(ds, de, hora: tuple[int, int]) -> bool:
    if not ds or not de:
        return True
    a, b = _hhmm(ds), _hhmm(de)
    return a <= hora < b if a < b else (hora >= a or hora < b)


def recuento_directo(host, coms: list[dict], tz) -> dict[int, int]:
    """Cuenta a mano, con un bucle simple y aparte, lo que debería contar cada compromiso. No usa `cumplimiento`."""
    db = host.db
    etiquetadas = {r["commitment_id"]: r["n"] for r in db.execute(
        "SELECT commitment_id, COUNT(*) n FROM playlog "
        "WHERE status = 'completed' AND commitment_id IS NOT NULL GROUP BY commitment_id")}
    out: dict[int, int] = {}
    for c in coms:
        n = etiquetadas.get(c["id"], 0)                 # emisiones ya atribuidas a este compromiso (A7)
        if c["asset_id"] is not None:
            ws, we = _utc(c["window_start"]), _utc(c["window_end"])
            filas = db.execute(
                "SELECT started_at FROM playlog WHERE status = 'completed' AND commitment_id IS NULL AND asset_id = ?",
                (c["asset_id"],)).fetchall()
            for r in filas:
                sa = _utc(r["started_at"])
                if ws <= sa < we:
                    loc = (sa.astimezone(tz) if tz else sa.astimezone())
                    if _en_franja(c["daypart_start"], c["daypart_end"], (loc.hour, loc.minute)):
                        n += 1
        out[c["id"]] = n
    return out


# -- informe -------------------------------------------------------------------------------------------------------------
def _fmt(v, ancho: int) -> str:
    return str(v)[:ancho].ljust(ancho)


def main() -> int:
    origen = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(os.environ.get("LOCALAPPDATA", "")) / "LeonRadio" / "leonradio.db"
    if not origen.is_file():
        print(f"No encuentro la base: {origen}")
        print("Pásame la ruta a una copia de la base real: python tools/verificar_a6.py <ruta>")
        return 2

    tmp = Path(tempfile.mkdtemp(prefix="verif-a6-")) / "copia.db"
    shutil.copy2(origen, tmp)   # copia de trabajo: la base de origen no se toca
    print(f"Base de origen : {origen}")
    print(f"Copia temporal : {tmp}  (se borra al terminar)\n")

    host = sdk.Host(str(tmp))
    estaciones.register_all(host)           # declara entidades y paneles, igual que al arrancar la app
    try:
        db = host.db
        ver = db.execute("PRAGMA user_version").fetchone()[0]
        n_com = db.execute("SELECT COUNT(*) FROM commitments").fetchone()[0]
        n_log = db.execute("SELECT COUNT(*) FROM playlog").fetchone()[0]
        n_tag = db.execute("SELECT COUNT(*) FROM playlog WHERE commitment_id IS NOT NULL").fetchone()[0]
        spots = db.execute("SELECT COUNT(*) FROM assets WHERE kind = 'spot' AND status = 'active'").fetchone()[0]
        print(f"Versión de la base (user_version): {ver}")
        print(f"Compromisos: {n_com} · Historial (playlog): {n_log} · con commitment_id: {n_tag} · "
              f"Cuñas activas en biblioteca: {spots}\n")
        if spots == 0:
            print("AVISO: no hay cuñas (kind='spot') activas. Si RRC tiene cuñas en otra carpeta, Programación debe "
                  "mapearla; si no, el panel no podrá elegir cuña (ver plan, Riesgos).\n")

        tz = C.zona(host.config)
        coms = C.todas(host.entities, "compromiso")
        if not coms:
            print("No hay compromisos cargados todavía. Crea al menos uno en el panel «Comercial» (pasos abajo) "
                  "y vuelve a correr esto.")
        else:
            panel = {r["compromiso_id"]: r for r in CU.calcular(host, solo_vigentes=False)}
            directo = recuento_directo(host, coms, tz)
            print("CONCILIACIÓN  (Emitido del panel  vs  recuento directo del historial)\n")
            cab = f"{'Cliente':20} {'Contrato':14} {'Cuña':22} {'Franja':13} {'Contr.':>6} {'Panel':>6} {'Directo':>7}  OK"
            print(cab)
            print("-" * len(cab))
            todo_ok = True
            for c in coms:
                p = panel.get(c["id"])
                if p is None:          # no debería pasar; calcular devuelve todos con solo_vigentes=False
                    continue
                d = directo[c["id"]]
                ok = p["emitido"] == d
                todo_ok = todo_ok and ok
                print(f"{_fmt(p['cliente'],20)} {_fmt(p['contrato'],14)} {_fmt(p['cuna'],22)} {_fmt(p['franja'],13)} "
                      f"{p['contratado']:>6} {p['emitido']:>6} {d:>7}  {'✓' if ok else '✗ DIFERENCIA'}")
            print()
            print("RESULTADO:", "✓ todo coincide — el panel cuenta bien." if todo_ok
                  else "✗ hay diferencias (revisar las filas marcadas con ✗).")

        # ayuda para el paso manual del plan: qué cuñas ya sonaron (para crear un compromiso de prueba)
        top = db.execute(
            "SELECT p.asset_id, a.title, COUNT(*) n, MIN(p.started_at) desde, MAX(p.started_at) hasta "
            "FROM playlog p JOIN assets a ON a.id = p.asset_id "
            "WHERE p.kind = 'spot' AND p.status = 'completed' AND p.asset_id IS NOT NULL "
            "GROUP BY p.asset_id ORDER BY n DESC LIMIT 10").fetchall()
        if top:
            print("\nCuñas que ya sonaron (para el paso manual: crear un compromiso que cubra esas fechas):")
            for r in top:
                print(f"  id {r['asset_id']:>5} · {str(r['title'])[:30]:30} · {r['n']:>5} veces · "
                      f"{str(r['desde'])[:10]} → {str(r['hasta'])[:10]}")
    finally:
        host.db.close()
        shutil.rmtree(tmp.parent, ignore_errors=True)

    print("\nPasos manuales en la app (lo que el script no puede hacer solo):")
    print("  1. Arranca la app contra la COPIA:  leonradio serve --audio null --library \"..\\Rockland Radio\"")
    print("     (con LEONRADIO_DB=<copia> y LEONRADIO_CONFIG=<config temporal> para no tocar tus ajustes)")
    print("  2. Panel «Comercial» (A6a): crea un cliente, un contrato y una pauta con una cuña real;")
    print("     edita una fecha; archiva en orden inverso. En el teléfono confirma que el formulario se usa bien.")
    print("  3. Panel «Cumplimiento de pauta» (A6b): crea un compromiso para una de las cuñas de arriba,")
    print("     cubriendo sus fechas, y confirma que «Emitido» = las veces que sonó. Repite poniéndole una franja.")
    print("  4. Avísale a quien lleva Producción para pasar A6 a «verificado».")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
