"""
Layout de la vista del analizador, montado dentro del shell
(components/shell.py) al navegar a la vista "analizador".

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

    return html.Div(
        className="app-container",
        children=[

            # ====================================================
            # CONTENIDO
            # ====================================================

            html.Main(
            className="main-content",
            children=[

                # ==================================================
                # CARGA DEL ARCHIVO
                # ==================================================

                html.Section(
                    className="upload-section",
                    children=[

                        html.H2(
                            "Importar archivo",
                            className="section-title"
                        ),

                        html.P(
                            "Selecciona un archivo Excel para comenzar.",
                            className="section-description"
                        ),

                        dcc.Upload(
                            id="upload-excel",

                            # Límite de tamaño en bytes: rechaza archivos
                            # demasiado grandes antes de intentar leerlos.
                            max_size=MAX_FILE_SIZE_BYTES,

                            children=html.Div(
                                [

                                    html.Div(
                                        "📂",
                                        className="upload-icon"
                                    ),

                                    html.Div(
                                        "Arrastra tu archivo aquí"
                                    ),

                                    html.Div(
                                        "o haz clic para seleccionarlo",
                                        className="upload-secondary"
                                    ),

                                    html.Div(
                                        f"Formatos compatibles: .xlsx, .xls, "
                                        f".xlsm "
                                        f"· Máximo {MAX_FILE_SIZE_MB} MB",
                                        className="upload-format"
                                    )
                                ]
                            ),

                            className="upload-box",

                            multiple=False
                        ),

                        html.Div(
                            id="file-status",
                            className="file-status",
                            children=estado.file_status,
                        ),

                        # Aviso "el archivo ya está en tu Bóveda" con
                        # Sobreescribir/Cancelar: se llena desde
                        # process_excel (Output 26º, agregado al final
                        # del contrato). Vacío = sin aviso.
                        html.Div(
                            id="boveda-duplicado-section",
                            children=estado.boveda_duplicado or [],
                        ),

                        html.Div(
                            className="upload-actions",
                            children=[
                                # Volver al selector del libro multi-hoja
                                # SIN volver a subirlo. El libro original
                                # queda en rango-filas-store["herramienta"]
                                # al elegir una tabla (2026-11-30).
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
                                    # El estado DECIDE la visibilidad:
                                    # el shell precargado (abrir desde
                                    # Bóveda/Compartidos y la navegación)
                                    # reconstruye la vista COMPLETA de
                                    # una vez y NINGÚN Output viene a
                                    # mostrar el botón después — nacía
                                    # oculto "en duro" y desaparecía del
                                    # analizador precargado. Con archivo
                                    # el estado trae {} (visible); vacío
                                    # trae HIDDEN_SECTION.
                                    style=estado.clear_file_button_style
                                )
                            ]
                        )
                    ]
                ),

                # ==================================================
                # COMPARTIR ARCHIVO
                # ==================================================
                # Solo visible cuando hay un archivo cargado (el upload
                # controla share-section.style). El callback valida el
                # rol con require_role antes de guardar.

                html.Section(
                    id="share-section",
                    className="share-section",
                    style=estado.share_section_style,
                    children=[
                        html.H2(
                            "Compartir archivo",
                            className="section-title"
                        ),

                        html.P(
                            "Comparte este archivo con el resto del equipo. "
                            "Los lectores solo lo verán si lo marcas como "
                            "visible.",
                            className="section-description"
                        ),

                        html.Div(
                            className="share-controls",
                            children=[
                                dcc.Checklist(
                                    id="share-visible-checkbox",
                                    options=[
                                        {
                                            "label": "Visible para lectores",
                                            "value": "si"
                                        }
                                    ],
                                    value=[],
                                    className="share-checkbox"
                                ),

                                html.Button(
                                    "Compartir con el equipo",
                                    id="share-file-button",
                                    className="share-button",
                                    n_clicks=0
                                )
                            ]
                        ),

                        html.Div(
                            id="share-message",
                            className="share-message"
                        )
                    ]
                ),

                # ==================================================
                # INFORMACIÓN DEL ARCHIVO
                # ==================================================

                html.Section(
                    id="file-info",
                    className="file-info-section",
                    style=estado.file_info_style,
                    children=estado.file_info,
                ),

                # ==================================================
                # VISTA PREVIA
                # ==================================================

                html.Section(
                    id="data-preview",
                    className="preview-section",
                    style=estado.data_preview_style,
                    children=estado.data_preview,
                ),

                # ==================================================
                # COLUMNAS DETECTADAS
                # ==================================================

                html.Section(
                    id="columns-section",
                    className="columns-section",
                    style=estado.columns_section_style,
                    children=estado.columns_section,
                ),

                # ==================================================
                # GENERADOR DE GRÁFICAS
                # ==================================================

                html.Section(
                    id="chart-builder-section",
                    className="chart-builder-section",
                    style=estado.chart_builder_style,

                    children=[

                        html.H2(
                            "Crear gráfica",
                            className="section-title"
                        ),

                        html.P(
                            "Selecciona una columna y el tipo de gráfica.",
                            className="section-description"
                        ),

                        html.Div(
                            className="chart-controls",

                            children=[

                                # ----------------------------------
                                # COLUMNA
                                # ----------------------------------

                                html.Div(
                                    className="control-group",
                                    children=[

                                        html.Label(
                                            "Columna",
                                            className="control-label"
                                        ),

                                        dcc.Dropdown(
                                            id="column-selector",

                                            options=estado.column_options,

                                            placeholder=(
                                                "Selecciona una columna..."
                                            ),

                                            clearable=False
                                        )
                                    ]
                                ),

                                # ----------------------------------
                                # TIPO DE GRÁFICA
                                # ----------------------------------

                                html.Div(
                                    className="control-group",
                                    children=[

                                        html.Label(
                                            "Tipo de gráfica",
                                            className="control-label"
                                        ),

                                        dcc.Dropdown(
                                            id="chart-type-selector",

                                            options=[],

                                            placeholder=(
                                                "Primero selecciona una columna"
                                            ),

                                            clearable=False,
                                            disabled=True
                                        )
                                    ]
                                ),

                                # ----------------------------------
                                # BOTÓN
                                # ----------------------------------

                                html.Button(
                                    "📊 Generar gráfica",

                                    id="generate-chart",

                                    className="generate-button",

                                    n_clicks=0,
                                    disabled=True
                                )
                            ]
                        ),

                        # ------------------------------------------
                        # FILTROS DE DATOS (v1): UN filtro a la vez
                        # (columna+valor O rango de fechas)
                        # ------------------------------------------

                        html.Div(
                            className="chart-controls filtros-controls",

                            children=[

                                html.Div(
                                    className="control-group",
                                    children=[

                                        html.Label(
                                            "Filtrar por columna",
                                            className="control-label"
                                        ),

                                        dcc.Dropdown(
                                            id="filtro-col",

                                            options=[],

                                            placeholder=(
                                                "Columna a filtrar..."
                                            ),

                                            clearable=True
                                        )
                                    ]
                                ),

                                html.Div(
                                    className="control-group",
                                    children=[

                                        html.Label(
                                            "Valor de la columna",
                                            className="control-label"
                                        ),

                                        dcc.Dropdown(
                                            id="filtro-val",

                                            options=[],

                                            placeholder=(
                                                "Primero elige la columna..."
                                            ),

                                            clearable=True
                                        )
                                    ]
                                ),

                                html.Div(
                                    className="control-group",
                                    children=[

                                        html.Label(
                                            "O por rango de fechas",
                                            className="control-label"
                                        ),

                                        dcc.DatePickerRange(
                                            id="filtro-fechas",

                                            start_date=None,
                                            end_date=None,

                                            display_format="DD/MM/YYYY",
                                            start_date_placeholder_text=(
                                                "Desde"
                                            ),
                                            end_date_placeholder_text=(
                                                "Hasta"
                                            ),
                                        )
                                    ]
                                ),

                                html.P(
                                    "Un filtro a la vez: si usas columna "
                                    "y valor, el rango de fechas se "
                                    "ignora (y viceversa).",
                                    className="section-hint"
                                )
                            ]
                        ),

                        # ------------------------------------------
                        # OPCIONES AVANZADAS (dispersión, periodo, bins)
                        # ------------------------------------------

                        html.Div(
                            className="chart-controls advanced-controls",

                            id="advanced-controls",

                            style={"display": "none"},

                            children=[

                                html.Div(
                                    className="control-group",
                                    id="secondary-column-group",
                                    children=[

                                        html.Label(
                                            "Segunda columna (X)",
                                            className="control-label"
                                        ),

                                        dcc.Dropdown(
                                            id="secondary-column-selector",

                                            options=estado.secondary_options,

                                            placeholder=(
                                                "Columna para dispersión..."
                                            ),

                                            clearable=True
                                        )
                                    ]
                                ),

                                html.Div(
                                    className="control-group",
                                    id="period-group",
                                    children=[

                                        html.Label(
                                            "Periodo temporal",
                                            className="control-label"
                                        ),

                                        dcc.Dropdown(
                                            id="period-selector",

                                            options=[
                                                {
                                                    "value": "D",
                                                    "label": "📅 Diario"
                                                },
                                                {
                                                    "value": "W",
                                                    "label": "🗓️ Semanal"
                                                },
                                                {
                                                    "value": "M",
                                                    "label": "📆 Mensual"
                                                },
                                                {
                                                    "value": "Q",
                                                    "label": "📊 Trimestral"
                                                },
                                                {
                                                    "value": "Y",
                                                    "label": "🗃️ Anual"
                                                }
                                            ],

                                            placeholder=(
                                                "Automático..."
                                            ),

                                            clearable=True
                                        )
                                    ]
                                ),

                                html.Div(
                                    className="control-group",
                                    id="nbins-group",
                                    children=[

                                        html.Label(
                                            "Barras del histograma",
                                            className="control-label"
                                        ),

                                        dcc.Slider(
                                            id="nbins-slider",

                                            min=5,
                                            max=100,
                                            step=5,
                                            value=25,
                                            marks={
                                                10: "10",
                                                25: "25",
                                                50: "50",
                                                75: "75",
                                                100: "100"
                                            },

                                            tooltip={
                                                "placement": "bottom"
                                            }
                                        )
                                    ]
                                )
                            ]
                        ),

                        # ------------------------------------------
                        # MENSAJES
                        # ------------------------------------------

                        html.Div(
                            id="chart-message",
                            className="chart-message"
                        )
                    ]
                ),

                # ==================================================
                # RESULTADO
                # ==================================================

                html.Section(
                    id="chart-result-section",

                    className="chart-result-section",

                    style=estado.chart_result_style,

                    children=[

                        html.H2(
                            "Resultado",
                            className="section-title"
                        ),

                        html.Div(
                            className="boveda-save-bar",
                            children=[
                                html.Button(
                                    "💾 Guardar gráfica en Bóveda",
                                    id="boveda-save",
                                    className="export-button",
                                    n_clicks=0
                                ),
                                html.Button(
                                    "✔ Confirmar guardado",
                                    id="boveda-save-confirmar",
                                    className="export-button success",
                                    style=HIDDEN_SECTION,
                                    n_clicks=0
                                ),
                                html.Button(
                                    "💾➕ Guardar y crear otra",
                                    id="boveda-save-next",
                                    className="export-button",
                                    style=HIDDEN_SECTION,
                                    n_clicks=0,
                                    title=(
                                        "Guarda esta gráfica y conserva "
                                        "la configuración para crear otra"
                                    ),
                                ),
                                html.Div(
                                    id="boveda-message",
                                    className="chart-message"
                                )
                            ]
                        ),

                        html.Div(
                            id="chart-placeholder",
                            className="chart-placeholder",
                            children=(
                                "📊 Aquí aparecerá tu gráfica una vez que "
                                "la generes."
                            )
                        ),

                        # El dcc.Loading muestra el spinner de marca
                        # (puntos rojos, decisión 5) mientras la gráfica
                        # llega; el Graph conserva su id y estilo, así
                        # que ningún callback cambia.
                        dcc.Loading(
                            id="chart-output-loading",
                            type="dot",
                            color="#FF0F0F",
                            delay_show={"duration": 250, "unit": "ms"},
                            children=dcc.Graph(
                                id="chart-output",

                                style={
                                    "width": "100%",
                                    "height": "600px",
                                    "display": "none"
                                },

                                config={
                                    "displaylogo": False,
                                    "toImageButtonOptions": {
                                        "format": "png",
                                        "filename": "grafica",
                                        "height": 600,
                                        "width": 1200,
                                        "scale": 2
                                    }
                                }
                            )
                        )
                    ]
                ),

                # ==================================================
                # INTERVALO DE FILAS
                # ==================================================
                # Se muestra SOLO si el archivo completo excede
                # MIN_FILAS_PARA_INTERVALO (config.py). Al aplicar un
                # rango, TODO el análisis (vista previa, estadísticas,
                # gráficas) se recalcula sobre ese subconjunto; el
                # archivo completo queda guardado en `excel-full-store`.

                html.Section(
                    id="interval-section",
                    className="interval-section",
                    style=estado.intervalo_section_style,
                    children=[
                        html.H2(
                            "Intervalo de filas",
                            className="section-title"
                        ),
                        html.P(
                            fuentes_intervalo(
                                estado.rango_filas,
                                "Analiza un rango de filas si el archivo "
                                "completo es demasiado grande."
                            ),
                            className="section-description"
                        ),
                        html.Div(
                            className="chart-controls intervalo-controls",
                            children=[
                                html.Div(
                                    className="control-group",
                                    children=[
                                        html.Label(
                                            "Desde fila",
                                            className="control-label",
                                            htmlFor="rango-desde",
                                        ),
                                        dcc.Input(
                                            id="rango-desde",
                                            type="number",
                                            min=1,
                                            step=1,
                                            value=(
                                                (estado.rango_filas or {})
                                                .get("desde")
                                            ),
                                            placeholder="Ej. 1",
                                            className="report-input",
                                        ),
                                    ],
                                ),
                                html.Div(
                                    className="control-group",
                                    children=[
                                        html.Label(
                                            "Hasta fila",
                                            className="control-label",
                                            htmlFor="rango-hasta",
                                        ),
                                        dcc.Input(
                                            id="rango-hasta",
                                            type="number",
                                            min=1,
                                            step=1,
                                            value=(
                                                (estado.rango_filas or {})
                                                .get("hasta")
                                            ),
                                            placeholder="Ej. 200",
                                            className="report-input",
                                        ),
                                    ],
                                ),
                                html.Button(
                                    "✂️ Aplicar intervalo",
                                    id="rango-aplicar",
                                    className="generate-button",
                                    n_clicks=0
                                ),
                                html.Button(
                                    "↩️ Rango completo",
                                    id="rango-reset",
                                    className="export-button",
                                    n_clicks=0
                                ),
                                html.Div(
                                    id="rango-message",
                                    className="chart-message"
                                )
                            ]
                        )
                    ]
                ),

                # ==================================================
                # DESCARGAS
                # ==================================================
                # El flujo nuevo (2026-11-05): en el analizador la única
                # acción de gráfica es "Guardar en Bóveda"; los CSV/PNG/
                # reporte de calidad y "Agregar al reporte" MUEREN. Las
                # gráficas entran al PDF desde la vista "Reportes"
                # (plantillas) asignándolas desde la Bóveda.
            ]
        )
    ]
)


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
