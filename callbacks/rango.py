"""
Callback del INTERVALO DE FILAS en el analizador.

Cuando el archivo completo excede MIN_FILAS_PARA_INTERVALO
(config.py), la sección "Intervalo de filas" permite acotar el análisis
a un subrango (desde/hasta fila, 1-based e inclusivo) o volver al rango
completo. El rango afecta a TODO el análisis: al aplicarlo se
reconstruye la UI con el DataFrame recortado y un análisis NUEVO, de
modo que vista previa, estadísticas, gráficas y exportaciones siempre
describen el mismo subconjunto.

Seguridad de los datos: el recorte NUNCA destruye el original. El JSON
completo vive en el store raíz `excel-full-store` (lo escribe
process_excel) y `excel-data-store` pasa a contener el subconjunto; el
store `rango-filas-store` guarda {"desde", "hasta", "filas", "usuario"}
para que la navegación y demás callbacks sepan del contexto. Si el
archivo vino de un libro multi-hoja, conserva además la llave opcional
"herramienta" con el libro original para "Cambiar de tabla".

Validación en SERVIDOR: enteros 1 <= desde <= hasta <= total; lo que
manda el navegador no se confía. Un intervalo inválido se rechaza con
un warning y NO toca ningún store.

Los 26 Outputs replican la lista completa de `process_excel`
(callbacks/upload.py) con allow_duplicate=True — es el mismo contrato
de escritura (estado del analizador), disparado por los botones
"Aplicar intervalo" / "Rango completo". Los tests usan índices fijos de
esa lista; el orden NO se reordena. Índices del final:
`clear-file-button.style` es el 23º, `chart-message.children` (aviso de
regenerar la gráfica) es el 24º y `boveda-duplicado-section.children`
(aviso de duplicado, SIEMPRE no_update aquí) es el 25º y último.
"""

import io

import pandas as pd
from dash import Input, Output, State, ctx, html, no_update
from dash.exceptions import PreventUpdate
from flask import session

from app_instance import analyzer
from app_instance import app
from components.analyzer_state import (
    build_upload_state,
    empty_upload_state,
)
from config import logger
from core.helpers import restore_column_types
from core.security import require_session
from services.excel_analyzer import ExcelAnalyzer


def _mensaje(texto, clase):
    return html.Div(texto, className=clase)


def _mensaje_exito(texto):
    return _mensaje(
        [html.Span("✓ ", className="success-icon"), html.Span(texto)],
        "success-message",
    )


def _recortar(dataframe, desde, hasta):
    """
    Sub-DataFrame del rango (1-based, inclusivo). Con rango completo
    (desde/hasta None) devuelve el dataframe sin cambios.
    """

    if not desde or not hasta:
        return dataframe

    return dataframe.iloc[int(desde) - 1:int(hasta)].copy()


def _estado_recortado(
    full_json, filename, desde, hasta, mensaje, usuario=None,
    herramienta=None,
):
    """
    Lee el JSON COMPLETO, lo recorta al rango, re-analiza y construye
    el estado completo de la UI sobre el subconjunto. La gráfica activa
    y sus parámetros quedaron obsoletos (describían otra porción de
    datos), así que se descartan igual que en un upload nuevo.
    """

    dataframe = pd.read_json(io.StringIO(full_json), orient="split")

    dataframe = ExcelAnalyzer.deduplicate_columns(dataframe)

    subconjunto = _recortar(dataframe, desde, hasta)

    result = analyzer.analyze(subconjunto)

    estado = build_upload_state(
        subconjunto,
        result,
        filename or "archivo.xlsx",
        status=mensaje,
        # El rango aplicado NO debe ocultar la sección: el control
        # siempre queda dispuesto para ampliar el rango.
        intervalo_visible=True,
        rango={
            "desde": int(desde) if desde else None,
            "hasta": int(hasta) if hasta else None,
            "filas": len(dataframe),
            "usuario": usuario,
            # Si la tabla vino de un libro multi-hoja, el libro original
            # sobrevive al recorte para "Cambiar de tabla" (2026-11-30).
            **({"herramienta": herramienta} if herramienta else {}),
        },
    )

    # El archivo COMPLETO no cambia con el rango: no se reescribe.
    estado.excel_full = no_update

    # El intervalo tampoco toca la barra del duplicado de la Bóveda
    # (el archivo activo es el mismo; no se repinta).
    estado.boveda_duplicado = no_update

    # La gráfica activa se descartó (describía otra porción de los
    # datos): se reemplaza el "✓ generada correctamente" anterior por
    # un aviso de que hay que regenerar sobre el nuevo subconjunto.
    estado.chart_message = html.Div(
        "✂️ El intervalo cambió los datos activos: pulsa «Generar "
        "gráfica» para recalcularla sobre las filas "
        f"{int(desde) if desde else 1}–"
        f"{int(hasta) if hasta else '…'}.",
        className="warning-message",
    )

    return estado.as_outputs()


def _solo_mensaje(texto, clase="warning-message"):
    """
    Respuesta de rechazo: mensaje (índice 0) y no_update en los demás
    Outputs (26 en total, coincidiendo con el contrato de process_excel,
    cuyo último output es boveda-duplicado-section).
    """

    return (_mensaje(texto, clase), *(no_update,) * 25)


def aplicar_rango(
    full_json, filename, desde, hasta, completo=False, usuario=None,
    herramienta=None,
):
    """
    Lógica pura del intervalo (invocable en tests sin runtime de Dash).

    Devuelve el tuple completo de 26 Outputs (el mismo contrato que
    process_excel en callbacks/upload.py).
    """

    if not full_json:
        return empty_upload_state(
            html.Div(
                "⚠️ Primero carga un archivo Excel para definir un "
                "intervalo de filas.",
                className="warning-message",
            )
        ).as_outputs()

    # "Rango completo" reconstruye TODO el archivo aunque los inputs
    # traigan valores (el botón los ignora).
    if completo:
        desde = hasta = None
    else:
        try:
            desde = (
                int(str(desde))
                if desde is not None and str(desde).strip() != ""
                else None
            )
            hasta = (
                int(str(hasta))
                if hasta is not None and str(hasta).strip() != ""
                else None
            )
        except (TypeError, ValueError):
            return _solo_mensaje(
                "⚠️ Los valores del intervalo deben ser números enteros "
                "(número de fila)."
            )

        if bool(desde) != bool(hasta):
            return _solo_mensaje(
                "⚠️ Completa AMBOS campos (desde y hasta) o pulsa "
                "«Rango completo»."
            )

        if desde is not None:
            try:
                dataframe = pd.read_json(
                    io.StringIO(full_json), orient="split"
                )
            except Exception as error:
                logger.warning(
                    "No se pudo leer el archivo completo para el "
                    "intervalo: %s",
                    error,
                )
                return _solo_mensaje(
                    html.Div(
                        "❌ No se pudo leer el archivo para aplicar el "
                        "intervalo. Vuelve a subir el archivo e "
                        "inténtalo de nuevo.",
                        className="error-message",
                    )
                )

            total = len(dataframe)

            if not (1 <= desde <= hasta <= total):
                return _solo_mensaje(
                    f"⚠️ Intervalo inválido: el archivo tiene {total} "
                    f"filas (1 a {total}), con «desde» ≤ «hasta»."
                )

    detalle = (
        f"Analizando las filas {desde}–{hasta} de "
        f"{filename or 'el archivo'}; el resto del análisis usa "
        "solamente ese rango."
        if desde
        else (
            "Rango completo restaurado: todos los datos del archivo "
            "vuelven a estar activos."
        )
    )

    return _estado_recortado(
        full_json,
        filename,
        desde,
        hasta,
        _mensaje_exito(detalle),
        usuario=usuario,
        herramienta=herramienta,
    )


# ============================================================
# CALLBACK: APLICAR INTERVALO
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
    # Mensaje de la gráfica (25º, AGREGADO AL FINAL, mismo contrato que
    # process_excel): al aplicar el intervalo la gráfica activa se
    # descarta, y aquí se advierte al usuario que pulse «Generar
    # gráfica» (el "✓ generada correctamente" anterior ya no vale).
    Output("chart-message", "children", allow_duplicate=True),
    # Aviso de duplicado en la Bóveda (26º y ÚLTIMO, mismo contrato que
    # process_excel): el intervalo NO toca la barra del duplicado (el
    # archivo activo es el mismo), así que SIEMPRE va no_update aquí.
    Output("boveda-duplicado-section", "children", allow_duplicate=True),

    Input("rango-aplicar", "n_clicks"),
    Input("rango-reset", "n_clicks"),
    State("rango-desde", "value"),
    State("rango-hasta", "value"),
    State("excel-full-store", "data"),
    State("current-file-store", "data"),
    State("rango-filas-store", "data"),
    prevent_initial_call=True,
)
def aplicar_rango_callback(_aplicar, _reset, desde, hasta, full_json, filename, rango_actual):
    require_session()

    # ========================================================
    # GUARD ANTI-DISPARO FANTASMA
    # ========================================================
    # Al montarse el analizador, los botones rango-aplicar/rango-reset
    # nacen con n_clicks=0 y Dash dispara ESTE callback una vez sin un
    # clic real (decisión 17 / punto 9 de AGENTS.md). Solo se actúa
    # ante un clic efectivo en cualquiera de los dos botones.
    if not _aplicar and not _reset:
        raise PreventUpdate

    # Validar que haya datos del archivo cargado
    if full_json is None:
        return _solo_mensaje(
            "⚠️ No se encontró el archivo para aplicar el rango. "
            "Vuelve a cargar el archivo."
        )

    return aplicar_rango(
        full_json,
        filename,
        desde,
        hasta,
        completo=ctx.triggered_id == "rango-reset",
        usuario=session.get("user_id"),
        herramienta=(rango_actual or {}).get("herramienta"),
    )


# ============================================================
# ESPEJO: ENCABEZADO PLEGABLE DEL INTERVALO (2026-12-08)
# ============================================================
# El rótulo "Filas 100–500 de 2,400" y el despliegue viven en el
# encabezado de `html.Details`, que NO es parte del contrato de 26
# Outputs de aplicar_rango. Este callback espejo observa el store (el
# mismo patrón que los toasts): no agrega Outputs a ningún contrato ni
# toca la visibilidad de la sección (`interval-section.style` sigue
# siendo del contrato). Al remontar la vista no se dispara: el layout
# ya nace con el `open`/rótulo correctos a partir del estado.

@app.callback(
    Output("intervalo-detalle", "open"),
    Output("intervalo-resumen-estado", "children"),
    Input("rango-filas-store", "data"),
    prevent_initial_call=True,
)
def actualizar_encabezado_intervalo(rango):
    require_session()

    rango = rango or {}
    desde, hasta = rango.get("desde"), rango.get("hasta")

    if not (desde and hasta):
        return False, ""

    filas = rango.get("filas")

    if filas:
        return True, f"Filas {desde}–{hasta} de {filas}"

    return True, f"Filas {desde}–{hasta}"
