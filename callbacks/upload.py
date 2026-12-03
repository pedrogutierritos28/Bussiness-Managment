"""
Callback de carga del archivo Excel: validación (extensión, tamaño,
archivo vacío), deduplicación de columnas, análisis y poblamiento de
todas las secciones dependientes del archivo.

La construcción de la UI de un archivo ya analizado vive en
components/analyzer_state.py (build_upload_state): la comparten este
callback y el analizador precargado al abrir un archivo compartido.
"""

import base64
import io
import os
from typing import Any

import pandas as pd
from dash import ALL, Input, Output, State, html, no_update, ctx
from dash.exceptions import PreventUpdate
from flask import session

from app_instance import app, analyzer
from components.analyzer_state import (
    HIDDEN_SECTION,
    SHOWN_SECTION,
    barra_duplicado,
    build_upload_state,
    empty_upload_state,
    estado_pendiente_duplicado,
    estado_selector_hoja,
    estilo_boton_cambiar_hoja,
    nombre_de_tabla,
)
from config import (
    ALLOWED_UPLOAD_EXTENSIONS,
    MAX_FILE_SIZE_BYTES,
    MAX_FILE_SIZE_MB,
    logger,
)
from core.helpers import user_facing_error
from core.security import require_session
from services import boveda
from services.excel_analyzer import ExcelAnalyzer
from services.hoja_herramienta import (
    MAX_FILAS_LECTURA,
    _extraer_de_matriz,
    detectar_tablas,
    extraer_tabla,
)


# ============================================================
# CONTEXTO DEL LIBRO MULTI-HOJA
# ============================================================

def _contexto_herramienta(herramienta, usuario, filas=None):
    """
    Contexto que se guarda junto al intervalo en `rango-filas-store`.

    La llave opcional `herramienta` conserva las tablas pre-extraídas del
    libro original: así "Cambiar de tabla" puede volver al selector sin
    volver a subir el archivo. El resto del contrato del store
    (desde/hasta/filas/usuario) se mantiene intacto.
    """

    return {
        "desde": None,
        "hasta": None,
        "filas": filas,
        "usuario": usuario,
        "herramienta": herramienta,
    }


# ============================================================
# AUTO-SAVE EN LA BÓVEDA
# ============================================================

def _guardar_archivo_en_boveda(dataframe_json, analysis, filename, user_id):
    """
    Best-effort: guarda el archivo recién subido en la Bóveda del
    usuario (tipos 'archivo'). NUNCA bloquea ni interrumpe el upload:
    cualquier fallo deja el registro en el log y el análisis continúa.

    Bajo pytest NO hace nada: la suite NO debe tocar la red (mismo
    patrón que services/chart_image.precalentar).
    """

    if os.environ.get("PYTEST_CURRENT_TEST"):
        return

    resultado = boveda.guardar_archivo(
        dataframe_json,
        analysis or {},
        filename or "archivo.xlsx",
        user_id,
    )

    if not resultado.get("success"):
        logger.warning(
            "No se pudo guardar %r en la Bóveda: %s",
            filename,
            resultado.get("error"),
        )


def _sellar_duplicado_o_guardar(estado, nombre, user_id):
    """
    Paso DE BÓVEDA compartido por process_excel y seleccionar_hoja: si
    el item con `nombre` ya existe en la Bóveda del usuario, pone la
    barra Sobreescribir/Cancelar y NO carga el archivo (pendiente);
    en otro caso guarda best-effort. Gated bajo pytest (sin red).

    Devuelve el estado FINAL (posiblemente articulado como pendiente).
    """

    duplicado = (
        None
        if os.environ.get("PYTEST_CURRENT_TEST")
        else boveda.buscar_archivo_por_nombre(user_id, nombre)
    )

    if duplicado:
        estado.boveda_duplicado = barra_duplicado(
            duplicado.get("nombre") or nombre
        )

        logger.info(
            "Auto-save omitido: %r ya está en la Bóveda del usuario; "
            "se omite insertar una copia (elección "
            "Sobreescribir/Cancelar).",
            nombre,
        )

        # El archivo duplicado NO se carga hasta "Sobreescribir": los
        # stores sí quedan sembrados (el resolver los necesita).
        return estado_pendiente_duplicado(estado)

    _guardar_archivo_en_boveda(
        estado.excel_data,
        estado.analysis,
        nombre,
        user_id,
    )

    return estado


def _tablas_del_libro(datos) -> tuple[list[dict], bool]:
    """
    Candidatas de un libro multi-hoja, CON sus DataFrames ya
    serializados (dataframe_json): el selector de la Fase 1 no vuelve a
    leer el archivo al elegir una hoja. Cada hoja se lee UNA sola vez
    (hasta 13 tablas x una re-lectura era demasiado lento).

    Devuelve (tablas, multi_hoja) donde `multi_hoja` = el libro trae
    MÁS de una hoja (decide si una ÚNICA tabla merece la extracción
    con nombre "archivo — etiqueta"; un archivo normal de una hoja no
    cambia su nombre). Ignora candidatas que ya no se puedan extraer;
    nunca lanza.
    """

    candidatas = detectar_tablas(datos)

    if not candidatas:
        return [], False

    try:
        libro = pd.ExcelFile(io.BytesIO(datos))
    except Exception:
        return [], False

    multi_hoja = len(libro.sheet_names) > 1

    cache: dict[str, Any] = {}

    tablas = []

    for candidata in candidatas:
        hoja = candidata["hoja"]

        try:
            if hoja not in cache:
                cache[hoja] = pd.read_excel(
                    libro,
                    sheet_name=hoja,
                    header=None,
                    nrows=MAX_FILAS_LECTURA,
                )

            dataframe = _extraer_de_matriz(cache[hoja], candidata)

            tabla = dict(candidata)

            # El conteo de la TARJETA refleja la tabla limpia (la
            # extracción ya cortó las columnas 100% vacías).
            tabla["columnas"] = len(dataframe.columns)

            tabla["dataframe_json"] = dataframe.to_json(
                orient="split",
                date_format="iso",
            )

            tablas.append(tabla)

        except Exception as error:
            logger.info(
                "Tabla %r de la hoja %r no se puede extraer: %s",
                candidata.get("etiqueta"),
                hoja,
                error,
            )

    return tablas, multi_hoja


# ============================================================
# CALLBACK 1
# CARGAR Y ANALIZAR EXCEL
# ============================================================

def _estado_sin_archivo(status):
    """
    Estado "sin archivo": todas las secciones dependientes ocultas.
    """

    return empty_upload_state(status).as_outputs()


@app.callback(
    Output("file-status", "children"),
    Output("file-info", "children"),
    Output("data-preview", "children"),
    Output("columns-section", "children"),
    Output("column-selector", "options"),
    Output("secondary-column-selector", "options"),
    Output("excel-data-store", "data"),
    Output("analysis-store", "data"),
    Output("file-info", "style"),
    Output("data-preview", "style"),
    Output("columns-section", "style"),
    Output("chart-builder-section", "style"),
    Output("chart-result-section", "style"),
    # Nuevos: la sección "Compartir" solo aparece con archivo cargado, y
    # el nombre se guarda para compartirlo (el callback de compartir no
    # debe adivinarlo desde la UI). Van AL FINAL para no alterar los
    # índices que ya usan los tests.
    Output("share-section", "style"),
    Output("current-file-store", "data"),
    # Reinicio de la gráfica al cargar otro archivo y visibilidad del
    # panel del reporte. Los cuatro outputs que también escribe
    # generate_chart llevan allow_duplicate=True (y por eso el callback
    # declara prevent_initial_call=True). Van AL FINAL para no alterar
    # los índices que ya usan los tests.
    Output("current-figure-store", "data", allow_duplicate=True),
    Output("chart-output", "figure", allow_duplicate=True),
    Output("chart-output", "style", allow_duplicate=True),
    Output("chart-placeholder", "style", allow_duplicate=True),
    Output("chart-params-store", "data", allow_duplicate=True),
    # Sección de intervalo de filas y campos NUEVOS del estado (20-22).
    # Los stores también los escriben aplicar_rango (callbacks/rango.py)
    # y abrir archivos (shared/bóveda), así que llevan
    # allow_duplicate=True.
    # NOTA: el antiguo Output "report-add-section.style" (posición 20)
    # se retiró con la sección (2026-11-05): el reporte se arma en la
    # vista "Reportes"; los índices 20-22 desplazaron.
    Output("interval-section", "style"),
    Output("rango-filas-store", "data", allow_duplicate=True),
    Output("excel-full-store", "data", allow_duplicate=True),
    Output("clear-file-button", "style", allow_duplicate=True),
    # Mensaje de la sección "Crear gráfica" (25º, AGREGADO AL FINAL):
    # un archivo nuevo invalida la última generación (el success
    # anterior ya no significa nada). El dueño original es
    # generate_chart; este callback lo comparte con allow_duplicate.
    Output("chart-message", "children", allow_duplicate=True),
    # Aviso de duplicado en la Bóveda (26º y ÚLTIMO del contrato): si el
    # archivo ya está guardado NO se auto-guarda una copia; aquí va la
    # barra con "Sobreescribir en Bóveda" / "Cancelar". El dueño de la
    # resolución es resolver_duplicado (callbacks/boveda.py), cuyo
    # callback comparte esta salida con allow_duplicate.
    Output("boveda-duplicado-section", "children", allow_duplicate=True),

    Input(
        "upload-excel",
        "contents"
    ),

    State(
        "upload-excel",
        "filename"
    ),
    prevent_initial_call=True,
)
def process_excel(contents, filename):

    require_session()

    if contents is None:
        # DISPARO FANTASMA del remonte de `upload-excel`: al abrir un
        # archivo desde la Bóveda o desde Compartidos, la MISMA oleada
        # de updates remonta el analizador y Dash re-dispara este
        # callback con contents=None; su respuesta llegaba a los pocos
        # ms DESPUÉS de la respuesta que monta el analizador cargado y
        # (con el estado vacío de abajo) BORRABA las secciones del
        # archivo recién abierto ("carga y se desaparece"). Misma
        # familia de guard anti-fantasma que authenticate/logout/
        # navigate (AGENTS.md, decisiones 3 y 9): sin contenido no hay
        # nada que procesar y NO se toca nada (no destructivo).
        raise PreventUpdate

    # ========================================================
    # VALIDAR EXTENSIÓN ANTES DE LEER EL ARCHIVO
    # ========================================================

    filename_lower = (filename or "").lower()

    if not filename_lower.endswith(ALLOWED_UPLOAD_EXTENSIONS):

        return _estado_sin_archivo(
            html.Div(
                "❌ Formato no soportado. Solo se aceptan archivos "
                f"{' o '.join(ALLOWED_UPLOAD_EXTENSIONS)}.",
                className="error-message"
            )
        )

    try:

        # ====================================================
        # DECODIFICAR
        # ====================================================

        content_type, content_string = contents.split(",")

        decoded = base64.b64decode(
            content_string
        )

        # ====================================================
        # VALIDAR TAMAÑO (defensa adicional al límite del
        # componente dcc.Upload, que solo se aplica en el cliente)
        # ====================================================

        if len(decoded) > MAX_FILE_SIZE_BYTES:

            return _estado_sin_archivo(
                html.Div(
                    f"❌ El archivo supera el límite de "
                    f"{MAX_FILE_SIZE_MB} MB permitido.",
                    className="error-message"
                )
            )

        file_buffer = io.BytesIO(
            decoded
        )

        # ====================================================
        # ESCENARIO MULTI-HOJA (la "Herramienta" del jefe)
        # ====================================================
        # Un libro multi-hoja con VARIAS tablas legibles NO es un
        # dataset: es una APLICACIÓN. En vez de leer la hoja 1 (que
        # puede ser el menú), se ofertan las tablas detectadas en
        # tarjetas y el usuario elige. El contenido completo queda en
        # excel-full-store (dict "herramienta") y NO se guarda nada en
        # la Bóveda hasta elegir una tabla.

        try:
            tablas, multi_hoja = _tablas_del_libro(decoded)
        except Exception as error:
            logger.info(
                "Detección de tablas falló en %r: %s",
                filename,
                error,
            )

            tablas = []
            multi_hoja = False

        if len(tablas) > 1:
            # Selector: el usuario elige la tabla a analizar. El libro
            # queda también en el contexto del rango: después de elegir
            # se conserva ahí para permitir "Cambiar de tabla".
            estado = estado_selector_hoja(filename, tablas)

            estado.rango_filas = _contexto_herramienta(
                estado.excel_full,
                session.get("user_id"),
            )

            logger.info(
                "Libro multi-tabla %r: %d tablas ofertadas en "
                "el selector.",
                filename,
                len(tablas),
            )

            return tuple(estado.as_outputs())

        # ====================================================
        # LEER EXCEL
        # ====================================================

        dataframe = None

        nombre = filename

        if len(tablas) == 1 and multi_hoja:
            # UNA sola tabla detectable en un MULTI-HOJA: es la tabla
            # real del libro (las demás hojas son menús/dashboards sin
            # tabla); se extrae limpio y el nombre guarda la etiqueta
            # de la hoja. Un archivo normal de UNA hoja NO entra aquí
            # (su nombre no cambia). Si la extracción falla, degrada a
            # la lectura normal de siempre.
            try:
                dataframe = extraer_tabla(decoded, tablas[0])

                nombre = nombre_de_tabla(filename, tablas[0])
            except Exception:
                dataframe = None

        if dataframe is None:
            dataframe = pd.read_excel(
                file_buffer
            )

        # ====================================================
        # NORMALIZAR COLUMNAS DUPLICADAS
        # ====================================================
        # Un Excel con dos encabezados iguales rompería la detección de
        # tipos y la generación de gráficas más adelante, ya que
        # dataframe["columna"] devolvería un DataFrame en vez de una
        # Serie. Se renombran para que cada columna sea única.

        dataframe = ExcelAnalyzer.deduplicate_columns(dataframe)

        # ====================================================
        # ARCHIVO SIN FILAS DE DATOS
        # ====================================================
        # Un Excel con solo encabezados (o completamente vacío) no
        # tiene sentido analizar ni graficar; se avisa explícitamente
        # en vez de dejar que fallen las secciones dependientes.

        if dataframe.shape[0] == 0:

            return _estado_sin_archivo(
                html.Div(
                    [
                        html.Span("⚠️ ", className="warning-icon"),
                        html.Span(
                            f"{filename} no contiene filas de datos "
                            "para analizar (solo encabezados)."
                        )
                    ],
                    className="warning-message"
                )
            )

        # ====================================================
        # ANALIZAR
        # ====================================================

        result = analyzer.analyze(
            dataframe
        )

        # ====================================================
        # ESTADO COMPLETO DE LA UI
        # ====================================================
        # Misma función que usa el analizador reconstruido (navegación)
        # y los archivos precargados: una sola fuente para tarjetas,
        # vista previa, columnas y opciones.

        estado = build_upload_state(
            dataframe,
            result,
            nombre
        )

        # Sella el dueño del estado en `rango-filas-store`: la
        # navegación descarta datos de una sesión previa distinta
        # (anti-fuga entre logins en la misma pestaña).
        if isinstance(estado.rango_filas, dict):
            estado.rango_filas["usuario"] = session.get("user_id")

        # ====================================================
        # BÓVEDA: AUTO-SAVE O AVISO DE DUPLICADO
        # ====================================================
        # Si el usuario YA tiene guardado un item con el mismo nombre,
        # NO se inserta una copia: se abre la barra y él decide
        # (Sobreescribir / Cancelar, resolver_duplicado en
        # callbacks/boveda.py). La consulta a la Bóveda está gated bajo
        # pytest (la suite NO toca red). Compartido con
        # seleccionar_hoja (la tabla elegida de un multi-hoja).

        estado = _sellar_duplicado_o_guardar(
            estado,
            nombre,
            session.get("user_id"),
        )

        outputs = estado.as_outputs()
        return tuple(outputs)

    except Exception as error:

        return _estado_sin_archivo(
            user_facing_error(
                f"Error al procesar el archivo '{filename}'",
                error
            )
        )


# ============================================================
# CALLBACK EXTRA
# LIMPIAR ARCHIVO (botón "Nuevo archivo")
# ============================================================

def estado_limpio_analizador():
    """
    Tupla EXACTA que resetea el analizador completo (28 Outputs, mismo
    orden que el decorador de clear_file). La usan clear_file
    (botón "🗑️ Nuevo archivo") y la barra de duplicado al CANCELAR
    (callbacks/boveda.py::resolver_duplicado_puro) — el usuario pedía
    que Cancelar no deje el archivo cargado ni guarde nada.
    """

    return (
        "", "", "", "", [], [],  # status, info, preview, columns, opts, sec_opts
        None, None,  # excel_data, analysis
        HIDDEN_SECTION, HIDDEN_SECTION, HIDDEN_SECTION, HIDDEN_SECTION, HIDDEN_SECTION,  # 5 section styles
        HIDDEN_SECTION,  # share_section_style
        None,  # current_file_store
        None, {}, HIDDEN_SECTION, SHOWN_SECTION, None,  # figure reset
        HIDDEN_SECTION,  # interval_section_style
        None,  # rango_filas_store
        None,  # excel_full_store
        {"display": "none"},  # clear_file_button hidden
        "",  # boveda-duplicado-section: la barra desaparece con el archivo
        [], True, True  # chart-type-selector options=[], disabled=True, generate disabled=True
    )


@app.callback(
    Output("file-status", "children", allow_duplicate=True),
    Output("file-info", "children", allow_duplicate=True),
    Output("data-preview", "children", allow_duplicate=True),
    Output("columns-section", "children", allow_duplicate=True),
    Output("column-selector", "options", allow_duplicate=True),
    Output("secondary-column-selector", "options", allow_duplicate=True),
    Output("excel-data-store", "data", allow_duplicate=True),
    Output("analysis-store", "data", allow_duplicate=True),
    Output("file-info", "style", allow_duplicate=True),
    Output("data-preview", "style", allow_duplicate=True),
    Output("columns-section", "style", allow_duplicate=True),
    Output("chart-builder-section", "style", allow_duplicate=True),
    Output("chart-result-section", "style", allow_duplicate=True),
    Output("share-section", "style", allow_duplicate=True),
    Output("current-file-store", "data", allow_duplicate=True),
    Output("current-figure-store", "data", allow_duplicate=True),
    Output("chart-output", "figure", allow_duplicate=True),
    Output("chart-output", "style", allow_duplicate=True),
    Output("chart-placeholder", "style", allow_duplicate=True),
    Output("chart-params-store", "data", allow_duplicate=True),
    Output("interval-section", "style", allow_duplicate=True),
    Output("rango-filas-store", "data", allow_duplicate=True),
    Output("excel-full-store", "data", allow_duplicate=True),
    Output("clear-file-button", "style", allow_duplicate=True),
    # La barra de duplicado también muere con "Nuevo archivo" (28º,
    # AGREGADO AL FINAL): la subida inicia limpia.
    Output("boveda-duplicado-section", "children", allow_duplicate=True),
    Output("chart-type-selector", "options", allow_duplicate=True),
    Output("chart-type-selector", "disabled", allow_duplicate=True),
    Output("generate-chart", "disabled", allow_duplicate=True),
    Input("clear-file-button", "n_clicks"),
    prevent_initial_call=True,
)
def clear_file(n_clicks):
    """
    Limpia todo el estado del analizador: vuelve a pantalla vacía.
    """
    if not n_clicks:
        raise PreventUpdate

    # Estado vacío + botón "Nuevo archivo" oculto + controles de
    # gráfica reseteados (compartido con "Cancelar" del duplicado).
    return estado_limpio_analizador()
# ============================================================
# CALLBACK 3
# SELECCIONAR TABLA DEL LIBRO MULTI-HOJA
# ============================================================

@app.callback(
    Output("file-status", "children", allow_duplicate=True),
    Output("file-info", "children", allow_duplicate=True),
    Output("data-preview", "children", allow_duplicate=True),
    Output("columns-section", "children", allow_duplicate=True),
    Output("column-selector", "options", allow_duplicate=True),
    Output("secondary-column-selector", "options", allow_duplicate=True),
    Output("excel-data-store", "data", allow_duplicate=True),
    Output("analysis-store", "data", allow_duplicate=True),
    Output("file-info", "style", allow_duplicate=True),
    Output("data-preview", "style", allow_duplicate=True),
    Output("columns-section", "style", allow_duplicate=True),
    Output("chart-builder-section", "style", allow_duplicate=True),
    Output("chart-result-section", "style", allow_duplicate=True),
    Output("share-section", "style", allow_duplicate=True),
    Output("current-file-store", "data", allow_duplicate=True),
    Output("current-figure-store", "data", allow_duplicate=True),
    Output("chart-output", "figure", allow_duplicate=True),
    Output("chart-output", "style", allow_duplicate=True),
    Output("chart-placeholder", "style", allow_duplicate=True),
    Output("chart-params-store", "data", allow_duplicate=True),
    Output("interval-section", "style", allow_duplicate=True),
    Output("rango-filas-store", "data", allow_duplicate=True),
    Output("excel-full-store", "data", allow_duplicate=True),
    Output("clear-file-button", "style", allow_duplicate=True),
    Output("chart-message", "children", allow_duplicate=True),
    Output("boveda-duplicado-section", "children", allow_duplicate=True),

    Input({"type": "hoja-card", "index": ALL}, "n_clicks"),

    State("excel-full-store", "data"),
    prevent_initial_call=True,
)
def seleccionar_hoja(disparos, herramienta):
    """
    Analiza la tabla elegida en el selector de un libro multi-hoja (la
    "Herramienta" del jefe): replica EXACTAMENTE el contrato de 26
    Outputs de process_excel (el final del flujo es el MISMO: análisis,
    sellado de rango y auto-save/duplicado de Bóveda con el nombre
    "archivo — etiqueta").

    El contenido del libro viaja pre-extraído en excel-full-store
    (dict {"herramienta": True, ...}): elegir una tabla NO re-lee el
    archivo. Después, ese dict se conserva en
    `rango-filas-store["herramienta"]` para "Cambiar de tabla".
    """

    require_session()

    # Solo actúa ante un clic REAL sobre una tarjeta del selector:
    # remontarlas (n_clicks=0) re-dispara el callback (misma familia
    # de guard anti-fantasma que authenticate/navigate/aplicar_rango).
    if not any(disparos or []):
        raise PreventUpdate

    if not isinstance(herramienta, dict) or not herramienta.get(
        "herramienta"
    ):
        raise PreventUpdate

    # El índice vive en el id de patrón de la tarjeta disparada.
    identidad = ctx.triggered_id

    if not isinstance(identidad, dict) or identidad.get(
        "type"
    ) != "hoja-card":
        raise PreventUpdate

    indice = identidad.get("index")

    tablas = herramienta.get("tablas") or []

    try:
        indice = int(indice)

        tabla = tablas[indice]
    except (ValueError, TypeError, IndexError):
        raise PreventUpdate

    try:
        dataframe = pd.read_json(
            io.StringIO(tabla["dataframe_json"]),
            orient="split",
        )
    except Exception as error:
        return _estado_sin_archivo(
            user_facing_error(
                "Error al abrir la tabla seleccionada",
                error,
            )
        )

    nombre = nombre_de_tabla(herramienta.get("archivo"), tabla)

    try:
        result = analyzer.analyze(dataframe)

        estado = build_upload_state(dataframe, result, nombre)

        if isinstance(estado.rango_filas, dict):
            estado.rango_filas["usuario"] = session.get("user_id")
            # El JSON completo de la tabla elegida pasa a
            # `excel-full-store`; el LIBRO original sobrevive aquí para
            # poder cambiar de tabla sin volver a subirlo (2026-11-30).
            estado.rango_filas["herramienta"] = herramienta

        estado = _sellar_duplicado_o_guardar(
            estado,
            nombre,
            session.get("user_id"),
        )

        return tuple(estado.as_outputs())

    except Exception as error:
        return _estado_sin_archivo(
            user_facing_error(
                f"Error al analizar la tabla '{nombre}'",
                error,
            )
        )


# ============================================================
# CAMBIAR DE TABLA SIN VOLVER A SUBIR EL LIBRO
# ============================================================

def _selector_desde_rango(rango, usuario):
    """
    Reconstruye el selector desde el libro conservado en el contexto del
    analizador. Devuelve None si no hay libro o si pertenece a otra
    sesión; el callback traduce ese caso a PreventUpdate (no destructivo).
    """

    if not isinstance(rango, dict):
        return None

    herramienta = rango.get("herramienta")

    if not isinstance(herramienta, dict) or not herramienta.get(
        "herramienta"
    ):
        return None

    dueño = rango.get("usuario")

    if dueño and usuario and dueño != usuario:
        return None

    estado = estado_selector_hoja(
        herramienta.get("archivo") or "libro.xlsx",
        herramienta.get("tablas") or [],
    )

    estado.rango_filas = _contexto_herramienta(herramienta, usuario)

    return estado


@app.callback(
    Output("file-status", "children", allow_duplicate=True),
    Output("file-info", "children", allow_duplicate=True),
    Output("data-preview", "children", allow_duplicate=True),
    Output("columns-section", "children", allow_duplicate=True),
    Output("column-selector", "options", allow_duplicate=True),
    Output("secondary-column-selector", "options", allow_duplicate=True),
    Output("excel-data-store", "data", allow_duplicate=True),
    Output("analysis-store", "data", allow_duplicate=True),
    Output("file-info", "style", allow_duplicate=True),
    Output("data-preview", "style", allow_duplicate=True),
    Output("columns-section", "style", allow_duplicate=True),
    Output("chart-builder-section", "style", allow_duplicate=True),
    Output("chart-result-section", "style", allow_duplicate=True),
    Output("share-section", "style", allow_duplicate=True),
    Output("current-file-store", "data", allow_duplicate=True),
    Output("current-figure-store", "data", allow_duplicate=True),
    Output("chart-output", "figure", allow_duplicate=True),
    Output("chart-output", "style", allow_duplicate=True),
    Output("chart-placeholder", "style", allow_duplicate=True),
    Output("chart-params-store", "data", allow_duplicate=True),
    Output("interval-section", "style", allow_duplicate=True),
    Output("rango-filas-store", "data", allow_duplicate=True),
    Output("excel-full-store", "data", allow_duplicate=True),
    Output("clear-file-button", "style", allow_duplicate=True),
    Output("chart-message", "children", allow_duplicate=True),
    Output("boveda-duplicado-section", "children", allow_duplicate=True),
    Input("change-sheet-button", "n_clicks"),
    State("rango-filas-store", "data"),
    prevent_initial_call=True,
)
def cambiar_hoja(n_clicks, rango):
    """Vuelve a las tarjetas del libro ya cargado, sin re-leer el Excel."""

    require_session()

    if not n_clicks:
        raise PreventUpdate

    estado = _selector_desde_rango(rango, session.get("user_id"))

    if estado is None:
        raise PreventUpdate

    return tuple(estado.as_outputs())


@app.callback(
    Output("change-sheet-button", "style"),
    Input("rango-filas-store", "data"),
    Input("file-info", "style"),
    prevent_initial_call=True,
)
def actualizar_boton_cambiar_hoja(rango, file_info_style):
    """Muestra el botón solo con una tabla multi-hoja realmente cargada."""

    require_session()

    return estilo_boton_cambiar_hoja(rango, file_info_style)
