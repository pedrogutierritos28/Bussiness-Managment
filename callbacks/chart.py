"""
Callback de generación de gráficas: reconstruye el DataFrame desde el
dcc.Store, restaura tipos semánticos (fechas) y delega la generación a
services/chart_generator.
"""

import io

import pandas as pd
from dash import Input, Output, State, html
from dash.exceptions import PreventUpdate

from app_instance import app, chart_generator
from core.helpers import restore_column_types, user_facing_error
from core.security import require_session
from services.chart_image import precalentar
from services.filtros_datos import aplicar_filtro
from services.report_summary import (
    descripcion_figura,
    encabezado_archivo,
    resumen_grafica,
)


# ============================================================
# CALLBACK 3
# GENERAR GRÁFICA
# ============================================================

@app.callback(
    Output(
        "chart-output",
        "figure",
        allow_duplicate=True
    ),

    Output(
        "chart-message",
        "children"
    ),

    Output(
        "current-figure-store",
        "data",
        allow_duplicate=True
    ),

    Output(
        "chart-placeholder",
        "style",
        allow_duplicate=True
    ),

    Output(
        "chart-output",
        "style",
        allow_duplicate=True
    ),

    # Parámetros de la gráfica activa + comentario ya calculado. Se
    # AGREGA AL FINAL para no cambiar el orden que ya usan los tests.
    # Lo consume el panel del reporte: "Agregar" no relee el DataFrame.
    Output(
        "chart-params-store",
        "data",
        allow_duplicate=True
    ),

    Input(
        "generate-chart",
        "n_clicks"
    ),

    State(
        "column-selector",
        "value"
    ),

    State(
        "chart-type-selector",
        "value"
    ),

    State(
        "secondary-column-selector",
        "value"
    ),

    State(
        "period-selector",
        "value"
    ),

    State(
        "size-column-selector",
        "value"
    ),

    State(
        "excel-data-store",
        "data"
    ),

    State(
        "analysis-store",
        "data"
    ),

    # Nombre del archivo de origen, para etiquetar la gráfica en el
    # reporte. Va al final y con default para no romper las llamadas
    # posicionales de los tests.
    State(
        "current-file-store",
        "data"
    ),

    # ========================================================
    # FILTROS DE DATOS (v1): NUEVOS DESPUÉS del filename para no
    # romper la posición de los tests (los 4 con default None, como
    # filename arriba). UN filtro a la vez: columna+valor O rango de
    # fechas (services/filtros_datos.py decide).
    # ========================================================
    State("filtro-col", "value"),
    State("filtro-val", "value"),
    State("filtro-fechas", "start_date"),
    State("filtro-fechas", "end_date"),

    # Intervalo de filas vigente (2026-12-01). Va AL FINAL con default
    # para no romper las llamadas posicionales de los tests. Solo
    # alimenta la línea "Alcance" del reporte: la gráfica describe el
    # subconjunto que el usuario está analizando.
    State("rango-filas-store", "data"),

    prevent_initial_call=True
)
def generate_chart(
    n_clicks,
    selected_column,
    selected_chart,
    secondary_column,
    period,
    size_column,
    dataframe_json,
    analysis,
    filename=None,
    filtro_columna=None,
    filtro_valor=None,
    filtro_desde=None,
    filtro_hasta=None,
    rango=None,
):

    require_session()

    # Guard contra el disparo fantasma de Dash al montar dinámicamente
    # el botón "Generar gráfica" dentro del layout del analizador.
    if not n_clicks:
        raise PreventUpdate

    # El placeholder ("Aquí aparecerá tu gráfica...") y la gráfica real
    # nunca se muestran a la vez: si esta ejecución no produce una
    # gráfica válida, dejamos visible el placeholder y el dcc.Graph
    # oculto, en vez de mostrar un gráfico vacío con ejes en blanco.
    show_placeholder = ({}, {"display": "none"})
    show_chart = ({"display": "none"}, {"width": "100%", "height": "600px"})

    def warning(text):
        return html.Div(text, className="warning-message")

    # ========================================================
    # VALIDACIONES
    # ========================================================

    if dataframe_json is None:

        return (
            {},
            warning("⚠️ Primero debes cargar un archivo Excel."),
            None,
            *show_placeholder,
            None
        )

    if selected_column is None:

        return (
            {},
            warning("⚠️ Selecciona una columna."),
            None,
            *show_placeholder,
            None
        )

    if selected_chart is None:

        return (
            {},
            warning("⚠️ Selecciona un tipo de gráfica."),
            None,
            *show_placeholder,
            None
        )

    try:

        # ====================================================
        # RECONSTRUIR DATAFRAME
        # ====================================================

        dataframe = pd.read_json(
            io.StringIO(dataframe_json),
            orient="split"
        )

        # ====================================================
        # RESTAURAR TIPOS SEMÁNTICOS (fechas perdidas por read_json)
        # ====================================================
        # pd.read_json devuelve las columnas de fecha como texto, por lo
        # que se reconstruyen a datetime usando la información del análisis.

        restore_column_types(dataframe, analysis)

        # ====================================================
        # FILTROS DE DATOS (v1)
        # ====================================================
        # El filtrado ocurre EN SERVIDOR, justo antes de generar: la
        # gráfica describe los datos filtrados y el detalle textual
        # viaja en params["filtros"] para el reporte. Un filtro
        # inconsistente SOLO avisa (no destruye la última gráfica).

        try:
            dataframe, detalle_filtro = aplicar_filtro(
                dataframe,
                filtro_columna,
                filtro_valor,
                filtro_desde,
                filtro_hasta,
            )
        except ValueError as error:
            return (
                {},
                warning(f"⚠️ {error}"),
                None,
                *show_placeholder,
                None
            )

        # ====================================================
        # GENERAR GRÁFICA
        # ====================================================
        # Calienta kaleido en segundo plano mientras el usuario mira la
        # gráfica: el primer "Agregar al reporte" no espera el arranque
        # del navegador headless (~8 s).
        precalentar()

        figure = chart_generator.generate(
            dataframe=dataframe,
            column=selected_column,
            chart_type=selected_chart,
            secondary_column=secondary_column,
            period=period,
            size_column=size_column,
        )

        # ====================================================
        # GUARDAR FIGURA PARA EXPORTACIÓN
        # ====================================================

        store_values = figure.to_plotly_json()

        # ====================================================
        # PARÁMETROS PARA EL REPORTE
        # ====================================================
        # El comentario y el encabezado se calculan AQUÍ, con el
        # DataFrame y los parámetros de esta gráfica: "Agregar al
        # reporte" no vuelve a leer el DataFrame ni recalcula nada.

        params = {
            "tipo": selected_chart,
            "columna": selected_column,
            "secundaria": secondary_column,
            "periodo": period,
            # El tamaño solo aplica a las burbujas; los payloads viejos
            # conservan "nbins" (None) por compatibilidad de esquema.
            "tamano": size_column if selected_chart == "bubbles" else None,
            "nbins": None,
            # Filtro aplicado (v1): texto humano para el PDF ("Filtro:
            # «Concepto» = Renta") y cadena vacía si no se filtró.
            "filtros": detalle_filtro,
            "descripcion": (
                f"{descripcion_figura(selected_chart, selected_column, secondary_column, period)}"
                + (f" — {detalle_filtro}" if detalle_filtro else "")
            ),
            "comentario": resumen_grafica(
                dataframe,
                tipo=selected_chart,
                columna=selected_column,
                secundaria=secondary_column,
                periodo=period,
            ),
            "encabezado": (
                encabezado_archivo(filename, dataframe) if filename else ""
            ),
            "archivo": filename,
        }

        # Intervalo de filas vigente: es un HECHO del análisis (no se
        # infiere). Se guarda en el payload de la Bóveda para que la
        # maqueta y el PDF lo estampen en la línea "Alcance: …".
        if (
            isinstance(rango, dict)
            and rango.get("desde")
            and rango.get("hasta")
        ):
            params["rango"] = {
                "desde": rango.get("desde"),
                "hasta": rango.get("hasta"),
                "filas": rango.get("filas"),
            }

        # ====================================================
        # MENSAJE
        # ====================================================

        message = html.Div(
            "✓ Gráfica generada correctamente.",
            className="success-message"
        )

        return (
            figure,
            message,
            store_values,
            *show_chart,
            params
        )

    except Exception as error:

        return (
            {},
            user_facing_error(
                f"Error al generar la gráfica de '{selected_column}'",
                error
            ),
            None,
            *show_placeholder,
            None
        )
