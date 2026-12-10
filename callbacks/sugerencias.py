"""
Callbacks de las GRÁFICAS SUGERIDAS (2026-12-07).

Dos salidas:

1. `actualizar_sugerencias` (callback "espejo"): al cambiar el análisis
   (archivo nuevo, intervalo, archivo compartido o de la Bóveda)
   reconstruye las tarjetas de `#analyzer-suggestions` con el MISMO
   helper que pinta el layout. No toca contratos de upload/rango.

2. `grafica_sugerida` ("híbrido"): dibuja la PRIMERA sugerencia sola al
   cargar el archivo (si no hay gráfica activa) y cambia de gráfica con
   un clic en cualquier tarjeta. Reutiliza `callbacks.chart.generate_chart`
   (el mismo motor y los mismos parámetros del reporte), así que no
   duplica la lógica de generación; solo le pasa la columna/tipo
   sugeridos y sincroniza los dropdowns del constructor.

Guards: `require_session()` primera línea, `tiene_archivo()` (el
duplicado pendiente y la vista vacía no dibujan) y anti-fantasma
(n_clicks=0 al remontar las tarjetas -> PreventUpdate).
"""

from dash import ALL, Input, Output, State, ctx
from dash.exceptions import PreventUpdate

from app_instance import app
from callbacks.chart import generate_chart
from components.analyzer_tabs import tiene_archivo
from components.graficas_sugeridas import bloque_sugerencias
from core.security import require_session
from services.sugerencias_graficas import sugerir_graficas


# ============================================================
# CALLBACK ESPEJO: TARJETAS DE SUGERENCIAS
# ============================================================

@app.callback(
    Output("analyzer-suggestions", "children"),
    Input("analysis-store", "data"),
    prevent_initial_call=True,
)
def actualizar_sugerencias(analysis):
    """
    Repinta las tarjetas cuando el análisis cambia. La vista sin archivo
    devuelve una lista vacía (el contenedor se oculta por CSS).
    """

    require_session()

    return bloque_sugerencias(analysis)


# ============================================================
# AUTO-DIBUJO + CLIC EN UNA SUGERENCIA
# ============================================================

def _sugerencia_por_indice(analysis, indice):
    """
    Resuelve la sugerencia del índice clicado con la MISMA función pura
    que pinta la tarjeta. Nunca lanza: devuelve None si el índice no
    existe (el callback no dibuja nada).
    """

    try:
        indice = int(indice)
    except (TypeError, ValueError):
        return None

    sugerencias = sugerir_graficas(analysis)

    if indice < 0 or indice >= len(sugerencias):
        return None

    return sugerencias[indice]


@app.callback(
    Output("chart-output", "figure", allow_duplicate=True),
    Output("chart-message", "children", allow_duplicate=True),
    Output("current-figure-store", "data", allow_duplicate=True),
    Output("chart-placeholder", "style", allow_duplicate=True),
    Output("chart-output", "style", allow_duplicate=True),
    Output("chart-params-store", "data", allow_duplicate=True),
    Output("column-selector", "value"),
    Output("chart-type-selector", "value"),
    Input("analysis-store", "data"),
    Input("file-info", "style"),
    Input({"type": "grafica-sugerida", "index": ALL}, "n_clicks"),
    State("current-figure-store", "data"),
    State("excel-data-store", "data"),
    State("current-file-store", "data"),
    State("rango-filas-store", "data"),
    State("filtro-col", "value"),
    State("filtro-val", "value"),
    State("filtro-fechas", "start_date"),
    State("filtro-fechas", "end_date"),
    prevent_initial_call=True,
)
def grafica_sugerida(
    analysis,
    file_info_style,
    disparos,
    figura_actual,
    dataframe_json,
    filename,
    rango,
    filtro_columna,
    filtro_valor,
    filtro_desde,
    filtro_hasta,
):
    """
    Dibuja la sugerencia clicada o, al cargar/repintar un archivo sin
    gráfica activa, la primera sugerencia.

    El resultado se calcula con `generate_chart`, que ya valida datos,
    aplica los filtros vigentes y arma los params del reporte.
    """

    require_session()

    if not tiene_archivo(file_info_style) or not dataframe_json or not analysis:
        raise PreventUpdate

    disparado = ctx.triggered_id
    es_clic = (
        isinstance(disparado, dict)
        and disparado.get("type") == "grafica-sugerida"
    )

    if es_clic:

        # Remonte de las tarjetas al repintar: no es un clic real.
        if not any(disparos or []):
            raise PreventUpdate

        indice = disparado.get("index")

    else:

        # Disparo por archivo/análisis: solo auto-dibuja si todavía no
        # hay una gráfica activa (si el usuario ya tenía la suya, no se
        # le pisa).
        if figura_actual:
            raise PreventUpdate

        indice = 0

    sugerencia = _sugerencia_por_indice(analysis, indice)

    if not sugerencia:
        raise PreventUpdate

    salidas = generate_chart(
        1,
        sugerencia["columna"],
        sugerencia["tipo"],
        sugerencia.get("secundaria"),
        sugerencia.get("periodo"),
        sugerencia.get("tamano"),
        dataframe_json,
        analysis,
        filename,
        filtro_columna,
        filtro_valor,
        filtro_desde,
        filtro_hasta,
        rango,
    )

    (
        figura,
        mensaje,
        figura_json,
        estilo_placeholder,
        estilo_grafica,
        params,
    ) = salidas

    return (
        figura,
        mensaje,
        figura_json,
        estilo_placeholder,
        estilo_grafica,
        params,
        sugerencia["columna"],
        sugerencia["tipo"],
    )
