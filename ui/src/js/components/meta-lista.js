// Lista de piezas de «Editar Metadatos» (A11): buscador con «Buscar» y «Limpiar» + tabla con miniatura de carátula,
// título, artista, álbum, género, año y pista. A3b: casillas para marcar piezas y una barra de lote para poner o vaciar el
// sello, el compositor o la editorial de todas las marcadas (comando derechos.guardar_lote).
// Las props son JSON y NO son de confianza: todo va con textContent/value (nunca innerHTML) y la miniatura solo se pide a
// /api/cover/<n> (n entero).
import { runCommand } from "../api.js";

const MAX_LOTE = 500;        // igual que derechos.MAX_LOTE en el servidor
const CAMPOS_LOTE = [["label", "Sello discográfico"], ["composer", "Compositor o autor"], ["publisher", "Editorial"]];
const marcadas = new Set();  // ids marcados: viven aquí para sobrevivir a los redibujados del panel y al cambio de página
const lote = { paso: null, valores: {}, vaciar: {}, ocupado: false, error: null, msg: null };
let ultimoQ = null;          // la búsqueda que mostró el servidor la última vez
let texto = "";              // lo escrito en el campo (sobrevive a los redibujados del panel)

function reiniciarLote() {
  lote.paso = null; lote.valores = {}; lote.vaciar = {}; lote.ocupado = false; lote.error = null;
}

function el(tag, cls, text) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text !== undefined && text !== null) n.textContent = text;
  return n;
}

function boton(texto, onClick, { primario = false, off = false, sm = false } = {}) {
  const b = el("button", `u-btn${sm ? " sm" : ""}${primario ? " on" : ""}`, texto);
  b.type = "button";
  b.disabled = off;
  b.addEventListener("click", onClick);
  return b;
}

const miles = (n) => String(n).replace(/\B(?=(\d{3})+(?!\d))/g, ".");
const piezas = (n) => `${miles(n)} ${n === 1 ? "pieza" : "piezas"}`;

export function metaLista(props, ctx = {}) {
  const q = String(props.q ?? "");
  if (q !== ultimoQ) { ultimoQ = q; texto = q; }
  const offset = Math.max(0, Number(props.offset) || 0);
  const total = Math.max(0, Number(props.total) || 0);
  const pagina = Math.max(1, Number(props.pagina) || 50);
  const filas = (Array.isArray(props.filas) ? props.filas : []).filter((f) => Number.isInteger(Number(f.id)) && Number(f.id) >= 1);
  const root = el("div", "meta-lista");
  const casillas = [];         // {id, inp}: se sincronizan sin redibujar el panel
  let cabecera = null;
  let ultimo = null;           // índice de la última casilla tocada (Shift + clic marca un rango)

  async function ir(args) {
    if (root.contains(document.activeElement)) document.activeElement.blur();   // con un campo enfocado el panel no se redibuja
    try { await runCommand("meta.buscar", args); } catch (e) { console.error(e); }
    ctx.refresh?.();
  }

  // ---- buscador ----
  const barra = el("div", "ml-barra");
  const inp = document.createElement("input");
  inp.type = "search"; inp.className = "u-fin ml-q"; inp.spellcheck = false; inp.maxLength = 100;
  inp.placeholder = "Título, artista o álbum";
  inp.setAttribute("aria-label", "Buscar piezas");
  inp.value = texto;
  inp.addEventListener("input", () => { texto = inp.value; limpiar.disabled = !texto && !q; });
  inp.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); ir({ q: texto.trim() }); } });
  const buscar = boton("Buscar", () => ir({ q: texto.trim() }), { primario: true });
  const limpiar = boton("Limpiar", () => { texto = ""; ir({ q: "", offset: 0 }); }, { off: !texto && !q });
  barra.append(inp, buscar, limpiar);
  root.append(barra);

  // La barra de lote vive siempre (también sin filas): marcadas de otra página o el resultado de un guardado siguen visibles.
  const panelLote = el("div", "ml-lote");
  const aviso = el("p", "u-label muted");              // avisos de la selección (por ejemplo, «afina la búsqueda»)
  aviso.setAttribute("role", "status");
  const estado = el("p", "u-label ok ml-estado sr-only");      // resultado del guardado: región fija (se le pone el texto después) y con foco; solo para lectores de pantalla: la barra ya muestra el texto
  estado.setAttribute("role", "status");
  estado.tabIndex = -1;
  estado.textContent = "";

  if (!filas.length) {
    root.append(el("p", "u-label muted", q ? `No hay piezas que coincidan con «${q}».` : "Aún no hay piezas en la biblioteca."), aviso, estado, panelLote);
    pintarLote();
    return root;
  }
  if (q) root.append(el("p", "u-label muted", `Resultados para «${q}»: ${total}.`));

  // ---- selección ----
  function sincronizar() {
    casillas.forEach(({ id, inp: c }) => { c.checked = marcadas.has(id); });
    if (cabecera) {
      const n = casillas.filter(({ id }) => marcadas.has(id)).length;
      cabecera.checked = n === casillas.length;
      cabecera.indeterminate = n > 0 && n < casillas.length;
    }
  }

  function cambiar(ids, marcar) {
    if (lote.ocupado) { sincronizar(); return; }         // durante «Guardando…» las marcas no se tocan
    aviso.textContent = "";
    estado.textContent = "";
    lote.msg = null;
    if (marcar) {
      const nuevos = ids.filter((id) => !marcadas.has(id));
      if (marcadas.size + nuevos.length > MAX_LOTE) {
        aviso.textContent = `Se pueden marcar hasta ${MAX_LOTE} piezas a la vez.`;
        sincronizar();
        return;
      }
      nuevos.forEach((id) => marcadas.add(id));
    } else {
      ids.forEach((id) => marcadas.delete(id));
    }
    if (lote.paso === "confirmar") { lote.paso = "form"; lote.error = null; }   // lo que se confirma siempre es lo que se ve marcado
    if (!marcadas.size) reiniciarLote();
    sincronizar();
    pintarLote();
  }

  async function marcarResultado() {
    aviso.textContent = "";
    try {
      const r = (await runCommand("meta.ids_resultado", { q })).result || {};
      const n = Number(r.total) || 0;
      if (n > MAX_LOTE) {
        aviso.textContent = `Hay ${miles(n)} resultados. Se pueden marcar hasta ${MAX_LOTE} a la vez: afina la búsqueda.`;
        return;
      }
      cambiar((Array.isArray(r.ids) ? r.ids : []).filter((x) => Number.isInteger(x) && x > 0), true);
    } catch (e) {
      console.error(e);
      aviso.textContent = "No se pudo marcar el resultado. Vuelve a intentarlo.";
    }
  }

  if (total > filas.length) {
    const todo = boton(`Marcar todo el resultado (${miles(total)})`, marcarResultado, { sm: true });
    todo.classList.add("ml-todo");
    root.append(todo);
  }
  root.append(aviso, estado);

  // ---- tabla ----
  const tabla = el("table", "u-tab ml-tab");
  const cab = el("tr");
  const thChk = el("th", "ml-th-chk");
  cabecera = document.createElement("input");
  cabecera.type = "checkbox";
  cabecera.setAttribute("aria-label", `Marcar las ${filas.length} piezas de esta página`);
  cabecera.addEventListener("change", () => { cambiar(filas.map((f) => Number(f.id)), cabecera.checked); });
  const lc = el("label", "ml-chk-l");
  lc.append(cabecera);
  thChk.append(lc);
  cab.append(thChk);
  [["", "ml-th-art"], ["Título", ""], ["Artista", ""], ["Álbum", "ml-opt"], ["Género", "ml-opt"], ["Año", "ml-opt"], ["Pista", "ml-opt"], ["Acción", "sr-only"]]
    .forEach(([t, c]) => { const th = el("th", c, t); cab.append(th); });
  const thead = el("thead"); thead.append(cab);
  const cuerpo = el("tbody");
  filas.forEach((f, i) => {
    const id = Number(f.id);
    const tr = el("tr");
    const tdc = el("td", "ml-chk");
    const l = el("label", "ml-chk-l");
    const c = document.createElement("input");
    c.type = "checkbox";
    c.setAttribute("aria-label", `Marcar ${String(f.titulo ?? "")}${f.artista ? ` — ${f.artista}` : ""}`);
    c.checked = marcadas.has(id);
    c.addEventListener("click", (e) => {
      const marcar = c.checked;
      if (e.shiftKey && ultimo !== null && ultimo < filas.length) {
        const [a, b] = [Math.min(ultimo, i), Math.max(ultimo, i)];
        cambiar(filas.slice(a, b + 1).map((x) => Number(x.id)), marcar);
      } else {
        cambiar([id], marcar);
      }
      ultimo = i;
    });
    l.append(c);
    tdc.append(l);
    tr.append(tdc);
    casillas.push({ id, inp: c });
    const art = el("td", "ml-art-td");
    const caja = el("div", "ml-art");
    if (f.tiene_caratula) {
      const img = document.createElement("img");
      img.loading = "lazy"; img.width = 36; img.height = 36; img.alt = "";
      img.onerror = () => img.remove();                  // sin vista previa: queda el hexágono de la marca
      img.src = `/api/cover/${id}?v=${Math.trunc(Number(f.v)) || 0}`;
      caja.append(img);
    }
    art.append(caja);
    tr.append(art);
    [["titulo", ""], ["artista", ""], ["album", "ml-opt"], ["genero", "ml-opt"], ["anio", "ml-opt"], ["pista", "ml-opt"]].forEach(([k, cl]) => {
      const td = el("td", cl, String(f[k] ?? ""));
      td.title = td.textContent;
      tr.append(td);
    });
    const acc = el("td", "u-acts");
    acc.append(boton("Editar", async () => {
      marcadas.clear(); reiniciarLote(); lote.msg = null;   // al abrir una pieza se descartan las marcas
      try { await runCommand("meta.elegir", { asset_id: id }); } catch (e) { console.error(e); }
      ctx.refresh?.();
    }, { sm: true }));
    tr.append(acc);
    cuerpo.append(tr);
  });
  tabla.append(thead, cuerpo);
  root.append(tabla);

  // ---- páginas ----
  const pie = el("div", "u-row ml-pie");
  if (offset > 0) pie.append(boton("← Anteriores", () => ir({ offset: Math.max(0, offset - pagina) }), { sm: true }));
  pie.append(el("span", "u-label muted", `${offset + 1}–${offset + filas.length} de ${total}`));
  if (offset + filas.length < total) pie.append(boton("Siguientes →", () => ir({ offset: offset + pagina }), { sm: true }));
  root.append(pie, panelLote);
  sincronizar();
  pintarLote();
  return root;

  // ---- barra de lote ----
  function foco(clave) { panelLote.querySelector(`[data-foco="${clave}"]:not(:disabled)`)?.focus(); }

  function resumen() {
    const out = [];
    CAMPOS_LOTE.forEach(([k, etiqueta]) => {
      if (lote.vaciar[k]) out.push(`${etiqueta}: se vaciará`);
      else if ((lote.valores[k] || "").trim()) out.push(`${etiqueta}: «${lote.valores[k].trim()}»`);
    });
    return out;
  }

  function pintarLote(claveFoco) {
    panelLote.replaceChildren();
    const n = marcadas.size;
    panelLote.hidden = !n && !lote.msg;
    if (!n) {                                            // solo queda el resultado del último guardado
      if (lote.msg) {
        panelLote.append(el("p", "u-label ok", lote.msg));
      }
      return;
    }
    panelLote.onkeydown = (e) => {                       // Esc retrocede un paso
      if (e.key !== "Escape" || lote.ocupado) return;
      if (lote.paso === "confirmar") { lote.paso = "form"; lote.error = null; pintarLote("revisar"); }
      else if (lote.paso === "form") { lote.paso = null; pintarLote("cambiar"); }
      else return;
      e.preventDefault();
    };
    if (lote.paso === "form") return pintarForm(n, claveFoco);
    if (lote.paso === "confirmar") return pintarConfirmar(n, claveFoco);
    const fila = el("div", "u-row ml-lote-fila");
    const t = el("span", "u-label ml-lote-n", `${piezas(n)} ${n === 1 ? "marcada" : "marcadas"}`);
    t.setAttribute("aria-live", "polite");
    const bCambiar = boton("Cambiar derechos…", () => { lote.paso = "form"; pintarLote("campo-label"); }, { primario: true });
    bCambiar.dataset.foco = "cambiar";
    fila.append(t, bCambiar, boton("Quitar marcas", () => {
      marcadas.clear(); reiniciarLote(); aviso.textContent = ""; sincronizar(); pintarLote();
      cabecera?.focus();                                  // el botón desaparece: el foco va a la casilla de la cabecera
    }, { off: lote.ocupado }));
    panelLote.append(fila);
    if (claveFoco) foco(claveFoco);
  }

  function pintarForm(n, claveFoco) {
    panelLote.append(el("p", "u-label accent", `DERECHOS DE ${piezas(n).toUpperCase()}`),
      el("p", "u-label muted", "Lo que dejes vacío no se toca. Marca «Vaciar» para borrar ese dato en todas."));
    const grid = el("div", "ml-form");
    const revisar = boton("Revisar cambios", () => { lote.paso = "confirmar"; lote.error = null; pintarLote("volver"); });
    revisar.dataset.foco = "revisar";
    const actualizar = () => { revisar.disabled = !resumen().length; };
    CAMPOS_LOTE.forEach(([k, etiqueta]) => {
      const fid = `ml-lote-${k}`;
      const lab = el("label", "u-flab", etiqueta);
      lab.htmlFor = fid;
      const campo = document.createElement("input");
      campo.id = fid; campo.type = "text"; campo.className = "u-fin"; campo.spellcheck = false; campo.maxLength = 200;
      campo.placeholder = "No tocar";
      campo.value = lote.valores[k] || "";
      campo.disabled = !!lote.vaciar[k];
      campo.dataset.foco = `campo-${k}`;
      campo.addEventListener("input", () => { lote.valores[k] = campo.value; actualizar(); });
      campo.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); if (!revisar.disabled) revisar.click(); } });
      const cid = `${fid}-vaciar`;
      const caja = document.createElement("input");
      caja.type = "checkbox"; caja.id = cid; caja.className = "u-fchk"; caja.checked = !!lote.vaciar[k];
      caja.addEventListener("change", () => {
        lote.vaciar[k] = caja.checked;
        if (caja.checked) { lote.valores[k] = ""; campo.value = ""; }
        campo.disabled = caja.checked;
        actualizar();
      });
      const lv = el("label", "ml-vaciar", "Vaciar este campo");
      lv.htmlFor = cid;
      const cel = el("span", "ml-vaciar-c");
      cel.append(caja, lv);
      grid.append(lab, campo, cel);
    });
    panelLote.append(grid);
    const fila = el("div", "u-row");
    const volver = boton("Volver", () => { lote.paso = null; pintarLote("cambiar"); });
    fila.append(revisar, volver);
    panelLote.append(fila);
    actualizar();
    if (claveFoco) foco(claveFoco);
  }

  function pintarConfirmar(n, claveFoco) {
    const cambios = resumen();
    const box = el("div", "ml-confirma");
    box.setAttribute("role", "group");
    box.setAttribute("aria-label", "Confirmar el cambio");
    box.append(el("p", "meta-confirm-t", `Se cambiará en ${piezas(n)}:`));
    const ul = el("ul", "meta-cambios");
    cambios.forEach((t) => ul.append(el("li", "", t)));
    box.append(ul,
      el("p", "u-label muted", "Si alguna ya tenía otro dato, se reemplaza. No se puede deshacer."),
      el("p", "u-label muted", "Las emisiones ya registradas no cambian."));
    if (lote.error) {
      const e = el("p", "u-label warn meta-msg", lote.error);
      e.setAttribute("role", "alert");
      box.append(e);
    }
    if (lote.ocupado) {
      const p = el("p", "u-label muted", "Guardando…");
      p.setAttribute("role", "status");
      box.append(p);
    }
    const fila = el("div", "u-row");
    const aplicar = boton(lote.error ? "Volver a intentar" : `Aplicar a ${piezas(n)}`, () => aplicarLote(n), { primario: true, off: lote.ocupado || !cambios.length });
    const volver = boton("Volver", () => { lote.paso = "form"; lote.error = null; pintarLote("revisar"); }, { off: lote.ocupado });
    volver.dataset.foco = "volver";
    fila.append(aplicar, volver);
    box.append(fila);
    panelLote.append(box);
    if (claveFoco) foco(claveFoco);
  }

  async function aplicarLote(n) {
    const ids = [...marcadas];
    const campos = {};
    const vaciar = [];
    CAMPOS_LOTE.forEach(([k]) => {
      if (lote.vaciar[k]) vaciar.push(k);
      else if ((lote.valores[k] || "").trim()) campos[k] = lote.valores[k].trim();
    });
    lote.ocupado = true; lote.error = null;
    pintarLote();
    try {
      const r = (await runCommand("derechos.guardar_lote", { ids, campos, vaciar })).result || {};
      const hechas = Number(r.actualizadas) || 0;
      lote.msg = hechas === n
        ? `Listo: se ${n === 1 ? "actualizó" : "actualizaron"} ${piezas(n)}.`
        : `Se actualizaron ${hechas} de ${piezas(n)}. ${n - hechas} ya no ${n - hechas === 1 ? "estaba disponible" : "estaban disponibles"}.`;
      marcadas.clear();
      reiniciarLote();
      aviso.textContent = "";
      sincronizar();
      pintarLote();
      estado.textContent = lote.msg;                     // la región ya estaba en el DOM: el lector de pantalla lo anuncia
      estado.focus({ preventScroll: true });
    } catch (e) {
      const t = e && typeof e.message === "string" ? e.message : "";
      lote.ocupado = false;
      lote.error = !t || e instanceof TypeError || /^derechos\.\w+: \d+$/.test(t) ? "No se pudo guardar. Revisa los datos y vuelve a intentarlo." : t;
      pintarLote("volver");
    }
  }
}
