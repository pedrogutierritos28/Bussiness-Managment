"""
Pruebas de las PESTAÑAS del analizador (2026-12-07).

La vista se reparte en cuatro paneles por función (Análisis, Gráficas,
Resumen por y Calidad) montados SIEMPRE; solo cambia su `display`. La
regla vive en components/analyzer_tabs.py y la aplican el layout y
callbacks/tabs.py (el patrón de las páginas del Reporte).
"""

from types import SimpleNamespace
from unittest.mock import patch

import pandas as pd
import pytest
from dash.exceptions import PreventUpdate
from flask import session

import app as appmod
from callbacks.tabs import cambiar_pestana_analizador
from components.analyzer import analyzer_layout
from components.analyzer_state import build_upload_state
from components.analyzer_tabs import (
    PESTANAS,
    clases_pestanas,
    estilo_barra,
    estilos_paneles,
    pestana_inicial,
    tiene_archivo,
)
from services.excel_analyzer import ExcelAnalyzer


@pytest.fixture()
def sesion_autenticada():
    ctx = appmod.app.server.test_request_context()
    ctx.push()
    session["authenticated"] = True
    session["user_id"] = "u-tabs"
    yield session
    ctx.pop()


def test_hay_archivo_lee_file_info():
    assert tiene_archivo({}) is True
    assert tiene_archivo(None) is True
    assert tiene_archivo({"display": "none"}) is False


def test_pestana_inicial():
    assert pestana_inicial({"display": "none"}, None) == "analisis"
    assert pestana_inicial({}, None) == "analisis"
    assert pestana_inicial({}, {"data": []}) == "graficas"


def test_estilos_y_clases():
    estilos = estilos_paneles("calidad")

    assert estilos["calidad"] == {}
    assert estilos["analisis"] == {"display": "none"}

    clases = clases_pestanas("graficas")

    assert len(clases) == len(PESTANAS)
    assert clases[1] == "analyzer-tab active"
    assert clases[0] == "analyzer-tab"


def test_barra_oculta_sin_archivo():
    assert estilo_barra({"display": "none"}) == {"display": "none"}
    assert estilo_barra({}) == {}


def test_layout_monta_los_cuatro_paneles():
    layout = analyzer_layout()

    texto = str(layout)

    for panel in (
        "panel-analisis",
        "panel-graficas",
        "panel-resumen",
        "panel-calidad",
    ):
        assert panel in texto

    # Sin archivo, la barra de pestañas nace oculta.
    assert "analyzer-tabs-bar" in texto


def test_layout_precargado_pinta_calidad_y_resumen():
    """
    Al remontar la vista (navegación) el layout debe nacer COMPLETO: los
    callbacks espejo no se disparan si el análisis no cambió, así que
    Calidad y las opciones de "Resumen por" se siembran desde el estado.
    """

    dataframe = pd.DataFrame(
        {
            "Cliente": ["A", "B", "A", "C"],
            "Monto": [10.0, 20.0, 30.0, 40.0],
        }
    )

    analisis = ExcelAnalyzer().analyze(dataframe)
    estado = build_upload_state(dataframe, analisis, "ventas.xlsx")

    texto = str(analyzer_layout(estado))

    assert "calidad-wrap" in texto
    assert "resumen-dimension" in texto
    assert "resumen-medida" in texto
    assert "Cliente" in texto


def test_intervalo_oculto_en_archivos_normales():
    """
    2026-12-08: el umbral subió a 2,000 filas; un archivo de 999 (como
    el de la captura del usuario) ya no muestra el intervalo.
    """

    dataframe = pd.DataFrame({"Monto": list(range(999))})
    estado = build_upload_state(
        dataframe, ExcelAnalyzer().analyze(dataframe), "normal.xlsx"
    )

    assert estado.intervalo_section_style == {"display": "none"}


def test_intervalo_visible_y_plegado_en_archivos_grandes():
    dataframe = pd.DataFrame({"Monto": list(range(2001))})
    estado = build_upload_state(
        dataframe, ExcelAnalyzer().analyze(dataframe), "grande.xlsx"
    )

    assert estado.intervalo_section_style == {}

    texto = str(analyzer_layout(estado))

    # Nace PLEGADO (html.Details) y conserva los ids del contrato.
    assert "Details(" in texto
    assert "Analizar solo un rango de filas" in texto
    assert "rango-desde" in texto
    assert "rango-hasta" in texto


def test_callback_anti_fantasma(sesion_autenticada):
    with patch(
        "callbacks.tabs.ctx",
        SimpleNamespace(
            triggered_id={"type": "analyzer-tab", "index": "calidad"}
        ),
    ):
        with pytest.raises(PreventUpdate):
            cambiar_pestana_analizador({}, [0, 0, 0, 0], None)


def test_callback_cambia_de_pestana(sesion_autenticada):
    with patch(
        "callbacks.tabs.ctx",
        SimpleNamespace(
            triggered_id={"type": "analyzer-tab", "index": "calidad"}
        ),
    ):
        salidas = cambiar_pestana_analizador({}, [1, 0, 0, 0], None)

    assert len(salidas) == 6
    assert salidas[0] == {}
    assert salidas[1] == {"display": "none"}
    assert salidas[4] == {}
    assert salidas[5][3] == "analyzer-tab active"


def test_callback_repinta_pestana_inicial(sesion_autenticada):
    # Al repintar (sin clic), un archivo con gráfica activa aterriza en
    # Gráficas: no se esconde el trabajo hecho al volver de otra vista.
    with patch(
        "callbacks.tabs.ctx",
        SimpleNamespace(triggered_id="file-info"),
    ):
        salidas = cambiar_pestana_analizador(
            {},
            [0, 0, 0, 0],
            {"data": [{"x": [1]}]},
        )

    assert salidas[1] == {"display": "none"}  # Análisis oculto
    assert salidas[2] == {}  # Gráficas visible
    assert salidas[5][1] == "analyzer-tab active"
