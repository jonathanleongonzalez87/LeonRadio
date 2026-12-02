// Reloj de un reloj de programación (A4a): silueta discreta de cronómetro (corona acanalada, dos pulsadores, caja de bronce
// como la del reloj analógico y cristal), hermano del reloj analógico, los VU y los monitores. Esfera crema con escala
// de minutos y números grandes, anillo de cuñas (una por espacio, proporcional a su duración, en sentido horario desde las 12)
// y una subesfera central con el nombre y el total. La geometría la calcula Python; aquí solo se dibuja.
// Props (JSON, no de confianza: setAttribute/textContent y números/hex validados):
//   nombre, total_s, texto_total, cunas [{id, n, tipo_nombre (el nombre del momento, o la etiqueta del tipo), protegido (bool), categoria,
//   etiqueta, ang_desde, ang_hasta, rango, dur, color, tinta, origen ("formula" | "espacio" | "" = sin fórmula), posicion (puesto del Top, 0 si no hay),
//   canciones (solo un BLOQUE de música: el nombre de cada canción estimada; sigue siendo una sola cuña)}],
//   vacio {ang_desde, ang_hasta, texto} | null, sobran_s, texto_sobran, al_aire {minuto, angulo} | null, abierto (id del espacio
//   abierto en edición) | null, command, vacio_texto
import { runCommand } from "../api.js";

const NS = "http://www.w3.org/2000/svg";
const HEX = /^#[0-9a-fA-F]{6}$/;
const CX = 150, CY = 172;                               // centro de la esfera (viewBox 300 × 306)
const R_CAJA = 130, R_CARA = 118, R_OUT = 82, R_IN = 58, R_SUB = 55;
const num = (v, min, max, def = 0) => { const n = Number(v); return Number.isFinite(n) ? Math.min(max, Math.max(min, n)) : def; };
const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
const sv = (tag, attrs = {}, text) => {
  const e = document.createElementNS(NS, tag);
  Object.entries(attrs).forEach(([k, v]) => e.setAttribute(k, String(v)));
  if (text != null) e.textContent = text;
  return e;
};
const pt = (r, deg) => { const a = (deg * Math.PI) / 180; return [CX + r * Math.sin(a), CY - r * Math.cos(a)]; };
const f = (n) => n.toFixed(2);
const corto = (t, n) => (t.length > n ? `${t.slice(0, n - 1)}…` : t);

function marcaCategoria(c) {                           // «Inglés (fórmula)», «Top n.º 7 (fórmula)», «Rock (propia)»; sin fórmula, la categoría sola
  if (c.origen === "formula" && c.pos > 0) return `Top n.º ${c.pos} (fórmula)`;
  if (!c.cat || !c.origen) return c.cat;
  return `${c.cat} (${c.origen === "formula" ? "fórmula" : "propia"})`;
}

function marcaBloque(c, completa) {                    // «12 canciones (fórmula) · Rock Anglo · Rock en Castellano · …» (corta: 4 y «…»)
  const n = c.canciones.length, quien = c.origen === "espacio" ? "propia" : "fórmula";
  if (c.origen === "espacio") return `${n} canciones (${quien}) · ${c.cat}`;
  const lista = !completa && n > 4 ? [...c.canciones.slice(0, 4), "…"] : c.canciones;
  return `${n} canciones (${quien}) · ${lista.join(" · ")}`;
}

function renglones(nombre) {                            // hasta 2 renglones balanceados por palabras
  const t = nombre.trim().replace(/\s+/g, " ");
  if (t.length <= 14) return [t];
  const p = t.split(" ");
  let mejor = [t, ""], dif = Infinity;
  for (let i = 1; i < p.length; i++) {
    const a = p.slice(0, i).join(" "), b = p.slice(i).join(" ");
    if (Math.max(a.length, b.length) < dif) { dif = Math.max(a.length, b.length); mejor = [a, b]; }
  }
  return mejor[1] ? mejor.map((x) => corto(x, 15)) : [corto(t, 15)];
}

function cuna(a0, a1) {                                 // anillo parcial entre dos ángulos (grados, horario desde las 12)
  const z = Math.min(a1, a0 + 359.99);
  const [x0, y0] = pt(R_OUT, a0), [x1, y1] = pt(R_OUT, z), [x2, y2] = pt(R_IN, z), [x3, y3] = pt(R_IN, a0);
  const big = z - a0 > 180 ? 1 : 0;
  return `M${f(x0)} ${f(y0)}A${R_OUT} ${R_OUT} 0 ${big} 1 ${f(x1)} ${f(y1)}L${f(x2)} ${f(y2)}A${R_IN} ${R_IN} 0 ${big} 0 ${f(x3)} ${f(y3)}Z`;
}

function degradado(defs, id, tipo, attrs, paradas) {
  const g = sv(tipo, { id, ...attrs });
  paradas.forEach(([o, c, op]) => g.append(sv("stop", { offset: o, style: `stop-color:${c}`, ...(op != null ? { "stop-opacity": op } : {}) })));
  defs.append(g);
}

function arco(r, a0, a1, attrs) {
  const [x0, y0] = pt(r, a0), [x1, y1] = pt(r, a1);
  return sv("path", { d: `M${f(x0)} ${f(y0)}A${r} ${r} 0 0 1 ${f(x1)} ${f(y1)}`, fill: "none", "stroke-linecap": "round", ...attrs });
}

function marco(svg, uid) {                              // corona, pulsadores, caja de bronce (como el reloj analógico) y esfera crema
  const defs = sv("defs");
  degradado(defs, `${uid}m`, "linearGradient", { x1: 0, y1: 0, x2: 1, y2: 1 },     // el mismo degradado simple del reloj analógico
    [[0, "var(--c-bronze)"], [1, "var(--c-bronze-d)"]]);
  degradado(defs, `${uid}s`, "radialGradient", { cx: "50%", cy: "50%", r: "50%" },    // reflejo del cristal: de claro a transparente
    [[0, "#ffffff", 0.42], [1, "#ffffff", 0]]);
  degradado(defs, `${uid}e`, "radialGradient", { cx: "50%", cy: "50%", r: "50%" },    // oscurecimiento del borde del cristal
    [[0.8, "#000000", 0], [1, "#000000", 0.14]]);
  const hatch = sv("pattern", { id: `${uid}h`, width: 5, height: 5, patternUnits: "userSpaceOnUse", patternTransform: "rotate(45)" });
  hatch.append(sv("line", { x1: 0, y1: 0, x2: 0, y2: 5, stroke: "var(--c-carbon)", "stroke-width": 1.3, "stroke-opacity": 0.6 }));
  defs.append(hatch);
  svg.append(defs);
  const metal = { fill: "var(--c-bronze)", stroke: "var(--c-bronze-d)", "stroke-width": 1 };     // planos y discretos
  svg.append(sv("rect", { x: CX - 9, y: 26, width: 18, height: 22, ...metal }));
  const corona = sv("g");
  corona.append(sv("rect", { x: CX - 14, y: 4, width: 28, height: 24, rx: 6, ...metal }));
  for (let i = -4; i <= 4; i++) corona.append(sv("line", { x1: CX + i * 2.8, y1: 7, x2: CX + i * 2.8, y2: 25, stroke: "var(--c-bronze-d)", "stroke-opacity": 0.55, "stroke-width": 0.8 }));
  svg.append(corona);
  [-42, 42].forEach((g) => {                           // pulsadores en los hombros, inclinados hacia afuera
    const b = sv("g", { transform: `rotate(${g} ${CX} ${CY})` });
    b.append(sv("rect", { x: CX - 5, y: CY - R_CAJA - 16, width: 10, height: 20, ...metal }),
             sv("rect", { x: CX - 8, y: CY - R_CAJA - 24, width: 16, height: 9, rx: 2.5, ...metal }));
    svg.append(b);
  });
  svg.append(sv("circle", { cx: CX, cy: CY, r: R_CAJA, fill: `url(#${uid}m)`, class: "rel-aro" }),
             sv("circle", { cx: CX, cy: CY, r: R_CARA, class: "rel-cara" }));
  for (let m = 0; m < 60; m++) {                        // escala de minutos fina; marcas más largas cada 5, con su número grande
    const g = m * 6, mayor = m % 5 === 0;
    const [x0, y0] = pt(mayor ? 102 : 106, g), [x1, y1] = pt(114, g);
    svg.append(sv("line", { x1: f(x0), y1: f(y0), x2: f(x1), y2: f(y1), class: mayor ? "rel-marca mayor" : "rel-marca" }));
    if (mayor) { const [tx, ty] = pt(93, g); svg.append(sv("text", { x: f(tx), y: f(ty + 5), class: "rel-num", "text-anchor": "middle" }, m === 0 ? "60" : String(m))); }
  }
}

function subesfera(g) {                                 // círculo pequeño central con marcas finas y números 0/15/30/45
  g.append(sv("circle", { cx: CX, cy: CY, r: R_SUB, class: "rel-sub" }));
  for (let m = 0; m < 60; m++) {
    const mayor = m % 5 === 0, a = m * 6;
    const [x0, y0] = pt(mayor ? 47 : 50, a), [x1, y1] = pt(53, a);
    g.append(sv("line", { x1: f(x0), y1: f(y0), x2: f(x1), y2: f(y1), class: mayor ? "rel-marca-s mayor" : "rel-marca-s" }));
  }
  [[0, "0"], [90, "15"], [180, "30"], [270, "45"]].forEach(([a, t]) => {
    const [x, y] = pt(41, a);
    g.append(sv("text", { x: f(x), y: f(y + 2.3), class: "rel-num-s", "text-anchor": "middle" }, t));
  });
}

function cristal(svg, uid) {                            // cristal curvo: reflejo suave, destello fino, borde oscurecido y aro de luz
  const g = sv("g", { class: "rel-cristal", "pointer-events": "none" });
  g.append(sv("circle", { cx: CX, cy: CY, r: R_CARA, fill: `url(#${uid}e)` }),
           sv("ellipse", { cx: CX - 38, cy: CY - 62, rx: 66, ry: 38, transform: `rotate(-32 ${CX - 38} ${CY - 62})`, fill: `url(#${uid}s)` }),
           arco(R_CARA - 4, -108, -42, { stroke: "#ffffff", "stroke-opacity": 0.42, "stroke-width": 2.6 }),
           arco(R_CARA - 4, 128, 152, { stroke: "#ffffff", "stroke-opacity": 0.38, "stroke-width": 1.4 }),
           sv("circle", { cx: CX, cy: CY, r: R_CARA - 1.5, fill: "none", stroke: "#ffffff", "stroke-opacity": 0.3, "stroke-width": 1 }));
  svg.append(g);
}

export function reloj(props, ctx) {
  const card = el("div", "rel");
  ["a", "b", "c", "d"].forEach((p) => card.append(el("span", `rel-tor ${p}`)));   // tornillos, como en los monitores
  const nombre = String(props.nombre ?? "");
  const aire = props.al_aire && typeof props.al_aire === "object" ? props.al_aire : null;
  const abierto = Number.isInteger(props.abierto) ? props.abierto : null;
  const cab = el("div", "rel-cab");
  const rot = el("span", "rel-rotulo", "RELOJ");
  cab.append(rot);
  if (nombre) { const n = el("span", "rel-nombre-t", `· ${nombre}`); n.title = nombre; rot.after(n); }
  if (aire) cab.append(el("span", "rel-aire", `Al aire · min ${num(aire.minuto, 0, 59)}`));
  card.append(cab);

  const cuerpo = el("div", "rel-cuerpo");
  const uid = `rel${Math.random().toString(36).slice(2, 8)}`;
  const svg = sv("svg", { viewBox: "0 0 300 306", preserveAspectRatio: "xMinYMin meet", class: "rel-dial", role: "img",
                          "aria-label": `Reloj ${nombre}: ${String(props.texto_total ?? "")}${aire ? `, al aire, minuto ${num(aire.minuto, 0, 59)}` : ""}` });
  marco(svg, uid);
  const abrir = async (id) => {
    try { await runCommand(props.command || "parrilla.ver", { entidad: "slot", id }); } catch (err) { console.error(err); }
    ctx.refresh?.();
  };
  const cunas = (Array.isArray(props.cunas) ? props.cunas : []).map((c) => ({
    id: Number.isInteger(c?.id) ? c.id : null, n: num(c?.n, 0, 9999), a0: num(c?.ang_desde, 0, 360), a1: num(c?.ang_hasta, 0, 360),
    tipo: String(c?.tipo_nombre ?? ""), prot: c?.protegido === true, cat: String(c?.categoria ?? ""), etq: String(c?.etiqueta ?? ""),
    rango: String(c?.rango ?? ""), dur: String(c?.dur ?? ""), color: HEX.test(c?.color) ? c.color : "#6B625A", claro: c?.tinta === "claro",
    origen: c?.origen === "formula" || c?.origen === "espacio" ? c.origen : "", pos: num(c?.posicion, 0, 200),
    canciones: Array.isArray(c?.canciones) && c.canciones.length > 1 ? c.canciones.slice(0, 60).map((x) => corto(String(x ?? ""), 40)) : null,
  })).map((c) => (c.canciones ? { ...c, marca: marcaBloque(c, false), completa: marcaBloque(c, true) } : { ...c, marca: marcaCategoria(c), completa: marcaCategoria(c) }))
    .filter((c) => c.a1 > c.a0);
  const legend = el("div", "rel-leyenda");
  const par = (g, row, on) => { g.classList.toggle("hov", on); row.classList.toggle("hov", on); svg.classList.toggle("dim", on); };
  cunas.forEach((c) => {
    const sel = c.id !== null && c.id === abierto;
    const descr = [`Espacio ${c.n}`, c.tipo, c.prot ? "protegido" : "", c.completa, c.etq, `${c.rango} (${c.dur})`].filter(Boolean).join(" · ");
    const g = sv("g", { class: `rel-cuna${sel ? " sel" : ""}${c.prot ? " rel-prot" : ""}`, role: "button", tabindex: 0, "aria-label": descr, "aria-pressed": sel });
    if (sel) g.setAttribute("aria-current", "true");
    g.append(sv("title", {}, descr), sv("path", { d: cuna(c.a0, c.a1), fill: c.color, "fill-opacity": 0.85, class: "rel-fill" }));
    if (c.marca) g.append(sv("path", { d: cuna(c.a0, c.a1), fill: `url(#${uid}h)`, class: "rel-hatch" }));   // rayado = tiene categoría
    if (c.a1 - c.a0 >= 11) {
      const [tx, ty] = pt((R_OUT + R_IN) / 2, (c.a0 + c.a1) / 2);
      g.append(sv("text", { x: f(tx), y: f(ty + 4), class: `rel-n${c.claro ? " claro" : ""}`, "text-anchor": "middle" }, String(c.n)));
    }
    const row = el(c.id !== null ? "button" : "div", `rel-fila${sel ? " sel" : ""}`);
    if (c.canciones) row.title = descr;
    if (c.id !== null) { row.type = "button"; row.setAttribute("aria-pressed", String(sel)); }
    if (sel) row.setAttribute("aria-current", "true");
    if (c.id !== null) {
      g.addEventListener("click", () => abrir(c.id));
      g.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); abrir(c.id); } });
      row.addEventListener("click", () => abrir(c.id));
    }
    g.addEventListener("mouseenter", () => { par(g, row, true); row.scrollIntoView?.({ block: "nearest" }); });
    g.addEventListener("focus", () => { par(g, row, true); row.scrollIntoView?.({ block: "nearest" }); });
    g.addEventListener("mouseleave", () => par(g, row, false));
    g.addEventListener("blur", () => par(g, row, false));
    row.addEventListener("mouseenter", () => par(g, row, true));
    row.addEventListener("focus", () => par(g, row, true));
    row.addEventListener("mouseleave", () => par(g, row, false));
    row.addEventListener("blur", () => par(g, row, false));
    svg.append(g);
    const sw = el("span", "rel-sw"); sw.style.background = c.color;
    row.append(sw, el("span", "rel-fila-txt", [`${c.n}`, c.tipo, c.prot ? "protegido" : "", c.marca || c.etq, c.rango, c.dur].filter(Boolean).join(" · ")));
    legend.append(row);
  });
  const vacio = props.vacio && typeof props.vacio === "object" ? props.vacio : null;
  if (vacio && num(vacio.ang_hasta, 0, 360) > num(vacio.ang_desde, 0, 360)) {
    const txt = String(vacio.texto ?? "");
    const g = sv("g", { class: "rel-vacio" });
    g.append(sv("title", {}, txt), sv("path", { d: cuna(num(vacio.ang_desde, 0, 360), num(vacio.ang_hasta, 0, 360)), class: "rel-hueco" }));
    svg.append(g);
    legend.append(el("div", "rel-fila falta", txt));
  }
  const sobran = num(props.sobran_s, 0, 1e7);
  if (sobran > 0) {
    svg.append(sv("circle", { cx: CX, cy: CY, r: R_OUT + 3, class: "rel-sobra" }));
    legend.append(el("div", "rel-fila sobra", String(props.texto_sobran ?? "")));
  }
  // subesfera central (crema y opaca): nombre en el semicírculo inferior, total en la fuente digital del reloj y avisos arriba
  const centro = sv("g", { class: "rel-centro" });
  centro.append(sv("title", {}, `${nombre} · ${String(props.texto_total ?? "")}`));
  subesfera(centro);
  const lin = renglones(nombre);
  lin.forEach((t, i) => centro.append(sv("text", { x: CX, y: CY + (lin.length === 2 ? 13 + i * 7.5 : 15), class: "rel-nombre", "text-anchor": "middle" }, t)));
  if (cunas.length) {
    centro.append(sv("text", { x: CX, y: CY + 34, class: "rel-total", "text-anchor": "middle" }, String(props.texto_total ?? "").split(" de ")[0]));
    const aviso = sobran > 0 ? String(props.texto_sobran ?? "") : (vacio ? String(vacio.texto ?? "") : "");
    if (aviso) centro.append(sv("text", { x: CX, y: CY - 17, class: "rel-aviso", "text-anchor": "middle" }, aviso));
  }
  svg.append(centro);
  cristal(svg, uid);
  if (aire) {                                            // aguja naranja fina sobre todo, con cola de contrapeso y cubo encima
    const ang = num(aire.angulo, 0, 360);
    const [x1, y1] = pt(104, ang), [x0, y0] = pt(-18, ang);
    svg.append(sv("line", { x1: f(x0), y1: f(y0), x2: f(x1), y2: f(y1), class: "rel-mano" }), sv("circle", { cx: CX, cy: CY, r: 5, class: "rel-cubo" }));
  }
  cuerpo.append(svg);
  if (!cunas.length) cuerpo.append(el("p", "rel-vacio-txt", String(props.vacio_texto ?? "Este reloj no tiene espacios.")));
  else cuerpo.append(legend);
  card.append(cuerpo);
  return card;
}
