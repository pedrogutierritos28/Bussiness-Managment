"""
Layout de la vista del analizador, montado dentro del shell
(components/shell.py) al navegar a la vista "analizador".

Organización por PESTAÑAS (2026-12-07): la vista crecía en scroll
vertical cada vez que se agregaba una función. Ahora el contenido se
reparte en cuatro paneles por función — "Análisis", "Gráficas",
"Resumen por" y "Calidad" — que viven SIEMPRE montados y solo alternan
su visibilidad (`display`). Es el mismo patrón de las páginas del
Reporte: ningún callback pierde sus ids y los contratos de
process_excel/aplicar_rango no cambian. La regla de qué panel se ve la
comparten este layout y callbacks/tabs.py a través de
components/analyzer_tabs.py.

Perspectiva de ESTADO (revoca lo que decía esta cabecera): los stores
del analizador (`excel-data-store`, `analysis-store`,
`current-figure-store`, `chart-params-store`, `current-file-store` +
`excel-full-store`/`rango-filas-store`) viven en el LAYOUT RAÍZ
(app.py), y `analyzer_layout(estado)` pinta la vista a partir del
estado que le entrega quien navega (callback navigation.py ->
analyzer_state.estado_desde_stores). Así el archivo, la gráfica activa
y el intervalo de filas SOBREVIVEN al cambio de vista.

El flujo de las gráficas cambió (2026-11-05): aquí la ÚNICA acción
sobre la gráfica activa es "Guardar en Bóveda" (dos pasos). Los botones
de descarga (CSV/PNG/reporte de calidad) y "Agregar al reporte" se
retiraron: las gráficas entran al reporte PDF desde la vista
"Reportes", asignándolas desde la Bóveda con plantillas
(services/reporte_plantillas.py).
"""

from dash import dcc, html

from components.analyzer_state import (
    HIDDEN_SECTION,
    SHOWN_SECTION,
    UploadState,
    empty_upload_state,
    estilo_boton_cambiar_hoja,
)
from components.analyzer_tabs import (
    ETIQUETAS,
    ICONOS,
    PESTANAS,
    clases_pestanas,
    estilo_barra,
    estilos_paneles,
    pestana_inicial,
)
from components.calidad import bloque_calidad
from components.graficas_sugeridas import bloque_sugerencias
from components.resumen_por import bloque_resumen_por
from config import MAX_FILE_SIZE_BYTES, MAX_FILE_SIZE_MB, logger


def analyzer_layout(estado=None):
    """
    Estado de arranque: `estado` es un UploadState (ver
    components/analyzer_state.py). None = analizador vacío (primera
    entrada tras el login); el callback de "Abrir archivo compartido /
    de la Bóveda" rellena las secciones vía Outputs en la misma
    respuesta.
    """

    if estado is None:
        estado = empty_upload_state("")

    # Pestaña con la que nace la vista (misma regla que el callback de
    # cambio de pestaña: components/analyzer_tabs.py).
    activa = pestana_inicial(estado.file_info_style, estado.current_figure)

    return html.Div(
        className="app-container",
        children=[
            html.Main(
                className="main-content",
                children=[

                    # ==================================================
                    # BARRA DE PESTAÑAS + ACCIONES DEL ARCHIVO
                    # ==================================================
                    # Solo existe con un archivo cargado (la vista vacía
                    # es solo el cajón de importar). Las acciones van
                    # aquí, a la vista en todas las pestañas, en vez de
                    # dentro del panel "Análisis".

                    html.Div(
                        id="analyzer-tabs-bar",
                        className="analyzer-tabs-bar",
                        style=estilo_barra(estado.file_info_style),
                        children=[
                            html.Div(
                                [
                                    html.Button(
                                        [
                                            html.Span(
                                                ICONOS[pestana],
                                                className="analyzer-tab-icon",
                                                **{"aria-hidden": "true"},
                                            ),
                                            html.Span(ETIQUETAS[pestana]),
                                        ],
                                        id={
                                            "type": "analyzer-tab",
                                            "index": pestana,
                                        },
                                        className=clase,
                                        n_clicks=0,
                                        type="button",
                                    )
                                    for pestana, clase in zip(
                                        PESTANAS,
                                        clases_pestanas(activa),
                                    )
                                ],
                                className="analyzer-tabs",
                            ),
                            html.Div(
                                className="analyzer-actions",
                                children=[
                                    # Volver al selector del libro
                                    # multi-hoja SIN volver a subirlo. El
                                    # libro original queda en
                                    # rango-filas-store["herramienta"] al
                                    # elegir una tabla (2026-11-30).
                                    html.Button(
                                        "🔀 Cambiar de tabla",
                                        id="change-sheet-button",
                                        className="export-button",
                                        n_clicks=0,
                                        style=estilo_boton_cambiar_hoja(
                                            estado.rango_filas,
                                            estado.file_info_style,
                                        ),
                                    ),
                                    html.Button(
                                        "🗑️ Nuevo archivo",
                                        id="clear-file-button",
                                        className="export-button",
                                        n_clicks=0,
                                        # El estado DECIDE la
                                        # visibilidad: el shell
                                        # precargado reconstruye la
                                        # vista COMPLETA de una vez.
                                        style=estado.clear_file_button_style,
                                    ),
                                ],
                            ),
                        ],
                    ),

                    # ==================================================
                    # PANEL 1 — ANÁLISIS
                    # ==================================================

                    html.Section(
                        id="panel-analisis",
                        className="analyzer-panel",
                        style=estilos_paneles(activa)["analisis"],
                        children=[

                            # ------------------------------------------
                            # CARGA DEL ARCHIVO
                            # ------------------------------------------

                            html.Section(
                                className="upload-section",
                                children=[
                                    html.H2(
                                        "Importar archivo",
                                        className="section-title",
                                    ),
                                    html.P(
                                        "Selecciona un archivo Excel para "
                                        "comenzar.",
                                        className="section-description",
                                    ),
                                    dcc.Upload(
                                        id="upload-excel",
                                        # Límite de tamaño en bytes:
                                        # rechaza archivos demasiado
                                        # grandes antes de leerlos.
                                        max_size=MAX_FILE_SIZE_BYTES,
                                        children=html.Div(
                                            [
                                                html.Div(
                                                    "📂",
                                                    className="upload-icon",
                                                ),
                                                html.Div(
                                                    "Arrastra tu archivo "
                                                    "aquí"
                                                ),
                                                html.Div(
                                                    "o haz clic para "
                                                    "seleccionarlo",
                                                    className="upload-secondary",
                                                ),
                                                html.Div(
                                                    f"Formatos compatibles: "
                                                    f".xlsx, .xls, .xlsm "
                                                    f"· Máximo "
                                                    f"{MAX_FILE_SIZE_MB} MB",
                                                    className="upload-format",
                                                ),
                                            ]
                                        ),
                                        className="upload-box",
                                        multiple=False,
                                    ),
                                    html.Div(
                                        id="file-status",
                                        className="file-status",
                                        children=estado.file_status,
                                    ),
                                    # Aviso "el archivo ya está en tu
                                    # Bóveda" con Sobreescribir/Cancelar
                                    # (Output 26º de process_excel).
                                    html.Div(
                                        id="boveda-duplicado-section",
                                        children=estado.boveda_duplicado
                                        or [],
                                    ),
                                ],
                            ),

                            # ------------------------------------------
                            # COMPARTIR ARCHIVO
                            # ------------------------------------------

                            html.Section(
                                id="share-section",
                                className="share-section",
                                style=estado.share_section_style,
                                children=[
                                    html.H2(
                                        "Compartir archivo",
                                        className="section-title",
                                    ),
                                    html.P(
                                        "Comparte este archivo con el resto "
                                        "del equipo. Los lectores solo lo "
                                        "verán si lo marcas como visible.",
                                        className="section-description",
                                    ),
                                    html.Div(
                                        className="share-controls",
                                        children=[
                                            dcc.Checklist(
                                                id="share-visible-checkbox",
                                                options=[
                                                    {
                                                        "label": (
                                                            "Visible para "
                                                            "lectores"
                                                        ),
                                                        "value": "si",
                                                    }
                                                ],
                                                value=[],
                                                className="share-checkbox",
                                            ),
                                            html.Button(
                                                "Compartir con el equipo",
                                                id="share-file-button",
                                                className="share-button",
                                                n_clicks=0,
                                            ),
                                        ],
                                    ),
                                    html.Div(
                                        id="share-message",
                                        className="share-message",
                                    ),
                                ],
                            ),

                            # ------------------------------------------
                            # INFORMACIÓN DEL ARCHIVO
                            # ------------------------------------------

                            html.Section(
                                id="file-info",
                                className="file-info-section",
                                style=estado.file_info_style,
                                children=estado.file_info,
                            ),

                            # ------------------------------------------
                            # VISTA PREVIA
                            # ------------------------------------------

                            html.Section(
                                id="data-preview",
                                className="preview-section",
                                style=estado.data_preview_style,
                                children=estado.data_preview,
                            ),

                            # ------------------------------------------
                            # COLUMNAS DETECTADAS
                            # ------------------------------------------

                            html.Section(
                                id="columns-section",
                                className="columns-section",
                                style=estado.columns_section_style,
                                children=estado.columns_section,
                            ),

                            # ------------------------------------------
                            # INTERVALO DE FILAS
                            # ------------------------------------------
                            # Visible SOLO si el archivo completo excede
                            # MIN_FILAS_PARA_INTERVALO (config.py) y desde
                            # 2026-12-08 PLEGADO: en archivos normales ya
                            # no aparece y, cuando aparece, no estorba al
                            # final de "Análisis" (decisión de producto
                            # A + B). La sección conserva su id/style: el
                            # visor lo siguen controlando los mismos
                            # Outputs de upload/rango/bóveda.
                            #
                            # `open` solo cuando hay un rango APLICADO: al
                            # volver a la vista se ve de inmediato qué
                            # filas se están analizando. Aplicar un rango
                            # no remonta el layout, así que el despliegue
                            # del usuario se conserva.

                            html.Section(
                                id="interval-section",
                                className="interval-section",
                                style=estado.intervalo_section_style,
                                children=[
                                    html.Details(
                                        id="intervalo-detalle",
                                        className="intervalo-detalle",
                                        open=bool(
                                            (estado.rango_filas or {}).get(
                                                "desde"
                                            )
                                            and (
                                                estado.rango_filas or {}
                                            ).get("hasta")
                                        ),
                                        children=[
                                            html.Summary(
                                                className="intervalo-resumen",
                                                children=[
                                                    html.Span(
                                                        "✂️ Analizar solo "
                                                        "un rango de filas",
                                                        className=(
                                                            "intervalo-"
                                                            "resumen-titulo"
                                                        ),
                                                    ),
                                                    html.Span(
                                                        _rotulo_rango(
                                                            estado
                                                            .rango_filas
                                                        ),
                                                        id=(
                                                            "intervalo-"
                                                            "resumen-estado"
                                                        ),
                                                        className=(
                                                            "intervalo-"
                                                            "resumen-estado"
                                                        ),
                                                    ),
                                                ],
                                            ),
                                            html.P(
                                                fuentes_intervalo(
                                                    estado.rango_filas,
                                                    "Analiza un rango de "
                                                    "filas si el archivo "
                                                    "completo es demasiado "
                                                    "grande.",
                                                ),
                                                className=(
                                                    "section-description"
                                                ),
                                            ),
                                            html.Div(
                                                className=(
                                                    "chart-controls "
                                                    "intervalo-controls"
                                                ),
                                                children=[
                                                    html.Div(
                                                        className=(
                                                            "control-group"
                                                        ),
                                                        children=[
                                                            html.Label(
                                                                "Desde fila",
                                                                className=(
                                                                    "control-"
                                                                    "label"
                                                                ),
                                                                htmlFor=(
                                                                    "rango-"
                                                                    "desde"
                                                                ),
                                                            ),
                                                            dcc.Input(
                                                                id=(
                                                                    "rango-"
                                                                    "desde"
                                                                ),
                                                                type="number",
                                                                min=1,
                                                                step=1,
                                                                value=(
                                                                    (
                                                                        estado
                                                                        .rango_filas
                                                                        or {}
                                                                    ).get(
                                                                        "desde"
                                                                    )
                                                                ),
                                                                placeholder=(
                                                                    "Ej. 1"
                                                                ),
                                                                className=(
                                                                    "report-"
                                                                    "input"
                                                                ),
                                                            ),
                                                        ],
                                                    ),
                                                    html.Div(
                                                        className=(
                                                            "control-group"
                                                        ),
                                                        children=[
                                                            html.Label(
                                                                "Hasta fila",
                                                                className=(
                                                                    "control-"
                                                                    "label"
                                                                ),
                                                                htmlFor=(
                                                                    "rango-"
                                                                    "hasta"
                                                                ),
                                                            ),
                                                            dcc.Input(
                                                                id=(
                                                                    "rango-"
                                                                    "hasta"
                                                                ),
                                                                type="number",
                                                                min=1,
                                                                step=1,
                                                                value=(
                                                                    (
                                                                        estado
                                                                        .rango_filas
                                                                        or {}
                                                                    ).get(
                                                                        "hasta"
                                                                    )
                                                                ),
                                                                placeholder=(
                                                                    "Ej. 200"
                                                                ),
                                                                className=(
                                                                    "report-"
                                                                    "input"
                                                                ),
                                                            ),
                                                        ],
                                                    ),
                                                    html.Button(
                                                        "✂️ Aplicar "
                                                        "intervalo",
                                                        id="rango-aplicar",
                                                        className=(
                                                            "generate-button"
                                                        ),
                                                        n_clicks=0,
                                                    ),
                                                    html.Button(
                                                        "↩️ Rango completo",
                                                        id="rango-reset",
                                                        className=(
                                                            "export-button"
                                                        ),
                                                        n_clicks=0,
                                                    ),
                                                    html.Div(
                                                        id="rango-message",
                                                        className=(
                                                            "chart-message"
                                                        ),
                                                    ),
                                                ],
                                            ),
                                        ],
                                    ),
                                ],
                            ),
                        ],
                    ),

                    # ==================================================
                    # PANEL 2 — GRÁFICAS
                    # ==================================================
                    # Sugerencias generadas por tipo de dato + el
                    # constructor manual de siempre.

                    html.Section(
                        id="panel-graficas",
                        className="analyzer-panel",
                        style=estilos_paneles(activa)["graficas"],
                        children=[
                            html.Div(
                                id="analyzer-suggestions",
                                className="analyzer-suggestions",
                                children=bloque_sugerencias(
                                    estado.analysis
                                ),
                            ),

                            # ------------------------------------------
                            # GENERADOR DE GRÁFICAS
                            # ------------------------------------------

                            html.Section(
                                id="chart-builder-section",
                                className="chart-builder-section",
                                style=estado.chart_builder_style,
                                children=[
                                    html.H2(
                                        "Crear gráfica",
                                        className="section-title",
                                    ),
                                    html.P(
                                        "Selecciona una columna y el tipo "
                                        "de gráfica.",
                                        className="section-description",
                                    ),
                                    html.Div(
                                        className="chart-controls",
                                        children=[
                                            html.Div(
                                                className="control-group",
                                                children=[
                                                    html.Label(
                                                        "Columna",
                                                        className=(
                                                            "control-label"
                                                        ),
                                                    ),
                                                    dcc.Dropdown(
                                                        id="column-selector",
                                                        options=estado
                                                        .column_options,
                                                        placeholder=(
                                                            "Selecciona una "
                                                            "columna..."
                                                        ),
                                                        clearable=False,
                                                    ),
                                                ],
                                            ),
                                            html.Div(
                                                className="control-group",
                                                children=[
                                                    html.Label(
                                                        "Tipo de gráfica",
                                                        className=(
                                                            "control-label"
                                                        ),
                                                    ),
                                                    dcc.Dropdown(
                                                        id=(
                                                            "chart-type-"
                                                            "selector"
                                                        ),
                                                        options=[],
                                                        placeholder=(
                                                            "Primero "
                                                            "selecciona una "
                                                            "columna"
                                                        ),
                                                        clearable=False,
                                                        disabled=True,
                                                    ),
                                                ],
                                            ),
                                            html.Button(
                                                "📊 Generar gráfica",
                                                id="generate-chart",
                                                className="generate-button",
                                                n_clicks=0,
                                                disabled=True,
                                            ),
                                        ],
                                    ),

                                    # ----------------------------------
                                    # FILTROS DE DATOS (v1): UN filtro
                                    # a la vez (columna+valor O fechas)
                                    # ----------------------------------

                                    html.Div(
                                        className=(
                                            "chart-controls "
                                            "filtros-controls"
                                        ),
                                        children=[
                                            html.Div(
                                                className="control-group",
                                                children=[
                                                    html.Label(
                                                        "Filtrar por columna",
                                                        className=(
                                                            "control-label"
                                                        ),
                                                    ),
                                                    dcc.Dropdown(
                                                        id="filtro-col",
                                                        options=[],
                                                        placeholder=(
                                                            "Columna a "
                                                            "filtrar..."
                                                        ),
                                                        clearable=True,
                                                    ),
                                                ],
                                            ),
                                            html.Div(
                                                className="control-group",
                                                children=[
                                                    html.Label(
                                                        "Valor de la columna",
                                                        className=(
                                                            "control-label"
                                                        ),
                                                    ),
                                                    dcc.Dropdown(
                                                        id="filtro-val",
                                                        options=[],
                                                        placeholder=(
                                                            "Primero elige "
                                                            "la columna..."
                                                        ),
                                                        clearable=True,
                                                    ),
                                                ],
                                            ),
                                            html.Div(
                                                className="control-group",
                                                children=[
                                                    html.Label(
                                                        "O por rango de "
                                                        "fechas",
                                                        className=(
                                                            "control-label"
                                                        ),
                                                    ),
                                                    dcc.DatePickerRange(
                                                        id="filtro-fechas",
                                                        start_date=None,
                                                        end_date=None,
                                                        display_format=(
                                                            "DD/MM/YYYY"
                                                        ),
                                                        start_date_placeholder_text=(
                                                            "Desde"
                                                        ),
                                                        end_date_placeholder_text=(
                                                            "Hasta"
                                                        ),
                                                    ),
                                                ],
                                            ),
                                            html.P(
                                                "Un filtro a la vez: si "
                                                "usas columna y valor, el "
                                                "rango de fechas se ignora "
                                                "(y viceversa).",
                                                className="section-hint",
                                            ),
                                        ],
                                    ),

                                    # ----------------------------------
                                    # OPCIONES AVANZADAS
                                    # ----------------------------------

                                    html.Div(
                                        className=(
                                            "chart-controls "
                                            "advanced-controls"
                                        ),
                                        id="advanced-controls",
                                        style={"display": "none"},
                                        children=[
                                            html.Div(
                                                className="control-group",
                                                id="secondary-column-group",
                                                children=[
                                                    html.Label(
                                                        "Segunda columna "
                                                        "numérica",
                                                        className=(
                                                            "control-label"
                                                        ),
                                                    ),
                                                    dcc.Dropdown(
                                                        id=(
                                                            "secondary-"
                                                            "column-selector"
                                                        ),
                                                        options=estado
                                                        .secondary_options,
                                                        placeholder=(
                                                            "Para dispersión, "
                                                            "combinadas o "
                                                            "burbujas..."
                                                        ),
                                                        clearable=True,
                                                    ),
                                                ],
                                            ),
                                            html.Div(
                                                className="control-group",
                                                id="size-column-group",
                                                children=[
                                                    html.Label(
                                                        "Tamaño de la "
                                                        "burbuja",
                                                        className=(
                                                            "control-label"
                                                        ),
                                                    ),
                                                    dcc.Dropdown(
                                                        id=(
                                                            "size-column-"
                                                            "selector"
                                                        ),
                                                        options=estado
                                                        .secondary_options,
                                                        placeholder=(
                                                            "Solo para "
                                                            "burbujas..."
                                                        ),
                                                        clearable=True,
                                                    ),
                                                ],
                                            ),
                                            html.Div(
                                                className="control-group",
                                                id="period-group",
                                                children=[
                                                    html.Label(
                                                        "Periodo temporal",
                                                        className=(
                                                            "control-label"
                                                        ),
                                                    ),
                                                    dcc.Dropdown(
                                                        id="period-selector",
                                                        options=[
                                                            {
                                                                "value": "D",
                                                                "label": (
                                                                    "📅 Diario"
                                                                ),
                                                            },
                                                            {
                                                                "value": "W",
                                                                "label": (
                                                                    "🗓️ "
                                                                    "Semanal"
                                                                ),
                                                            },
                                                            {
                                                                "value": "M",
                                                                "label": (
                                                                    "📆 "
                                                                    "Mensual"
                                                                ),
                                                            },
                                                            {
                                                                "value": "Q",
                                                                "label": (
                                                                    "📊 "
                                                                    "Trimestral"
                                                                ),
                                                            },
                                                            {
                                                                "value": "Y",
                                                                "label": (
                                                                    "🗃️ Anual"
                                                                ),
                                                            },
                                                        ],
                                                        placeholder=(
                                                            "Automático..."
                                                        ),
                                                        clearable=True,
                                                    ),
                                                ],
                                            ),
                                        ],
                                    ),

                                    html.Div(
                                        id="chart-message",
                                        className="chart-message",
                                    ),
                                ],
                            ),

                            # ------------------------------------------
                            # RESULTADO
                            # ------------------------------------------

                            html.Section(
                                id="chart-result-section",
                                className="chart-result-section",
                                style=estado.chart_result_style,
                                children=[
                                    html.H2(
                                        "Resultado",
                                        className="section-title",
                                    ),
                                    html.Div(
                                        className="boveda-save-bar",
                                        children=[
                                            html.Button(
                                                "💾 Guardar gráfica en "
                                                "Bóveda",
                                                id="boveda-save",
                                                className="export-button",
                                                n_clicks=0,
                                            ),
                                            html.Button(
                                                "✔ Confirmar guardado",
                                                id="boveda-save-confirmar",
                                                className=(
                                                    "export-button success"
                                                ),
                                                style=HIDDEN_SECTION,
                                                n_clicks=0,
                                            ),
                                            html.Button(
                                                "💾➕ Guardar y crear otra",
                                                id="boveda-save-next",
                                                className="export-button",
                                                style=HIDDEN_SECTION,
                                                n_clicks=0,
                                                title=(
                                                    "Guarda esta gráfica y "
                                                    "conserva la "
                                                    "configuración para "
                                                    "crear otra"
                                                ),
                                            ),
                                            html.Div(
                                                id="boveda-message",
                                                className="chart-message",
                                            ),
                                        ],
                                    ),
                                    html.Div(
                                        id="chart-placeholder",
                                        className="chart-placeholder",
                                        children=(
                                            "📊 Aquí aparecerá tu gráfica "
                                            "una vez que la generes."
                                        ),
                                    ),
                                    dcc.Loading(
                                        id="chart-output-loading",
                                        type="dot",
                                        color="#FF0F0F",
                                        delay_show={
                                            "duration": 250,
                                            "unit": "ms",
                                        },
                                        children=dcc.Graph(
                                            id="chart-output",
                                            style={
                                                "width": "100%",
                                                "height": "600px",
                                                "display": "none",
                                            },
                                            config={
                                                "displaylogo": False,
                                                "responsive": True,
                                                "toImageButtonOptions": {
                                                    "format": "png",
                                                    "filename": "grafica",
                                                    "height": 600,
                                                    "width": 1200,
                                                    "scale": 2,
                                                },
                                            },
                                        ),
                                    ),
                                ],
                            ),
                        ],
                    ),

                    # ==================================================
                    # PANEL 3 — RESUMEN POR
                    # ==================================================
                    # Agrupar y totalizar (monto por cliente, ventas por
                    # mes...). Se llena en components/resumen_por.py y
                    # callbacks/resumen.py.

                    html.Section(
                        id="panel-resumen",
                        className="analyzer-panel",
                        style=estilos_paneles(activa)["resumen"],
                        children=[bloque_resumen_por(estado.analysis)],
                    ),

                    # ==================================================
                    # PANEL 4 — CALIDAD
                    # ==================================================
                    # Revisión de confiabilidad del archivo. Se llena en
                    # components/calidad.py y callbacks/calidad.py.

                    html.Section(
                        id="panel-calidad",
                        className="analyzer-panel",
                        style=estilos_paneles(activa)["calidad"],
                        children=[
                            html.Div(
                                id="calidad-panel-contenido",
                                children=bloque_calidad(estado.analysis),
                            ),
                        ],
                    ),

                    # ==================================================
                    # DESCARGAS
                    # ==================================================
                    # El flujo nuevo (2026-11-05): en el analizador la
                    # única acción de gráfica es "Guardar en Bóveda";
                    # los CSV/PNG/reporte de calidad y "Agregar al
                    # reporte" MURIERON. Las gráficas entran al PDF
                    # desde la vista "Reportes" (plantillas).
                ],
            )
        ],
    )


def _rotulo_rango(rango):
    """
    Rótulo corto del rango activo para el encabezado plegable
    ("Filas 100–500 de 999"). Sin rango devuelve cadena vacía para no
    ensuciar el Summary.
    """

    rango = rango or {}
    desde, hasta = rango.get("desde"), rango.get("hasta")

    if not (desde and hasta):
        return ""

    filas = rango.get("filas")

    if filas:
        return f"Filas {desde}–{hasta} de {filas}"

    return f"Filas {desde}–{hasta}"


def fuentes_intervalo(rango, texto_base):
    """
    Descripción del estado del intervalo para la sección: con rango
    aplicado dice qué filas se están analizando; sin él, el texto base.
    """

    rango = rango or {}
    desde, hasta = rango.get("desde"), rango.get("hasta")
    filas = rango.get("filas")

    if desde and hasta and filas:
        return (
            f"Analizando las filas {desde}–{hasta} de {filas} del "
            "archivo completo. Ajusta el rango o vuelve al rango "
            "completo cuando quieras."
        )

    return texto_base
