"""Estación produccion: aquí van SUS paneles y comandos (ver docs/estaciones.md)."""

from __future__ import annotations

from ... import sdk
from ..panel import make_panel


def register(host: sdk.Host) -> None:
    from . import (comercial, cotizaciones, cumplimiento, derechos, entidades, facturas, inventario, paneles,
                   reporte_musical, reporte_operacion, reporte_pauta)   # import tardío: db importa este paquete antes que entities (como Programación)

    sdk.register_editor(make_panel("produccion"))
    for entity in entidades.ALL:
        host.entities.declare(entity)
    comercial.register(host)
    sdk.register_editor(paneles.ComercialPanel)
    cumplimiento.register(host)                        # A6b: filtro del panel de cumplimiento
    sdk.register_editor(paneles.CumplimientoPanel)
    # Nuevos paneles de esta estación: sdk.register_editor(MiPanel); comandos: host.register_command(...)
    inventario.register(host)                      # B1a: inventario de equipos (al final, para no chocar con A6b)
    sdk.register_editor(inventario.InventarioPanel)
    inventario.register_mnt(host)                  # B1b: mantenimiento de equipos (pestaña del mismo panel)
    cotizaciones.register(host)                    # B1c-1: cotizaciones a clientes (al final, para no chocar con A6b)
    sdk.register_editor(cotizaciones.CotizacionesPanel)
    facturas.register(host)                        # B1d: facturas ya emitidas, ligadas a un contrato (al final)
    sdk.register_editor(facturas.FacturasPanel)
    derechos.register(host)                        # B2a: asistente «Derechos musicales» (al final; siembra los pasos)
    sdk.register_editor(derechos.DerechosPanel)
    reporte_musical.register(host)                 # B2b: reporte interno mensual de ejecución musical (solo lectura del historial)
    sdk.register_editor(reporte_musical.ReporteMusicalPanel)
    reporte_pauta.register(host)                   # B2d-1: reporte de pauta por cliente del mes (contratado vs emitido; solo lectura)
    sdk.register_editor(reporte_pauta.ReportePautaPanel)
    reporte_operacion.register(host)               # B2d-2: reporte de operación del mes (auditoría de todo lo emitido; solo lectura)
    sdk.register_editor(reporte_operacion.ReporteOperacionPanel)
