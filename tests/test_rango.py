"""
Pruebas del intervalo de filas del analizador (callbacks/rango.py):

    - aplicar_rango: recorta el DataFrame, re-analiza y siembra todo el
      estado (26 Outputs, el mismo contrato que process_excel).
    - Rechazos: un intervalo inválido es NO destructivo (mensaje y
      no_update en el resto de los Outputs).
    - "Rango completo": restaura el análisis completo; el archivo
      original (excel-full-store) NUNCA se reescribe.

Nada de red ni kaleido: se invoca la lógica pura directamente.
"""

import io

import pandas as pd
import pytest
from dash import no_update
from flask import session

import app as appmod
from callbacks.rango import (
    actualizar_encabezado_intervalo,
    aplicar_rango,
)


@pytest.fixture()
def sesion_autenticada():
    ctx = appmod.app.server.test_request_context()
    ctx.push()
    session["authenticated"] = True
    session["user_id"] = "u-rango"
    yield session
    ctx.pop()

EXCELS_DATA = 6
ANALYSIS = 7
FILE_STATUS = 0
INTERVAL_SECTION = 20
RANGO_STORE = 21
EXCEL_FULL = 22
CLEAR_FILE_BUTTON = 23
CHART_MESSAGE = 24
DUPLICADO_SECTION = 25

N_OUTPUTS = 26

DATAFRAME = pd.DataFrame(
    {
        "Ventas": list(range(1, 121)),
        "Region": ["Norte"] * 60 + ["Sur"] * 60,
    }
)

FULL_JSON = DATAFRAME.to_json(date_format="iso", orient="split")


def _leer(json_texto) -> pd.DataFrame:
    return pd.read_json(io.StringIO(str(json_texto)), orient="split")


def test_sin_archivo_levanta_aviso():
    resultado = aplicar_rango(None, "ventas.xlsx", 1, 10)

    assert len(resultado) == N_OUTPUTS
    assert "Primero carga un archivo" in str(resultado[FILE_STATUS])


def test_intervalo_valido_recorta_y_reanaliza():
    resultado = aplicar_rango(FULL_JSON, "ventas.xlsx", 2, 5, usuario="u-1")

    assert len(resultado) == N_OUTPUTS

    # El DataFrame activo pasa a ser el subconjunto (4 filas).
    subconjunto = _leer(resultado[EXCELS_DATA])

    assert len(subconjunto) == 4

    # El análisis describe el subconjunto.
    assert resultado[ANALYSIS]["rows"] == 4

    # El rango quedó sembrado en el store con el dueño sellado.
    rango = resultado[RANGO_STORE]

    assert rango["desde"] == 2
    assert rango["hasta"] == 5
    assert rango["filas"] == 120
    assert rango["usuario"] == "u-1"

    # El archivo COMPLETO no se reescribe mientras el recorte está
    # activo (recortar nunca destruye el original).
    assert resultado[EXCEL_FULL] is no_update

    # La gráfica activa anterior se descartó: describía otra porción
    # de los datos (figura vacía + sección de resultado oculta).
    assert resultado[16] == {}  # chart-output.figure
    assert resultado[17] == {"display": "none"}  # chart-output.style
    assert resultado[15] is None  # current-figure-store
    assert resultado[19] is None  # chart-params-store

    # El mensaje de la gráfica cambia al aviso de regenerar: el
    # "✓ generada correctamente" anterior ya no describe nada.
    assert "Generar" in str(resultado[CHART_MESSAGE])

    # La barra del duplicado de la Bóveda NO la toca el intervalo.
    assert resultado[DUPLICADO_SECTION] is no_update

    # Mensaje de éxito visible.
    assert "success-message" in str(resultado[FILE_STATUS])

    # La sección del intervalo SIGUE visible para ampliar el rango.
    assert resultado[INTERVAL_SECTION] == {}


def test_intervalo_conserva_el_libro_multihoja_original():
    herramienta = {
        "herramienta": True,
        "archivo": "libro.xlsm",
        "tablas": [],
    }

    resultado = aplicar_rango(
        FULL_JSON,
        "libro — Ventas",
        2,
        5,
        usuario="u-1",
        herramienta=herramienta,
    )

    rango = resultado[RANGO_STORE]

    assert rango["desde"] == 2
    assert rango["hasta"] == 5
    assert rango["herramienta"] == herramienta


def test_intervalo_invalido_es_no_destructivo():
    # desde > hasta
    resultado = aplicar_rango(FULL_JSON, "ventas.xlsx", 10, 2, usuario="u-1")

    assert "warning-message" in str(resultado[FILE_STATUS])
    assert all(value is no_update for value in resultado[1:])

    # Fuera de rango: hasta total + 10.
    resultado = aplicar_rango(FULL_JSON, "ventas.xlsx", 1, 500, usuario="u-1")

    assert "warning-message" in str(resultado[FILE_STATUS])
    assert resultado[RANGO_STORE] is no_update
    assert resultado[EXCELS_DATA] is no_update


def test_campos_no_enteros_tienen_aviso():
    resultado = aplicar_rango(FULL_JSON, "ventas.xlsx", "a", 5, usuario="u-1")

    assert "números enteros" in str(resultado[FILE_STATUS])
    assert resultado[EXCELS_DATA] is no_update


def test_rango_completo_restaura_y_no_reescribe_el_original():
    resultado = aplicar_rango(
        FULL_JSON, "ventas.xlsx", 2, 5, completo=True, usuario="u-1"
    )

    # El análisis vuelve a cubrir el archivo COMPLETO.
    assert len(_leer(resultado[EXCELS_DATA])) == 120

    rango = resultado[RANGO_STORE]

    assert rango["desde"] is None
    assert rango["hasta"] is None
    assert rango["filas"] == 120

    # El original tampoco se reescribe al restaurar: era el mismo.
    assert resultado[EXCEL_FULL] is no_update


def test_rango_con_un_solo_extremo_tiene_aviso():
    resultado = aplicar_rango(FULL_JSON, "ventas.xlsx", 2, None, usuario="u-1")

    assert "AMBOS campos" in str(resultado[FILE_STATUS])
    assert resultado[EXCELS_DATA] is no_update


def test_rotulo_del_encabezado_intervalo_se_refresca(sesion_autenticada):
    """
    El rótulo de `html.Details` no está en el contrato de 26 Outputs:
    lo actualiza un callback espejo sobre rango-filas-store.
    """

    abierto, rotulo = actualizar_encabezado_intervalo(
        {"desde": 2, "hasta": 5, "filas": 120}
    )

    assert abierto is True
    assert rotulo == "Filas 2–5 de 120"

    abierto, rotulo = actualizar_encabezado_intervalo(
        {"desde": None, "hasta": None, "filas": 120}
    )

    assert abierto is False
    assert rotulo == ""
