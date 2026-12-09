"""Generador de la cola de la Emisión desde la parrilla (A4b): PROPONE una lista de ficheros para 1–4 horas y, solo si el
operador lo pide, la agrega AL FINAL de la Emisión. No reordena, no vacía, no reemplaza nada y no escribe en la base.

`proponer` es una función pura (lee la parrilla, los relojes, las fórmulas y la biblioteca; no escribe). Los ficheros completos
(con ruta, que el motor necesita) viven solo en el servidor; al navegador llega un resumen sin rutas. Todo SQL va parametrizado y
los nombres de columna salen solo de `dimensiones.condicion_sql`.
"""

from __future__ import annotations

import random
import re
import secrets
import threading
import time
from datetime import date, datetime, timedelta

from ... import sdk
from ...engine import files
from . import dimensiones, formulas, momentos, parrilla

MAX_HORAS = 4
MAX_CANCIONES_ESPACIO = 40
VENCE_S = 30 * 60
MAX_FICHEROS = 400
UMBRAL = 0.10                                      # diferencia entre lo propuesto y lo planeado que ya merece un aviso
DIAS_CORTOS = ("lun", "mar", "mié", "jue", "vie", "sáb", "dom")
HORA = re.compile(r"^([01]\d|2[0-3]):00$")
SIN_PROPUESTA = "no hay propuesta: pulsa «Proponer»"
RESERVADOS = ("Tanda", "Nota", "Marcador")      # filas que reservan tiempo sin audio propio
TIPO_FILA = {"musica": "Música", "biblioteca": "Pieza", "hueco": "Tanda", "nota": "Nota", "marcador": "Marcador"}


def _ts() -> float:
    return time.time()


def _ahora(host) -> datetime:
    tz = parrilla.zona(host.config)
    return datetime.now(tz) if tz else datetime.now().astimezone()


def _local(host, cuando: datetime) -> datetime:
    """`cuando` en la zona de la emisora (naive = ya es hora local)."""
    tz = parrilla.zona(host.config)
    if cuando.tzinfo is None:
        return cuando.replace(tzinfo=tz) if tz else cuando.astimezone()
    return cuando.astimezone(tz) if tz else cuando.astimezone()


def _mmss(s: float) -> str:
    s = int(round(abs(s)))
    return f"{s // 60}:{s % 60:02d}"


def _hora_en_punto(loc: datetime) -> datetime:
    base = loc.replace(minute=0, second=0, microsecond=0)
    return base if loc == base else base + timedelta(hours=1)


def _horas_validas(horas) -> int:
    if isinstance(horas, bool) or not isinstance(horas, int) or not 1 <= horas <= MAX_HORAS:
        raise ValueError(f"elige entre 1 y {MAX_HORAS} horas")
    return horas


class _Armado:
    """Lo que `proponer` lee y reparte: cachés de la llamada (una consulta de candidatas por `kind` + categoría) y las piezas ya usadas."""

    def __init__(self, host, semilla: int) -> None:
        self.host, self.reg = host, host.entities
        self.rng = random.Random(semilla)
        self.usadas: set[int] = set()
        self._momentos: dict = {}
        self._categorias: dict = {}
        self._candidatas_cache: dict = {}
        self._relojes: dict = {}
        self.avisos: list[str] = []
        self.avisos_protegidos: list[str] = []
        self.entradas: list[dict] = []             # en orden: {fila, item?, aid?, protegido}

    # -- lecturas con caché ---------------------------------------------------------------------------------------------
    def momento(self, id) -> dict | None:
        if id is None:
            return None
        if id not in self._momentos:
            try:
                self._momentos[id] = self.reg.get("momento", id)
            except ValueError:
                self._momentos[id] = None
        return self._momentos[id]

    def categoria(self, id) -> tuple[str, list[dict]]:
        if id not in self._categorias:
            try:
                nombre = self.reg.get("categoria", id)["nombre"]
            except ValueError:
                nombre = "(categoría no disponible)"
            self._categorias[id] = (nombre, parrilla.criterios_de(self.reg, id))
        return self._categorias[id]

    def reloj(self, id) -> dict | None:
        if id not in self._relojes:
            try:
                fila = self.reg.get("reloj", id)
            except ValueError:
                self._relojes[id] = None
                return None
            slots = sorted(parrilla.todas(self.reg, "reloj_slot", where={"reloj_id": id}), key=lambda s: (s["orden"], s["id"]))
            if fila["archived"]:
                slots = []
            plano = formulas.reloj_plano(self.reg, fila) if slots else None
            ranking = ""
            if plano and plano["formula"] and plano["formula"]["tipo"] == "top":
                try:
                    ranking = self.reg.get("ranking", self.reg.get("formula", fila["formula_id"])["ranking_id"])["nombre"]
                except ValueError:
                    ranking = ""
            self._relojes[id] = {"fila": fila, "slots": slots, "plano": plano, "ranking": ranking, "top": None}
        return self._relojes[id]

    def candidatas(self, kind: str, criterios: list[dict]) -> tuple[list[int], dict[int, int]]:
        """`(ids por id, {id: duration_ms})` de las piezas activas de ese `kind` que cumplen los criterios. Una consulta por combinación."""
        clave = (kind, tuple((c["dimension"], c["valor"]) for c in criterios))
        if clave not in self._candidatas_cache:
            cond, params = dimensiones.condicion_sql(criterios)
            with self.host.db_lock:
                filas = self.host.db.execute(
                    "SELECT id, duration_ms FROM assets WHERE status = 'active' AND kind = ? AND duration_ms > 0"
                    + (f" AND {cond}" if cond else "") + " ORDER BY id", [kind, *params]).fetchall()
            self._candidatas_cache[clave] = ([f[0] for f in filas], {f[0]: f[1] for f in filas})
        return self._candidatas_cache[clave]

    def top_disponible(self, reloj: dict) -> dict[int, int]:
        """`{pieza_id: duration_ms}` de las piezas del ranking que siguen siendo música activa (una consulta por reloj)."""
        if reloj["top"] is None:
            ids = sorted(set(reloj["plano"]["formula"]["ranking"]["items"].values()))
            filas = []
            if ids:
                with self.host.db_lock:
                    filas = self.host.db.execute(
                        "SELECT id, duration_ms FROM assets WHERE status = 'active' AND kind = 'music' AND duration_ms > 0 "
                        f"AND id IN ({', '.join('?' * len(ids))})", ids).fetchall()
            reloj["top"] = {f[0]: f[1] for f in filas}
        return reloj["top"]

    def elegir(self, ids: list[int]) -> int | None:
        """Una pieza no usada: muestreo con rechazo (máx. 8 intentos) y, si no hay suerte, la lista de las libres."""
        if not ids:
            return None
        for _ in range(8):
            a = ids[self.rng.randrange(len(ids))]
            if a not in self.usadas:
                return a
        libres = [a for a in ids if a not in self.usadas]
        return self.rng.choice(libres) if libres else None

    # -- salida ----------------------------------------------------------------------------------------------------------
    def agregar(self, hora: str, tipo: str, titulo: str, espacio: str, duracion_s: float, en_cola: bool,
                item: dict | None = None, aid: int | None = None, protegido: bool = False) -> None:
        if item is not None and protegido:
            item["protegido"] = True
        self.entradas.append({"fila": {"tipo": tipo, "titulo": titulo, "artista": "", "duracion_s": duracion_s,
                                       "en_cola": en_cola, "espacio": espacio, "hora": hora},
                              "item": item, "aid": aid, "protegido": protegido, "hora": hora})

    def avisar(self, texto: str, protegido: bool = False) -> None:
        (self.avisos_protegidos if protegido else self.avisos).append(texto)


def _comportamiento(slot: dict, momento: dict | None) -> tuple[str, str | None]:
    """`(comportamiento, kind)` de un espacio: si trae momento manda `momentos.comportamiento`, nunca `tipo`."""
    if momento is not None:
        comp = momento["comportamiento"]
        return comp, (momento["kind"] or momentos.tipo_de(momento)) if comp == "biblioteca" else None
    tipo = slot["tipo"]
    if tipo == "musica":
        return "musica", "music"
    if tipo in ("jingle", "pisador", "separador"):
        return "biblioteca", tipo
    if tipo == "tanda":
        return "hueco", None
    return "nota", None                                  # mencion


def _cancion(entrada: dict, formula: dict | None, k0: int, i: int) -> dict:
    """La canción `i` de un espacio: la de la lista estimada de `resolver_musica`; más allá, la fórmula continúa por su cuenta."""
    cs = entrada["canciones"]
    if i < len(cs):
        return cs[i]
    if cs[0]["origen"] == "espacio" or not formula:
        return dict(cs[-1])
    k = k0 + i
    if formula["tipo"] == "patron":
        pat = formulas.expandir(formula["pasos"])
        return {"categoria_id": pat[k % len(pat)], "origen": "formula", "posicion": None, "pieza_id": None}
    r = formula["ranking"]
    pos = r["tamano"] - k if formula.get("sentido", "regresivo") == "regresivo" else k + 1
    if 1 <= pos <= r["tamano"]:
        return {"categoria_id": None, "origen": "formula", "posicion": pos, "pieza_id": r["items"].get(pos)}
    return {"categoria_id": None, "origen": None, "posicion": None, "pieza_id": None}


def _musica(a: _Armado, hora: str, slot: dict, nombre_slot: str, donde: str, entrada: dict, reloj: dict, k0: int) -> None:
    """Llena el bloque canción por canción con la duración REAL y se detiene en la que deja la suma más cerca del objetivo."""
    formula = reloj["plano"]["formula"]
    propio = entrada["canciones"][0]["origen"] == "espacio"
    top = bool(formula and formula["tipo"] == "top" and not propio)
    objetivo = (slot["duracion_obj_s"] or 0) * 1000
    elegidas: list[int] = []
    total, i = 0, 0
    cat_nombre = ""
    while len(elegidas) < MAX_CANCIONES_ESPACIO and i < 200:
        if elegidas and (objetivo <= 0 or total >= objetivo):
            break
        c = _cancion(entrada, formula, k0, i)
        i += 1
        if top:
            if c["posicion"] is None:
                a.avisar(f"el Top cubre solo {formula['ranking']['tamano']} de las {max(len(entrada['canciones']), i)} "
                         f"canciones de este espacio ({donde})")
                break
            pid = c["pieza_id"]
            dur = a.top_disponible(reloj).get(pid) if pid is not None else None
            if dur is None:
                a.avisar(f"la posición {c['posicion']} del ranking «{reloj['ranking']}» no tiene una canción disponible")
                continue
            if pid in a.usadas:
                a.avisar(f"la posición {c['posicion']} del ranking «{reloj['ranking']}» ya está en la propuesta: se omite")
                continue
            aid = pid
        else:
            criterios = []
            if c["categoria_id"] is not None:
                cat_nombre, criterios = a.categoria(c["categoria_id"])
            ids, durs = a.candidatas("music", criterios)
            aid = a.elegir(ids)
            if aid is None:
                etiqueta = f" «{cat_nombre}»" if c["categoria_id"] is not None else ""
                if elegidas:
                    a.avisar(f"no hay más piezas para música{etiqueta} ({donde}): el bloque quedó más corto")
                else:
                    a.avisar(f"sin piezas para música{etiqueta} ({donde})")
                break
            dur = durs[aid]
        if elegidas and total + dur > objetivo and total + dur - objetivo > objetivo - total:
            break                                    # esta canción dejaría la suma más lejos del objetivo que la actual
        elegidas.append(aid)
        a.usadas.add(aid)
        total += dur
    for aid in elegidas:
        a.agregar(hora, "Música", "", nombre_slot, 0, True, aid=aid)


def _espacio(a: _Armado, hora: str, reloj: dict, idx: int, slot: dict, entradas: dict, k0: int) -> None:
    momento = a.momento(slot["momento_id"])
    comp, kind = _comportamiento(slot, momento)
    nombre_slot = slot["etiqueta"] or (momento["nombre"] if momento else parrilla.TIPOS.get(slot["tipo"], slot["tipo"]))
    donde = f"espacio {idx + 1} del reloj «{reloj['fila']['nombre']}»"
    obj = slot["duracion_obj_s"] or 0
    protegido = bool(momento and momento["protegido"])
    params = {"duracion_obj_s": obj, "momento_id": slot["momento_id"]}
    if comp == "musica":
        _musica(a, hora, slot, nombre_slot, donde, entradas[slot["id"]], reloj, k0)
    elif comp == "biblioteca":
        ids, _ = a.candidatas(kind, [])
        aid = a.elegir(ids)
        if aid is not None:
            a.usadas.add(aid)
            a.agregar(hora, TIPO_FILA["biblioteca"], "", nombre_slot, 0, True, aid=aid, protegido=protegido)
        elif protegido:
            titulo = f"FALTA: {momento['nombre']} (sin piezas)"
            a.avisar(f"{titulo}: {donde}; no hay piezas de tipo «{kind}»", protegido=True)
            a.agregar(hora, "Marcador", titulo, nombre_slot, obj, True, files.event_file("marker", titulo, **params),
                      protegido=True)
        else:
            a.avisar(f"sin piezas para {nombre_slot} ({donde})")
    elif comp == "hueco":
        if momento is None or momento["nombre_norm"] == "tanda":
            titulo = next(t["title"] for t in files.templates() if t["key"] == "marca-tanda")
        else:
            titulo = f"Hueco: {momento['nombre']}"
        a.agregar(hora, TIPO_FILA["hueco"], titulo, nombre_slot, obj, True, files.event_file("marker", titulo, **params),
                  protegido=protegido)
    elif comp == "nota":
        a.agregar(hora, TIPO_FILA["nota"], nombre_slot, nombre_slot, obj, True, files.other_file("note", nombre_slot, **params),
                  protegido=protegido)
    else:                                            # marcador: ocupa su tiempo pero no entra a la cola
        a.agregar(hora, TIPO_FILA["marcador"], nombre_slot, nombre_slot, obj, False)


def proponer(host, cuando: datetime, horas: int = 1, semilla: int | None = None) -> dict:
    """Función pura: la lista de ficheros que saldría para `horas` horas desde la primera hora en punto a partir de `cuando`.
    No escribe en la base ni en `host.state` ni toca el `Playout`. Devuelve filas para mostrar (sin rutas) e `items` para cargar."""
    horas = _horas_validas(horas)
    if semilla is None:
        semilla = secrets.randbits(32)
    elif isinstance(semilla, bool) or not isinstance(semilla, int) or not 0 <= semilla < 2 ** 32:
        raise ValueError("la semilla debe ser un entero entre 0 y 4294967295")
    inicio = _hora_en_punto(_local(host, cuando))
    a = _Armado(host, semilla)
    reg = host.entities
    bloques: set = set()
    resumen_horas: list[dict] = []
    for n in range(horas):
        h = inicio + timedelta(hours=n)
        hh = h.strftime("%H:%M")
        hora = {"inicio": h, "fin": h + timedelta(hours=1), "celda": {"reloj": None, "programa": None}, "planeado_s": 0,
                "reloj": None}
        resumen_horas.append(hora)
        celda = parrilla.celda_en(host, h)
        if celda is None:
            a.avisar(f"no hay reloj ni programa para {DIAS_CORTOS[h.weekday()]} {hh}")
            continue
        if celda["programa_id"] is not None:
            try:
                prog = reg.get("programa", celda["programa_id"])
            except ValueError:
                prog = None
            if prog is None or prog["archived"]:
                a.avisar(f"el programa de las {hh} está archivado")
            else:
                hora["celda"]["programa"] = prog["nombre"]
                clave = (celda["parrilla_id"], celda["inicio_hora"])
                if clave not in bloques:             # un marcador por bloque: en su primera hora dentro de la propuesta
                    bloques.add(clave)
                    titulo = (f"Programa: {prog['nombre']} ({celda['inicio_hora'].strftime('%H:%M')}–"
                              f"{celda['fin_hora'].strftime('%H:%M')})")
                    a.agregar(hh, "Programa", titulo, "Programa", 0, True,
                              files.event_file("marker", titulo, programa_id=prog["id"]))
                    if celda["reloj_id"] is None:
                        a.avisar(f"el contenido de «{prog['nombre']}» lo pone su escaleta")
        if celda["reloj_id"] is None:
            if celda["programa_id"] is None:
                a.avisar(f"no hay reloj ni programa para {DIAS_CORTOS[h.weekday()]} {hh}")
            continue
        reloj = a.reloj(celda["reloj_id"])
        if reloj is None or not reloj["slots"]:
            a.avisar(f"el reloj «{reloj['fila']['nombre'] if reloj else 'sin nombre'}» no tiene espacios")
            continue
        hora["celda"]["reloj"] = reloj["fila"]["nombre"]
        hora["reloj"] = reloj["fila"]["nombre"]
        hora["planeado_s"] = sum(s["duracion_obj_s"] or 0 for s in reloj["slots"])
        res = formulas.resolver_musica(reloj["plano"])                  # una vez por reloj y por hora
        por_slot = {e["slot_id"]: e for e in res}
        k0 = 0                                                          # canciones libres que ya gastó el reloj (para extender el patrón)
        for idx, slot in enumerate(reloj["slots"]):
            _espacio(a, hh, reloj, idx, slot, por_slot, k0)
            if slot["id"] in por_slot and por_slot[slot["id"]]["canciones"][0]["origen"] != "espacio":
                k0 += len(por_slot[slot["id"]]["canciones"])

    # -- datos de las piezas elegidas: UNA consulta con IN (...) -------------------------------------------------------------
    aids = sorted({e["aid"] for e in a.entradas if e["aid"] is not None})
    filas_db: dict[int, dict] = {}
    if aids:
        with host.db_lock:
            for f in host.db.execute("SELECT id, kind, title, artist, duration_ms, path, intro_ms, outro_ms FROM assets "
                                     f"WHERE id IN ({', '.join('?' * len(aids))})", aids).fetchall():
                filas_db[f["id"]] = dict(f)
    items: list[dict] = []
    filas_por_hora: dict[str, list[dict]] = {}
    real_por_hora: dict[str, float] = {}
    for e in a.entradas:
        if e["aid"] is not None:
            row = filas_db.get(e["aid"])
            if row is None:
                continue                              # la pieza desapareció entre la elección y la lectura
            item = files.audio_file(row)
            if e["protegido"]:
                item["protegido"] = True
            e["fila"].update(titulo=row["title"], artista=row["artist"] or "", duracion_s=round(item["duration_ms"] / 1000, 3))
            real_por_hora[e["hora"]] = real_por_hora.get(e["hora"], 0.0) + item["duration_ms"] / 1000
            items.append(item)
        elif e["item"] is not None:
            items.append(e["item"])
        filas_por_hora.setdefault(e["hora"], []).append(e["fila"])

    salida_horas = []
    avisos_duracion: list[str] = []
    for hora in resumen_horas:
        hh = hora["inicio"].strftime("%H:%M")
        real = round(real_por_hora.get(hh, 0.0), 3)
        planeado = hora["planeado_s"]
        reservado = round(sum(f["duracion_s"] for f in filas_por_hora.get(hh, [])
                              if f["tipo"] in RESERVADOS and not f["titulo"].startswith("FALTA")), 3)
        if hora["reloj"] is not None:
            if planeado != 3600:
                avisos_duracion.append(f"el reloj «{hora['reloj']}» de las {hh} suma {_mmss(planeado)} y no 60:00")
            if abs(real + reservado - planeado) > UMBRAL * planeado:
                avisos_duracion.append(f"la hora de las {hh} queda en {_mmss(real + reservado)} de {_mmss(planeado)}")
        salida_horas.append({"inicio": hora["inicio"].isoformat(), "fin": hora["fin"].isoformat(), "celda": hora["celda"],
                             "planeado_s": planeado, "real_s": real, "reservado_s": reservado,
                             "filas": filas_por_hora.get(hh, [])})
    avisos = list(dict.fromkeys([*a.avisos_protegidos, *a.avisos, *avisos_duracion]))
    if not items:
        avisos.append("no hay nada que proponer")
    return {"semilla": semilla, "generado": _ts(), "inicio": inicio.isoformat(),
            "fin": (inicio + timedelta(hours=horas)).isoformat(), "horas": salida_horas, "avisos": avisos, "items": items,
            "planeado_s": sum(h["planeado_s"] for h in salida_horas), "real_s": round(sum(h["real_s"] for h in salida_horas), 3),
            "reservado_s": round(sum(h["reservado_s"] for h in salida_horas), 3)}


# -- comandos y estado --------------------------------------------------------------------------------------------------------
def dias(host) -> list[tuple[str, str]]:
    """Hoy y los 6 días siguientes: `(fecha ISO, «lun 14/12»)`."""
    hoy = _ahora(host).date()
    return [((d := hoy + timedelta(days=n)).isoformat(), f"{DIAS_CORTOS[d.weekday()]} {d.strftime('%d/%m')}") for n in range(7)]


def borrador_por_defecto(host) -> dict:
    ahora = _ahora(host)
    sig = ahora.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    return {"dia": sig.date().isoformat(), "hora": f"{sig.hour:02d}:00", "horas": 1}


def borrador_de(host) -> dict:
    """El borrador del formulario con lo que quede de válido, completado con la siguiente hora en punto."""
    b = {**borrador_por_defecto(host), **(host.state.get("generador.borrador") or {})}
    if b["dia"] not in {d for d, _ in dias(host)}:
        b["dia"] = borrador_por_defecto(host)["dia"]
    return b


def _validar(host, clave: str, valor):
    if clave == "dia":
        if valor not in {d for d, _ in dias(host)}:
            raise ValueError("elige un día de los próximos 7")
        return valor
    if clave == "hora":
        if not isinstance(valor, str) or not HORA.match(valor):
            raise ValueError("elige una hora en punto, de 00:00 a 23:00")
        return valor
    if clave == "horas":
        if isinstance(valor, str) and valor.strip().isdigit():
            valor = int(valor)
        return _horas_validas(valor)
    raise ValueError("el generador no tiene ese campo")


def register(host: sdk.Host) -> None:
    candado = threading.Lock()
    guardada: dict = {"p": None}                      # la propuesta completa (con rutas): solo aquí, nunca en host.state

    def resumen(p: dict) -> dict:
        """Lo que va a `host.state`: sin ficheros, rutas ni claves de archivo."""
        return {"semilla": p["semilla"], "generado": p["generado"], "inicio": p["inicio"], "fin": p["fin"], "avisos": p["avisos"],
                "planeado_s": p["planeado_s"], "real_s": p["real_s"], "reservado_s": p["reservado_s"], "ficheros": len(p["items"]),

                "horas": [{"inicio": h["inicio"], "fin": h["fin"], "celda": h["celda"], "planeado_s": h["planeado_s"],
                           "real_s": h["real_s"], "reservado_s": h["reservado_s"],
                           "filas": [{k: f[k] for k in ("tipo", "titulo", "artista", "duracion_s", "en_cola", "espacio", "hora")}
                                     for f in h["filas"]]} for h in p["horas"]]}

    def campo(ctx, clave=None, valor=None, **valores) -> None:
        if clave is not None:
            valores[clave] = valor
        if not valores:
            raise ValueError("no hay nada que guardar")
        nuevo = {k: _validar(host, k, v) for k, v in valores.items()}
        host.set_state("generador.borrador", {**borrador_de(host), **nuevo})

    def hacer_propuesta(ctx, dia=None, hora=None, horas=None) -> dict:
        pedido = {k: v for k, v in (("dia", dia), ("hora", hora), ("horas", horas)) if v is not None}
        b = {**borrador_de(host), **{k: _validar(host, k, v) for k, v in pedido.items()}}
        d = date.fromisoformat(b["dia"])
        cuando = _local(host, datetime(d.year, d.month, d.day, int(b["hora"][:2])))
        if cuando < _ahora(host).replace(minute=0, second=0, microsecond=0):
            raise ValueError("esa hora ya pasó: elige la actual o una posterior")  # al pedirla; al cargar el texto apunta a «Proponer de nuevo»
        try:
            p = proponer(host, cuando, b["horas"])
        except ValueError:
            raise
        except Exception:  # noqa: BLE001 - el motivo técnico va al registro, no a la pantalla
            sdk.log.exception("no se pudo generar la propuesta")
            raise ValueError("no se pudo generar la propuesta. Vuelve a intentarlo; si sigue igual, avisa a quien administra") from None
        with candado:
            guardada["p"] = {"generado": p["generado"], "items": p["items"], "avisos": p["avisos"],
                             "fin": datetime.fromisoformat(p["fin"])}
        host.set_state("generador.borrador", b)
        host.set_state("generador.ultimo", None)
        host.set_state("generador.propuesta", resumen(p))
        return {"ficheros": len(p["items"]), "semilla": p["semilla"]}

    def descartar(ctx) -> None:
        with candado:
            guardada["p"] = None
        host.set_state("generador.propuesta", None)

    def _descartar_y_fallar(mensaje: str):
        guardada["p"] = None
        host.set_state("generador.propuesta", None)
        raise ValueError(mensaje)

    def _vigentes(items: list[dict]) -> bool:
        """¿Siguen activas en la biblioteca, con la misma ruta, todas las piezas de la propuesta?"""
        pares = {(i["id"], i["path"]) for i in items if i["file"] == "audio"}
        if not pares:
            return True
        ids = sorted({a for a, _ in pares})
        with host.db_lock:
            hoy = {f[0]: f[1] for f in host.db.execute(
                f"SELECT id, path FROM assets WHERE status = 'active' AND id IN ({', '.join('?' * len(ids))})", ids)}
        return all(hoy.get(a) == r for a, r in pares)

    def cargar(ctx) -> dict:
        with candado:
            p = guardada["p"]
            if p is None:
                raise ValueError(SIN_PROPUESTA)
            playout = host.playout
            if playout is None:
                raise ValueError("la emisión no está disponible")
            if _ts() - p["generado"] > VENCE_S:
                _descartar_y_fallar("la propuesta es vieja (más de 30 min): pulsa «Proponer de nuevo»")
            if p["fin"] <= _ahora(host):
                _descartar_y_fallar("esa hora ya pasó: pulsa «Proponer de nuevo» con una hora actual")
            if not _vigentes(p["items"]):
                _descartar_y_fallar("la biblioteca cambió desde que se propuso: pulsa «Proponer de nuevo»")
            agregados = playout.add_many("emision", p["items"])
            guardada["p"] = None
        host.set_state("generador.propuesta", None)
        host.set_state("generador.ultimo", (f"Se agregó 1 elemento al final de Emisión." if agregados == 1 else f"Se agregaron {agregados} elementos al final de Emisión."))
        return {"agregados": agregados}

    host.register_command("generador.campo", campo)
    host.register_command("generador.proponer", hacer_propuesta)
    host.register_command("generador.descartar", descartar)
    host.register_command("generador.cargar", cargar, risk="emision")
