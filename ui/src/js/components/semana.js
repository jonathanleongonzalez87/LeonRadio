// Horario semanal (A4a): 24 horas × 7 días, como una hoja de papelería. Los relojes base van de fondo y los programas
// encima, como bloques de color. Props (JSON, no de confianza: solo textContent y números validados):
//   bloques: [{dia 0–6, desde_min, hasta_min, tipo "programa"|"reloj", titulo, detalle, franja, parrilla_id, color_key}]
//     (`detalle` del reloj o del programa: el formato y/o «2.ª h: …» si las horas no usan el mismo reloj)
//   franjas: [{dia 0–6, desde_min, hasta_min, nombre}] las franjas globales con las horas de CADA día (banda lateral)
//   ahora: {dia, min} (hoy, hora de la emisora) · command: comando que abre la edición (parrilla.ver)
import { runCommand } from "../api.js";

const DIAS = ["LUN", "MAR", "MIÉ", "JUE", "VIE", "SÁB", "DOM"];
const NCOLORES = 8;                        // tonos del manual (ver .sem-c0 … .sem-c7 en app.css)
const num = (v, min, max) => { const n = Number(v); return Number.isFinite(n) ? Math.min(max, Math.max(min, n)) : null; };
const hhmm = (m) => `${Math.floor(m / 60) % 24}:${String(m % 60).padStart(2, "0")}`.replace(/^(\d):/, "0$1:");
const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };

export function semana(props, ctx) {
  const wrap = el("div", "sem");
  const sheet = el("div", "sem-sheet");
  const bloques = (Array.isArray(props.bloques) ? props.bloques : []).map((b) => ({
    dia: num(b?.dia, 0, 6), a: num(b?.desde_min, 0, 1440), z: num(b?.hasta_min, 0, 1440),
    tipo: b?.tipo === "programa" ? "programa" : "reloj", titulo: String(b?.titulo ?? ""), detalle: String(b?.detalle ?? ""),
    franja: String(b?.franja ?? ""), id: Number.isInteger(b?.parrilla_id) ? b.parrilla_id : null,
    color: Math.abs(Math.trunc(Number(b?.color_key) || 0)) % NCOLORES, hex: /^#[0-9a-fA-F]{6}$/.test(b?.color) ? b.color : null,
  })).filter((b) => b.dia !== null && b.a !== null && b.z !== null && b.z > b.a);
  const franjas = (Array.isArray(props.franjas) ? props.franjas : []).map((f) => ({
    dia: num(f?.dia, 0, 6), a: num(f?.desde_min, 0, 1440), z: num(f?.hasta_min, 0, 1440), nombre: String(f?.nombre ?? ""),
  })).filter((f) => f.dia !== null && f.a !== null && f.z !== null && f.z > f.a);
  const hoy = props.ahora && num(props.ahora.dia, 0, 6) !== null ? { dia: num(props.ahora.dia, 0, 6), min: num(props.ahora.min, 0, 1439) ?? 0 } : null;

  const head = el("div", "sem-row sem-head");
  head.append(el("span", "sem-corner"), el("span", "sem-corner", "H"));
  DIAS.forEach((n, i) => {
    const h = el("span", `sem-dayname${hoy && hoy.dia === i ? " hoy" : ""}`, n);
    if (hoy && hoy.dia === i) h.append(el("span", "sem-stamp", "AHORA"));
    head.append(h);
  });

  const body = el("div", "sem-row sem-body");
  const band = el("div", "sem-band");
  const hours = el("div", "sem-hours");
  for (let h = 0; h < 24; h++) hours.append(el("span", "sem-hour", `${h}:00`));
  body.append(band, hours);
  const cols = DIAS.map((n, i) => { const c = el("div", `sem-day${hoy && hoy.dia === i ? " hoy" : ""}`); body.append(c); return c; });

  if (hoy) {                               // banda lateral: las franjas de hoy con sus horas de hoy (si no llegan, las de los relojes)
    const tramos = franjas.length ? franjas.filter((f) => f.dia === hoy.dia).map((f) => ({ a: f.a, z: f.z, franja: f.nombre }))
      : bloques.filter((b) => b.tipo === "reloj" && b.dia === hoy.dia);
    tramos.forEach((b) => {
      const s = el("span", "sem-band-seg", b.franja);
      s.style.top = `calc(${b.a / 60} * var(--sem-h))`;
      s.style.height = `calc(${(b.z - b.a) / 60} * var(--sem-h))`;
      band.append(s);
    });
  }

  const orden = [...bloques].sort((x, y) => (x.tipo === y.tipo ? 0 : x.tipo === "reloj" ? -1 : 1));   // el reloj queda debajo
  orden.forEach((b) => {
    const largo = (b.z - b.a) / 60;
    const node = el(b.id !== null ? "button" : "div", `sem-blk sem-${b.tipo}${b.hex ? "" : ` sem-c${b.color}`}${largo < 1.5 ? " corto" : ""}`);
    if (b.id !== null) node.type = "button";
    if (b.hex) node.style.setProperty("--sem-tone", b.hex);        // color elegido del programa (o el automático de su id)
    node.style.top = `calc(${b.a / 60} * var(--sem-h))`;
    node.style.height = `calc(${largo} * var(--sem-h))`;
    const rango = `${hhmm(b.a)}–${b.z >= 1440 ? "24:00" : hhmm(b.z)}`;
    node.title = [b.tipo === "programa" ? "Programa" : "Reloj", b.titulo, rango, b.franja, b.detalle].filter(Boolean).join(" · ");
    if (b.tipo === "reloj") {
      node.append(el("span", "sem-blk-franja", b.franja), el("span", "sem-blk-sub", b.titulo));
      if (b.detalle) node.append(el("span", "sem-blk-sub", b.detalle));        // relojes de las horas que no usan el mismo (A4c-3)
    } else {
      node.append(el("span", "sem-blk-title", b.titulo));
      if (largo >= 2 && b.detalle) node.append(el("span", "sem-blk-sub", b.detalle));
      if (largo >= 2) node.append(el("span", "sem-blk-time", rango));
    }
    if (b.id !== null) {
      node.addEventListener("click", async () => {
        try { await runCommand(props.command || "parrilla.ver", { entidad: "parrilla", id: b.id }); } catch (err) { console.error(err); }
        ctx.refresh?.();
      });
    }
    cols[b.dia].append(node);
  });

  if (hoy) {                               // línea horaria de ahora, solo en la columna de hoy
    const line = el("div", "sem-now");
    line.style.top = `calc(${hoy.min / 60} * var(--sem-h))`;
    line.append(el("span", "sem-now-tag", hhmm(hoy.min)));
    cols[hoy.dia].append(line);
  }
  if (!bloques.length) body.append(el("p", "sem-empty", "Esta semana aún no tiene nada en el horario."));

  sheet.append(head, body);
  wrap.append(sheet);
  return wrap;
}
