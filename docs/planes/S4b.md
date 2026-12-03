# S4b — Streaming: fuente elegible

Sin BLOQUEO: las decisiones abiertas tienen valor por defecto (ver Diseño). Sin infraestructura nueva (todo local, `config.json`).

## Objetivo
En el panel «Streaming» el operador elige qué se emite: la **mezcla** del motor (como hoy) o una **entrada** de audio (interfaz/consola) con canales L/R, estéreo/mono y ganancia -24..+24 dB, viendo nivel y estado de la fuente. Si la entrada falta o se ocupa, el stream **no se corta**: emite silencio y reintenta solo.

## Criterios de aceptación
- [ ] `cd core; python -m pytest -q` pasa (583 previas + las nuevas de `test_stream_source.py`), sin audio real.
- [ ] `stream_set(source="mezcla")` por defecto: los tests de streaming existentes pasan sin cambios.
- [ ] Con `source="entrada"` y un `InputStream` falso que entrega una senoide, el MP3 grabado a archivo contiene esa señal (y NO la mezcla del motor, aunque suene algo): se decodifica y se mide el pico/frecuencia.
- [ ] Mapeo: entrada de 4 canales, `left=3,right=4` estéreo -> solo esos canales; modo mono -> (L+R)/2 en ambos lados. Ganancia +6 dB duplica la amplitud (±1 %); fuera de -24..24 -> `ValueError` (400).
- [ ] `input_device` que no está en `list_inputs()` -> `ValueError` claro; nunca se acepta una ruta ni un índice libre.
- [ ] Dispositivo ausente: estado `absent`, mensaje «Entrada «X» no encontrada», el stream sigue `live`, se emite silencio a ritmo de reloj (en 3 s se envían ~3 s de audio, ±20 %), y al «aparecer» (el fake deja de fallar) pasa a `ok` sin reconectar con Icecast.
- [ ] Dispositivo ocupado (el fake lanza `PortAudioError`-like) -> estado `busy` «Entrada ocupada por otro programa»; mismo reintento (cada 3 s).
- [ ] Sin señal: pico < -60 dBFS durante 10 s (se acorta en tests con parámetro) -> estado `silent` (sigue emitiendo).
- [ ] Un fallo del callback/hilo de captura no tumba el hilo de envío ni el motor (`status()["state"]` sigue igual).
- [ ] `status()["input"]` = `{state, message, peak_db, device}`; no contiene la contraseña ni rutas.
- [ ] Al cambiar la fuente/dispositivo con el stream en vivo, el socket Icecast NO se reconecta (mismo `_since`).
- [ ] Un solo dueño: dos `start` seguidos de la misma entrada abren UN `InputStream`; al `disconnect`+sin grabación+sin medidor se cierra (0 streams abiertos).
- [ ] `--audio null`: `leonradio serve --audio null` lista una «Entrada simulada (tono)» y permite elegirla; el nivel se mueve.
- [ ] UI (a mano, `--audio null`): pestaña «Fuente» con selector, canales, modo, ganancia y medidor; escribir en un campo no se pierde al llegar el estado (regla de paneles con campos).

## Diseño
**Flujo.** Captura -> canalización (mapeo de canales, mono/estéreo, ganancia, remuestreo si hace falta) -> la misma cola `StreamService.frames` -> codificador MP3 (siempre 44,1 kHz estéreo: Icecast no se entera del cambio de fuente).

**Config** (en `DEFAULTS` de `stream.py`, validada en `_clean`; no son secretos):
`source` ("mezcla"|"entrada", def. mezcla), `input_device` (id «nombre|api» o ""), `input_mode` ("estereo"|"mono"), `input_left` (1..N, def. 1), `input_right` (def. 2), `input_gain_db` (-24..24, def. 0). `set_config` ya rechaza campos desconocidos. `public_config` los expone tal cual.

**`engine/capture.py` (nuevo) — `InputCapture`**: único dueño del dispositivo; lo crea y cierra `StreamService`.
- `__init__(sink, opener=None, clock=time.monotonic)`; `opener(device_id, channels, samplerate, callback)` devuelve un objeto con `start/stop/close` (por defecto `sounddevice.InputStream`; se inyecta un fake en pruebas, como en `output.py`).
- Hilo supervisor propio: intenta abrir; en fallo guarda estado (`absent` si el id ya no está en `list_inputs`, `busy` si PortAudio informa dispositivo ocupado/en uso, `error` con el mensaje corto en otro caso) y reintenta cada 3 s mientras se necesite. Nunca lanza hacia afuera.
- Abre a `SR`=44100 con `WasapiSettings(auto_convert=True)` si la API es WASAPI (igual que la salida). Si falla por frecuencia no soportada, reabre a `default_samplerate` y remuestrea cada bloque con `np.interp` (lineal, con la última muestra del bloque previo para continuidad). Documentado como «suficiente para voz/emisión»; mejora en la deuda.
- Callback (hilo de audio): mapea canales, mono = (L+R)/2, aplica ganancia lineal `10**(dB/20)`, calcula pico, llama `sink(bloque)`. Solo NumPy corto y `put_nowait`, sin bloquear ni lanzar (try/except que deja el bloque en silencio).
- **Deriva**: el único reloj es el de la captura; el codificador consume lo que llega, así que no hay deriva con el reloj de la salida. La cola ya tiene tope (400 bloques) y descarta lo más viejo si la red va atrasada.
- **Estado**: `closed|opening|ok|silent|absent|busy|error` + `message` + `peak_db` (suavizado, caída lenta).
- Fuente simulada `SimulatedInput` (tono 440 Hz a -20 dBFS, hilo con reloj) para `--audio null`; `list_inputs` simulado = `[{"id": "simulada|LeonRadio", "name": "Entrada simulada (tono)", "hostapi": "LeonRadio", "channels": 2, "index": -1}]`.

**`StreamService`** (modifica):
- `feed(mix)`: si `source != "mezcla"` ignora la mezcla (el tap sigue registrado).
- La captura se necesita si `source=="entrada"` y (`_want_live` o `_want_record` o medidor activo). `_sync_capture()` la abre/cierra/reinicia; se llama desde `connect/disconnect/record/set_config/shutdown`.
- Medidor: `input_monitor(on)` abre la captura sin transmitir (para ver nivel antes de salir al aire); se apaga solo a los 120 s o al conectar/desconectar.
- Silencio mientras falta la fuente: en `_run`, si `get(timeout=0.25)` no trae audio y `source=="entrada"` y hay `sock`/`rec`, se codifican `round(Δt·SR)` ceros (Δt con `monotonic`, tope 1 s) para mantener el flujo a ritmo real y que Icecast/oyentes no se corten. Con `mezcla` el comportamiento actual no cambia.
- `status()` agrega `"input"`.

**`Playout`** (modifica): `stream_set` valida `input_device` contra `self.input_lister()` (default `output.list_inputs`, o el simulado si `output.simulated`); publica `stream.inputs` (lista para el selector) al arrancar y con `stream.refresh_inputs`; `_publish_stream` publica cada 0,25 s (en vez de 1 s) solo si la captura está activa, para que el medidor se mueva. Sin PortAudio: lista vacía, sin excepción (como `/api/audio`).

**Comandos** (en `builtin/__init__.py`): `stream.set` (ya existe, grupo `config`) ahora acepta los campos nuevos; `stream.input_monitor(on: bool)` y `stream.refresh_inputs` en el mismo grupo `config` que `stream.set` (cambian ajustes/abren un dispositivo local; no tocan datos). Errores -> `ValueError` con mensaje (400).

**UI** (`StreamingEditor`): pestaña nueva «Fuente» con `ui.form("stream.set", …)`: selector Fuente (Mezcla del motor / Entrada de audio), Dispositivo (de `stream.inputs`), Modo, Canal izq./der. (select 1..N), Ganancia dB. Botón «Probar nivel» (`stream.input_monitor`). El medidor (`ui.progress` del pico) y el estado (ok/ausente/ocupado/sin señal) van en la pestaña «Transmisión» (sin campos), así el redibujado frecuente no destruye el formulario. La etiqueta «Transmite lo mismo que sale por la salida principal» pasa a depender de la fuente. Verificar a mano que el `select` acepte valores distintos de la etiqueta; si no, mostrar el id tal cual.

## Archivos
- Crear `core/src/leonradio_core/engine/capture.py`: `InputCapture`, `SimulatedInput`, mapeo/ganancia/remuestreo puros (`process_block`).
- Crear `core/tests/test_stream_source.py`: pruebas de abajo (fake `InputStream`, `--audio null`).
- Modificar `engine/stream.py`: DEFAULTS/`_clean` (validación), `feed`, `_sync_capture`, relleno de silencio, `status()["input"]`, `input_monitor`.
- Modificar `engine/playout.py`: validación del dispositivo, `stream.inputs`, cadencia de publicación, cierre en `stop()`.
- Modificar `engine/output.py`: nada salvo (si hace falta) exponer `default_samplerate` en `list_inputs`.
- Modificar `builtin/__init__.py`: pestaña «Fuente», medidor/estado en «Transmisión», comandos nuevos y su `risk`/grupo.
- Modificar `docs/arquitectura.md` (sección streaming, 5 líneas) y `ROADMAP.md` (fila, al cerrar el ciclo).

## Pasos
1. `capture.py::process_block` (mapeo, mono, ganancia, remuestreo) + pruebas puras con NumPy.
2. `InputCapture` con opener falso: estados absent/busy/ok/silent, reintento, cierre limpio (pruebas con reloj inyectado, sin `sleep` largos).
3. `stream.py`: config + validación + `feed` condicional + relleno de silencio + `status`.
4. `playout.py` y comandos; prueba de integración grabando a archivo con el fake.
5. `SimulatedInput` para `--audio null`.
6. UI y verificación manual con `leonradio serve --audio null` (carpeta de datos temporal, nunca la base real).

## Pruebas
Unitarias (datos sintéticos, sin audio): mapeo de canales (4 ch, L/R elegidos), mono, ganancia ±6 dB y límites, remuestreo 48000->44100 conserva longitud ±1 y frecuencia de una senoide, validación de id/canales/ganancia, absent->ok sin reconectar Icecast, busy, silent, silencio a ritmo de reloj, un solo `InputStream` abierto, cierre al desconectar, `source=mezcla` intacto (suite existente). Integración: `Playout` con `NullOutput` + fake, `record` a `tmp_path`, decodificar el MP3 (miniaudio) y medir. Con datos reales (a mano, antes de pasar a `verificado`): interfaz de audio del dueño, comprobar nivel, L/R, ocupar el dispositivo con otro programa, desenchufar y reenchufar con el stream abierto contra un Icecast real.

## Riesgos
- Seguridad: el id del dispositivo se valida contra `list_inputs()` (nunca ruta ni índice libre); ganancia/canales acotados; los comandos van en el grupo `config`; el estado publicado no incluye contraseña. Un dispositivo de entrada es un micrófono: solo se abre al conectar/grabar/medir y se cierra después (privacidad; el medidor se apaga solo a 120 s).
- Rendimiento y costo: callback con NumPy de bloques de ~1024×2 float32 (<0,1 ms); remuestreo lineal solo si el dispositivo no admite 44,1 kHz. Publicar estado a 4 Hz solo con captura activa (hoy 1 Hz). Cola máxima 400 bloques (~9 s a 1024 muestras) como hoy. Sin costo de APIs.
- UX: PortAudio devuelve mensajes crípticos; se traducen a «ausente/ocupado». WASAPI exclusivo puede dar «ocupado» aunque otro programa solo lo use en modo compartido: el mensaje sugiere cerrar el otro programa. Cambiar de fuente en vivo puede dar un salto audible (sin fundido). Deriva: no hay (reloj único). Recordar la regla: nunca dejar el medidor abierto sin aviso.
- Dudas verificables: el texto exacto del error de PortAudio para «ocupado» varía por API; la clasificación se prueba con el fake y se confirma con el equipo real.

## Fuera de alcance
Mezclar entrada + motor a la vez (micrófono sobre la mezcla), varios flujos/destinos, procesador de dinámica/EQ, selección de canales por dispositivo guardada por perfil, ASIO, remuestreo de alta calidad, fundido al cambiar de fuente, mostrar la entrada en el panel VU.

## Fila propuesta para docs/ROADMAP.md
`| S4b | S | Al Aire: Streaming con fuente elegible (mezcla o entrada de audio: canales L/R, estéreo/mono, ganancia, nivel, reconexión sin cortar) | 2 | pendiente | S4 | Al Aire | @jonathanleongonzalez87 |`

## Deuda para los próximos ciclos
(se completa al cerrar). Heredada de S4/C3: Opus/Ogg y Shoutcast siguen en C3; remuestreo de calidad y fundido al cambiar de fuente quedan aquí como candidatos.
