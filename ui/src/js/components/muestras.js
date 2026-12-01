// Selector de color con muestras (swatches) clicables, reutilizable (programas, y luego franjas, categorías y relojes).
// Props (JSON, no de confianza: textContent y hex validado):
//   colores: [{clave, nombre, hex}] · actual: clave elegida ("" = sin color) · command: comando que anota el color
//   args: argumentos fijos del comando (opcional) · sin_color: texto de la opción «sin color» (si falta, no se ofrece)
import { runCommand } from "../api.js";

const HEX = /^#[0-9a-fA-F]{6}$/;
const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };

export function muestras(props, ctx) {
  const root = el("div", "mue");
  root.setAttribute("role", "radiogroup");
  const actual = typeof props.actual === "string" ? props.actual : "";
  const elegir = async (clave) => {
    try { await runCommand(props.command, { ...(props.args && typeof props.args === "object" ? props.args : {}), clave }); }
    catch (err) { console.error(err); }
    ctx.refresh?.();
  };
  const boton = (nombre, clave, hex) => {
    const b = el("button", `mue-sw${clave === actual ? " on" : ""}${hex ? "" : " none"}`);
    b.type = "button";
    b.title = nombre;
    b.setAttribute("aria-label", nombre);
    b.setAttribute("role", "radio");
    b.setAttribute("aria-checked", String(clave === actual));
    if (hex) b.style.background = hex;
    b.addEventListener("click", () => elegir(clave));
    return b;
  };
  (Array.isArray(props.colores) ? props.colores : []).forEach((c) => {
    if (c && typeof c.clave === "string" && typeof c.hex === "string" && HEX.test(c.hex)) {
      root.append(boton(String(c.nombre || c.clave), c.clave, c.hex));
    }
  });
  if (typeof props.sin_color === "string" && props.sin_color) root.append(boton(props.sin_color, "", null));
  const nombre = (Array.isArray(props.colores) ? props.colores : []).find((c) => c && c.clave === actual);
  root.append(el("span", "mue-name", nombre ? String(nombre.nombre) : "Sin color"));
  return root;
}
