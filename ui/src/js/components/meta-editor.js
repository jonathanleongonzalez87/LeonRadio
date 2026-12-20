// Editor de metadatos reales de una pieza (A11): campos + carátula, y guardar como COPIA o SOBRESCRIBIR (con respaldo).
// Las props son JSON y NO son de confianza: todo va con textContent/value; la imagen solo desde /api/cover/<n>.
//
// Los paneles se redibujan al cambiar el estado y esto destruiría lo escrito. Por eso el formulario vive en `drafts`
// (fuera del DOM): el componente se vuelve a pintar desde ahí, así que no pierde campos, carátula elegida ni el paso de
// confirmación. Un borrador nuevo solo nace si cambia la pieza (asset_id) o la versión (sube tras guardar).
import { runCommand } from "../api.js";

const CAMPOS = [
  ["titulo", "Título"], ["artista", "Artista"], ["album", "Álbum"],
  ["genero", "Género"], ["anio", "Año"], ["pista", "Pista (por ejemplo 3 o 3/12)"],
];
// Derechos (A3b): se guardan en la base de LeonRadio (comando derechos.guardar), no en el archivo.
const DERECHOS = [
  ["label", "Sello discográfico (productor fonográfico)",
    "Quien produjo la grabación. Suele venir como «Sony Music», «Universal Music» o el nombre del sello independiente."],
  ["composer", "Compositor o autor", "Quien escribió la música. Si son varios, sepáralos con « / »."],
  ["publisher", "Editorial", "La editorial musical de la obra. No es lo mismo que el sello. Si no la sabes, déjala vacía."],
  ["isrc", "ISRC", "Código de 12 caracteres de la grabación, por ejemplo CO-ABC-26-00001. Se guarda sin guiones."],
  ["rights_notes", "Notas de derechos", "Solo para uso interno. No escribas teléfonos ni correos."],
];
const ISRC_RE = /^[A-Z]{2}[A-Z0-9]{3}\d{7}$/;
const MSG_ISRC = "El ISRC debe tener 12 caracteres: 2 letras, 3 letras o números y 7 dígitos (por ejemplo QZXX12600001)";
const MAX_NOTAS = 2000;
const normIsrc = (v) => String(v).replace(/[\s-]/g, "").toUpperCase();
const derDrafts = new Map();         // "e|d"+asset_id -> {der, base, msg, ocupado, paint}: viven aparte de las etiquetas (otra versión, otro guardado)
const MAX_LADO = 1000;               // px: lado mayor de la carátula que se envía
const MAX_BYTES = 170000;            // el servidor acepta 180 000; se deja margen
const drafts = new Map();            // "asset:version" -> borrador (solo se conserva el último)
const avisos = new Map();            // asset_id -> resultado del último guardado, para mostrarlo tras redibujar

function el(tag, cls, text) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text !== undefined && text !== null) n.textContent = text;
  return n;
}

function boton(texto, onClick, { primario = false, off = false } = {}) {
  const b = el("button", `u-btn${primario ? " on" : ""}`, texto);
  b.type = "button";
  b.disabled = off;
  b.addEventListener("click", onClick);
  return b;
}

function borrador(props) {
  const key = `${props.asset_id}:${props.version}`;
  if (!drafts.has(key)) {
    drafts.clear();
    const aviso = avisos.get(props.asset_id);                  // solo se muestra en una versión POSTERIOR a la del guardado
    const vigente = aviso && Number(props.version) > aviso.desde;
    if (vigente) avisos.delete(props.asset_id);
    drafts.set(key, {
      campos: Object.fromEntries(CAMPOS.map(([k]) => [k, String(props.campos?.[k] ?? "")])),
      caratula: { accion: "mantener", url: null, b64: null },
      paso: "form", ocupado: false, mensaje: vigente ? aviso : null, paint: null,
    });
  }
  return drafts.get(key);
}

function leerComoBase64(blob) {
  return new Promise((ok, mal) => {
    const r = new FileReader();
    r.onload = () => ok(String(r.result).split(",")[1] || "");
    r.onerror = () => mal(new Error("No se pudo leer la imagen."));
    r.readAsDataURL(blob);
  });
}

function cargarImagen(file) {
  return new Promise((ok, mal) => {
    const url = URL.createObjectURL(file);
    const img = new Image();
    img.onload = () => { URL.revokeObjectURL(url); ok(img); };
    img.onerror = () => { URL.revokeObjectURL(url); mal(new Error("Esa imagen no se puede abrir. Elige un JPEG o un PNG.")); };
    img.src = url;
  });
}

function aBlob(canvas, calidad) {
  return new Promise((ok) => canvas.toBlob(ok, "image/jpeg", calidad));
}

// Lado mayor <= 1000 px y JPEG hasta <= 170 000 bytes (un PNG con transparencia se aplana sobre carbón).
async function reducir(file) {
  const img = await cargarImagen(file);
  const w0 = img.naturalWidth, h0 = img.naturalHeight;
  if (!w0 || !h0) throw new Error("Esa imagen no se puede abrir. Elige un JPEG o un PNG.");
  if ((file.type === "image/jpeg" || file.type === "image/png") && file.size <= MAX_BYTES && Math.max(w0, h0) <= MAX_LADO) {
    return file;                                       // ya sirve tal cual
  }
  if (!document.createElement("canvas").getContext) throw new Error("Tu navegador no puede reducir la imagen. Usa una de menos de 170 KB.");
  let escala = Math.min(1, MAX_LADO / Math.max(w0, h0));
  for (let ronda = 0; ronda < 6; ronda++) {
    const c = document.createElement("canvas");
    c.width = Math.max(1, Math.round(w0 * escala));
    c.height = Math.max(1, Math.round(h0 * escala));
    const g = c.getContext("2d");
    g.fillStyle = "#262626";
    g.fillRect(0, 0, c.width, c.height);
    g.drawImage(img, 0, 0, c.width, c.height);
    for (let q = 0.9; q >= 0.4; q -= 0.1) {
      const b = await aBlob(c, q);
      if (b && b.size <= MAX_BYTES) return b;
    }
    escala *= 0.8;
  }
  throw new Error("No se pudo reducir la imagen lo bastante. Prueba con otra más pequeña.");
}

function derState(props, clave) {
  const actual = props.derechos || {};
  const base = Object.fromEntries(DERECHOS.map(([k]) => [k, String(actual[k] ?? "")]));
  let s = derDrafts.get(clave);
  if (!s) {
    for (const k of [...derDrafts.keys()]) if (k[0] === clave[0]) derDrafts.delete(k);     // solo se recuerda la última pieza de cada modo
    s = { der: { ...base }, base, msg: null, ocupado: false, paint: null };
    derDrafts.set(clave, s);
  } else {
    const sucio = DERECHOS.some(([k]) => s.der[k].trim() !== s.base[k].trim());
    if (!sucio) s.der = { ...base };                       // sin ediciones propias: se muestra lo que hay hoy en la base
    s.base = base;
  }
  return s;
}

// Sección «Derechos»: texto de la base, sin leer el archivo. Funciona también con WAV y archivos no editables.
function seccionDerechos(props, ctx, id, solo) {
  const clave = `${solo ? "d" : "e"}${id}`;
  const s = derState(props, clave);
  const sec = el("section", "meta-der");
  sec.setAttribute("aria-label", "Derechos");
  const norm = (k) => (k === "isrc" ? normIsrc(s.der[k]) : s.der[k].trim());
  const baseN = (k) => (k === "isrc" ? normIsrc(s.base[k]) : s.base[k].trim());
  const cambiados = () => DERECHOS.map(([k]) => k).filter((k) => norm(k) !== baseN(k));
  const isrcMalo = () => { const v = normIsrc(s.der.isrc); return v !== "" && !ISRC_RE.test(v); };

  async function guardar() {
    const ks = cambiados();
    if (!ks.length) { s.msg = { tipo: "ok", texto: "Sin cambios." }; s.foco = true; return pintar(); }
    if (isrcMalo()) return;
    const campos = Object.fromEntries(ks.map((k) => [k, norm(k)]));
    s.ocupado = true; s.msg = null; pintar();
    try {
      await runCommand("derechos.guardar", { asset_id: id, campos });
      ks.forEach((k) => { s.der[k] = norm(k); });
      s.base = { ...s.der };
      s.ocupado = false;
      s.msg = { tipo: "ok", texto: "Derechos guardados." };
      if (solo) {                                           // vuelve solo al resumen; las cifras se recalculan porque cambió la versión
        derDrafts.delete(clave);
        try { await runCommand("derechos.elegir", { asset_id: null }); } catch (e) { console.error(e); }
        ctx.refresh?.();
        return;
      }
    } catch (e) {
      const t = e && typeof e.message === "string" ? e.message : "";
      s.ocupado = false;
      s.msg = { tipo: "warn", texto: !t || e instanceof TypeError || /^derechos\.\w+: \d+$/.test(t)
        ? "No se pudo guardar. Revisa tu conexión y vuelve a intentarlo." : t };
    }
    s.foco = true;
    s.paint?.();
    ctx.refresh?.();
  }

  function pintar() {
    sec.replaceChildren();
    sec.append(el("p", "u-label accent", "DERECHOS (para ACINPRO y SAYCO)"), el("p", "u-label muted", "Se guarda en LeonRadio, no en el archivo."));
    const grid = el("div", "meta-der-campos");
    let hint, bGuardar, msgBox;
    const refrescarBoton = () => { const malo = isrcMalo(); bGuardar.disabled = s.ocupado || malo; hint.textContent = malo ? "Corrige el ISRC para guardar." : ""; };
    DERECHOS.forEach(([k, etiqueta, ayuda]) => {
      const fid = `der-${clave}-${k}`;
      const caja = el("div", "meta-der-f");
      const lab = el("label", "u-flab", etiqueta);
      lab.htmlFor = fid;
      const notas = k === "rights_notes";
      const inp = document.createElement(notas ? "textarea" : "input");
      inp.id = fid; inp.className = "u-fin"; inp.spellcheck = false;
      if (notas) inp.rows = 3; else inp.type = "text";
      inp.maxLength = notas ? MAX_NOTAS : k === "isrc" ? 20 : 200;
      inp.value = s.der[k];
      inp.disabled = s.ocupado;
      const ay = el("p", "u-label muted meta-ayuda", ayuda);
      ay.id = `${fid}-ayuda`;
      const desc = [ay.id];
      let err = null, cont = null;
      if (k === "isrc") {
        err = el("p", "u-label warn meta-msg", isrcMalo() ? MSG_ISRC : "");
        err.id = `${fid}-err`; err.setAttribute("role", "alert");
        desc.push(err.id);
        inp.addEventListener("blur", () => { err.textContent = isrcMalo() ? MSG_ISRC : ""; refrescarBoton(); });
      }
      if (notas) { cont = el("span", "meta-cont", `${inp.value.length} / ${MAX_NOTAS}`); ay.append(" ", cont); }
      inp.setAttribute("aria-describedby", desc.join(" "));
      inp.addEventListener("input", () => {
        s.der[k] = inp.value; s.msg = null;
        msgBox?.replaceChildren();
        if (cont) cont.textContent = `${inp.value.length} / ${MAX_NOTAS}`;
        if (err && !isrcMalo()) err.textContent = "";
        refrescarBoton();
      });
      caja.append(lab, inp, ay);
      if (err) caja.append(err);
      grid.append(caja);
    });
    sec.append(grid);
    const fila = el("div", "u-row meta-der-acc");
    bGuardar = boton("Guardar derechos", guardar, { primario: true, off: s.ocupado });
    hint = el("span", "u-label muted");
    fila.append(bGuardar, hint);
    sec.append(fila);
    msgBox = el("div");
    if (s.ocupado) { const p = el("p", "u-label muted", "Guardando…"); p.setAttribute("role", "status"); msgBox.append(p); }
    if (s.msg) {
      const p = el("p", `u-label ${s.msg.tipo === "ok" ? "ok" : "warn"} meta-msg`, s.msg.texto);
      p.setAttribute("role", s.msg.tipo === "ok" ? "status" : "alert");
      msgBox.append(p);
    }
    sec.append(msgBox);
    refrescarBoton();
    if (s.foco) {                                           // el DOM se reconstruyó: el foco vuelve al botón si quedó en el aire
      s.foco = false;
      setTimeout(() => { const a = document.activeElement; if (sec.isConnected && (!a || a === document.body)) bGuardar.focus(); }, 0);
    }
  }

  s.paint = pintar;
  pintar();
  return sec;
}

export function metaEditor(props, ctx = {}) {
  const root = el("div", "meta-editor");
  const id = Number(props.asset_id);
  if (!Number.isInteger(id) || id < 1) { root.append(el("p", "u-label warn", "No se pudo abrir esta pieza. Vuelve a la lista y elige otra.")); return root; }
  if (props.solo_derechos) {                         // desde el panel «Derechos»: solo esta sección, con el nombre de la pieza
    const t = el("p", "u-label title", String(props.pieza || ""));
    t.title = t.textContent;
    root.append(t, seccionDerechos(props, ctx, id, true));
    return root;
  }
  const d = borrador(props);
  const secDer = seccionDerechos(props, ctx, id, false);
  const carpeta = String(props.carpeta_respaldos || "_Respaldos LeonRadio");
  const coverV = Number.isFinite(Number(props.cover_v)) ? Math.trunc(Number(props.cover_v)) : 0;
  const original = props.campos || {};

  const soltarUrl = () => { if (d.caratula.url) URL.revokeObjectURL(d.caratula.url); d.caratula.url = null; };
  const vacio = (v) => (v === "" ? "(vacío)" : `«${v}»`);

  // Lista legible de lo que cambiará: «Título: «antes» → «ahora»», «Carátula: se reemplazará».
  function cambios() {
    const out = [];
    CAMPOS.forEach(([k, etiqueta]) => {
      const antes = String(original[k] ?? "").trim(), ahora = String(d.campos[k] ?? "").trim();
      if (antes !== ahora) out.push(`${etiqueta.replace(/ \(.*\)$/, "")}: ${vacio(antes)} → ${vacio(ahora)}`);
    });
    if (d.caratula.accion === "nueva") out.push(`Carátula: ${props.tiene_caratula ? "se reemplazará" : "se agregará"}`);
    if (d.caratula.accion === "quitar" && props.tiene_caratula) out.push("Carátula: se quitará");
    return out;
  }

  function pedirFoco(clave) { d.foco = clave; }

  async function elegirImagen(file) {
    if (!file) return;
    d.mensaje = null; d.preparando = true; d.paint?.();
    try {
      const blob = await reducir(file);
      const b64 = await leerComoBase64(blob);
      soltarUrl();
      d.caratula = { accion: "nueva", url: URL.createObjectURL(blob), b64 };
      d.mensaje = { tipo: "ok", texto: "Carátula nueva lista. Se aplicará al guardar." };
    } catch (e) {
      d.mensaje = { tipo: "warn", texto: e.message };
    }
    d.preparando = false;
    pedirFoco("cambiar");
    d.paint?.();
  }

  function aviso(texto) { d.mensaje = { tipo: "warn", texto }; pedirFoco(null); d.paint?.(); }

  function irAConfirmar() {
    if (!cambios().length) return aviso("No hay cambios que guardar.");
    d.paso = "confirmar"; d.mensaje = null; pedirFoco("cancelar"); d.paint?.();
  }

  async function guardar(modo) {
    if (!cambios().length) { d.paso = "form"; return aviso("No hay cambios que guardar."); }
    d.ocupado = true; d.mensaje = null; d.paint?.();
    const car = d.caratula.accion === "nueva" ? { accion: "nueva", datos_b64: d.caratula.b64 } : { accion: d.caratula.accion };
    try {
      const r = (await runCommand("meta.guardar", { asset_id: id, campos: d.campos, caratula: car, modo, confirmar: modo === "sobrescribir" })).result || {};
      const desde = Number(props.version);
      avisos.set(id, modo === "copia"
        ? { tipo: "ok", copiaId: r.asset_id, desde,
            texto: `Copia guardada: «${r.archivo}». El original no cambió. El formulario muestra el original; para ver los cambios, abre la copia.` }
        : { tipo: "ok", desde, extra: r.aviso || "",
            texto: `Original actualizado. Respaldo en «${carpeta}»: ${r.respaldo}.` });
      soltarUrl();
      drafts.clear();
      d.ocupado = false;
      if (ctx.refresh) { ctx.refresh(); return; }
    } catch (e) {
      let t = e.message || "Error desconocido.";
      if (!/^No se pudo/i.test(t)) t = `No se pudo guardar. ${t}`;
      d.mensaje = { tipo: "warn", texto: t, enUso: /en uso/i.test(t) };
      d.paso = "form";
      pedirFoco("sobrescribir");
    }
    d.ocupado = false;
    d.paint?.();
  }

  function pintar() {
    root.replaceChildren();
    const confirmando = d.paso === "confirmar";
    const top = el("div", "meta-top");

    const col = el("div", "meta-art-col");
    const art = el("div", "meta-art");
    const src = d.caratula.accion === "nueva" ? d.caratula.url
      : d.caratula.accion === "mantener" && props.tiene_caratula ? `/api/cover/${id}?v=${coverV}` : null;
    if (src) {
      const img = document.createElement("img");
      img.alt = d.caratula.accion === "nueva" ? "Carátula nueva" : "Carátula actual";
      img.onerror = () => img.remove();                // sin vista previa: queda el hexágono de la marca
      img.src = src;
      art.append(img);
    }
    col.append(art);
    if (props.editable) {
      const file = document.createElement("input");
      file.type = "file"; file.accept = "image/jpeg,image/png"; file.hidden = true;
      file.addEventListener("change", () => { const f = file.files[0]; file.value = ""; elegirImagen(f); });
      const fila = el("div", "u-row");
      const bCambiar = boton("Cambiar carátula…", () => { pedirFoco("cambiar"); file.click(); }, { off: d.ocupado || confirmando });
      bCambiar.dataset.foco = "cambiar";
      const bQuitar = boton("Quitar carátula", () => { soltarUrl(); d.caratula = { accion: "quitar", url: null, b64: null }; pedirFoco("quitar"); d.paint?.(); },
        { off: d.ocupado || confirmando || d.caratula.accion === "quitar" || (d.caratula.accion === "mantener" && !props.tiene_caratula) });
      bQuitar.dataset.foco = "quitar";
      fila.append(bCambiar, bQuitar, file);
      col.append(fila);
      if (d.caratula.accion === "quitar") col.append(el("p", "u-label muted", "Se quitará la carátula al guardar."));
    }

    const grid = el("div", "meta-fields");
    CAMPOS.forEach(([k, etiqueta]) => {
      const inp = document.createElement("input");
      const fid = `meta-${id}-${k}`;
      inp.id = fid; inp.type = "text"; inp.className = "u-fin"; inp.spellcheck = false;
      inp.maxLength = k === "anio" ? 4 : k === "pista" ? 9 : 200;
      inp.value = d.campos[k];
      inp.disabled = !props.editable || d.ocupado || confirmando;
      inp.addEventListener("input", () => { d.campos[k] = inp.value; });
      const lab = el("label", "u-flab", etiqueta);
      lab.htmlFor = fid;
      grid.append(lab, inp);
    });
    top.append(col, grid);
    root.append(top);

    if (!props.editable) {
      root.append(el("p", "u-label warn", String(props.motivo || "Este archivo no se puede editar.")));
    } else if (confirmando) {
      const box = el("div", "meta-confirm");
      box.setAttribute("role", "group");
      box.setAttribute("aria-label", "Confirmar sobrescritura");
      box.append(el("p", "meta-confirm-t", "Sobrescribir el original"),
        el("p", "u-label", `Vas a cambiar el archivo «${String(props.nombre || "")}». Antes se guarda una copia de seguridad en «${carpeta}».`));
      const ul = el("ul", "meta-cambios");
      cambios().forEach((t) => ul.append(el("li", "", t)));
      box.append(ul);
      const f = el("div", "u-row");
      const bCancelar = boton("Cancelar", () => { d.paso = "form"; pedirFoco("sobrescribir"); d.paint?.(); }, { primario: true, off: d.ocupado });
      bCancelar.dataset.foco = "cancelar";
      f.append(bCancelar, boton("Sobrescribir el original", () => guardar("sobrescribir"), { off: d.ocupado }));
      box.append(f);
      root.append(box);
    } else {
      const f = el("div", "u-row");
      const bCopia = boton("Guardar como copia", () => guardar("copia"), { primario: true, off: d.ocupado });
      const bSobre = boton("Sobrescribir original…", irAConfirmar, { off: d.ocupado });
      bSobre.dataset.foco = "sobrescribir";
      f.append(bCopia, bSobre);
      root.append(f);
      const nom = String(props.nombre || ""), punto = nom.lastIndexOf(".");
      const copia = punto > 0 ? `${nom.slice(0, punto)} (editado)${nom.slice(punto)}` : `${nom} (editado)`;
      root.append(el("p", "u-label muted", `La copia se llamará parecido a «${copia}»; el original no cambia.`));
    }
    const estado = (t) => { const p = el("p", "u-label muted", t); p.setAttribute("role", "status"); root.append(p); };
    if (d.preparando) estado("Preparando la imagen…");
    if (d.ocupado) estado("Guardando…");
    if (d.mensaje) {
      const m = el("p", `u-label ${d.mensaje.tipo === "ok" ? "ok" : "warn"} meta-msg`, d.mensaje.texto);
      m.setAttribute("role", d.mensaje.tipo === "ok" ? "status" : "alert");
      root.append(m);
      if (d.mensaje.extra) {
        const x = el("p", "u-label warn meta-msg", d.mensaje.extra);
        x.setAttribute("role", "alert");
        root.append(x);
      }
      if (d.mensaje.enUso) {
        const fila = el("div", "u-row");
        fila.append(boton("Guardar como copia", () => guardar("copia"), { primario: true, off: d.ocupado }));
        root.append(fila);
      }
      if (d.mensaje.copiaId) {
        const fila = el("div", "u-row");
        fila.append(boton("Editar la copia", async () => {
          try { await runCommand("meta.elegir", { asset_id: d.mensaje.copiaId }); } catch (e) { console.error(e); }
          ctx.refresh?.();
        }));
        root.append(fila);
      }
    }
    root.append(el("hr", "u-sep"), secDer);
    if (d.foco) {                                       // el DOM se reconstruye: se devuelve el foco al botón que lo tenía
      const clave = d.foco;
      setTimeout(() => {
        const a = document.activeElement;
        if (root.isConnected && (!a || a === document.body)) root.querySelector(`[data-foco="${clave}"]:not(:disabled)`)?.focus();
        if (d.paso !== "confirmar") d.foco = null;
      }, 0);
    }
  }

  d.paint = pintar;           // el guardado en curso pinta en el componente VIGENTE aunque el panel se haya redibujado
  pintar();
  return root;
}
