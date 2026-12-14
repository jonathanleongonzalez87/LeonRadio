// Lista de piezas de «Editar Metadatos» (A11): buscador con «Buscar» y «Limpiar» + tabla con miniatura de carátula,
// título, artista, álbum, género, año y pista. Las props son JSON y NO son de confianza: todo va con textContent y la
// miniatura solo se pide a /api/cover/<n> (n entero).
import { runCommand } from "../api.js";

let ultimoQ = null;          // la búsqueda que mostró el servidor la última vez
let texto = "";              // lo escrito en el campo (sobrevive a los redibujados del panel)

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

export function metaLista(props, ctx = {}) {
  const q = String(props.q ?? "");
  if (q !== ultimoQ) { ultimoQ = q; texto = q; }
  const offset = Math.max(0, Number(props.offset) || 0);
  const total = Math.max(0, Number(props.total) || 0);
  const pagina = Math.max(1, Number(props.pagina) || 50);
  const filas = Array.isArray(props.filas) ? props.filas : [];
  const root = el("div", "meta-lista");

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

  if (!filas.length) {
    root.append(el("p", "u-label muted", q ? `No hay piezas que coincidan con «${q}».` : "Aún no hay piezas en la biblioteca."));
    return root;
  }
  if (q) root.append(el("p", "u-label muted", `Resultados para «${q}»: ${total}.`));

  // ---- tabla ----
  const tabla = el("table", "u-tab ml-tab");
  const cab = el("tr");
  [["", "ml-th-art"], ["Título", ""], ["Artista", ""], ["Álbum", "ml-opt"], ["Género", "ml-opt"], ["Año", "ml-opt"], ["Pista", "ml-opt"], ["", ""]]
    .forEach(([t, c]) => { const th = el("th", c, t); cab.append(th); });
  const thead = el("thead"); thead.append(cab);
  const cuerpo = el("tbody");
  filas.forEach((f) => {
    const id = Number(f.id);
    if (!Number.isInteger(id) || id < 1) return;
    const tr = el("tr");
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
    [["titulo", ""], ["artista", ""], ["album", "ml-opt"], ["genero", "ml-opt"], ["anio", "ml-opt"], ["pista", "ml-opt"]].forEach(([k, c]) => {
      const td = el("td", c, String(f[k] ?? ""));
      td.title = td.textContent;
      tr.append(td);
    });
    const acc = el("td", "u-acts");
    acc.append(boton("Editar", async () => {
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
  root.append(pie);
  return root;
}
