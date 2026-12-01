"""Pantallazos de las estaciones con su diseño inicial y de la Parrilla (hoja Semana, reloj-cronómetro) y Programas.

Requisitos (fuera de las dependencias del proyecto):
    pip install playwright          # usa el Edge instalado; no descarga navegadores
Uso (recomendado: servidor aparte, sin sonido y con una COPIA de la base, para no tocar la emisión real):
    leonradio serve --audio null --port 8766 --db <copia.db> --library "<carpeta de la emisora>"
    python tools/screenshots_parrilla.py [http://127.0.0.1:8766] [docs/img]
Necesita que la base tenga una parrilla, un reloj con espacios y programas (los datos de ejemplo de RRC sirven).
Genera: programacion.png, direccion.png, produccion.png, parrilla-semana.png, parrilla-reloj.png y direccion-programas.png.
Siempre en un contexto limpio (sin diseños guardados), así que muestra el diseño inicial de cada estación (ui/src/js/main.js).
"""

from __future__ import annotations

import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

URL = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8766"
OUT = Path(sys.argv[2] if len(sys.argv) > 2 else Path(__file__).resolve().parents[1] / "docs" / "img")
OUT.mkdir(parents=True, exist_ok=True)
OCULTAR = (Path(__file__).parent / "_ocultar_usuario.js").read_text(encoding="utf-8")   # sin el usuario de Windows en las rutas


def guardar(locator, name: str) -> None:
    locator.page.evaluate("window.__ocultar && window.__ocultar()")
    locator.scroll_into_view_if_needed()
    locator.screenshot(path=str(OUT / f"{name}.png"))
    print("guardado", OUT / f"{name}.png")


def estacion(page, nombre: str, archivo: str) -> None:
    page.get_by_role("tab", name=nombre).click()
    page.wait_for_timeout(2500)
    page.mouse.move(0, 0)
    page.evaluate("window.__ocultar && window.__ocultar()")
    page.screenshot(path=str(OUT / f"{archivo}.png"))
    print("guardado", OUT / f"{archivo}.png")


with sync_playwright() as p:
    browser = p.chromium.launch(channel="msedge")
    ctx = browser.new_context(viewport={"width": 1600, "height": 1000})
    page = ctx.new_page()
    page.add_init_script(OCULTAR)
    page.goto(URL)
    page.wait_for_selector("#splash.ready")
    page.click("#splash")
    page.wait_for_selector(".area .body")
    page.wait_for_timeout(2000)

    # --- las estaciones con su diseño inicial ---------------------------------------------------------------------------
    estacion(page, "Producción", "produccion")
    estacion(page, "Dirección", "direccion")
    caja = page.locator(".area:visible", has_text="Aquí defines los programas").first.bounding_box()
    page.evaluate("window.__ocultar && window.__ocultar()")
    page.screenshot(path=str(OUT / "direccion-programas.png"),      # solo la parte con contenido (el panel es alto)
                    clip={**caja, "height": min(caja["height"], 450)})
    print("guardado", OUT / "direccion-programas.png")
    estacion(page, "Programación", "programacion")

    # --- Parrilla: hoja Semana y reloj-cronómetro (el panel ya está en el diseño inicial de Programación) --------------
    page.wait_for_selector(".sem")
    guardar(page.locator(".sem:visible").first, "parrilla-semana")
    page.evaluate("""async () => {
        const w = (ms) => new Promise((r) => setTimeout(r, ms));
        const vis = (e) => e.offsetParent !== null;
        [...document.querySelectorAll('[role=tab]')].filter(vis).find((t) => /relojes/i.test(t.textContent)).click(); await w(900);
        const filas = [...document.querySelectorAll('tr')].filter(vis);
        const fila = filas.find((r) => /60:00 de 60:00/.test(r.textContent)) || filas.find((r) => /Abrir/.test(r.textContent));
        [...fila.querySelectorAll('button')].find((b) => b.textContent.trim() === 'Abrir').click(); await w(1800);
    }""")
    page.wait_for_selector(".rel-cab")
    page.wait_for_timeout(800)
    guardar(page.locator(".rel-cab:visible").first.locator("xpath=.."), "parrilla-reloj")
    browser.close()
