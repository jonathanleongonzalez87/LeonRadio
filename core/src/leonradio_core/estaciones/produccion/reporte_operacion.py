"""Reporte de operación del mes (B2d-2): auditoría de TODO lo que se emitió, exportable a `.xlsx`. Solo lectura.

A diferencia del reporte de pauta (B2d-1), que mira lo contratado por cliente, esta auditoría lee **todo el historial del
mes** —todos los `kind` y todos los `status`— porque su valor está justamente en las fallas, los saltos y las
interrupciones (`historial-de-emision.md` §«Operación y auditoría»: «todo lo que suena se registra»). Tampoco es el panel
vivo «Cumplimiento de pauta» (A6b): es el archivo de un mes cerrado.

El mes y la carpeta se eligen igual que en B2b/B2d-1 (`reporte_musical`), de donde se reutilizan los ayudantes de
mes/carpeta/zona/avisos. El `.xlsx` lo arma el builder común `xlsx.build`. El mes es el de la hora de la emisora
(`America/Bogota`): un evento a las 23:30 del 31 cuenta en ese mes. La atribución cliente/contrato de una emisión con
`commitment_id` se toma de `cumplimiento.calcular` (no se vuelven a unir las tablas de compromisos).
"""

from __future__ import annotations

from . import comercial as C
from . import cumplimiento as CU
from . import reporte_musical as RM
from . import xlsx
from ... import sdk
from ...uischema import UI

# Columnas de cada hoja (plan §4). «Valor» (no «Cantidad») porque mezcla conteos, porcentaje, horas y el periodo.
RESUMEN_COLUMNS = ["Concepto", "Valor"]
CRONO_COLUMNS = ["Fecha", "Hora", "Tipo", "Título", "Artista/Detalle", "Duración", "Estado", "Salida", "Fuente",
                 "Cliente/Contrato"]

# Los cuatro estados reales del historial, en orden y en términos del usuario (plan + db.py CHECK de `status`).
# «Emitida» es la misma palabra que usa el reporte de pauta (reporte_pauta.EMISION_TEXTO) para lo que salió completo.
ESTADOS = ("completed", "skipped", "interrupted", "failed")
ESTADO_TEXTO = {"completed": "Emitida", "skipped": "Saltada", "interrupted": "Interrumpida", "failed": "Fallida"}
# Tipos conocidos del historial (singular, para la columna «Tipo» del cronológico); desconocido → «Otro» (nunca crudo).
KIND_TEXTO = {"music": "Música", "jingle": "Jingle", "pisador": "Pisador", "separador": "Separador", "spot": "Cuña",
              "voice": "Voz", "effect": "Efecto", "other": "Otro", "pause": "Pausa"}
# Plurales por tipo (resumen y vista previa): mismos textos que builtin._KIND_LABEL —la pestaña «Eventos» de la
# Botonera los usa—; desconocido → «Otros».
KIND_PLURAL = {"music": "Música", "jingle": "Jingles", "pisador": "Pisadores", "separador": "Separadores",
               "spot": "Cuñas", "voice": "Voces", "effect": "Efectos", "other": "Otros", "pause": "Pausas"}
FUENTE_TEXTO = {"auto": "Automática", "live": "En vivo", "cart": "Botonera", "manual": "Manual"}
SALIDA_TEXTO = {"fm": "FM", "stream": "Streaming", "all": "FM y streaming"}

GENERICO = ("No se pudo exportar el reporte de operación. Vuelve a intentarlo; si sigue igual, avisa a quien "
            "administra la plataforma.")


def _dur(ms) -> str:
    """Duración reproducida como «MM:SS» (o «H:MM:SS» si pasa de la hora); vacío si el fichero no la trae."""
    if ms is None:
        return ""
    s = int(ms) // 1000
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    return f"{h}:{m:02d}:{sec:02d}" if h else f"{m:02d}:{sec:02d}"


def _horas(ms: int) -> str:
    """Σ de milisegundos como «H:MM:SS» (las horas pueden pasar de 24 en un mes). Para el Excel."""
    s = ms // 1000
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    return f"{h}:{m:02d}:{sec:02d}"


def _horas_legible(ms: int) -> str:
    """Σ de milisegundos en unidad legible para el panel: «312 h 45 min» (o «45 min» si no llega a la hora)."""
    s = ms // 1000
    h, rem = divmod(s, 3600)
    m = rem // 60
    return f"{h} h {m:02d} min" if h else f"{m} min"


def _agregados(host, ini: str, fin: str) -> dict:
    """Totales del mes con agregación en la base (`COUNT`/`GROUP BY`/`SUM`), sin materializar cada emisión: lo que el panel
    necesita en cada redibujo. Tres consultas livianas por `idx_playlog_started`. `por_estado` trae los cuatro estados (0
    incluidos); `por_tipo`, cada `kind` presente, más sonado primero; `ms_aire`, Σ `played_ms` solo de lo emitido."""
    with host.db_lock:
        est = host.db.execute("SELECT status, COUNT(*) n FROM playlog WHERE started_at >= ? AND started_at < ? "
                              "GROUP BY status", (ini, fin)).fetchall()
        tip = host.db.execute("SELECT kind, COUNT(*) n FROM playlog WHERE started_at >= ? AND started_at < ? "
                              "GROUP BY kind", (ini, fin)).fetchall()
        aire = host.db.execute("SELECT COALESCE(SUM(played_ms), 0) FROM playlog WHERE status = 'completed' AND "
                               "started_at >= ? AND started_at < ?", (ini, fin)).fetchone()[0]
    por_estado = {e: 0 for e in ESTADOS}
    for r in est:
        if r["status"] in por_estado:
            por_estado[r["status"]] += r["n"]
    por_tipo: dict[str, int] = {}
    for r in tip:
        por_tipo[r["kind"] or ""] = por_tipo.get(r["kind"] or "", 0) + r["n"]
    total = sum(r["n"] for r in tip)
    completed = por_estado["completed"]
    # % emitido: 100 solo si TODO salió completo; si falta algo, se trunca hacia abajo y nunca llega a 100 (no engaña).
    pct = 0 if not total else (100 if completed == total else min(99, 100 * completed // total))
    return {"total": total, "por_estado": por_estado, "pct": pct,
            "por_tipo": sorted(por_tipo.items(), key=lambda kv: (-kv[1], kv[0])), "ms_aire": int(aire)}


def agregados(host, mes: str | None = None) -> dict:
    """Solo los totales del mes para el panel: {periodo, periodo_nombre, total, por_estado, pct, por_tipo, ms_aire}.

    No arma el detalle cronológico (eso solo cuesta al exportar) ni resuelve cliente/contrato: el panel redibuja con
    agregados de la base, no con la lista completa de emisiones."""
    periodo, ini, fin = RM._rango_mes(host.config, mes)
    return {"periodo": periodo, "periodo_nombre": RM._mes_nombre(periodo, host.config), **_agregados(host, ini, fin)}


def datos(host, mes: str | None = None) -> dict:
    """Todo lo que necesita el export: los agregados de `agregados()` más `eventos` (el detalle cronológico).

    Los agregados salen de la base (`_agregados`); el detalle, de una lectura de las mismas filas del mes, así reconcilian.
    La atribución cliente/contrato de las filas etiquetadas sale de `cumplimiento.calcular` (no se reúnen tablas aquí)."""
    periodo, ini, fin = RM._rango_mes(host.config, mes)
    tz = C.zona(host.config)
    ag = _agregados(host, ini, fin)
    with host.db_lock:
        filas = host.db.execute(
            "SELECT started_at, played_ms, kind, title, artist, source, output, commitment_id, status "
            "FROM playlog WHERE started_at >= ? AND started_at < ? ORDER BY started_at, id", (ini, fin)).fetchall()
    cc: dict[int, str] = {}
    if any(r["commitment_id"] is not None for r in filas):
        for row in CU.calcular(host, solo_vigentes=False):
            cc[row["compromiso_id"]] = f"{row['cliente']} · {row['contrato']}"
    eventos = [_evento_fila(r, tz, cc) for r in filas]
    return {"periodo": periodo, "periodo_nombre": RM._mes_nombre(periodo, host.config), **ag, "eventos": eventos}


def _evento_fila(r, tz, cc: dict[int, str]) -> list:
    dt = C.local(r["started_at"], tz)
    cid = r["commitment_id"]
    return [dt.strftime("%d/%m/%Y"), dt.strftime("%H:%M:%S"), KIND_TEXTO.get(r["kind"] or "", "Otro"),
            r["title"] or "", r["artist"] or "", _dur(r["played_ms"]),
            ESTADO_TEXTO.get(r["status"], r["status"] or ""), SALIDA_TEXTO.get(r["output"], r["output"] or ""),
            FUENTE_TEXTO.get(r["source"], r["source"] or ""), cc.get(cid, "") if cid is not None else ""]


def _filas_resumen(d: dict) -> list[list]:
    """Hoja «Resumen de operación» como pares Concepto/Valor, con secciones. Los conteos van como número (Excel suma)."""
    filas: list[list] = [["Periodo", d["periodo_nombre"]], ["Total de emisiones", d["total"]], [],
                         ["Por estado"]]
    filas += [[ESTADO_TEXTO[e], d["por_estado"][e]] for e in ESTADOS]
    filas += [["Porcentaje emitido (%)", d["pct"]], [], ["Por tipo"]]
    filas += [[KIND_PLURAL.get(k, "Otros"), n] for k, n in d["por_tipo"]]
    filas += [[], ["Horas al aire (emitidas, h:mm:ss)", _horas(d["ms_aire"])]]
    return filas


def construir_xlsx(d: dict) -> bytes:
    return xlsx.build([xlsx.Sheet("Resumen de operación", RESUMEN_COLUMNS, _filas_resumen(d)),
                       xlsx.Sheet("Registro cronológico", CRONO_COLUMNS, d["eventos"])])


def exportar(ctx: sdk.Context, mes: str | None, carpeta: str) -> dict:
    """Genera `operacion-AAAA-MM.xlsx` del mes en la carpeta elegida (ETIQUETA de una carpeta permitida, se traduce a su
    ruta real antes de validar con `safe_path`). Devuelve {ruta, periodo, total, completadas}."""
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
    nombre = f"operacion-{d['periodo']}.xlsx"           # nombre fijo y validado; sin texto del usuario en el nombre
    dest = p / nombre
    try:
        dest.write_bytes(data)
    except PermissionError:                             # típico: el archivo del mes abierto en Excel
        raise RM._Aviso(f"No se pudo guardar {nombre}. Si lo tienes abierto en Excel, ciérralo y vuelve a pulsar "
                        "«Exportar a Excel».") from None
    return {"ruta": str(dest), "periodo": d["periodo"], "total": d["total"],
            "completadas": d["por_estado"]["completed"], "por_estado": d["por_estado"]}


# -- comandos ----------------------------------------------------------------------------------------------------------
def _aviso(ctx, aviso: str | None = None, listo: str | None = None, periodo: str | None = None) -> None:
    """Guarda el aviso/«listo» atado al mes al que se refiere, para que no reaparezca al cambiar de mes (como B2b)."""
    ctx.set_state("produccion.roper_aviso", aviso)
    ctx.set_state("produccion.roper_listo", listo)
    ctx.set_state("produccion.roper_msg_mes", periodo)


def register(host: sdk.Host) -> None:
    def campo(ctx, **valores) -> None:
        """Recuerda el mes y la carpeta elegidos (el panel redibuja la vista previa del mes)."""
        if "mes" in valores:
            mes = valores["mes"]
            ctx.set_state("produccion.roper_mes", mes.strip() if isinstance(mes, str) else "")
        if "carpeta" in valores:
            car = valores["carpeta"]
            ctx.set_state("produccion.roper_carpeta", car if isinstance(car, str) else "")
        _aviso(ctx)

    def exportar_cmd(ctx) -> dict | None:
        cfg = ctx._host.config
        mes = RM._mes_efectivo(cfg, ctx.state.get("produccion.roper_mes"))
        carpeta = RM._carpeta_efectiva(ctx._host.places(), ctx.state.get("produccion.roper_carpeta"))
        try:
            res = exportar(ctx, mes, carpeta)
        except RM._Aviso as exc:                        # mensaje pensado para el usuario (sin carpeta, etiqueta, archivo abierto)
            _aviso(ctx, aviso=str(exc), periodo=mes)
            raise ValueError(str(exc)) from None
        except Exception:  # noqa: BLE001 - nunca el texto técnico en pantalla
            sdk.log.exception("Producción: no se pudo exportar el reporte de operación")
            _aviso(ctx, aviso=GENERICO, periodo=mes)
            raise ValueError(GENERICO) from None
        nombre = RM._mes_nombre(res["periodo"], cfg)
        pe = res["por_estado"]
        lineas = [f"Listo: reporte de operación de {nombre} guardado.",
                  f"Archivo: {res['ruta']} ({res['total']} emisiones: {pe['completed']} emitidas, "
                  f"{pe['skipped']} saltadas, {pe['interrupted']} interrumpidas, {pe['failed']} fallidas)",
                  "Tiene dos hojas: «Resumen de operación» y «Registro cronológico».",
                  "Si ya había un reporte de ese mes, se reemplazó."]
        # «El mes aún no termina…» va como aviso (warn), no «ok»: es una salvedad sobre un reporte incompleto.
        warn = "El mes aún no termina: el reporte queda incompleto." if nombre.endswith("(en curso)") else None
        _aviso(ctx, periodo=res["periodo"], listo="\n".join(lineas), aviso=warn)
        return res

    host.register_command("produccion.roper_campo", campo, risk="normal")
    host.register_command("produccion.roper_exportar", exportar_cmd, risk="archivos")


# -- panel -------------------------------------------------------------------------------------------------------------
class ReporteOperacionPanel(sdk.Editor):
    id, label, icon = "produccion.reporte_operacion", "Reporte de operación", "⬡"
    station = "produccion"

    def draw(self, ui: UI, ctx: sdk.Context) -> None:
        ui.label("Reporte de operación del mes", "title")
        ui.label("Excel del mes con todo lo que salió al aire, también lo que se saltó, se cortó o falló: el registro de "
                 "cómo operó la emisora. Para ver la pauta por cliente abre «Reporte de pauta»; para el estado de hoy, "
                 "«Cumplimiento de pauta»; para la música, «Reporte musical».", "muted")
        cfg = ctx._host.config
        st = ctx.state
        places = ctx._host.places()
        mes_val = RM._mes_efectivo(cfg, st.get("produccion.roper_mes"))
        meses = RM._meses_recientes(cfg)
        if mes_val not in [o["value"] for o in meses]:                 # un mes elegido fuera de los últimos 12: se sigue viendo
            meses.insert(0, {"value": mes_val, "label": RM._mes_nombre(mes_val, cfg)})
        fields = [{"key": "mes", "label": "Mes", "kind": "select", "value": mes_val, "options": meses}]
        if places:
            fields.append({"key": "carpeta", "label": "Guardar en", "kind": "select",
                           "value": RM._carpeta_efectiva(places, st.get("produccion.roper_carpeta")),
                           "options": [lab for lab, _ in places]})
        ui.form("produccion.roper_campo", fields)
        if not places:
            ui.label(RM.SIN_CARPETAS, "warn")
        try:
            d = agregados(ctx._host, mes_val)           # solo agregados: el detalle cronológico solo se arma al exportar
        except Exception as exc:  # noqa: BLE001
            if isinstance(exc, ValueError) and str(exc) == RM.MSG_MES:   # solo el aviso de mes se muestra tal cual
                ui.label(str(exc), "warn")
                return
            sdk.log.exception("Producción: no se pudo leer el reporte de operación")
            ui.label("No se pudo leer el historial del mes. Vuelve a intentarlo; si sigue igual, avisa a quien "
                     "administra la plataforma.", "warn")
            ui.button("Reintentar", "produccion.roper_campo", {})
            return
        ui.separator()
        self._resumen(ui, d, RM._mes_nombre(mes_val, cfg), bool(places),
                      st if st.get("produccion.roper_msg_mes") == mes_val else {})

    def _resumen(self, ui: UI, d: dict, nombre: str, hay_carpetas: bool, msg: dict) -> None:
        pe = d["por_estado"]
        ui.kv("Mes", nombre)
        ui.kv("Emisiones registradas", d["total"])
        if not d["total"]:
            ui.label(f"No hay emisiones registradas en {nombre}. Elige otro mes en la lista de arriba.", "muted")
            return
        ui.kv("Emitidas", f"{pe['completed']} ({d['pct']}%)")
        ui.kv("Saltadas", pe["skipped"])
        ui.kv("Interrumpidas", pe["interrupted"])
        ui.kv("Fallidas", pe["failed"])
        ui.kv("Horas al aire", _horas_legible(d["ms_aire"]))
        ui.label("«Horas al aire» suma solo la duración de lo emitido completo. Una emisión interrumpida salió al aire en "
                 "parte, pero no suma aquí; saltadas y fallidas tampoco. Todas quedan en el Excel para la auditoría.",
                 "muted")
        tipos = [[KIND_PLURAL.get(k, "Otros"), n] for k, n in d["por_tipo"][:20]]
        ui.table(["Tipo", "Cantidad"], tipos)
        if len(d["por_tipo"]) > 20:
            ui.label(f"Se muestran los 20 tipos más frecuentes de {len(d['por_tipo'])}; el Excel los trae todos.", "muted")
        for linea in (msg.get("produccion.roper_aviso") or "").split("\n"):   # éxito/error justo encima del botón
            if linea:
                ui.label(linea, "warn")
        for linea in (msg.get("produccion.roper_listo") or "").split("\n"):
            if linea:
                ui.label(linea, "ok")
        if hay_carpetas:
            ui.label("Se guardará como operacion-AAAA-MM.xlsx; si ya existe en esa carpeta, se reemplaza.", "muted")
            if nombre.endswith("(en curso)"):
                ui.label("El mes aún no termina: lo que salga al aire después no estará.", "muted")
            with ui.row():
                ui.button("Exportar a Excel", "produccion.roper_exportar")
