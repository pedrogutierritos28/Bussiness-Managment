"""
Construcción del estado visual del analizador a partir de un DataFrame
ya analizado.

Existe para que DOS caminos produzcan EXACTAMENTE la misma UI:
    1. Subir un Excel (callbacks/upload.py -> process_excel).
    2. Abrir un archivo compartido (callbacks/shared.py), que reconstruye
       el DataFrame desde `shared_files` y llama a esta misma función.

Así el analizador puede construirse "precargado" sin duplicar la
construcción de tarjetas, vista previa, columnas y opciones de gráfica.
La reconstrucción desde los stores raíz (persistencia del analizador al
cambiar de vista) usa `estado_desde_stores`; los archivos precargados
desde la base de datos (compartidos/Bóveda) usan `estado_desde_fila_archivo`.

Este módulo es de PRESENTACIÓN pura: no consulta Supabase ni lee la
sesión. Las reglas de negocio viven en services/ y core/.
"""

import io
import json
import os
from dataclasses import dataclass
from typing import Any, cast

import pandas as pd
from dash import dash_table, html

from config import MIN_FILAS_PARA_INTERVALO
from core.helpers import restore_column_types


HIDDEN_SECTION = {"display": "none"}
SHOWN_SECTION = {}


@dataclass
class UploadState:
    """
    Estado completo que devuelve `process_excel` (y que también usa el
    analizador precargado).

    Antes esta respuesta era una tupla de 14 elementos sin nombre que
    debía casar *por posición* con los Output del decorador. Cualquier
    reordenamiento o adición de un Output producía un error en runtime
    (o, peor, un valor asignado silenciosamente al componente
    equivocado).

    Con este dataclass los campos tienen nombre y el `return` se escribe
    como `UploadState(...)`, de modo que es imposible intercambiar dos
    valores sin que su nombre lo delate.

    Los campos nuevos se AGREGAN AL FINAL a propósito: los índices de la
    tupla que ya usan los tests no cambian. Orden de las últimas
    posiciones: share_section_style (13), file_name (14), el reinicio
    de la gráfica (15-19) y, desde la revisión de plantillas
    (2026-11-05), interval_section_style (20), rango_filas (21,
    contenido de `rango-filas-store`) y excel_full (22, contenido de
    `excel-full-store`). El output `report-add-section.style` (antigua
    posición 20) desapareció junto a la sección: el reporte se arma en
    la vista "Reportes", NO en el analizador.

    Aviso: los tests que invocan `process_excel`/`aplicar_rango`
    desempaquetan la tupla POR ÍNDICE; los índices >= 19 se movieron
    con este cambio (ver tests/test_rango.py).
    """

    file_status: Any
    file_info: Any
    data_preview: Any
    columns_section: Any
    column_options: Any
    secondary_options: Any
    excel_data: Any
    analysis: Any
    file_info_style: dict
    data_preview_style: dict
    columns_section_style: dict
    chart_builder_style: dict
    chart_result_style: dict
    share_section_style: dict
    file_name: Any
    # Reinicio de la gráfica al cargar otro archivo: sin esto, la
    # gráfica anterior seguía visible y podía reutilizar sus
    # parámetros aunque describiera otro archivo.
    current_figure: Any
    chart_figure: Any
    chart_output_style: dict
    chart_placeholder_style: dict
    chart_params: Any
    # Sección "Intervalo de filas": visible solo cuando el archivo
    # completo excede MIN_FILAS_PARA_INTERVALO.
    intervalo_section_style: dict
    # Estado del rango de filas elegido: {"desde", "hasta", "filas"} —
    # desde/hasta None = rango completo. "filas" guarda cuántas filas
    # tiene el archivo COMPLETO (el análisis puede estar acotado).
    rango_filas: Any
    # JSON del archivo COMPLETO (antes de aplicar rango). Se separa de
    # excel_data para que "Volver al rango completo" no pierda datos.
    excel_full: Any
    # Estilo del botón "Nuevo archivo" (visible cuando hay archivo)
    clear_file_button_style: dict
    # Mensaje de la sección "Crear gráfica" (chart-message). Nuevo output
    # AGREGADO AL FINAL (posición 24): con él, aplicar_rango puede
    # advertir que la gráfica activa quedó obsoleta en lugar de dejar
    # el "✓ generada correctamente" anterior, que contradice lo
    # visible. En un upload nuevo va vacío.
    chart_message: Any
    # Barra de duplicado en la Bóveda (boveda-duplicado-section, posición
    # 25). Cuando el archivo subido YA está guardado en la Bóveda del
    # usuario, process_excel NO auto-guarda una copia y aquí colocan la
    # barra con las acciones "Sobreescribir" / "Cancelar". Vacío = sin
    # aviso (el dueño del contenido es callbacks/boveda.py
    # resolver_duplicado).
    boveda_duplicado: Any

    def as_outputs(self) -> tuple:
        """
        Devuelve los valores en el MISMO orden que declara el decorador
        `@app.callback` de `process_excel`. Es el único punto donde el
        orden importa, y está junto al propio callback para poder
        verificarlo de un vistazo.
        """

        return (
            self.file_status,
            self.file_info,
            self.data_preview,
            self.columns_section,
            self.column_options,
            self.secondary_options,
            self.excel_data,
            self.analysis,
            self.file_info_style,
            self.data_preview_style,
            self.columns_section_style,
            self.chart_builder_style,
            self.chart_result_style,
            self.share_section_style,
            self.file_name,
            self.current_figure,
            self.chart_figure,
            self.chart_output_style,
            self.chart_placeholder_style,
            self.chart_params,
            self.intervalo_section_style,
            self.rango_filas,
            self.excel_full,
            self.clear_file_button_style,
            self.chart_message,
            self.boveda_duplicado,
        )


def empty_upload_state(status_children) -> UploadState:
    """
    Construye el estado "sin archivo / archivo inválido" dejando todas
    las secciones dependientes del archivo vacías y OCULTAS (no tiene
    sentido mostrar "Vista previa", "Crear gráfica", "Resultado" o
    "Compartir" cuando no hay ningún archivo cargado).

    Evita repetir el estado en cada rama de validación del upload.
    """

    return UploadState(
        file_status=status_children,
        file_info="",
        data_preview="",
        columns_section="",
        column_options=[],
        secondary_options=[],
        excel_data=None,
        analysis=None,
        file_info_style=HIDDEN_SECTION,
        data_preview_style=HIDDEN_SECTION,
        columns_section_style=HIDDEN_SECTION,
        chart_builder_style=HIDDEN_SECTION,
        chart_result_style=HIDDEN_SECTION,
        share_section_style=HIDDEN_SECTION,
        file_name=None,
        current_figure=None,
        chart_figure={},
        chart_output_style=HIDDEN_SECTION,
        chart_placeholder_style=SHOWN_SECTION,
        chart_params=None,
        intervalo_section_style=HIDDEN_SECTION,
        rango_filas=None,
        excel_full=None,
        clear_file_button_style=HIDDEN_SECTION,
        chart_message="",
        boveda_duplicado="",
    )


def barra_duplicado(nombre):
    """
    Barra de aviso "el archivo YA está en tu Bóveda" con las dos
    acciones del usuario (Sobreescribir / Cancelar). La consumen
    process_excel (detección, callbacks/upload.py) y
    resolver_duplicado (resultado, callbacks/boveda.py); los ids de los
    botones son ESTÁTICOS: solo existe una barra en el analizador.
    """

    return html.Div(
        className="warning-message duplicado-barra",
        children=[
            html.Span(
                f"⚠️ El archivo «{nombre or 'archivo.xlsx'}» ya está "
                "guardado en tu Bóveda. ¿Qué quieres hacer?"
            ),
            html.Div(
                className="duplicado-acciones",
                children=[
                    html.Button(
                        "🔄 Sobreescribir en Bóveda",
                        id="boveda-duplicado-sobreescribir",
                        className="export-button",
                        n_clicks=0,
                    ),
                    html.Button(
                        "❌ Cancelar",
                        id="boveda-duplicado-cancelar",
                        className="export-button",
                        n_clicks=0,
                    ),
                ],
            ),
        ],
    )


def estado_pendiente_duplicado(estado) -> UploadState:
    """
    Estado del analizador al subir un archivo DUPLICADO (comportamiento
    del 2026-11-08, revoca el del 7-nov): el archivo NO se carga en el
    analizador hasta que el usuario pulse "Sobreescribir". La vista
    queda vacía (secciones ocultas, clear-file-button oculto) con un
    aviso en el cuadro de estado y la barra abierta; los stores SÍ
    quedan sembrados: son los datos con los que resolver_duplicado
    (callbacks/boveda.py) guarda en la Bóveda y reconstruye el
    analizador al sobreescribir.

    `estado` es el estado COMPLETO ya construido (build_upload_state,
    con la barra ya puesta en `boveda_duplicado`): aquí solo se
    re-pinta la parte visual, conservando los stores. El cuadro de
    estado queda VACÍO: el único aviso es la barra (con los botones) —
    dos avisos iguales confundían (2026-11-08).
    """

    pendiente = empty_upload_state("")

    # Stores sembrados: el resolver los necesita. Sobreviven a la
    # navegación; si el usuario se va sin decidir y vuelve, el repintado
    # los verá cargados (comportamiento aceptado: Cancelar sigue
    # limpiando TODO y Sobreescribir sigue funcionando igual).
    pendiente.excel_data = estado.excel_data
    pendiente.analysis = estado.analysis
    pendiente.file_name = estado.file_name
    pendiente.rango_filas = estado.rango_filas
    pendiente.excel_full = estado.excel_full
    pendiente.boveda_duplicado = estado.boveda_duplicado

    return pendiente


# ============================================================
# SELECTOR DE TABLA (libros multi-hoja, la "Herramienta")
# ============================================================

def nombre_de_tabla(nombre_archivo, tabla) -> str:
    """
    Nombre del item en el analizador/Bóveda para UNA tabla elegida de
    un libro multi-hoja: "<base sin extensión> — <etiqueta>". Con la
    etiqueta de la herramienta los nombres resultan "Herramienta
    Financiera México — Ventas Anuales".
    """

    base = os.path.splitext(nombre_archivo or "archivo")[0]

    etiqueta = (tabla or {}).get("etiqueta") or ""
    hoja = (tabla or {}).get("hoja") or "tabla"

    return f"{base} — {etiqueta or hoja}"


def tarjetas_hoja(tablas) -> html.Div:
    """
    Tarjetas del SELECTOR de tabla: una por candidata detectada en el
    libro multi-hoja. Cada tarjeta es un BUTTON de patrón
    {"type": "hoja-card", "index"} — lo consume seleccionar_hoja
    (callbacks/upload.py). Solo muestran hojas con tabla legible
    (nada de tarjetas fantasma).
    """

    tarjetas = []

    for indice, tabla in enumerate(tablas):
        etiqueta = (tabla.get("etiqueta") or tabla.get("hoja") or
                    f"Tabla {indice + 1}")

        tarjetas.append(
            html.Button(
                id={"type": "hoja-card", "index": indice},
                className="hoja-card",
                type="button",
                title=f"Analizar la tabla “{etiqueta}”",
                children=[
                    html.Span(
                        "📊",
                        className="hoja-card-icono",
                    ),
                    html.Div(
                        [
                            html.Strong(
                                str(etiqueta),
                                className="hoja-card-titulo",
                            ),
                            html.Small(
                                f"Hoja {tabla.get('hoja')} · "
                                f"{tabla.get('filas')} filas × "
                                f"{tabla.get('columnas')} columnas",
                                className="hoja-card-meta",
                            ),
                            html.Span(
                                "Analizar esta tabla →",
                                className="hoja-card-accion",
                            ),
                        ],
                        className="hoja-card-cuerpo",
                    ),
                ],
            )
        )

    return html.Div(
        [
            html.Div(
                [
                    html.Span("📊 ", className="info-icon"),
                    html.Span(
                        f"Este libro tiene {len(tarjetas)} tablas con "
                        "datos. Elige la que quieres analizar; las "
                        "demás quedan intactas."
                    ),
                ],
                className="info-message",
            ),
            html.Div(tarjetas, className="hoja-cards-grid"),
        ],
        className="hoja-selector",
    )


def estado_selector_hoja(nombre_archivo, tablas) -> UploadState:
    """
    Estado del analizador cuando el libro subido es MULTI-HOJA con
    varias tablas legibles (la "Herramienta Financiera México"): NO
    carga ningún archivo; las tarjetas del selector quedan en el cuadro
    de estado y el contenido COMPLETO del libro viaja en
    `excel-full-store` como dict {"herramienta": True, "archivo",
    "tablas": [...]} — seleccionar_hoja (callbacks/upload.py) lo
    consume. Nada se guarda en la Bóveda hasta elegir una tabla.

    Si el usuario navega a otra vista sin decidir, el SELECTOR se
    conserva: el dict completo vive en `excel-full-store` y
    `estado_desde_stores` lo repinta al volver (2026-11-29). Después de
    elegir, el mismo dict se conserva en
    `rango-filas-store["herramienta"]` para que "Cambiar de tabla"
    vuelva aquí sin volver a subir el libro (2026-11-30). "Nuevo
    archivo" sigue siendo la vía para cancelar y limpiar todo.
    """

    estado = empty_upload_state(
        tarjetas_hoja(tablas),
    )

    estado.file_name = None

    estado.excel_full = {
        "herramienta": True,
        "archivo": nombre_archivo,
        "tablas": list(tablas),
    }

    # "Nuevo archivo" visible: cancelar el selector es parte del flujo.
    estado.clear_file_button_style = {}

    return estado


def estilo_boton_cambiar_hoja(rango, file_info_style):
    """
    Visibilidad de "Cambiar de tabla": solo con una tabla multi-hoja YA
    cargada. También queda oculto en el selector, en una vista vacía o
    pendiente del duplicado de Bóveda (`file-info` oculto).
    """

    if not isinstance(rango, dict):
        return HIDDEN_SECTION

    herramienta = rango.get("herramienta")

    if not isinstance(herramienta, dict) or not herramienta.get(
        "herramienta"
    ):
        return HIDDEN_SECTION

    if (file_info_style or {}).get("display") == "none":
        return HIDDEN_SECTION

    return {}


def build_upload_state(
    dataframe,
    result,
    filename,
    status=None,
    figura=None,
    params=None,
    rango=None,
    intervalo_visible=None,
) -> UploadState:
    """
    Construye el estado COMPLETO de un archivo ya analizado: mensaje,
    tarjetas de información, vista previa, columnas detectadas, opciones
    de gráfica y los datos para los stores.

    `status` permite reemplazar el mensaje de éxito (p. ej. al abrir un
    archivo compartido: "compartido por ..."). Las secciones quedan
    visibles: hay datos reales para mostrarlas.

    `figura` y `params` reconstruyen el dashboard con la gráfica ACTIVA
    existente (se usan al volver al analizador en lugar de perderla).

    `rango` ({"desde", "hasta", "filas"}) conserva el intervalo de
    filas elegido; None = archivo completo.

    `intervalo_visible` fuerza la visibilidad de la sección "Intervalo
    de filas": None = automático (visible si result["rows"] supera
    MIN_FILAS_PARA_INTERVALO).
    """

    dataframe_json = dataframe.to_json(
        orient="split",
        date_format="iso"
    )

    if status is None:
        status = html.Div(
            [
                html.Span("✓ ", className="success-icon"),
                html.Span(f"{filename} cargado correctamente")
            ],
            className="success-message"
        )

    # ========================================================
    # INFORMACIÓN
    # ========================================================

    quality = result.get("quality_summary") or {}
    completitud = quality.get("completeness_score", "—")
    duplicados = quality.get("duplicate_rows", 0)

    info = html.Div(
        [
            html.Div(
                [
                    html.Span("Archivo"),
                    html.Strong(str(filename))
                ],
                className="info-card"
            ),
            html.Div(
                [
                    html.Span("Registros"),
                    html.Strong(f"{result.get('rows', len(dataframe)):,}")
                ],
                className="info-card"
            ),
            html.Div(
                [
                    html.Span("Columnas"),
                    html.Strong(str(result.get("columns", len(dataframe.columns))))
                ],
                className="info-card"
            ),
            html.Div(
                [
                    html.Span("Calidad de datos"),
                    html.Strong(f"{completitud}%"),
                    html.Small(f"{duplicados} duplicados")
                ],
                className="info-card"
            )
        ],
        className="info-grid"
    )

    # ========================================================
    # VISTA PREVIA
    # ========================================================

    preview_data = cast(
        Any,
        dataframe
        .head(10)
        .to_dict("records")
    )

    preview_columns = cast(
        Any,
        [
            {
                "name": str(column),
                "id": str(column)
            }
            for column in dataframe.columns
        ]
    )

    preview = html.Div(
        [
            html.H2("Vista previa", className="section-title"),
            dash_table.DataTable(
                data=preview_data,
                columns=preview_columns,
                page_size=10,
                style_table={"overflowX": "auto"},
                style_cell={"padding": "12px", "textAlign": "left"},
                style_header={"fontWeight": "bold"}
            )
        ]
    )

    # ========================================================
    # COLUMNAS DETECTADAS
    # ========================================================

    icons = {
        "numeric": "🔢",
        "date": "📅",
        "categorical": "🏷️",
        "boolean": "☑️",
        "text": "📝"
    }

    type_names = {
        "numeric": "Numérico",
        "date": "Fecha",
        "categorical": "Categórico",
        "boolean": "Booleano",
        "text": "Texto"
    }

    column_cards = []

    for column in result.get("column_info") or []:
        column_type = column["type"]

        details = [
            html.Strong(column["name"]),
            html.Span(
                type_names.get(column_type, column_type),
                className="column-type"
            ),
            html.Small(
                f"{column.get('unique', 0)} valores únicos · "
                f"{column.get('total_missing', 0)} vacíos"
            )
        ]

        # Estadísticas descriptivas (solo numéricas) y badge de
        # identificador. El badge es independiente de las estadísticas:
        # una columna de folios alfanuméricos puede ser identificador
        # sin tener estadísticas numéricas.
        statistics = column.get("statistics", {})
        is_identifier = bool(column.get("identifier"))

        # Columna numérica TODAVÍA SIN CAPTURAS: min = max = 0 implica
        # que TODOS los valores son 0 (la plantilla de la Herramienta
        # llegaba virgen). Badge discreto para que la gráfica de
        # barras iguales no se lea como un bug; cuando el jefe capture
        # datos reales el badge desaparece solo.
        es_plantilla_cero = (
            column_type == "numeric"
            and statistics.get("min") == 0
            and statistics.get("max") == 0
        )

        if statistics:
            identifier_badge = " · 🔑 ID" if is_identifier else ""

            details.append(
                html.Small(
                    f"Promedio {statistics.get('mean', '—')} · "
                    f"Mín {statistics.get('min', '—')} · "
                    f"Máx {statistics.get('max', '—')}"
                    f"{identifier_badge}",
                    className="column-stats"
                )
            )

        elif is_identifier:
            details.append(
                html.Small(
                    "🔑 Parece un identificador/folio (valores únicos "
                    "consecutivos)",
                    className="column-stats"
                )
            )

        if es_plantilla_cero:
            details.append(
                html.Small(
                    "⚠️ Plantilla sin capturas: todos los valores son 0",
                    className="column-stats column-plantilla"
                )
            )

        column_cards.append(
            html.Div(
                [
                    html.Div(
                        icons.get(column_type, "📄"),
                        className="column-icon"
                    ),
                    html.Div(details, className="column-details")
                ],
                className="column-card"
            )
        )

    columns_view = html.Div(
        [
            html.H2("Columnas detectadas", className="section-title"),
            html.Div(column_cards, className="columns-grid")
        ]
    )

    # ========================================================
    # OPCIONES DE COLUMNAS
    # ========================================================

    column_info = result.get("column_info") or []

    column_options = [
        {"label": str(column["name"]), "value": str(column["name"])}
        for column in column_info
    ]

    # Columnas numéricas (para dispersión / eje X).
    secondary_options = [
        {"label": str(column["name"]), "value": str(column["name"])}
        for column in column_info
        if column["type"] == "numeric"
    ]

    return UploadState(
        file_status=status,
        file_info=info,
        data_preview=preview,
        columns_section=columns_view,
        column_options=column_options,
        secondary_options=secondary_options,
        excel_data=dataframe_json,
        analysis=result,
        file_info_style=SHOWN_SECTION,
        data_preview_style=SHOWN_SECTION,
        columns_section_style=SHOWN_SECTION,
        chart_builder_style=SHOWN_SECTION,
        chart_result_style=SHOWN_SECTION,
        share_section_style=SHOWN_SECTION,
        file_name=filename,
        # Gráfica activa: None en un archivo NUEVO (la anterior deja de
        # ser válida) o la existente al reconstruir la vista.
        current_figure=figura,
        chart_figure=figura or {},
        chart_output_style=(
            SHOWN_SECTION if figura else HIDDEN_SECTION
        ),
        chart_placeholder_style=(
            HIDDEN_SECTION if figura else SHOWN_SECTION
        ),
        chart_params=params,
        intervalo_section_style=_estilo_intervalo(
            result, intervalo_visible
        ),
        rango_filas=rango if rango is not None else {
            "desde": None,
            "hasta": None,
            "filas": result.get("rows", len(dataframe)),
        },
        excel_full=dataframe_json,
        # Botón "Nuevo archivo" visible cuando hay archivo cargado
        clear_file_button_style={},
        # Mensaje de la gráfica: vacío en un archivo NUEVO (la última
        # generación ya no corresponde); se reconstituye vacío igual
        # que la gráfica activa.
        chart_message="",
        # Sin archivo no hay duplicado que avise.
        boveda_duplicado="",
    )


def _estilo_intervalo(result, intervalo_visible):
    """
    Visibilidad de la sección "Intervalo de filas": explícita cuando
    quien llama la fuerza (p. ej. acotar el rango no debe ocultar el
    control), automática por tamaño del archivo completo en otro caso.
    """

    if intervalo_visible is not None:
        return SHOWN_SECTION if intervalo_visible else HIDDEN_SECTION

    filas = (result or {}).get("rows", 0) or 0

    return (
        SHOWN_SECTION
        if filas > MIN_FILAS_PARA_INTERVALO
        else HIDDEN_SECTION
    )


# ============================================================
# RECONSTRUCCIÓN DEL ESTADO (persistencia del analizador)
# ============================================================

def estado_desde_stores(
    excel_data,
    analysis,
    filename,
    figura=None,
    params=None,
    rango=None,
    excel_full=None,
) -> UploadState:
    """
    Reconstruye el estado visual del analizador a partir de los stores
    RAÍZ (ver app.py): es lo que la navegación usa para repintar el
    analizador al volver a la vista SIN perder el archivo, la gráfica
    activa ni el intervalo de filas (los stores sobreviven a la
    navegación; la pantalla se repinta aquí, en el mismo callback).

    Con stores vacíos/ilegibles, degrada a un estado vacío (el analizador
    nace limpio: mismo resultado que re-entrar tras un login).

    `excel_full` es el contenido de `excel-full-store`. Si es el dict
    {"herramienta": True, ...} de un libro multi-hoja SIN tabla elegida,
    repinta el SELECTOR de tablas: así el usuario no pierde la pantalla
    de elección al ir a otra vista y volver (2026-11-29). Cuando ya hay
    una tabla cargada, `excel_full` es el JSON de esa tabla y este camino
    no aplica.
    """

    if isinstance(excel_full, dict) and excel_full.get("herramienta"):
        return estado_selector_hoja(
            excel_full.get("archivo") or filename or "libro.xlsx",
            excel_full.get("tablas") or [],
        )

    try:
        if not excel_data or not isinstance(analysis, dict):
            return empty_upload_state("")

        dataframe = pd.read_json(io.StringIO(excel_data), orient="split")

        restore_column_types(dataframe, analysis)
    except Exception as error:
        from config import logger

        logger.warning(
            "No se pudo reconstruir el analizador desde los stores: %s",
            error,
        )

        return empty_upload_state("")

    nombre = filename or "archivo.xlsx"
    desde, hasta = ((rango or {}).get("desde"), (rango or {}).get("hasta"))
    filas_total = (rango or {}).get("filas") or len(dataframe)

    if desde and hasta:
        detalle = (
            f" ({desde}–{hasta} de {filas_total} filas)"
        )
    else:
        detalle = ""

    status = html.Div(
        [
            html.Span("✓ ", className="success-icon"),
            html.Span(f"{nombre} sigue cargado en esta sesión{detalle}."),
        ],
        className="success-message",
    )

    return build_upload_state(
        dataframe,
        analysis,
        nombre,
        status=status,
        figura=figura,
        params=params,
        rango=rango,
        intervalo_visible=(
            True if filas_total > MIN_FILAS_PARA_INTERVALO else False
        ),
    )


def estado_desde_fila_archivo(archivo, mensaje_estado) -> UploadState:
    """
    Estado PRECARGADO desde una fila de la base de datos (un archivo
    compartido o un elemento "archivo" de la Bóveda): reconstruye el
    DataFrame y pinta el analizador ya montado.

    `mensaje_estado` es el texto del cuadro de estado (p. ej.
    "compartido por ..."). Si los datos vienen corruptos lanza
    ValueError; quien llama decide el degradado (ver callbacks/shared.py).
    """

    dataframe, analysis, nombre = deserializar_archivo_compartido(archivo)

    return build_upload_state(
        dataframe,
        analysis,
        nombre,
        status=mensaje_estado,
    )


# ============================================================
# ARCHIVOS COMPARTIDOS: RECONSTRUCCIÓN Y PRESENTACIÓN
# ============================================================

def autor_desde_archivo(archivo) -> str:
    """
    Texto del autor de un archivo compartido ("Nombre (correo)"), con
    degradación elegante si profiles no trae nombre o correo.
    """

    perfil = (archivo or {}).get("profiles")

    if isinstance(perfil, list):
        perfil = perfil[0] if perfil else {}

    perfil = perfil or {}

    nombre = (perfil.get("nombre") or "").strip()
    correo = (perfil.get("correo") or "").strip()

    if nombre and correo:
        return f"{nombre} ({correo})"

    return nombre or correo or "otro usuario"


def deserializar_archivo_compartido(archivo) -> tuple[pd.DataFrame, dict, str]:
    """
    Reconstruye (DataFrame, análisis, nombre) desde una fila de
    `shared_files`.

    `dataframe_json` y `analysis_json` pueden volver de PostgREST ya
    parseados (dict) o como texto (según cómo se insertaron): se aceptan
    ambos formatos. Restaura los tipos semánticos (fechas) con el
    análisis para que las gráficas temporales funcionen.

    Lanza ValueError si no hay datos utilizables; quien llama decide el
    mensaje para el usuario (ver analyzer_layout).
    """

    crudo = (archivo or {}).get("dataframe_json")

    if isinstance(crudo, str):
        dataframe = pd.read_json(io.StringIO(crudo), orient="split")
    elif isinstance(crudo, dict) and "data" in crudo:
        dataframe = pd.DataFrame(
            data=crudo.get("data"),
            index=crudo.get("index"),
            columns=crudo.get("columns"),
        )
    else:
        raise ValueError("El archivo compartido no trae datos utilizables.")

    analisis = (archivo or {}).get("analysis_json") or {}

    if isinstance(analisis, str):
        analisis = json.loads(analisis)

    if not isinstance(analisis, dict):
        raise ValueError("El análisis del archivo compartido no es válido.")

    restore_column_types(dataframe, analisis)

    nombre = (archivo or {}).get("nombre_archivo") or "archivo compartido"

    return dataframe, analisis, nombre
