"""
Callbacks de los controles del generador de gráficas: lista de tipos de
gráfica compatibles con la columna seleccionada y visibilidad de los
controles avanzados (segunda columna, periodo, tamaño de burbuja). También
por el selector de datos (filtros v1): opciones del filtro de columna y de
valor.

Filtros (Fase 2): UN filtro a la vez — columna con valor concreto O
rango de fechas; la comparación es por texto y las fechas inclusivas
(services/filtros_datos.py).
"""

import io

import pandas as pd
from dash import Input, Output, State

from app_instance import app, chart_generator
from config import MAX_OPCIONES_FILTRO
from core.helpers import restore_column_types
from core.security import require_session


# ============================================================
# CALLBACK 2
# ACTUALIZAR TIPOS DE GRÁFICA
# ============================================================

@app.callback(
    Output(
        "chart-type-selector",
        "options"
    ),
    Output(
        "chart-type-selector",
        "disabled"
    ),
    Output(
        "generate-chart",
        "disabled"
    ),

    Input(
        "column-selector",
        "value"
    ),

    State(
        "analysis-store",
        "data"
    )
)
def update_chart_types(
    selected_column,
    analysis
):

    require_session()

    if (
        selected_column is None
        or analysis is None
    ):

        return [], True, True  # options vacías, disabled=True, generate disabled=True

    # ========================================================
    # BUSCAR COLUMNA
    # ========================================================

    column_type = None

    for column in analysis["column_info"]:

        if column["name"] == selected_column:

            column_type = column["type"]

            break

    if column_type is None:

        return [], True, True  # sin columna válida, todo disabled

    # ========================================================
    # OBTENER GRÁFICAS COMPATIBLES
    # ========================================================

    return chart_generator.get_available_charts(
        column_type
    ), False, True  # opciones, selector habilitado, generar sigue disabled hasta elegir tipo


# ============================================================
# CALLBACK 2b
# MOSTRAR/OCULTAR CONTROLES AVANZADOS SEGÚN EL TIPO DE GRÁFICA
# ============================================================

@app.callback(
    Output("advanced-controls", "style"),
    Output("secondary-column-group", "style"),
    Output("period-group", "style"),
    Output("size-column-group", "style"),

    Input("chart-type-selector", "value"),

    State("column-selector", "value"),

    State("analysis-store", "data")
)
def update_advanced_controls(chart_type, selected_column, analysis):

    hidden = {"display": "none"}
    shown = {}

    empty = (
        {"display": "none"},
        hidden,
        hidden,
        hidden
    )

    if chart_type is None:
        return empty

    # Determinar el tipo de la columna seleccionada
    column_type = None

    if selected_column and analysis:
        for column in analysis["column_info"]:
            if column["name"] == selected_column:
                column_type = column["type"]
                break

    # Dispersión y combinada: mostrar selector de segunda columna.
    # Burbujas: además, el tamaño.
    if chart_type in ("scatter", "combo", "bubbles"):
        return (
            shown,
            shown,
            hidden,
            shown if chart_type == "bubbles" else hidden,
        )

    # Línea sobre fecha: mostrar selector de periodo
    if chart_type == "line" and column_type == "date":
        return (
            shown,
            hidden,
            shown,
            hidden
        )

    # Cualquier otro caso (bar, line sin fecha, pie, donut, funnel,
    # waterfall): ocultar
    return empty


# ============================================================
# CALLBACK 2e
# ACTUALIZAR MAX DE "HASTA FILA" SEGÚN TOTAL DE FILAS
# ============================================================

@app.callback(
    Output(
        "rango-hasta",
        "max"
    ),

    Input(
        "rango-filas-store",
        "data"
    )
)
def update_rango_hasta_max(rango_data):
    """
    El input 'Hasta fila' no puede superar el total de filas del archivo.
    `rango-filas-store` trae: {"desde", "hasta", "filas"} donde `filas`
    es el total del archivo COMPLETO.
    """

    if not rango_data or not rango_data.get("filas"):
        return None  # sin límite hasta que se cargue archivo

    return int(rango_data["filas"])


# ============================================================
# CALLBACK 2c
# HABILITAR BOTÓN "GENERAR" CUANDO HAY TIPO DE GRÁFICA
# ============================================================

@app.callback(
    Output(
        "generate-chart",
        "disabled",
        allow_duplicate=True
    ),

    Input(
        "chart-type-selector",
        "value"
    ),

    prevent_initial_call=True
)
def enable_generate_button(chart_type):

    if chart_type is None:
        return True

    return False


# ============================================================
# CALLBACK 2d
# ACTUALIZAR OPCIONES DE COLUMNA SECUNDARIA (excluir primary)
# ============================================================
@app.callback(
    Output(
        "secondary-column-selector",
        "options"
    ),
    Output(
        "size-column-selector",
        "options"
    ),

    Input(
        "column-selector",
        "value"
    ),

    State(
        "analysis-store",
        "data"
    )
)
def update_secondary_column_options(selected_column, analysis):

    if (
        selected_column is None
        or analysis is None
    ):

        return [], []

    # Filtrar columnas numéricas excluyendo la primaria
    column_info = analysis.get("column_info") or []

    opciones = [
        {"label": str(column["name"]), "value": str(column["name"])}
        for column in column_info
        if column["type"] == "numeric" and column["name"] != selected_column
    ]

    # El tamaño de la burbuja puede ser cualquiera de esas numéricas
    # (puede repetir la segunda columna, aunque no aporte nada).
    return opciones, opciones


# ============================================================
# CALLBACK 2f
# OPCIONES DEL FILTRO POR COLUMNA (todas las columnas)
# ============================================================

@app.callback(
    Output(
        "filtro-col",
        "options"
    ),

    Input(
        "analysis-store",
        "data"
    )
)
def update_filtro_col_options(analysis):
    """
    El filtro por columna puede apoyarse en CUALQUIER columna del
    archivo (textos, estado, área, mes...): por eso sus opciones son
    las mismas que "Columna" pero sin exclusión.
    """

    if not analysis:
        return []

    return [
        {"label": str(column["name"]), "value": str(column["name"])}
        for column in (analysis.get("column_info") or [])
    ]


# ============================================================
# CALLBACK 2g
# OPCIONES DE VALOR DEL FILTRO (encadenado a la columna)
# ============================================================

@app.callback(
    Output(
        "filtro-val",
        "options"
    ),

    Input(
        "filtro-col",
        "value"
    ),

    Input(
        "excel-data-store",
        "data"
    ),

    State(
        "analysis-store",
        "data"
    ),
    prevent_initial_call=True,
)
def update_filtro_val_options(columna, dataframe_json, analysis):
    """
    Valores únicos de la columna elegida (a partir del DataFrame en el
    store), acotados a 300 opciones: valores de columnas de texto de
    la herramienta no llegan a miles, y un dropdown kilométrico es
    inutilizable. Limpia la selección si la columna ya no existe.
    """

    if not columna or not dataframe_json:
        return []

    try:
        dataframe = pd.read_json(
            io.StringIO(dataframe_json),
            orient="split",
        )
    except Exception:
        return []

    if columna not in dataframe.columns:
        return []

    # Tipos restaurados: las fechas del JSON llegan como texto; las
    # opciones de una fecha se muestran dd/mm/yyyy y comparan igual.
    try:
        restore_column_types(dataframe, analysis)
    except Exception:
        pass

    valores = (
        dataframe[columna]
        .dropna()
        .astype(str)
        .str.strip()
    )

    valores = (
        valores[valores != ""]
        .unique()
        .tolist()
    )

    return [
        {"label": valor, "value": valor}
        for valor in sorted(valores)[:MAX_OPCIONES_FILTRO]
    ]
