// Reloj-torta de un reloj de programación (A4a): esfera de 60 minutos con una cuña por espacio, proporcional a su duración,
// en sentido horario desde las 12. La geometría (ángulos, cuña vacía, sobrante) la calcula Python; aquí solo se dibuja.
// Props (JSON, no de confianza: setAttribute/textContent y números/hex validados):
//   nombre, total_s, texto_total, cunas [{id, n, tipo_nombre, categoria, etiqueta, ang_desde, ang_hasta, rango, dur, color, tinta}],
//   vacio {ang_desde, ang_hasta, texto} | null, sobran_s, texto_sobran, command, vacio_texto
import { runCommand } from "../api.js";

const NS = "http://www.w3.org/2000/svg";
const HEX = /^#[0-9a-fA-F]{6}$/;
const C = 130, R_OUT = 88, R_IN = 44;                  // centro y radios de las cuñas (esfera de 260 × 260)
const num = (v, min, max, def = 0) => { const n = Number(v); return Number.isFinite(n) ? Math.min(max, Math.max(min, n)) : def; };
const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
const sv = (tag, attrs = {}, text) => {
  const e = document.createElementNS(NS, tag);
  Object.entries(attrs).forEach(([k, v]) => e.setAttribute(k, String(v)));
  if (text != null) e.textContent = text;
  return e;
};
const pt = (r, deg) => { const a = (deg * Math.PI) / 180; return [C + r * Math.sin(a), C - r * Math.cos(a)]; };
const f = (n) => n.toFixed(2);

function cuna(a0, a1) {                                 // anillo parcial entre dos ángulos (grados, horario desde las 12)
  const z = Math.min(a1, a0 + 359.99);
  const [x0, y0] = pt(R_OUT, a0), [x1, y1] = pt(R_OUT, z), [x2, y2] = pt(R_IN, z), [x3, y3] = pt(R_IN, a0);
  const big = z - a0 > 180 ? 1 : 0;
  return `M${f(x0)} ${f(y0)}A${R_OUT} ${R_OUT} 0 ${big} 1 ${f(x1)} ${f(y1)}L${f(x2)} ${f(y2)}A${R_IN} ${R_IN} 0 ${big} 0 ${f(x3)} ${f(y3)}Z`;
}

export function reloj(props, ctx) {
  const wrap = el("div", "rel");
  const uid = `rel${Math.random().toString(36).slice(2, 8)}`;
  const svg = sv("svg", { viewBox: "0 0 260 260", class: "rel-dial", role: "img",
                          "aria-label": `Reloj ${String(props.nombre ?? "")}: ${String(props.texto_total ?? "")}` });
  const defs = sv("defs");
  const hatch = sv("pattern", { id: `${uid}h`, width: 5, height: 5, patternUnits: "userSpaceOnUse", patternTransform: "rotate(45)" });
  hatch.append(sv("line", { x1: 0, y1: 0, x2: 0, y2: 5, stroke: "var(--sem-ink)", "stroke-width": 1.4, "stroke-opacity": 0.55 }));
  defs.append(hatch);
  svg.append(defs,
    sv("circle", { cx: C, cy: C, r: 127, class: "rel-borde" }), sv("circle", { cx: C, cy: C, r: 122, class: "rel-borde fino" }),
    sv("circle", { cx: C, cy: C, r: R_OUT + 1, class: "rel-aro" }));
  for (let m = 0; m < 60; m++) {                        // marcas cada minuto; más largas cada 5, con su número
    const g = m * 6, largo = m % 5 === 0;
    const [x0, y0] = pt(largo ? 93 : 96, g), [x1, y1] = pt(103, g);
    svg.append(sv("line", { x1: f(x0), y1: f(y0), x2: f(x1), y2: f(y1), class: largo ? "rel-marca mayor" : "rel-marca" }));
    if (largo) { const [tx, ty] = pt(112, g); svg.append(sv("text", { x: f(tx), y: f(ty + 3), class: "rel-num", "text-anchor": "middle" }, String(m))); }
  }
  const abrir = async (id) => {
    try { await runCommand(props.command || "parrilla.ver", { entidad: "slot", id }); } catch (err) { console.error(err); }
    ctx.refresh?.();
  };
  const cunas = (Array.isArray(props.cunas) ? props.cunas : []).map((c) => ({
    id: Number.isInteger(c?.id) ? c.id : null, n: num(c?.n, 0, 9999), a0: num(c?.ang_desde, 0, 360), a1: num(c?.ang_hasta, 0, 360),
    tipo: String(c?.tipo_nombre ?? ""), cat: String(c?.categoria ?? ""), etq: String(c?.etiqueta ?? ""),
    rango: String(c?.rango ?? ""), dur: String(c?.dur ?? ""), color: HEX.test(c?.color) ? c.color : "#6B625A", claro: c?.tinta === "claro",
  })).filter((c) => c.a1 > c.a0);
  const legend = el("div", "rel-leyenda");
  cunas.forEach((c) => {
    const descr = [`Espacio ${c.n}`, c.tipo, c.cat, c.etq, `${c.rango} (${c.dur})`].filter(Boolean).join(" · ");
    const g = sv("g", { class: "rel-cuna", role: "button", tabindex: 0, "aria-label": descr });
    g.append(sv("title", {}, descr), sv("path", { d: cuna(c.a0, c.a1), fill: c.color, "fill-opacity": 0.8, class: "rel-fill" }));
    if (c.cat) g.append(sv("path", { d: cuna(c.a0, c.a1), fill: `url(#${uid}h)`, class: "rel-hatch" }));   // rayado = tiene categoría
    if (c.a1 - c.a0 >= 14) {
      const [tx, ty] = pt((R_OUT + R_IN) / 2, (c.a0 + c.a1) / 2);
      g.append(sv("text", { x: f(tx), y: f(ty + 3.5), class: `rel-n ${c.claro ? "claro" : ""}`, "text-anchor": "middle" }, String(c.n)));
    }
    if (c.id !== null) {
      g.addEventListener("click", () => abrir(c.id));
      g.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); abrir(c.id); } });
    }
    svg.append(g);
    const row = el(c.id !== null ? "button" : "div", "rel-fila");
    if (c.id !== null) { row.type = "button"; row.addEventListener("click", () => abrir(c.id)); }
    const sw = el("span", "rel-sw"); sw.style.background = c.color;
    row.append(sw, el("span", "rel-fila-txt", [`${c.n}`, c.tipo, c.cat || c.etq, c.rango, c.dur].filter(Boolean).join(" · ")));
    legend.append(row);
  });
  const vacio = props.vacio && typeof props.vacio === "object" ? props.vacio : null;
  if (vacio && num(vacio.ang_hasta, 0, 360) > num(vacio.ang_desde, 0, 360)) {
    const a0 = num(vacio.ang_desde, 0, 360), a1 = num(vacio.ang_hasta, 0, 360), txt = String(vacio.texto ?? "");
    const g = sv("g", { class: "rel-vacio" });
    g.append(sv("title", {}, txt), sv("path", { d: cuna(a0, a1), class: "rel-hueco" }));
    svg.append(g);
    legend.append(el("div", "rel-fila falta", txt));
  }
  const sobran = num(props.sobran_s, 0, 1e7);
  if (sobran > 0) {
    svg.append(sv("circle", { cx: C, cy: C, r: R_OUT + 5, class: "rel-sobra" }));
    legend.append(el("div", "rel-fila sobra", String(props.texto_sobran ?? "")));
  }
  const centro = sv("g", { class: "rel-centro" });
  centro.append(sv("circle", { cx: C, cy: C, r: R_IN - 2, class: "rel-disco" }));
  const nombre = String(props.nombre ?? ""), corto = nombre.length > 16 ? `${nombre.slice(0, 15)}…` : nombre;
  centro.append(sv("text", { x: C, y: C - 8, class: "rel-nombre", "text-anchor": "middle" }, corto));
  if (cunas.length) {
    centro.append(sv("text", { x: C, y: C + 6, class: "rel-total", "text-anchor": "middle" }, String(props.texto_total ?? "").split(" de ")[0]));
    centro.append(sv("text", { x: C, y: C + 17, class: "rel-de", "text-anchor": "middle" }, "de 60:00"));
    const aviso = sobran > 0 ? String(props.texto_sobran ?? "") : (vacio ? String(vacio.texto ?? "") : "");
    if (aviso) centro.append(sv("text", { x: C, y: C + 28, class: "rel-aviso", "text-anchor": "middle" }, aviso));
  }
  svg.append(centro);
  wrap.append(svg);
  if (!cunas.length) wrap.append(el("p", "rel-vacio-txt", String(props.vacio_texto ?? "Este reloj no tiene espacios.")));
  else wrap.append(legend);
  return wrap;
}
