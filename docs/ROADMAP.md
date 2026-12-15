# ROADMAP (tier list)

`node scripts/avance.mjs` calcula el avance a partir de la tabla de tareas y escribe `docs/ESTADO.md`.
La visión y las fases históricas (F0–F5) están en [../ROADMAP.md](../ROADMAP.md); **este archivo manda** para el seguimiento.

## Pesos y valores

| Tier | Qué es | Peso en el total |
|---|---|---|
| S | Núcleo: sin esto no sirve | 45% |
| A | Muy importante | 30% |
| B | Pulido | 15% |
| C | Extras | 10% |

Dentro de cada tier pesan los **puntos** (1 = chica, 2 = mediana, 3 = grande).

| Estado | Valor |
|---|---|
| `pendiente` | 0 |
| `en curso` | 0,3 |
| `hecho` | 0,8 (implementado, revisado, con pruebas) |
| `verificado` | 1 (probado con datos reales y aprobado por el usuario) |

| Tier del producto | Condición |
|---|---|
| D · Prototipo | S < 50% |
| C · Alfa | S ≥ 50% |
| B · MVP usable | S al 100% |
| A · Producto sólido | S y A al 100% |
| S · Completo | S, A y B al 100% |

## Reglas de edición
- Solo el ciclo cambia la columna `estado` (después de la revisión o de QA). El responsable la propone en su PR.
- El arquitecto puede proponer filas nuevas o partir una fila. Un id no se reutiliza.
- El id empieza con la letra de su tier (S1, A3, B2…). `depende` lleva ids separados por coma, o `—`.
- Las dos últimas columnas (`estación`, `responsable`) no entran en el cálculo: sirven para trazar quién hace qué. Estaciones: `Núcleo`, `Al Aire`, `Programación`, `Dirección`, `Producción`, `Marca`.
- **S7 pasó a A9** (2026-11-26): el dueño pospone usuarios, roles y permisos; hasta entonces todas las estaciones tienen acceso total. Los comentarios y planes que dicen «S7» se refieren a A9.
- Cada tarea de GitHub (issue) lleva su id del ROADMAP en el título, p. ej. `[A1] Detectar marcas intro/outro`, y la etiqueta de su estación.

## Tareas

| id | tier | función | puntos | estado | depende | estación | responsable |
|---|---|---|---|---|---|---|---|
| S1 | S | Esqueleto: proyecto, pruebas (pytest), README, kit de desarrollo y guía básica | 1 | hecho | — | Núcleo | @jonathanleongonzalez87 |
| S2 | S | Al Aire: motor de audio real, listas de ficheros, crossfade, ducking, VU, historial (F1) | 3 | verificado | — | Al Aire | @jonathanleongonzalez87 |
| S3 | S | Al Aire: Controles, Varios (Botonera, Eventos, Explorador, Navegador), Metadatos, Auxiliares, Preferencias de audio | 3 | hecho | S2 | Al Aire | @jonathanleongonzalez87 |
| S4 | S | Al Aire: Streaming Icecast (MP3, metadatos, grabación) y Monitores remotos | 2 | hecho | S2 | Al Aire | @jonathanleongonzalez87 |
| S4b | S | Al Aire: Streaming con fuente elegible (mezcla o entrada de audio: canales L/R, estéreo/mono, ganancia, nivel, reconexión sin cortar) | 2 | verificado | S4 | Al Aire | @jonathanleongonzalez87 |
| S5 | S | Núcleo: base de datos persistente y compartida (SQLite en archivo, migraciones, copia de seguridad) | 3 | verificado | — | Núcleo | @jonathanleongonzalez87 |
| S6 | S | Núcleo: seguridad de la API (autenticación, validar rutas, origen, límites, modo red seguro) | 3 | verificado | — | Núcleo | @jonathanleongonzalez87 |
| S8 | S | Núcleo: marco de entidades compartidas + Artista, Álbum, Género y Pieza (con su dueño) y panel «Entidades» | 2 | verificado | S5 | Núcleo | @jonathanleongonzalez87 |
| S10 | S | Núcleo: entidades de Dirección y Al Aire (Programa, Persona, Invitado) | 1 | hecho | S8 | Núcleo | @jonathanleongonzalez87 |
| S9 | S | Núcleo: estaciones como módulos (registro, menú de editores por estación, convención de paneles; `builtin/` queda como motor de emisión compartido) | 2 | hecho | — | Núcleo | @jonathanleongonzalez87 |
| A1 | A | Programación: detectar marcas intro/outro y loudness (en segundo plano tras el escaneo, #24) | 2 | hecho | S5 | Programación | @jonathanleongonzalez87 |
| A2 | A | Programación: pisadores automáticos sobre la intro (#23) | 2 | pendiente | A1 | Programación | @jonathanleongonzalez87 |
| A3a | A | Programación: base interna de derechos, núcleo sin pantallas (migración 21: productor fonográfico y notas de derechos en la Pieza, copia al historial al emitir, lectura de etiquetas al escanear y comandos de edición, también por lotes; ver docs/planes/A3.md) | 1 | hecho | S8 | Programación | @jonathanleongonzalez87 |
| A3b | A | Programación: pantallas de derechos (panel «Derechos» con completitud, sección en Editar Metadatos y edición por lotes en la lista) | 1 | pendiente | A3a | Programación | @jonathanleongonzalez87 |
| A4a | A | Programación: dayparts, relojes, categorías y parrilla (migración 8, comandos validados, «¿qué reloj toca a tal hora?») con panel «Parrilla» | 2 | hecho | S8 | Programación | @jonathanleongonzalez87 |
| A4c-1 | A | Programación: semana como plantilla con nombre y vigencia (migración 11) | 1 | hecho | A4a | Programación | @jonathanleongonzalez87 |
| A4c-2 | A | Programación: franjas globales (Madrugada, Mañana, Tarde, Noche) con horario por día; reemplaza las 16 sin borrar (migración 12) | 2 | hecho | A4c-1 | Programación | @jonathanleongonzalez87 |
| A4c-3 | A | Programación: reloj por hora en programas de varias horas; panel y hoja «Semana» (migración 13) | 1 | hecho | A4c-2 | Programación | @jonathanleongonzalez87 |
| A4d-1 | A | Programación: catálogo editable de momentos del reloj (tanda, cápsula, cuña protegida, mención, jingle, noticias, hora y clima…) | 2 | verificado | A4c-3 | Programación | @jonathanleongonzalez87 |
| A4d-2 | A | Programación: fórmulas de programación musical en los relojes (patrón de categorías y Top N con ranking) | 2 | verificado | A4c-3 | Programación | @jonathanleongonzalez87 |
| A4b | A | Programación: generador que propone la cola de la Emisión desde la parrilla («Agregar al final de Emisión») | 1 | verificado | A4d-1, A4d-2 | Programación | @jonathanleongonzalez87 |
| A4d-3 | A | Al Aire: panel de menciones (lo que el locutor debe leer en el reloj en curso) | 1 | pendiente | A4d-1, A4b | Al Aire | @jonathanleongonzalez87 |
| A5 | A | Programación: reglas de rotación (separación de artista/título, por década) | 3 | pendiente | A4b | Programación | @jonathanleongonzalez87 |
| A6a | A | Producción: clientes, contratos (pauta y patrocinio) y compromisos, con panel «Comercial» | 2 | hecho | S8 | Producción | @contactocergroup-art |
| A6b | A | Producción: panel «Cumplimiento de pauta» (contratado vs emitido) | 1 | hecho | A6a | Producción | @contactocergroup-art |
| A7 | A | Programación + Producción: tandas comerciales ligadas a compromisos (#9) | 3 | pendiente | A4b, A6a | Programación | @jonathanleongonzalez87 |
| A8 | A | Al Aire: escaleta, guiones e invitados («Mi programa») | 3 | pendiente | S10 | Al Aire | @jonathanleongonzalez87 |
| A9 | A | Núcleo: usuarios, roles y permisos por estación (antes S7; pospuesta por el dueño: por ahora todas las estaciones tienen acceso total para probar) | 3 | pendiente | S5, S6 | Núcleo | @jonathanleongonzalez87 |
| A10 | A | Programación: taxonomía musical en red (géneros, subgéneros y fusiones como grafo; origen por país, ciudad e idioma; ámbito anglo/latino/otros) | 3 | pendiente | A3, A4a | Programación | @jonathanleongonzalez87 |
| A11 | A | Programación: panel «Editar Metadatos» (título, artista, álbum, género, año, pista y carátula reales del archivo: guardar como copia o sobrescribir con respaldo y registro) | 3 | verificado | S8 | Programación | @jonathanleongonzalez87 |
| B1a | B | Producción: inventario de equipos de estudio (entidad Equipo, migración 17, panel «Inventario» ▸ Equipos) | 2 | verificado | A6a | Producción | @contactocergroup-art |
| B1b | B | Producción: mantenimiento de equipos (entidad Mantenimiento ligada a Equipo, pestaña «Mantenimientos») | 1 | verificado | B1a | Producción | @contactocergroup-art |
| B1c-1 | B | Producción: cotizaciones a clientes (entidades Cotización + ítems, migración m19, panel «Cotizaciones»; total con IVA editable por cotización, sin PDF) | 2 | verificado | A6a | Producción | @contactocergroup-art |
| B1c-2 | B | Producción: convertir una cotización aceptada en contrato de A6a (acción explícita) | 1 | verificado | B1c-1 | Producción | @contactocergroup-art |
| B1d | B | Producción: registro de facturas ya emitidas, ligado al contrato (sin emitir ni DIAN; lo emite el contable externo) | 2 | verificado | A6a | Producción | @contactocergroup-art |
| B2a | B | Producción: asistente «Derechos musicales» (pasos con SAYCO y ACINPRO, estado, siguiente paso y recordatorio mensual; ver docs/planes/B2.md) | 2 | hecho | — | Producción | @contactocergroup-art |
| B2b | B | Producción: reporte interno mensual de ejecución musical (Excel propio con resumen por obra y registro cronológico, con todos los campos conocidos) | 2 | hecho | A3a, B2a | Producción | @contactocergroup-art |
| B2c | B | Producción: mapear el reporte interno a los formatos oficiales de ACINPRO (FO-R-02) y SAYCO (cuando se priorice y se tenga su formato) | 1 | pendiente | A3a, B2b | Producción | @contactocergroup-art |
| B2d-1 | B | Producción: reporte de pauta exportable (contratado vs emitido, por cliente y por mes; .xlsx; ver docs/planes/B2d.md) | 2 | en curso | A6b | Producción | @contactocergroup-art |
| B2d-2 | B | Producción: reporte de operación (auditoría de lo emitido en el mes; .xlsx; ver docs/planes/B2d.md) | 1 | pendiente | B2d-1 | Producción | @contactocergroup-art |
| B3a | B | Dirección: identidad y línea artística del programa (concepto, público, tono, slogan, qué suena y qué se evita; ficha en el panel «Programas»; solo `programa`, sin tocar la parrilla) | 1 | pendiente | S10 | Dirección | @contactocergroup-art |
| B3b | B | Dirección: catálogo de formatos editable (magazín, musical, noticias…); `programa.formato` pasa de texto libre a formato del catálogo, migrando los programas existentes | 1 | pendiente | B3a | Dirección | @contactocergroup-art |
| B3c | B | Dirección: ficha de talento (Persona: rol, programas en los que participa, bio breve; datos personales mínimos) | 1 | pendiente | S10 | Dirección | @contactocergroup-art |
| B4 | B | Workspaces en el servidor y exportar/importar (#19) | 1 | pendiente | S5 | Núcleo | @jonathanleongonzalez87 |
| B5 | B | Marca: firma LeonRadio, wordmark según el manual, retícula de fondo | 2 | pendiente | — | Marca | @jonathanleongonzalez87 |
| B6 | B | Al Aire: comunicación interna y participación de la audiencia | 2 | pendiente | A9 | Al Aire | @jonathanleongonzalez87 |
| B7 | B | Pruebas automáticas de la UI (#20) | 2 | pendiente | — | Núcleo | @jonathanleongonzalez87 |
| C1 | C | Addons en proceso aparte del motor de audio (#18, #14) | 3 | pendiente | A9 | Núcleo | @jonathanleongonzalez87 |
| C2 | C | Gestor de addons, plantilla y guía para autores (#17) | 2 | pendiente | C1 | Núcleo | @jonathanleongonzalez87 |
| C3 | C | Streaming: Opus/Ogg y Shoutcast | 2 | pendiente | S4 | Al Aire | @jonathanleongonzalez87 |
| C4 | C | Escucha previa con salida propia y entradas de línea (Live Assist) | 3 | pendiente | S3 | Al Aire | @jonathanleongonzalez87 |
