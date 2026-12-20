# LeonRadio

Automatizador de radio con experiencia de estación vintage, hecho para 2026.
Estación de prueba: **RRC – Rockland Radio Colombia** (https://rocklandradio.co/).

## Versión 0.7.0

Novedades de la 0.7.0: Producción suma **convertir una cotización aceptada en contrato** y el **registro de facturas** ligado al contrato (migración 20; solo registra las facturas que emite el contable externo). La versión ahora se ve en el splash y en Ayuda ▸ Acerca de. Al actualizar, la base se migra sola, con copia previa en la carpeta «copias».

## Versión 0.6.0

Novedades de la 0.6.0: nuevo panel **Generar cola** (Programación) que propone la cola de la Emisión desde la parrilla, hora por hora, con los relojes, las fórmulas y los rankings; solo al pulsar «Agregar al final de Emisión» se suma después de lo que ya espera, sin tocar lo que suena. Producción suma **Cotizaciones** a clientes con IVA, y todos los campos de fecha de Producción se pueden elegir en un **calendario** además de digitarlos. Al actualizar, la base se migra sola, con copia previa en la carpeta «copias».

## Versión 0.5.0

Novedades de la 0.5.0: la fórmula de programación musical se aplica ahora sobre un **bloque de música** (un espacio largo que alterna canción a canción); el **streaming** puede tomar la mezcla del motor o una **entrada de audio** de la interfaz; nuevo panel **Editar metadatos** (título, artista, álbum, género, año, pista y carátula, con copia o sobrescritura con respaldo); y Producción suma **Inventario** y **Mantenimiento** de equipos. Al actualizar, la base se migra sola, con copia previa en la carpeta «copias».

## Versión 0.4.0

Novedades de la 0.4.0: la **Parrilla** se completa: la Semana es una plantilla con nombre y vigencia, las franjas son cuatro (Madrugada, Mañana, Tarde y Noche) con horas por día, y cada programa puede llevar un reloj distinto en cada hora. Los relojes ganan un catálogo editable de **momentos** (tanda, cápsula, cuña protegida, mención…) y **fórmulas** de programación musical («1 y 1», Top N con ranking). Si actualizas desde una versión anterior, la base se migra sola, con copia previa en la carpeta «copias».

## Versión 0.3.1

Novedades de la 0.3.1: las estaciones abren con un diseño inicial pensado para el trabajo diario (por ejemplo, Programación con la Parrilla a la vista) y los pantallazos del README se regeneraron con él.

Novedades de la 0.3.0: la estación **Programación** estrena su **Parrilla** (hoja semanal de 24 h × 7 días, relojes de una hora con reloj-cronómetro, franjas y categorías), y **Dirección** estrena el panel **Programas** (con color de una paleta armónica con la marca). Ver «Parrilla, relojes y programas» más abajo.


Novedades de la 0.2.3: pestaña **Mezcla** en Preferencias (ducking por banda de voz y fusión antes del final del pisador), cuenta regresiva en la Botonera, análisis de loudness e intro/salida en segundo plano y las entidades Persona, Programa e Invitado.

Novedades de la 0.2.2: sin carpeta de la emisora junto al programa, `iniciar-leonradio.bat` usa el audio de prueba incluido (`datos-de-prueba\Rockland Radio`) y la Botonera trae jingles, pisadores y separadores.

Novedades de la 0.2.1: `iniciar-leonradio.bat` arranca en modo red y **Ayuda ▸ Conectar el teléfono (QR)** abre el control en el teléfono sin teclear la clave (mismo Wi-Fi); si la salida de audio guardada no existe, usa la predeterminada de Windows en vez del modo simulado.

Plataforma de gestión de una emisora con **audio real** (WASAPI), listas de ficheros, botonera, streaming, monitoreo remoto y paneles intercambiables. Novedades de la 0.2.0 sobre la 0.1.0:

- **Cuatro estaciones de trabajo** como pestañas: Al Aire, Programación, Dirección y Producción, sobre un núcleo común (ver [docs/estaciones.md](docs/estaciones.md)).
- **Base de datos persistente** (el historial y la biblioteca sobreviven a los reinicios) con migraciones y copias de seguridad automáticas.
- **Seguridad para la red local**: clave de acceso, sesión, comprobación de origen, carpetas permitidas y límites; el PC que emite entra sin clave.
- **Entidades compartidas** (Pieza, Artista, Álbum, Género) con su dueño por estación, y un contrato para que cada estación declare las suyas.
- **Streaming** a Icecast, **Monitores** para escuchar desde el teléfono o la tableta, **Preferencias** de audio por salida y **Navegador** integrado.
- Historial en la **hora de la emisora**, guía para colaborar, kit de desarrollo en `herramientas/` y audio propio de RRC para pruebas en `datos-de-prueba/`.

![Pantalla de carga](docs/img/splash.png)

## Capturas

> Las piezas que se ven son de la emisora de pruebas RRC. Las capturas se hicieron sin salida de audio (VU «SIMULADO»); con `iniciar-leonradio.bat` suena de verdad.

**Estación «Al Aire»**: una franja superior delgada con Reloj, VU de agujas, Aire (barra con control deslizante, tiempo restante y hora de fin), Próxima y los **Controles** de reproducción (Play, Pausa, Stop, Siguiente y «parar tras la actual»). Debajo, **Varios** (un panel de pestañas: Botonera, Eventos, Explorador, Navegador y los que acoples con ＋) y el Historial a la izquierda, y la **Emisión** con la ficha de **Metadatos** debajo. Las **4 listas Auxiliares** se activan desde la barra de herramientas (AUX 1–4) y se abren en fila, con los mismos controles que la Emisión.

![Workspace Aire, tema oscuro](docs/img/aire-oscuro.png)

**Listas de ficheros**: elige una fila con un clic, **arrástrala** para reordenar y pulsa **Supr** para quitarla. La Botonera tiene 10 pads (1–9 y 0) que se activan con el **teclado numérico**: quedan encendidos mientras suenan y, al pulsarlos otra vez, se detienen.

**Varios ▸ Explorador**: navega la **biblioteca** por tipo y década o tu **disco duro** («Mi equipo»), elige el destino (Emisión o una de las 4 Auxiliares) y agrega piezas con ＋.

![Botonera, pestaña Explorador](docs/img/botonera-explorador.png)

**Tema claro** (misma disposición):

![Workspace Aire, tema claro](docs/img/aire-claro.png)

**Las cuatro estaciones**: la barra superior tiene una pestaña por estación de trabajo —**Al Aire**, **Programación**, **Dirección** y **Producción**—, cada una con su diseño de paneles. Comparten la misma información y los paneles comunes (Historial, Metadatos…); cada una crece por separado con sus propios paneles: Programación (Parrilla), Dirección (Programas) y Producción (Comercial); ver [docs/estaciones.md](docs/estaciones.md). Las áreas se dividen, unen y redimensionan, y cada una cambia de editor desde su menú en columnas.

![Estación Programación](docs/img/programacion.png)

![Estación Dirección](docs/img/direccion.png)

![Estación Producción](docs/img/produccion.png)

### Parrilla, relojes y programas
La **Parrilla** (estación Programación) es la hoja semanal de la emisora, en estilo de papelería vintage: franjas del día (Madrugada, Mañana, Tarde y Noche), el reloj base de cada franja y los programas con su horario dentro de ella. El día de hoy se marca con un sello «AHORA».

![Parrilla: hoja Semana](docs/img/parrilla-semana.png)

Un **reloj** es la plantilla de una hora (música, pisadores, separadores, jingles, tandas…). Se ve como un cronómetro: cada espacio es una cuña proporcional a su duración, la aguja naranja marca el minuto cuando ese reloj está al aire, y al pasar el ratón por una cuña se resalta su fila de la leyenda.

![Parrilla: reloj de una hora](docs/img/parrilla-reloj.png)

Los **programas** los define Dirección (panel «Programas»): nombre, formato, estado, responsable y un color de una paleta de 20 tonos. La Parrilla solo los usa por referencia.

![Dirección: programas](docs/img/direccion-programas.png)

El panel **Generar cola** (menú de paneles de Programación) arma la propuesta de las próximas 1 a 4 horas desde la parrilla: eliges el día y la hora, pulsas «Proponer», revisas la lista con su duración y los avisos, y recién con «Agregar al final de Emisión» entra a la cola.

Los pantallazos de esta sección se regeneran con `tools/screenshots_parrilla.py` (ver el encabezado del script).

**En el teléfono**: en pantallas estrechas las áreas se apilan, la página se desplaza, los botones son táctiles y las tablas ocultan columnas secundarias.

<p>
<img src="docs/img/telefono-aire.png" alt="Workspace Aire en un teléfono" width="300">
<img src="docs/img/telefono-produccion.png" alt="Workspace Producción en un teléfono" width="300">
</p>

Se regeneran con `tools/screenshots.py` (ver el encabezado del script).

```
leonradio/
├─ core/   Motor Python: biblioteca, historial de emisión, (audio y programación en camino)
├─ ui/     Interfaz HTML: consola vintage, tokens de marca y maquetas (prototypes/)
├─ docs/   Arquitectura y especificaciones (historial de emisión)
└─ ROADMAP.md
```

Tablero: [Proyecto LeonRadio](https://github.com/users/jonathanleongonzalez87/projects/1) · Issues: pestaña *Issues* de este repo.

## Iniciar el programa (Windows)
Haz doble clic en **`iniciar-leonradio.bat`**. La primera vez crea su entorno de Python (fuera de OneDrive, en
`%LOCALAPPDATA%\LeonRadio\venv`) e instala lo necesario; después arranca el servidor y abre el navegador en
`http://127.0.0.1:8765/`. Usa la carpeta de la emisora que esté junto al repo (`..\Rockland Radio`), o pásala como
argumento: `iniciar-leonradio.bat "D:\Mi Emisora"`. Si ya hay un servidor, solo abre el navegador.
Para detenerlo, cierra la ventana negra o pulsa Ctrl+C.

**Biblioteca en otra carpeta o disco:** `iniciar-leonradio.bat "E:\mi-biblioteca"`, o fíjala una vez con `setx LEONRADIO_LIB "E:\mi-biblioteca"` y reabre la consola. La música debe estar bajo una carpeta llamada `Música` (y dentro, una por década: `80s`, `90s`…); si la tuya se llama distinto, crea un acceso directo: `mklink /J "E:\mi-biblioteca\Música" "E:\mi-musica"`.

**Aviso:** la primera vez con una biblioteca grande el arranque tarda (se lee todo el audio para identificarlo, ~100 MB/s: puede ser de varios minutos) y el progreso sale en la ventana negra. Los arranques siguientes solo comparan tamaño y fecha: ~1,5 s por cada 20.000 archivos.

Necesita Python 3.12 o superior (python.org, marcando «Add python.exe to PATH») y conexión a internet la primera vez.

## Audio real
`iniciar-leonradio.bat` abre tu dispositivo de salida de Windows (WASAPI) y la emisión **empieza en pausa**: pulsa
**▶ Play** en los Controles. El panel Aire muestra el dispositivo en uso (si dice «SIMULADO», no hay audio real).

- **Monitores** (pestaña *Monitores* de Varios): escucha la emisión desde el teléfono, la tableta u otra PC de la red (ver *Usarlo en tu red local*), con dos monitores vintage, interruptor y perilla de volumen estilo consola. El volumen es de cada dispositivo. Ábrelo en un dispositivo distinto al que emite.
- **Streaming** (pestaña *Streaming* de Varios, como BUTT): transmite la mezcla principal a un servidor **Icecast 2** en MP3 (64–320 kbps), con reconexión automática, título y artista de cada canción, y grabación a archivo. La grabación se puede dividir (pestaña *Emisora* › «Dividir la grabación»): sin límite, **cada hora en punto** (un reloj completo, en la zona horaria de la emisora) o cada N minutos (1 a 720); los archivos se llaman p. ej. `RRC 2026-12-21 15h.mp3` (o `14h25` si empezó a mitad de hora) y nunca pisan uno existente. El corte cuenta muestras de audio: no se pierde ni se repite nada entre un archivo y el siguiente. El corte se vuelve a alinear con el reloj en cada archivo: si se pierde audio o la captura se atasca, el archivo puede cerrarse hasta unos 2 segundos tarde y el siguiente arranca igual en la hora real (puede llamarse p. ej. `16h03`); la desviación normal del reloj de audio es de milisegundos por hora y no se acumula. Si la carpeta de grabaciones no está permitida, no se graba y el panel lo avisa. Configura servidor, usuario, contraseña y punto de montaje en la pestaña *Servidor*; la contraseña se guarda solo en tu archivo de configuración local.
- **Preferencias** (menú *Archivo ▸ Preferencias…* o Ctrl+,): elige la tarjeta de sonido de la salida principal, las 4 Auxiliares y la Botonera, agrupadas por interfaz de Windows; cada una puede salir por una tarjeta distinta. Se aplica al momento y se recuerda en `%LOCALAPPDATA%\LeonRadio\config.json`. La escucha previa y las entradas de línea se guardan, pero aún no se usan.

- **Mezcla** (pestaña de Preferencias): cuánto baja la música mientras suena un pisador, separador o jingle. «Solo la banda de la voz» baja únicamente 300 Hz–3 kHz y deja graves y agudos, así el pisador se funde sin que se note el bajón; «Toda la música» es el comportamiento anterior (por defecto).
- Probar la salida sin música: `%LOCALAPPDATA%\LeonRadio\venv\Scripts\leonradio.exe beep` (tono por el izquierdo y luego el derecho).
- Ver los dispositivos: `leonradio devices`. Elegir uno: variable `LEONRADIO_DEVICE` (número o parte del nombre).
- Empezar a sonar al arrancar: variable `LEONRADIO_AUTOPLAY=1`. Sin sonido (solo simulado): `leonradio serve --audio null`.
- Las listas (Emisión y 4 Auxiliares) reproducen **ficheros**: audios, eventos y otros ([docs/ficheros.md](docs/ficheros.md)).

## Usarlo en tu red local
Para abrirlo también desde el teléfono, la tableta u otra PC: haz doble clic en **`iniciar-leonradio.bat`** y usa Ayuda ▸ Conectar el teléfono (QR) (o
`leonradio serve --host 0.0.0.0`). La ventana muestra la dirección, por ejemplo `http://192.168.1.20:8765/`; ábrela
desde un dispositivo de la misma red. Todos ven y controlan la misma emisión; cada navegador guarda su propio diseño de
paneles. El audio sale solo por la tarjeta de sonido del PC que ejecuta LeonRadio; los demás dispositivos pueden
escucharlo con el panel **Monitores**.

- Windows pedirá permiso en el Firewall: permite las **redes privadas** (si tu red está marcada como pública, cámbiala a
  privada o crea una regla para el puerto 8765).
- **Clave de acceso**: los dispositivos de la red la piden. Se genera la primera vez y se muestra **una sola vez** en la
  ventana negra; si la pierdes, `leonradio clave` crea otra. El PC que emite entra sin clave. Tras 5 intentos fallidos
  se bloquea esa dirección 15 minutos. La conexión **no va cifrada** (HTTP): úsalo solo en una red de confianza y no
  abras el puerto 8765 hacia internet. Usuarios y roles llegarán más adelante (tarea A9).

## Probar la interfaz sin servidor
Para iterar rápido en la interfaz no hace falta servidor: haz doble clic en **`probar-ui.bat`**. Genera
`dist\LeonRadio-demo.html` (la interfaz **y el motor Python** en un solo archivo, con una insignia «DEMO LOCAL») y lo
abre en tu navegador como archivo local. El motor corre dentro del navegador con Pyodide, así que se prueba el mismo
código del servidor, sin copias. Tras cambiar el código, vuelve a ejecutar `probar-ui.bat` y recarga la página.

- La primera vez necesita internet (el navegador descarga Pyodide, ~10 MB, y luego lo guarda).
- Usa un catálogo de demostración (solo títulos y duraciones de la emisora RRC) y audio simulado.
- Para la emisora real, con tus archivos de audio, usa `iniciar-leonradio.bat`.

## Empezar (desarrollo)
```powershell
cd core
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[api,dev]" httpx
.venv\Scripts\python -m pytest
.venv\Scripts\leonradio serve --library "C:\ruta\a\Rockland Radio"
# abre http://127.0.0.1:8765
```
La UI tiene áreas (◫ ⬓ ✕, menú de editores en columnas), workspaces (pestañas; doble clic = renombrar/eliminar) y un addon de ejemplo en `addons/`.

## Documentos
- [docs/guia-basica.md](docs/guia-basica.md) — **empieza aquí si vas a colaborar** · [docs/estaciones.md](docs/estaciones.md) · [docs/entidades.md](docs/entidades.md) · [docs/marca.md](docs/marca.md)
- [docs/ROADMAP.md](docs/ROADMAP.md) (seguimiento) · [ROADMAP.md](ROADMAP.md) (visión y fases)
- [docs/arquitectura.md](docs/arquitectura.md)
- [docs/historial-de-emision.md](docs/historial-de-emision.md)
- [docs/editores-y-addons.md](docs/editores-y-addons.md) — editores, workspaces y addons
- [core/README.md](core/README.md) · [ui/README.md](ui/README.md)

## Licencia
- Código (`core/`, `ui/`): **GPL-3.0-or-later** (`core/LICENSE`, `ui/LICENSE`).
- Documentación y diseño: **CC BY-SA 4.0** (`LICENSE`).
- El **isotipo hexagonal** (símbolo de LeonRadio, en la cabecera) y el nombre «Jonathan León» tienen derechos reservados y no están cubiertos por estas licencias — ver [NOTICE.md](NOTICE.md).

El audio de las emisoras no se versiona, salvo el material propio de RRC para pruebas en [`datos-de-prueba/`](datos-de-prueba/LEEME.md) (sin la música comercial).
