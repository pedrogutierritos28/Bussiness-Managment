"""
Callback de las PESTAÑAS del analizador (2026-12-07).

La vista se organiza en cuatro paneles por función (Análisis, Gráficas,
Resumen por y Calidad) que viven SIEMPRE montados y solo alternan su
visibilidad con `display`: el mismo patrón de las páginas del Reporte.
Así ningún callback existente pierde sus ids (los 26/28 outputs de
process_excel/aplicar_rango/clear_file no cambian) y no hace falta
`dcc.Tabs` (que desmontaría contenido).

Dos disparos:

- Clic real en un botón {"type": "analyzer-tab", "index"} -> se activa
  esa pestaña.
- Cambio del estilo de `file-info` (subida, error, "Nuevo archivo",
  duplicado pendiente, selector multi-hoja, repintado al navegar) -> se
  recalcula la pestaña inicial con components/analyzer_tabs.py:
  sin archivo "Análisis"; con archivo y gráfica activa "Gráficas".

Guard anti-fantasma: al remontarse la vista los botones nacen con
n_clicks=0 y Dash re-dispara el callback; solo se actúa ante un clic
REAL (misma familia que navigate/authenticate/aplicar_rango).
"""

from dash import ALL, Input, Output, State, ctx
from dash.exceptions import PreventUpdate

from app_instance import app
from components.analyzer_tabs import (
    PESTANAS,
    clases_pestanas,
    estilo_barra,
    estilos_paneles,
    pestana_inicial,
)
from core.security import require_session


@app.callback(
    Output("analyzer-tabs-bar", "style"),
    Output("panel-analisis", "style"),
    Output("panel-graficas", "style"),
    Output("panel-resumen", "style"),
    Output("panel-calidad", "style"),
    Output({"type": "analyzer-tab", "index": ALL}, "className"),
    Input("file-info", "style"),
    Input({"type": "analyzer-tab", "index": ALL}, "n_clicks"),
    State("current-figure-store", "data"),
    prevent_initial_call=True,
)
def cambiar_pestana_analizador(file_info_style, disparos, figura):
    """
    Alterna el panel visible del analizador. SIEMPRE devuelve una lista
    de clases del largo de PESTANAS (Dash resuelve index=ALL en orden de
    aparición y un valor suelto rompería la respuesta).
    """

    require_session()

    activa = pestana_inicial(file_info_style, figura)

    disparado = ctx.triggered_id

    if isinstance(disparado, dict) and disparado.get("type") == "analyzer-tab":

        # Remonte de los botones: no es un clic del usuario.
        if not any(disparos or []):
            raise PreventUpdate

        if disparado.get("index") in PESTANAS:
            activa = disparado.get("index")

    estilos = estilos_paneles(activa)

    return (
        estilo_barra(file_info_style),
        estilos["analisis"],
        estilos["graficas"],
        estilos["resumen"],
        estilos["calidad"],
        clases_pestanas(activa),
    )
