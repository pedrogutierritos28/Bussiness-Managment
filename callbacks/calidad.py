"""
Callback de la pestaña "Calidad" (2026-12-07).

Callback "espejo": observa `analysis-store` (el mismo patrón de los
toasts) y repinta `#calidad-panel-contenido`. No agrega Outputs a
`process_excel` ni a `aplicar_rango`: el informe ya viaja DENTRO del
análisis (`result["calidad"]`, calculado una sola vez en
`ExcelAnalyzer.analyze`).

Un análisis viejo sin ese bloque degrada con
`calidad_datos.desde_analisis` (solo lo que sale de `quality_summary` y
`column_info`); nunca lanza.
"""

from dash import Input, Output

from app_instance import app
from components.calidad import bloque_calidad
from core.security import require_session


@app.callback(
    Output("calidad-panel-contenido", "children"),
    Input("analysis-store", "data"),
    prevent_initial_call=True,
)
def actualizar_calidad(analysis):
    """Repinta el informe al cargar/cambiar de archivo o de intervalo."""

    require_session()

    return bloque_calidad(analysis)
