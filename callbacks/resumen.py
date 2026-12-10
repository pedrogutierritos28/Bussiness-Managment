"""
Callbacks de la pestaña "Resumen por" (2026-12-07).

Tres pasos:

1. `actualizar_controles_resumen` (espejo): al cambiar el análisis
   rellena las opciones de dimensión/medida y LIMPIA el resultado
   anterior (un resumen del archivo previo no debe quedar visible).
2. `generar_resumen`: reconstruye el DataFrame, agrega con
   services/resumen_por.py y pinta tabla + barras. Un error de
   parámetros es NO destructivo (solo el mensaje cambia).
3. `guardar_resumen_boveda`: dos pasos que reutilizan el MISMO guardado
   de la gráfica del analizador (`_guardar_grafica_puro`), para que el
   ranking por cliente/mes pueda entrar al reporte desde la Bóveda.
"""

import io

import pandas as pd
from dash import Input, Output, State, ctx, html, no_update
from dash.exceptions import PreventUpdate
from flask import session

from app_instance import app
from callbacks.boveda import _guardar_grafica_puro
from components.resumen_por import tabla_resumen
from core.helpers import restore_column_types, user_facing_error
from core.security import require_session
from services.resumen_por import (
    agregar,
    figura_resumen,
    opciones_dimension,
    opciones_medida,
)


def _aviso(texto):
    return html.Div(texto, className="warning-message")


def _exito(texto):
    return html.Div(texto, className="info-message")


# ============================================================
# CALLBACK ESPEJO: CONTROLES Y LIMPIEZA
# ============================================================

@app.callback(
    Output("resumen-dimension", "options"),
    Output("resumen-medida", "options"),
    Output("resumen-dimension", "value"),
    Output("resumen-medida", "value"),
    Output("resumen-tabla", "children", allow_duplicate=True),
    Output("resumen-grafica", "figure", allow_duplicate=True),
    Output("resumen-grafica", "style", allow_duplicate=True),
    Output("resumen-guardar", "style", allow_duplicate=True),
    Output("resumen-figura-store", "data", allow_duplicate=True),
    Input("analysis-store", "data"),
    prevent_initial_call=True,
)
def actualizar_controles_resumen(analysis):
    require_session()

    oculto = {"display": "none"}

    return (
        opciones_dimension(analysis),
        opciones_medida(analysis),
        None,
        None,
        [],
        {},
        oculto,
        oculto,
        None,
    )


# ============================================================
# CALCULAR EL RESUMEN
# ============================================================

@app.callback(
    Output("resumen-message", "children"),
    Output("resumen-tabla", "children", allow_duplicate=True),
    Output("resumen-grafica", "figure", allow_duplicate=True),
    Output("resumen-grafica", "style", allow_duplicate=True),
    Output("resumen-guardar", "style", allow_duplicate=True),
    Output("resumen-figura-store", "data", allow_duplicate=True),
    Input("resumen-generar", "n_clicks"),
    State("resumen-dimension", "value"),
    State("resumen-medida", "value"),
    State("resumen-agregacion", "value"),
    State("excel-data-store", "data"),
    State("analysis-store", "data"),
    State("current-file-store", "data"),
    prevent_initial_call=True,
)
def generar_resumen(
    n_clicks,
    dimension,
    medida,
    agregacion,
    dataframe_json,
    analysis,
    filename,
):
    require_session()

    # El botón nace con n_clicks=0 al remontarse la vista.
    if not n_clicks:
        raise PreventUpdate

    if not dataframe_json:
        return _aviso("⚠️ Primero carga un archivo."), *(
            no_update,
        ) * 5

    if not dimension:
        return _aviso("⚠️ Elige por cuál columna agrupar."), *(
            no_update,
        ) * 5

    if not medida:
        return _aviso("⚠️ Elige qué medida totalizar."), *(
            no_update,
        ) * 5

    try:
        dataframe = pd.read_json(
            io.StringIO(dataframe_json),
            orient="split",
        )

        restore_column_types(dataframe, analysis)

    except Exception as error:
        return (
            html.Div(
                user_facing_error(
                    "No se pudo leer el archivo cargado",
                    error,
                ),
                className="error-message",
            ),
            *(no_update,) * 5,
        )

    try:
        resultado = agregar(
            dataframe,
            dimension,
            medida,
            agregacion or "suma",
        )

        figura = figura_resumen(resultado)

    except ValueError as error:
        # Parámetros que no aplican al archivo: aviso NO destructivo.
        return _aviso(f"⚠️ {error}"), *(no_update,) * 5

    except Exception as error:
        return (
            html.Div(
                user_facing_error(
                    "No se pudo calcular el resumen",
                    error,
                ),
                className="error-message",
            ),
            *(no_update,) * 5,
        )

    if figura is None:
        return (
            _aviso("⚠️ No hay datos para mostrar con esos criterios."),
            *(no_update,) * 5,
        )

    filas = resultado["filas"]
    primera = filas[0]

    payload = {
        "figura": figura.to_plotly_json(),
        "params": {
            "tipo": "bar",
            "columna": dimension,
            "secundaria": None,
            "periodo": None,
            "nbins": None,
            "filtros": "",
            "descripcion": (
                f"{resultado['etiqueta']} de "
                f"{resultado['medida_etiqueta']} por {dimension}"
            ),
            "comentario": (
                f"{resultado['categorias']} categorías de «{dimension}». "
                f"La mayor es «{primera['dimension']}» con "
                f"{primera['valor']:,.2f}."
            ),
            "encabezado": "",
            "archivo": filename or "",
        },
        "archivo": filename or "",
    }

    mensaje = _exito(
        f"✓ {resultado['etiqueta']} de "
        f"{resultado['medida_etiqueta']} por «{dimension}»: "
        f"{resultado['categorias']} categorías. "
        f"La mayor es «{primera['dimension']}»."
    )

    return (
        mensaje,
        tabla_resumen(resultado),
        figura,
        {"width": "100%", "height": "420px"},
        {},
        payload,
    )


# ============================================================
# GUARDAR EL RESUMEN EN LA BÓVEDA (dos pasos)
# ============================================================

@app.callback(
    Output("resumen-guardar-confirmar", "style"),
    Output("resumen-boveda-message", "children"),
    Input("resumen-guardar", "n_clicks"),
    Input("resumen-guardar-confirmar", "n_clicks"),
    State("resumen-figura-store", "data"),
    prevent_initial_call=True,
)
def guardar_resumen_boveda(_guardar, _confirmar, datos):
    require_session()

    disparo = ctx.triggered_id

    # Guard anti-fantasma: ambos botones nacen con n_clicks=0.
    if (
        (disparo == "resumen-guardar" and not _guardar)
        or (
            disparo == "resumen-guardar-confirmar"
            and not _confirmar
        )
        or disparo not in ("resumen-guardar", "resumen-guardar-confirmar")
    ):
        raise PreventUpdate

    if not datos or not datos.get("figura"):
        raise PreventUpdate

    estilo, mensaje = _guardar_grafica_puro(
        datos.get("figura"),
        datos.get("params"),
        datos.get("archivo"),
        session.get("user_id"),
        confirmado=disparo == "resumen-guardar-confirmar",
    )

    return estilo, mensaje
