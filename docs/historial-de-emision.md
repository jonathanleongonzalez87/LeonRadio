# Historial de emisión (as-run log)

Objetivo: tener **prueba de lo que sonó**, no de lo que se programó. Sirve para tres cosas distintas:

| Uso | Qué necesita | Filtro típico |
|---|---|---|
| **Derechos de autor / conexos** | título, artista, ISRC, compositor, editorial, duración real | `kind = music` |
| **Compromisos comerciales** | qué cuña, cuántas veces, en qué ventana y franja horaria | `kind = spot` + `commitment_id` |
| **Operación y auditoría** | fuente (auto/live/cart), salida (fm/stream), fallas, saltos | todo |

## Principios
0. **Todo fichero** (audio, evento u otro) queda con su `file_type`: ver [ficheros.md](ficheros.md).
1. **Inmutable.** Cada emisión es un hecho; se copian título/artista/ISRC en la fila para que editar o borrar el archivo no altere reportes pasados.
2. **UTC.** Se guarda en UTC; los reportes convierten a la hora local de la emisora.
3. **Estado real.** `completed` solo si sonó completo; `skipped`/`interrupted`/`failed` quedan registrados con los ms reproducidos.
4. **Todo lo que suena se registra:** música, jingles, pisadores, separadores, cuñas, botonera y voz en vivo.

## Tablas (en `core/src/leonradio_core/db.py`)
- `assets` — biblioteca, con `isrc`, `composer`, `publisher`.
- `commitments` — pauta contratada (entidad **Compromiso**, la escribe Producción desde A6): contrato (`contrato_id` → `contrato` → `cliente`), campaña, cuña, `plays_required`, ventana y franja. Se carga en el panel **Comercial** de Producción; `client`/`contract_ref` quedan solo para filas anteriores a A6.
- `playlog` — el historial.

## Reportes (F4)
- **Música para sociedades de gestión.** Pendiente confirmar a cuál(es) reporta RRC y su formato exacto; el CSV base ya incluye los campos comunes.
- **Constancia de pauta** por cliente: fecha/hora de cada emisión + contratado vs emitido.
- **Cumplimiento:** el panel **Cumplimiento de pauta** de Producción (A6b, `estaciones/produccion/cumplimiento.py`) calcula contratado vs emitido desde este historial, respetando vigencia y franja (hora de la emisora) y con caché por `host`; cuenta una emisión por su `commitment_id` (A7) o, si no lo tiene, por cuña dentro de ventana y franja. El viejo `commitment_status()` (sin franja ni cuña) queda solo para `test_core.py`. F4 añadirá alertas antes del vencimiento.
- **Operación:** fallas, silencios, interrupciones.

## Pendiente de definir
- Formato oficial de reporte de la(s) sociedad(es) de gestión de RRC.
- Si las cuñas se reparten por franja (daypart) obligatoria o solo por cantidad.
- Retención del historial (recomendado: indefinida, con copia de seguridad).
