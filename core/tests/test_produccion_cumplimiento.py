"""A6b: cumplimiento de pauta (contratado vs emitido desde el historial). `:memory:`, datos inventados.

Zona de la emisora: America/Bogota (UTC-5). Local 06:00 = 11:00Z; local 10:00 = 15:00Z.
"""

import json
from datetime import datetime, timezone
from time import perf_counter

import pytest

from leonradio_core import estaciones, sdk
from leonradio_core.estaciones.produccion import cumplimiento as CU


@pytest.fixture
def host():
    h = sdk.Host(":memory:")
    estaciones.register_all(h)
    return h


def A(y, mo, d, h=0, mi=0):
    return datetime(y, mo, d, h, mi, tzinfo=timezone.utc)


def run(host, name, **args):
    return host.run_command(name, args)


def cuna(host, title="Cuña Prueba", kind="spot", status="active") -> int:
    cur = host.db.execute("INSERT INTO assets (path, kind, title, status) VALUES (?,?,?,?)",
                          (f"x/{title}-{kind}-{status}.wav", kind, title, status))
    host.db.commit()
    return cur.lastrowid


def log(host, started_at, asset_id=None, commitment_id=None, status="completed", kind="spot", title="Cuña"):
    host.db.execute("INSERT INTO playlog (station, started_at, kind, title, asset_id, commitment_id, status) "
                    "VALUES ('RRC',?,?,?,?,?,?)", (started_at, kind, title, asset_id, commitment_id, status))
    host.db.commit()


def base(host):
    """Cliente, contrato de diciembre (01–31) y una cuña."""
    cli = run(host, "cliente.crear", nombre="Cliente Uno S.A.S.")
    con = run(host, "contrato.crear", codigo="RRC-2026-001", cliente_id=cli, tipo="pauta",
              desde="2026-12-01", hasta="2026-12-31")
    return cli, con, cuna(host)


def uno(host, pid, **kw):
    return next(r for r in CU.calcular(host, solo_vigentes=False, **kw) if r["compromiso_id"] == pid)


# --- conteo (criterio 15) ---------------------------------------------------------------------------------------------
def test_cumplimiento_cuenta_solo_lo_que_corresponde(host):
    cli, con, aid = base(host)
    otra = cuna(host, "Otra Cuña")
    pid = run(host, "compromiso.crear", contrato_id=con, asset_id=aid, cantidad=10,
              desde="2026-12-01", hasta="2026-12-10", franja_desde="06:00", franja_hasta="10:00")
    con2 = run(host, "contrato.crear", codigo="RRC-NOV", cliente_id=cli, tipo="pauta",
               desde="2026-11-01", hasta="2026-11-30")
    pid2 = run(host, "compromiso.crear", contrato_id=con2, asset_id=aid, cantidad=5,
               desde="2026-11-01", hasta="2026-11-30")
    # 4 que cuentan: dentro de 01–10/12 y de la franja (límites exactos 06:00 y media mañana)
    log(host, "2026-12-02T11:00:00Z", asset_id=aid)        # local 06:00 exactas -> dentro
    for d in (3, 4, 5):
        log(host, f"2026-12-0{d}T12:00:00Z", asset_id=aid)  # local 07:00
    log(host, "2026-12-06T15:00:00Z", asset_id=aid)        # local 10:00 exactas -> fuera
    log(host, "2026-12-06T10:59:00Z", asset_id=aid)        # local 05:59 -> fuera
    log(host, "2026-12-11T12:00:00Z", asset_id=aid)        # 11/12 >= window_end -> fuera
    log(host, "2026-12-04T12:00:00Z", asset_id=aid, status="interrupted")   # no completada -> fuera
    log(host, "2026-12-04T12:00:00Z", asset_id=otra)       # otra pieza -> fuera
    log(host, "2026-12-04T12:00:00Z", asset_id=aid, commitment_id=pid2)     # etiquetada a otro -> fuera
    r = uno(host, pid, ahora=A(2027, 1, 1))
    assert r["emitido"] == 4 and r["faltan"] == 6 and r["contratado"] == 10


# --- estados (criterio 16) --------------------------------------------------------------------------------------------
def comp(host, con, cant, emit, title):
    """Compromiso 01–10/12 (sin franja) con su propia cuña y `emit` emisiones completas dentro de la vigencia."""
    aid = cuna(host, title)
    pid = run(host, "compromiso.crear", contrato_id=con, asset_id=aid, cantidad=cant,
              desde="2026-12-01", hasta="2026-12-10")
    for _ in range(emit):
        log(host, "2026-12-02T12:00:00Z", asset_id=aid)
    return pid


def test_estados(host):
    _cli, con, _aid = base(host)
    pe = comp(host, con, 10, 0, "PorEmpezar")
    cu = comp(host, con, 3, 3, "Cumplido")
    ve = comp(host, con, 10, 4, "Vencido")
    at = comp(host, con, 10, 4, "Atrasado")
    ec = comp(host, con, 10, 5, "EnCurso")

    antes = {r["compromiso_id"]: r for r in CU.calcular(host, ahora=A(2026, 11, 30), solo_vigentes=False)}
    assert antes[pe]["estado"] == "por empezar" and antes[pe]["vigente"]

    # 06/12 05:00Z = 5 días de 10 -> esperado = floor(10 * 5/10) = 5
    medio = {r["compromiso_id"]: r for r in CU.calcular(host, ahora=A(2026, 12, 6, 5), solo_vigentes=False)}
    assert medio[at]["estado"] == "atrasado"       # 4 < 5
    assert medio[ec]["estado"] == "en curso"       # 5 >= 5
    assert medio[cu]["estado"] == "cumplido"       # 3 >= 3

    fin = {r["compromiso_id"]: r for r in CU.calcular(host, ahora=A(2026, 12, 20), solo_vigentes=False)}
    assert fin[ve]["estado"] == "vencido" and fin[ve]["faltan"] == 6 and not fin[ve]["vigente"]
    assert fin[cu]["estado"] == "cumplido"

    # solo_vigentes: en mitad de la ventana están todas; terminada la ventana (20/12) no queda ninguna
    en_curso = {r["compromiso_id"] for r in CU.calcular(host, ahora=A(2026, 12, 6, 5), solo_vigentes=True)}
    assert {pe, cu, ve, at, ec} <= en_curso
    assert CU.calcular(host, ahora=A(2026, 12, 20), solo_vigentes=True) == []


def test_franja_nocturna(host):
    _cli, con, aid = base(host)
    pid = run(host, "compromiso.crear", contrato_id=con, asset_id=aid, cantidad=10,
              desde="2026-12-01", hasta="2026-12-10", franja_desde="22:00", franja_hasta="02:00")
    log(host, "2026-12-03T04:30:00Z", asset_id=aid)    # local 23:30 -> dentro
    log(host, "2026-12-03T06:30:00Z", asset_id=aid)    # local 01:30 -> dentro
    log(host, "2026-12-03T08:00:00Z", asset_id=aid)    # local 03:00 -> fuera
    assert uno(host, pid, ahora=A(2027, 1, 1))["emitido"] == 2


def test_cuna_compartida(host):
    _cli, con, aid = base(host)
    p1 = run(host, "compromiso.crear", contrato_id=con, asset_id=aid, cantidad=5, desde="2026-12-01", hasta="2026-12-15")
    p2 = run(host, "compromiso.crear", contrato_id=con, asset_id=aid, cantidad=5, desde="2026-12-10", hasta="2026-12-20")
    log(host, "2026-12-12T12:00:00Z", asset_id=aid)    # dentro de ambas vigencias (10–15)
    res = {r["compromiso_id"]: r for r in CU.calcular(host, ahora=A(2026, 12, 13), solo_vigentes=False)}
    assert res[p1]["compartida"] and res[p2]["compartida"]
    assert res[p1]["emitido"] == 1 and res[p2]["emitido"] == 1


def test_commitment_id_tiene_prioridad(host):
    cli, con, aid = base(host)
    otra = cuna(host, "Otra")
    pid = run(host, "compromiso.crear", contrato_id=con, asset_id=aid, cantidad=5, desde="2026-12-01", hasta="2026-12-10")
    con2 = run(host, "contrato.crear", codigo="RRC-2", cliente_id=cli, tipo="pauta", desde="2026-12-01", hasta="2026-12-31")
    pid2 = run(host, "compromiso.crear", contrato_id=con2, asset_id=aid, cantidad=5, desde="2026-12-01", hasta="2026-12-10")
    log(host, "2026-12-02T12:00:00Z", asset_id=otra, commitment_id=pid)    # etiquetada a pid, otra pieza -> cuenta
    log(host, "2026-12-02T12:00:00Z", asset_id=aid, commitment_id=pid2)    # la cuña de pid pero etiquetada a pid2
    res = {r["compromiso_id"]: r for r in CU.calcular(host, ahora=A(2027, 1, 1), solo_vigentes=False)}
    assert res[pid]["emitido"] == 1 and res[pid2]["emitido"] == 1


def test_filas_v1_con_z(host):
    _cli, _con, aid = base(host)
    cur = host.db.execute(
        "INSERT INTO commitments (client, campaign, asset_id, plays_required, window_start, window_end, "
        "archived, created_at, updated_at, created_by, updated_by) VALUES "
        "('Cliente Viejo', 'Campaña A', ?, 3, '2026-12-01T05:00:00Z', '2026-12-11T05:00:00Z', 0, 'x', 'x', 's', 's')",
        (aid,))
    host.db.commit()
    cid = cur.lastrowid
    log(host, "2026-12-02T12:00:00.000Z", asset_id=aid)
    r = uno(host, cid, ahora=A(2027, 1, 1))
    assert r["contrato"] == "(sin contrato)" and r["cliente"] == "Cliente Viejo" and r["emitido"] == 1


# --- rendimiento y caché (criterio 17) --------------------------------------------------------------------------------
def test_rendimiento_y_cache(host):
    _cli = run(host, "cliente.crear", nombre="Cliente Volumen")
    con = run(host, "contrato.crear", codigo="RRC-VOL", cliente_id=_cli, tipo="pauta",
              desde="2026-01-01", hasta="2026-03-31")
    cunas = [cuna(host, f"Cuña {i:03d}") for i in range(100)]
    comps = [run(host, "compromiso.crear", contrato_id=con, asset_id=cunas[i], cantidad=100,
                 desde="2026-01-01", hasta="2026-03-31") for i in range(100)]
    filas = []
    for k in range(30000):
        if k < 8000:
            filas.append(("RRC", f"2026-02-{(k % 28) + 1:02d}T12:00:00Z", "spot", "C", cunas[k % 100], None, "completed"))
        else:
            filas.append(("RRC", f"2026-02-{(k % 28) + 1:02d}T18:00:00Z", "music", "M", None, None, "completed"))
    host.db.executemany(
        "INSERT INTO playlog (station, started_at, kind, title, asset_id, commitment_id, status) VALUES (?,?,?,?,?,?,?)",
        filas)
    host.db.commit()

    ahora = A(2026, 2, 20)
    t0 = perf_counter(); r1 = CU.calcular(host, ahora=ahora, solo_vigentes=False); primera = perf_counter() - t0
    t0 = perf_counter(); r2 = CU.calcular(host, ahora=ahora, solo_vigentes=False); segunda = perf_counter() - t0
    assert primera < 0.3, primera
    assert segunda < 0.05 and r2 is r1          # la identidad prueba que vino de la caché
    antes = {r["compromiso_id"]: r["emitido"] for r in r1}
    host.record_play(asset_id=cunas[0], started_at="2026-02-10T12:00:00Z")
    r3 = CU.calcular(host, ahora=ahora, solo_vigentes=False)
    assert r3 is not r1
    assert {r["compromiso_id"]: r["emitido"] for r in r3}[comps[0]] == antes[comps[0]] + 1


# --- panel (criterios 18–19) ------------------------------------------------------------------------------------------
def _walk(node):
    yield node
    for ch in node.get("children", []):
        yield from _walk(ch)
    for tab in node.get("tabs", []):
        for ch in tab.get("children", []):
            yield from _walk(ch)


def test_panel_cumplimiento_no_escribe(host):
    _cli, con, aid = base(host)
    run(host, "compromiso.crear", contrato_id=con, asset_id=aid, cantidad=5, desde="2026-12-01", hasta="2026-12-31")
    log(host, "2026-12-02T12:00:00Z", asset_id=aid)
    antes = host.db.total_changes
    tree = host.draw_editor("produccion.cumplimiento")
    assert host.db.total_changes == antes          # el panel no escribe nada
    nodes = list(_walk(tree))
    assert "Error en el editor" not in json.dumps(tree, ensure_ascii=False)
    tabla = next(n for n in nodes if n["t"] == "table")
    assert tabla["columns"] == ["Cliente", "Contrato", "Cuña", "Franja", "Contratado", "Emitido", "Faltan", "Estado"]
    fila = tabla["rows"][0]
    assert fila[0] == "Cliente Uno S.A.S." and fila[1] == "RRC-2026-001" and fila[2] == "Cuña Prueba"
    assert fila[4] == "5" and fila[5] == "1" and fila[6] == "4"     # ui.table serializa las celdas a texto
    assert any(n["t"] == "kv" and n["key"] == "Vencidos sin cumplir" for n in nodes)
    assert {"Vigentes", "Todos"} <= {n.get("label") for n in nodes if n["t"] == "button"}
    assert "Jonathan" not in json.dumps(tree, ensure_ascii=False)
