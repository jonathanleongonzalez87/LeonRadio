"""Reporte de pauta por cliente del mes (B2d-1): contratado vs emitido, exportable a `.xlsx`. Solo lectura.

No reimplementa el cálculo de A6b: toma de `cumplimiento.calcular(solo_vigentes=False)` el contratado, el emitido
acumulado, los faltan, el estado, la cuña, la franja, el contrato y el cliente de cada compromiso. Lo único nuevo es
**«Emitido en el mes»**, que sale de `cumplimiento.emitido_en_rango` (la misma atribución, acotada al rango del mes), para
no duplicar la lógica. El mes y la carpeta se eligen igual que en B2b (`reporte_musical`), de donde se reutilizan los
ayudantes de mes/carpeta/zona/avisos. El `.xlsx` lo arma el builder común `xlsx.build`.

«Por mes» NO prorratea lo contratado (decisión del plan): se muestra el contratado total del compromiso, su vigencia, lo
emitido en el mes y lo emitido acumulado; el % de cumplimiento es sobre el acumulado (contratado ≥ 1), no sobre un
prorrateo mensual. El mes es el de la hora de la emisora (`America/Bogota`): una emisión a las 23:30 del 31 cuenta en ese mes.
"""

from __future__ import annotations

from datetime import datetime

from . import comercial as C
from . import cumplimiento as CU
from . import reporte_musical as RM
from . import xlsx
from .paneles import NOTA_CUMPLIMIENTO       # A6b: qué cuenta el cálculo (una sola redacción para el panel y el reporte)
from ... import sdk
from ...uischema import UI

# Columnas de cada hoja (plan §2). El acumulado y el estado son «a hoy» (toda la vigencia), no al cierre del mes.
PAUTA_COLUMNS = ["Cliente", "Contrato", "Cuña", "Franja", "Vigencia", "Contratado", "Emitido en el mes",
                 "Emitido acumulado (hasta hoy)", "Faltan", "% cumplimiento", "Estado (hoy)"]
EMISIONES_COLUMNS = ["Fecha", "Hora", "Cliente", "Contrato", "Cuña", "Franja contratada", "Estado de emisión"]

ESTADO_TEXTO = {"por empezar": "Por empezar", "en curso": "En curso", "atrasado": "Atrasado",
                "cumplido": "Cumplido", "vencido": "Vencido"}
# El historial guarda el estado de cada emisión; se muestra en términos del usuario (plan: «Estado de emisión»).
EMISION_TEXTO = {"completed": "Emitida", "skipped": "Saltada", "interrupted": "Interrumpida", "failed": "Fallida"}

GENERICO = ("No se pudo exportar el reporte de pauta. Vuelve a intentarlo; si sigue igual, avisa a quien "
            "administra la plataforma.")
NOTA_COMPARTIDA = ("Cuña compartida: emisiones sin etiquetar pueden contarse en más de un cliente "
                   "(se resuelve al etiquetar).")


def _vigencia(com: dict, tz) -> str:
    """«01/12/2026 – 31/12/2026» en días de la emisora (el último día incluido, no la medianoche siguiente)."""
    return f"{C.fecha_corta(C.dia_inicio(com['window_start'], tz))} – {C.fecha_corta(C.dia_final(com['window_end'], tz))}"


def _emisiones_mes(host, coms: list[dict], ini: str, fin: str, tz, info: dict) -> list[list]:
    """Detalle cronológico de las emisiones del mes atribuibles a esos compromisos (todos los estados, para la auditoría).

    Misma atribución que `emitido_en_rango` pero conservando cada fila y su estado: la etiquetada cuenta para su
    compromiso; la no etiquetada, para cada compromiso de esa cuña cuya ventana y franja la contienen (una fila por
    atribución, así una cuña compartida aparece una vez por compromiso, igual que se cuenta). `info[cid]` trae el
    cliente/contrato/cuña/franja de ese compromiso. Ordenado por hora de emisión y contrato."""
    if not coms:
        return []
    ventanas = {c["id"]: (CU._utc(c["window_start"]), CU._utc(c["window_end"])) for c in coms}
    por_cuna: dict[int, list[dict]] = {}
    for c in coms:
        if c["asset_id"] is not None:
            por_cuna.setdefault(c["asset_id"], []).append(c)
    ids = [c["id"] for c in coms]
    cunas = sorted(por_cuna)
    clausula = [f"commitment_id IN ({','.join('?' * len(ids))})"]
    params: list = [ini, fin, *ids]
    if cunas:
        clausula.append(f"(commitment_id IS NULL AND asset_id IN ({','.join('?' * len(cunas))}))")
        params += cunas
    sql = ("SELECT started_at, asset_id, commitment_id, status FROM playlog "
           "WHERE started_at >= ? AND started_at < ? AND (" + " OR ".join(clausula) + ")")
    with host.db_lock:
        filas = host.db.execute(sql, params).fetchall()
    out: list[tuple] = []
    for r in filas:
        cid = r["commitment_id"]
        if cid is not None:
            emparejados = [cid] if cid in ventanas else []
        else:
            sa = CU._utc(r["started_at"])
            t = (sa.astimezone(tz) if tz else sa.astimezone()).time()
            emparejados = [c["id"] for c in por_cuna.get(r["asset_id"], [])
                           if ventanas[c["id"]][0] <= sa < ventanas[c["id"]][1]
                           and CU._franja_ok(c["daypart_start"], c["daypart_end"], t)]
        for mid in emparejados:
            d = info[mid]
            local = C.local(r["started_at"], tz)
            out.append((r["started_at"], d["contrato"],
                        [local.strftime("%d/%m/%Y"), local.strftime("%H:%M:%S"), d["cliente"], d["contrato"],
                         d["cuna"], d["franja"], EMISION_TEXTO.get(r["status"], r["status"] or "")]))
    out.sort(key=lambda x: (x[0], x[1]))
    return [fila for _sa, _con, fila in out]


def datos(host, mes: str | None = None) -> dict:
    """Todo lo que necesitan el panel y el export de un mes: {periodo, pautas, emisiones, totales}.

    `pautas`: una fila por compromiso cuya vigencia intersecta el mes, con contratado/emitido/estado. `emisiones`: detalle
    cronológico del mes. `totales`: sumas para la vista previa. Reutiliza la caché de `cumplimiento.calcular`."""
    periodo, ini, fin = RM._rango_mes(host.config, mes)
    tz = C.zona(host.config)
    base = {r["compromiso_id"]: r for r in CU.calcular(host, solo_vigentes=False)}
    coms = C.todas(host.entities, "compromiso")
    ini_dt, fin_dt = CU._utc(ini), CU._utc(fin)
    # del mes: la vigencia del compromiso intersecta el mes (window_start < fin y window_end > ini).
    coms_mes = [c for c in coms if CU._utc(c["window_start"]) < fin_dt and CU._utc(c["window_end"]) > ini_dt]
    emitido_mes = CU.emitido_en_rango(host, coms_mes, ini, fin, tz)

    info: dict = {}
    pautas: list[dict] = []
    for c in coms_mes:
        r = base.get(c["id"])
        if r is None:                                   # archivado entre calcular() y la lectura: se omite
            continue
        info[c["id"]] = {"cliente": r["cliente"], "contrato": r["contrato"], "cuna": r["cuna"], "franja": r["franja"]}
        contratado, acum = r["contratado"], r["emitido"]
        pautas.append({"_cid": c["id"], "cliente": r["cliente"], "contrato": r["contrato"], "cuna": r["cuna"],
                       "franja": r["franja"], "vigencia": _vigencia(c, tz), "contratado": contratado,
                       "emitido_mes": emitido_mes.get(c["id"], 0), "emitido_acum": acum, "faltan": r["faltan"],
                       "pct": round(100 * acum / contratado) if contratado else 0, "estado": r["estado"],
                       "compartida": r["compartida"]})
    pautas.sort(key=lambda p: (p["cliente"].lower(), p["contrato"], p["_cid"]))

    emisiones = _emisiones_mes(host, coms_mes, ini, fin, tz, info)
    totales = {"pautas": len(pautas), "contratado": sum(p["contratado"] for p in pautas),
               "emitido_mes": sum(p["emitido_mes"] for p in pautas),
               "emitido_acum": sum(p["emitido_acum"] for p in pautas), "registradas": len(emisiones)}
    return {"periodo": periodo, "pautas": pautas, "emisiones": emisiones, "totales": totales,
            "hay_compromisos": bool(coms)}


def _cuna_txt(p: dict) -> str:
    return f"{p['cuna']} · cuña compartida" if p["compartida"] else p["cuna"]


def _filas_pauta(pautas: list[dict]) -> list[list]:
    # «% cumplimiento» va como entero (número), no «NN%»: así Excel ordena y filtra bien la columna.
    return [[p["cliente"], p["contrato"], _cuna_txt(p), p["franja"], p["vigencia"], p["contratado"], p["emitido_mes"],
             p["emitido_acum"], p["faltan"], p["pct"], ESTADO_TEXTO.get(p["estado"], p["estado"])]
            for p in pautas]


def construir_xlsx(d: dict) -> bytes:
    filas = _filas_pauta(d["pautas"])
    if any(p["compartida"] for p in d["pautas"]):       # nota al pie de la hoja cuando hay cuñas compartidas
        filas += [[], [NOTA_COMPARTIDA]]
    return xlsx.build([xlsx.Sheet("Pauta por cliente", PAUTA_COLUMNS, filas),
                       xlsx.Sheet("Emisiones del mes", EMISIONES_COLUMNS, d["emisiones"])])


def _plural(n: int, sing: str, plur: str) -> str:
    return sing if n == 1 else plur


def _conteo_exito(res: dict) -> str:
    """«12 pautas, 340 emitidas; el Excel lista además 8 saltadas o fallidas» (omite el resto si todo lo registrado salió)."""
    pautas, emitidas = res["pautas"], res["emitido_mes"]
    nc = res["registradas"] - emitidas
    txt = f"{pautas} {_plural(pautas, 'pauta', 'pautas')}, {emitidas} {_plural(emitidas, 'emitida', 'emitidas')}"
    if nc:
        txt += f"; el Excel lista además {nc} {_plural(nc, 'saltada o fallida', 'saltadas o fallidas')}"
    return txt


def exportar(ctx: sdk.Context, mes: str | None, carpeta: str) -> dict:
    """Genera `pauta-AAAA-MM.xlsx` del mes en la carpeta elegida (ETIQUETA de una carpeta permitida, se traduce a su ruta
    real antes de validar con `safe_path`). Devuelve {ruta, periodo, pautas, emitido_mes}."""
    places = ctx._host.places()
    if not places:
        raise RM._Aviso(RM.SIN_CARPETAS)
    etiqueta = carpeta.strip() if isinstance(carpeta, str) else ""
    ruta = next((p for label, p in places if label == etiqueta), None)
    if ruta is None:
        raise RM._Aviso(RM.SIN_ETIQUETA)
    d = datos(ctx._host, mes)
    data = construir_xlsx(d)
    p = ctx.safe_path(str(ruta), "dir")                 # defensa: la carpeta debe caer dentro de las permitidas
    nombre = f"pauta-{d['periodo']}.xlsx"               # nombre fijo y validado; sin texto del usuario en el nombre
    dest = p / nombre
    try:
        dest.write_bytes(data)
    except PermissionError:                             # típico: el archivo del mes abierto en Excel
        raise RM._Aviso(f"No se pudo guardar {nombre}. Si lo tienes abierto en Excel, ciérralo y vuelve a pulsar "
                        "«Exportar a Excel».") from None
    return {"ruta": str(dest), "periodo": d["periodo"], "pautas": d["totales"]["pautas"],
            "emitido_mes": d["totales"]["emitido_mes"], "registradas": d["totales"]["registradas"]}


# -- comandos ----------------------------------------------------------------------------------------------------------
def _aviso(ctx, aviso: str | None = None, listo: str | None = None, periodo: str | None = None) -> None:
    """Guarda el aviso/«listo» atado al mes al que se refiere, para que no reaparezca al cambiar de mes (como B2b)."""
    ctx.set_state("produccion.rpauta_aviso", aviso)
    ctx.set_state("produccion.rpauta_listo", listo)
    ctx.set_state("produccion.rpauta_msg_mes", periodo)


def register(host: sdk.Host) -> None:
    def campo(ctx, **valores) -> None:
        """Recuerda el mes y la carpeta elegidos (el panel redibuja la vista previa del mes)."""
        if "mes" in valores:
            mes = valores["mes"]
            ctx.set_state("produccion.rpauta_mes", mes.strip() if isinstance(mes, str) else "")
        if "carpeta" in valores:
            car = valores["carpeta"]
            ctx.set_state("produccion.rpauta_carpeta", car if isinstance(car, str) else "")
        _aviso(ctx)

    def exportar_cmd(ctx) -> dict | None:
        cfg = ctx._host.config
        mes = RM._mes_efectivo(cfg, ctx.state.get("produccion.rpauta_mes"))
        carpeta = RM._carpeta_efectiva(ctx._host.places(), ctx.state.get("produccion.rpauta_carpeta"))
        try:
            res = exportar(ctx, mes, carpeta)
        except RM._Aviso as exc:                        # mensaje pensado para el usuario (sin carpeta, etiqueta, archivo abierto)
            _aviso(ctx, aviso=str(exc), periodo=mes)
            raise ValueError(str(exc)) from None
        except Exception:  # noqa: BLE001 - nunca el texto técnico en pantalla
            sdk.log.exception("Producción: no se pudo exportar el reporte de pauta")
            _aviso(ctx, aviso=GENERICO, periodo=mes)
            raise ValueError(GENERICO) from None
        nombre = RM._mes_nombre(res["periodo"], cfg)
        hoy = datetime.now(RM._tz(cfg)).strftime("%d/%m/%Y")
        lineas = [f"Listo: reporte de pauta de {nombre} guardado.",
                  f"Archivo: {res['ruta']} ({_conteo_exito(res)})",
                  f"Los acumulados y el estado están calculados al {hoy}.",
                  "Si ya había un reporte de ese mes, se reemplazó."]
        if nombre.endswith("(en curso)"):
            lineas.append("El mes aún no termina: el reporte queda incompleto.")
        _aviso(ctx, periodo=res["periodo"], listo="\n".join(lineas))
        return res

    host.register_command("produccion.rpauta_campo", campo, risk="normal")
    host.register_command("produccion.rpauta_exportar", exportar_cmd, risk="archivos")


# -- panel -------------------------------------------------------------------------------------------------------------
class ReportePautaPanel(sdk.Editor):
    id, label, icon = "produccion.reporte_pauta", "Reporte de pauta", "⬡"
    station = "produccion"

    def draw(self, ui: UI, ctx: sdk.Context) -> None:
        ui.label("Reporte de pauta del mes", "title")
        ui.label("Excel del mes para guardar o entregar: la pauta de cada cliente (lo contratado frente a lo que salió "
                 "al aire) y el detalle de cada emisión. Para ver cómo va la pauta hoy, en pantalla, abre «Cumplimiento "
                 "de pauta»; este reporte es el archivo de un mes cerrado.", "muted")
        ui.label("La hoja «Emisiones del mes» lista todo lo registrado, también lo saltado, interrumpido o fallido; la "
                 "columna «Estado de emisión» lo indica. En «Emitido en el mes» solo cuentan las emitidas.", "muted")
        ui.label(NOTA_CUMPLIMIENTO, "muted")
        cfg = ctx._host.config
        st = ctx.state
        places = ctx._host.places()
        mes_val = RM._mes_efectivo(cfg, st.get("produccion.rpauta_mes"))
        meses = RM._meses_recientes(cfg)
        if mes_val not in [o["value"] for o in meses]:                 # un mes elegido fuera de los últimos 12: se sigue viendo
            meses.insert(0, {"value": mes_val, "label": RM._mes_nombre(mes_val, cfg)})
        fields = [{"key": "mes", "label": "Mes", "kind": "select", "value": mes_val, "options": meses}]
        if places:
            fields.append({"key": "carpeta", "label": "Guardar en", "kind": "select",
                           "value": RM._carpeta_efectiva(places, st.get("produccion.rpauta_carpeta")),
                           "options": [lab for lab, _ in places]})
        ui.form("produccion.rpauta_campo", fields)
        if not places:
            ui.label(RM.SIN_CARPETAS, "warn")
        try:
            d = datos(ctx._host, mes_val)
        except ValueError as exc:
            ui.label(str(exc), "warn")
            return
        except Exception:  # noqa: BLE001
            sdk.log.exception("Producción: no se pudo leer el reporte de pauta")
            ui.label("No se pudo leer la pauta del mes. Vuelve a intentarlo; si sigue igual, avisa a quien administra "
                     "la plataforma.", "warn")
            ui.button("Reintentar", "produccion.rpauta_campo", {})
            return
        ui.separator()
        self._resumen(ui, d, RM._mes_nombre(mes_val, cfg), bool(places),
                      st if st.get("produccion.rpauta_msg_mes") == mes_val else {})

    def _resumen(self, ui: UI, d: dict, nombre: str, hay_carpetas: bool, msg: dict) -> None:
        pautas = d["pautas"]
        t = d["totales"]
        ui.kv("Mes", nombre)
        ui.kv("Pautas con vigencia en el mes", t["pautas"])
        ui.kv("Emitidas en el mes", t["emitido_mes"])
        if not pautas:
            if d["hay_compromisos"]:
                ui.label(f"No hay pautas con vigencia en {nombre}. Elige otro mes.", "muted")
            else:
                ui.label("Aún no hay pautas registradas. Crea la primera en «Comercial» › pestaña «Pauta» y "
                         "vuelve aquí.", "muted")
            return
        reg, emi = t["registradas"], t["emitido_mes"]
        ui.kv("Registradas en el mes", f"{reg} ({emi} emitidas, {reg - emi} no completadas)")
        ui.kv("Atrasadas", sum(1 for p in pautas if p["estado"] == "atrasado"))
        ui.kv("Vencidas sin cumplir", sum(1 for p in pautas if p["estado"] == "vencido"))
        if emi == 0:
            ui.label(f"Ninguna cuña salió al aire en {nombre}. Puedes exportar igual.", "muted")
        orden = sorted(pautas, key=lambda p: (p["estado"] != "atrasado", p["estado"] != "vencido"))   # atrasadas primero
        filas = [[p["cliente"], p["contrato"], _cuna_txt(p), p["contratado"], p["emitido_mes"], p["emitido_acum"],
                  p["faltan"], f"{p['pct']}%", ESTADO_TEXTO.get(p["estado"], p["estado"])] for p in orden[:20]]
        ui.table(["Cliente", "Contrato", "Cuña", "Contratado", "Emitido mes", "Emitido acum.", "Faltan", "% cumpl.",
                  "Estado"], filas, narrow_hide=[1, 2])
        if len(pautas) > 20:
            ui.label(f"Se muestran las primeras 20 de {len(pautas)}; el Excel las trae todas.", "muted")
        if any(p["compartida"] for p in pautas):
            ui.label(NOTA_COMPARTIDA, "muted")
        ui.label("Atrasado: va por debajo de lo esperado a hoy. Vencido: terminó la vigencia sin llegar a lo "
                 "contratado.", "muted")
        for linea in (msg.get("produccion.rpauta_aviso") or "").split("\n"):   # éxito/error justo encima del botón
            if linea:
                ui.label(linea, "warn")
        for linea in (msg.get("produccion.rpauta_listo") or "").split("\n"):
            if linea:
                ui.label(linea, "ok")
        if hay_carpetas:
            with ui.row():
                ui.button("Exportar a Excel", "produccion.rpauta_exportar")
