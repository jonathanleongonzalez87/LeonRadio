# Estado de LeonRadio (para retomar en una sesión nueva)

Última actualización: 2026-12-11 (v0.7.0). Lee esto primero; después `README.md`, `ROADMAP.md` y `docs/`.

## Qué es
Automatizador de radio con estética de cabina vintage: motor **Python** (`core/`) + interfaz **HTML** (`ui/`),
con paneles intercambiables y addons estilo Blender. Estación de prueba: **RRC – Rockland Radio Colombia**.
Repo: https://github.com/jonathanleongonzalez87/LeonRadio · Proyecto «LeonRadio» (tablero de issues).

## Dónde está todo
- Código: `C:\Users\leont\OneDrive\Documents\LeonRadio\LeonRadio` · audio de la emisora: `..\Rockland Radio` (no se versiona).
- Entorno de desarrollo: `C:\Users\leont\.venvs\leonradio` (fuera de OneDrive). Entorno del lanzador: `%LOCALAPPDATA%\LeonRadio\venv`.
- Pruebas: `cd core` y `C:\Users\leont\.venvs\leonradio\Scripts\python -m pytest -q` → **165 pasan** (1 omitida). El seguimiento por tareas y el % de avance están en `docs/ROADMAP.md` y `docs/ESTADO.md`; las guías para colaborar, en `docs/guia-basica.md`.

## Cómo ejecutarlo
- **Con audio real:** doble clic en `iniciar-leonradio.bat` (arranca en **pausa**; pulsa ▶ Reproducir). → http://127.0.0.1:8765/
- **Solo interfaz, sin servidor:** `probar-ui.bat` (genera `dist\LeonRadio-demo.html` con el motor dentro del navegador).
- Sin sonido: `leonradio serve --audio null`. Dispositivos: `leonradio devices`. Tono de prueba: `leonradio beep`.
- Capturas del README: `tools\screenshots.py` contra un servidor **sin audio** (si no, dispara sonido).

## Hecho (versión 0.1.0)
- **F0 / F0.5:** gestor de áreas y workspaces, editores y addons con permisos, UI declarativa en Python, componentes vintage.
- **F1 (el usuario confirmó que el audio suena bien):** motor NumPy + miniaudio + WASAPI; listas de **ficheros** (audio, evento, otro) en la Emisión y 4 Auxiliares; crossfade, segue, ducking, VU real, historial.
- **Listas:** elegir fila, arrastrar para reordenar, Supr para quitar; deslizador de posición; «parar tras la actual»; Próxima se vacía al armarlo.
- **Paneles:** Aire (tiempo restante y hora de fin), Controles (teclas de pletina), Próxima, Emisión, Metadatos (carátula y etiquetas), Historial, VU, Reloj, Dial/RDS, Auxiliar 1–4 (en fila), y **Varios** (pestañas: Botonera, Eventos, Explorador, Navegador, y los que se acoplen con ＋). Menú de editores en columnas.
- **Botonera:** 10 pads (1–9, 0) con el teclado numérico, pisadores → separadores → jingles; encendidos mientras suenan y se detienen al repulsar.
- **Explorador:** biblioteca o disco duro («Mi equipo»); **Navegador** web incrustado (los sitios que prohíben incrustarse se abren aparte).
- **Monitores** (panel de Varios): escucha remota por WebSocket (`/ws/monitor`, PCM 16 bits, ~0,3 s de retraso); volumen y encendido por dispositivo. Red local: `iniciar-leonradio-red.bat` (`--host 0.0.0.0`), sin contraseña.
- **Streaming** (panel de Varios): Icecast 2 en MP3 con `lameenc`, reconexión, metadatos y grabación; probado contra un Icecast falso en las pruebas, **falta probar contra un servidor real**. Contraseña solo en `config.json`.
- **Preferencias** (menú Archivo, Ctrl+,): tarjeta de sonido por salida (principal, Aux 1–4, Botonera; la escucha previa y las entradas solo se guardan). Ajustes en `%LOCALAPPDATA%\LeonRadio\config.json`.
- Barra de menú, pantalla de carga (se cierra con un clic) y diseños guardados v10 (cambiar `KEY` en `main.js` los restablece).

## Novedades de la 0.7.0
- **Cotización a contrato (B1c-2, Producción):** una cotización aceptada se convierte en contrato de A6a con una acción explícita. Pendiente de verificar con datos reales.
- **Facturas (B1d, Producción):** registro de facturas ya emitidas, ligado al contrato (entidad Factura, migración 20; no emite ni va a la DIAN). Pendiente de verificar con datos reales.
- **Versión visible:** la versión se ve en el splash y en Ayuda ▸ Acerca de.

## Novedades de la 0.6.0
- **Generar cola (A4b):** panel de Programación que propone la cola de 1 a 4 horas desde la parrilla (relojes, fórmulas, rankings y bloques de música; determinista con semilla y sin repetir piezas) y, solo con «Agregar al final de Emisión», la suma al final de la lista sin tocar lo que suena. Pendiente de verificar con la biblioteca real.
- **Cotizaciones (B1c-1, colaboradora):** cotizaciones a clientes con IVA y sus ítems (migración 19) en Producción.
- **Selector de fecha:** los campos de fecha de Producción se pueden digitar o elegir en un calendario.

## Novedades de la 0.5.0
- **Bloque de música (A4d):** un espacio largo de música es un bloque y la fórmula alterna canción a canción dentro de él.
- **Streaming con fuente elegible (S4b):** la emisión toma la mezcla del motor o una entrada de audio (dispositivo, canales L/R, estéreo/mono, ganancia), con medidor de nivel y reintento sin cortar Icecast. Pendiente de verificar con dispositivos reales.
- **Editar metadatos (A11):** título, artista, álbum, género, año, pista y carátula del archivo; guardar como copia o sobrescribir con respaldo y registro. Pendiente de verificar con la biblioteca real.
- **Producción (colaboradora):** inventario de equipos (B1a) y mantenimiento de equipos (B1b).
- Migraciones 16 a 18: solo agregan (la 16 reconstruye una tabla conservando todas las filas); la base se copia antes de migrar.

## Novedades de la 0.4.0
- **Parrilla completa (A4c):** la Semana es una plantilla con nombre y vigencia («Parrilla 2026»); las franjas son cuatro globales (Madrugada, Mañana, Tarde, Noche) con horas ajustables por día; un programa puede tener un reloj distinto en cada hora.
- **Momentos del reloj (A4d-1):** catálogo editable (tanda, cápsula, cuña protegida, mención, noticias, hora y clima…) con color y comportamiento base.
- **Fórmulas y rankings (A4d-2):** fórmulas de patrón («1 y 1», «1 vieja y 1 nueva»…) y Top N con ranking editable; el cronómetro muestra qué categoría toca en cada canción.
- Migraciones 11 a 15: solo agregan; la base se copia antes de migrar.

## Novedades de la 0.3.1
- **Diseño inicial de las estaciones** según el del dueño (Programación con la Parrilla a la vista; Dirección con Programas, Parrilla, Monitores y Emisión; Producción con Comercial). Solo para quien abre LeonRadio por primera vez o restablece el diseño.
- Pantallazos del README regenerados con esos diseños; las rutas visibles ya no muestran el usuario de Windows.

## Novedades de la 0.3.0
- **Parrilla (A4a):** hoja semanal 24 h × 7 días, franjas, relojes con reloj-cronómetro, categorías y programas dentro de las franjas.
- **Dirección:** panel «Programas» y «Personas», con color de una paleta de 20 tonos.
- Arreglo: las tablas de los paneles ahora dibujan los botones Editar/Archivar.

## Novedades de la 0.2.3
- **Mezcla:** pestaña en Preferencias con ducking por banda de voz (la música conserva graves y agudos), profundidad por tipo de pieza y «la música vuelve a su nivel» unos segundos antes de que termine el pisador.
- **Botonera:** cuenta regresiva del tiempo restante en el botón que suena.
- **Análisis (A1):** loudness (LUFS) y marcas de intro/salida propuestas por energía, en segundo plano.
- **Entidades (S10):** Persona, Programa e Invitado. Menú Herramientas ▸ Preferencias.

## Novedades de la 0.2.2
- **Botonera con datos de prueba:** si no hay carpeta de la emisora junto al programa, `iniciar-leonradio.bat` usa `datos-de-prueba\Rockland Radio` (jingles, pisadores y separadores) y la Botonera ya no sale vacía.

## Novedades de la 0.2.1
- **Teléfono sin pasos:** `iniciar-leonradio.bat` arranca en modo red (con clave) y Ayuda ▸ Conectar el teléfono (QR) abre en el PC un QR de un solo uso para entrar desde el teléfono en la misma red.
- **Audio:** si la salida guardada ya no existe (p. ej. unos auriculares desconectados) usa la predeterminada de Windows en vez del modo simulado.

## Novedades de la 0.2.0
- **Núcleo:** base SQLite persistente con migraciones y copias (S5), seguridad de la API con clave de acceso, sesión, origen y carpetas permitidas (S6), entidades compartidas Pieza/Artista/Álbum/Género con su dueño y panel «Entidades» (S8). Usuarios, roles y permisos se pospusieron a A9: por ahora acceso total a las estaciones.
- **Estaciones:** pestañas Al Aire, Programación, Dirección y Producción; reparto de trabajo en `docs/estaciones.md`; kit de desarrollo en `herramientas/`; audio propio de RRC en `datos-de-prueba/` (la música va en un repositorio privado).
- **Hora local** del Historial. Avance: 36 % (Tier C · Alfa).

## Pendiente (issues abiertos)
- **Producción (A6a + A6b): en «hecho», falta verificar con datos reales (issue #46).** No hay base real en el PC de Producción; correr la verificación del plan (docs/planes/A6.md) y el script `tools/verificar_a6.py` donde esté el historial real de RRC, y al pasar ponerlos en «verificado».
- Mejoras del motor/UI: #23 pisadores automáticos sobre la intro, #24 detectar marcas intro/outro y loudness.
- F2–F5: #8 metadatos ISRC, #9 compromisos y tandas, #10 reportes, #17 gestor de addons.
- F0.5: #14/#18 aislar addons en proceso aparte, #19 workspaces en el servidor, #20 pruebas de la UI.
- Ideas anotadas: escucha previa con su propia salida; entradas de línea (Live Assist); las Auxiliares abiertas en fila reparten el ancho a la mitad cada una; el audio del Navegador no pasa por el motor (sin VU ni ducking).
- **Preguntas sin responder (las necesita F3/F4):** #11 a qué sociedad de gestión reporta RRC y en qué formato · si las cuñas son por cantidad o también por franja · manual de marca de RRC.

## Reglas del usuario (importantes)
- **No hacer commit ni push salvo que lo pida en ese momento.**
- Solo **reencuadrar** composiciones, no cambiar el contenido de los paneles. VU siempre de agujas vintage.
- Isotipo hexagonal visible; el nombre «Jonathan León» no aparece en la interfaz. Licencias: código GPL-3.0, docs/diseño CC BY-SA 4.0.
- No dejar sonando audio sin avisar (probar en silencio o con `--audio null`).
- Gastar pocos tokens: pedidos acotados, pocas capturas, salidas resumidas.

## Cosas que cuestan tiempo (para no repetirlas)
- miniaudio no abre rutas con tilde: se leen los bytes desde Python (ya resuelto en `FileSource.load`).
- Decodificar dentro del candado del hilo de audio causó un bloque de 497 ms; ahora se precarga fuera.
- En Bash de esta sesión, `\\` se colapsa a `\`: escribir archivos con la herramienta Write o usar `chr(92)`.
- Un comando que mezcla el correo del usuario con peticiones de red lo bloquea el sistema: separarlos.
- El navegador guarda páginas viejas: el servidor ya sirve la UI bajo `/v/<versión>/`.

## Primer mensaje sugerido para la sesión nueva
> Lee `ESTADO.md` y el `ROADMAP.md` de mi proyecto LeonRadio. Quiero continuar con: <tu siguiente paso>.
> Recuerda: no subas nada a git hasta que te lo pida.
