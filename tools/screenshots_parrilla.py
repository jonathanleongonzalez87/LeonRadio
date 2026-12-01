"""Pantallazos de la Parrilla (hoja Semana, reloj-cronómetro), de Programas y de las estaciones Programación y Dirección para docs/img/.

Requisitos (fuera de las dependencias del proyecto):
    pip install playwright          # usa el Edge instalado; no descarga navegadores
Uso (recomendado: servidor aparte, sin sonido y con una COPIA de la base, para no tocar la emisión real):
    leonradio serve --audio null --port 8766 --db <copia.db> --library "<carpeta de la emisora>"
    python tools/screenshots_parrilla.py [http://127.0.0.1:8766] [docs/img]
Necesita que la base tenga una parrilla, un reloj con espacios y programas (los datos de ejemplo de RRC sirven).
"""

from __future__ import annotations

import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

URL = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8766"
OUT = Path(sys.argv[2] if len(sys.argv) > 2 else Path(__file__).resolve().parents[1] / "docs" / "img")
OUT.mkdir(parents=True, exist_ok=True)


def guardar(locator, name: str) -> None:
    locator.scroll_into_view_if_needed()
    locator.screenshot(path=str(OUT / f"{name}.png"))
    print("guardado", OUT / f"{name}.png")


with sync_playwright() as p:
    browser = p.chromium.launch(channel="msedge")
    ctx = browser.new_context(viewport={"width": 1500, "height": 1000}, device_scale_factor=1.5)
    page = ctx.new_page()
    page.goto(URL)
    page.wait_for_selector("#splash.ready")
    page.click("#splash")
    page.wait_for_selector(".area .body")
    page.wait_for_timeout(1500)

    # --- Dirección abre en «Programas» -------------------------------------------------------------------------------
    page.get_by_role("tab", name="Dirección").click()
    page.wait_for_selector("text=Aquí defines los programas")
    page.wait_for_timeout(800)
    panel = page.locator(".area:visible", has_text="Aquí defines los programas").first
    caja = panel.bounding_box()                              # solo la parte con contenido (el panel es alto y queda vacío abajo)
    page.screenshot(path=str(OUT / "direccion-programas.png"),
                    clip={**caja, "height": min(caja["height"], 450)})
    print("guardado", OUT / "direccion-programas.png")

    # --- Programación: el panel grande pasa a «Parrilla» --------------------------------------------------------------
    page.get_by_role("tab", name="Programación").click()
    page.wait_for_timeout(800)
    page.evaluate("""async () => {
        const w = (ms) => new Promise((r) => setTimeout(r, ms));
        const cab = [...document.querySelectorAll('button')].filter((b) => /Emisión/.test(b.textContent) && b.offsetParent)[0];
        cab.click(); await w(300);
        [...document.querySelectorAll('.emenu-it')].find((b) => /Parrilla/.test(b.textContent)).click(); await w(1200);
    }""")
    page.wait_for_selector(".sem")
    page.wait_for_timeout(800)
    guardar(page.locator(".sem").first, "parrilla-semana")

    # --- Relojes: el cronómetro del primer reloj con espacios ---------------------------------------------------------
    page.evaluate("""async () => {
        const w = (ms) => new Promise((r) => setTimeout(r, ms));
        const vis = (e) => e.offsetParent !== null;
        [...document.querySelectorAll('[role=tab]')].find((t) => /relojes/i.test(t.textContent)).click(); await w(900);
        const filas = [...document.querySelectorAll('tr')].filter(vis);
        const fila = filas.find((r) => /60:00 de 60:00/.test(r.textContent)) || filas.find((r) => /Abrir/.test(r.textContent));
        [...fila.querySelectorAll('button')].find((b) => b.textContent.trim() === 'Abrir').click(); await w(1800);
    }""")
    page.wait_for_selector(".rel-cab")
    page.wait_for_timeout(800)
    tarjeta = page.locator(".rel-cab").first.locator("xpath=..")
    guardar(tarjeta, "parrilla-reloj")

    # --- Estaciones con su diseño inicial (contexto limpio: sin diseños guardados) -----------------------------------
    for nombre, archivo in (("Programación", "programacion"), ("Dirección", "direccion")):
        limpio = browser.new_context(viewport={"width": 1600, "height": 1000})
        pg = limpio.new_page()
        pg.goto(URL)
        pg.wait_for_selector("#splash.ready")
        pg.click("#splash")
        pg.wait_for_selector(".area .body")
        pg.get_by_role("tab", name=nombre).click()
        pg.wait_for_timeout(2500)
        pg.mouse.move(0, 0)
        pg.screenshot(path=str(OUT / f"{archivo}.png"))
        print("guardado", OUT / f"{archivo}.png")
        limpio.close()
    browser.close()
