"""
Pruebas de las GRÁFICAS SUGERIDAS (services/sugerencias_graficas.py,
components/graficas_sugeridas.py y el callback espejo, 2026-12-07).

El auto-dibujo real (ctx de Dash) no se invoca aquí: se prueba la
selección pura, el render de tarjetas y el guard del callback sin
archivo. La generación de la figura usa el MISMO `generate_chart`, ya
cubierto por test_app_callbacks.py.
"""

import pytest
from dash.exceptions import PreventUpdate
from flask import session

import app as appmod
from callbacks.sugerencias import (
    _sugerencia_por_indice,
    actualizar_sugerencias,
    grafica_sugerida,
)
from components.graficas_sugeridas import bloque_sugerencias
from services.sugerencias_graficas import MAX_SUGERENCIAS, sugerir_graficas


@pytest.fixture()
def sesion_autenticada():
    ctx = appmod.app.server.test_request_context()
    ctx.push()
    session["authenticated"] = True
    session["user_id"] = "u-sugerencias"
    yield session
    ctx.pop()


ANALISIS = {
    "rows": 40,
    "columns": 5,
    "column_info": [
        {
            "name": "Cliente",
            "type": "categorical",
            "unique": 6,
            "total": 40,
            "total_missing": 0,
        },
        {
            "name": "Monto",
            "type": "numeric",
            "unique": 35,
            "total": 40,
            "total_missing": 0,
            "statistics": {"min": 10, "max": 900, "std": 120},
        },
        {
            "name": "Cantidad",
            "type": "numeric",
            "unique": 12,
            "total": 40,
            "total_missing": 0,
            "statistics": {"min": 1, "max": 8, "std": 1.5},
        },
        {
            "name": "Fecha",
            "type": "date",
            "unique": 20,
            "total": 40,
            "total_missing": 0,
        },
        {
            "name": "Folio",
            "type": "text",
            "unique": 40,
            "total": 40,
            "total_missing": 0,
            "identifier": True,
        },
    ],
}


def test_sugerencias_por_tipo_de_dato():
    sugerencias = sugerir_graficas(ANALISIS)

    assert 1 <= len(sugerencias) <= MAX_SUGERENCIAS

    nombres = [sugerencia["columna"] for sugerencia in sugerencias]

    # Los identificadores/folios nunca se sugieren.
    assert "Folio" not in nombres

    # La primera es la evolución de la columna "de dinero".
    assert sugerencias[0]["columna"] == "Monto"
    assert sugerencias[0]["tipo"] == "line"

    tipos = {sugerencia["tipo"] for sugerencia in sugerencias}
    assert "line" in tipos  # hay fecha -> actividad mensual
    assert "bar" in tipos  # hay categórica -> frecuencia
    assert "scatter" in tipos  # hay dos numéricas
    # 2026-12-08: histograma y caja ya no se sugieren.
    assert "histogram" not in tipos
    assert "box" not in tipos


def test_con_tres_numericas_se_sugieren_burbujas():
    analisis = {
        "column_info": [
            {
                "name": "Ventas",
                "type": "numeric",
                "unique": 10,
                "statistics": {"min": 1, "max": 100, "std": 20},
            },
            {
                "name": "Costo",
                "type": "numeric",
                "unique": 10,
                "statistics": {"min": 1, "max": 80, "std": 15},
            },
            {
                "name": "Margen",
                "type": "numeric",
                "unique": 9,
                "statistics": {"min": 1, "max": 40, "std": 5},
            },
        ]
    }

    sugerencias = sugerir_graficas(analisis)
    burbujas = [s for s in sugerencias if s["tipo"] == "bubbles"]

    assert len(burbujas) == 1
    assert burbujas[0]["tamano"] == "Margen"


def test_columnas_constantes_o_vacias_no_se_sugieren():
    analisis = {
        "column_info": [
            {
                "name": "TodoCero",
                "type": "numeric",
                "unique": 1,
                "statistics": {"min": 0, "max": 0},
            },
            {
                "name": "SinDatos",
                "type": "numeric",
                "unique": 0,
                "statistics": {},
            },
        ]
    }

    assert sugerir_graficas(analisis) == []


def test_analisis_vacio_no_propone_nada():
    assert sugerir_graficas(None) == []
    assert sugerir_graficas({}) == []


def test_bloque_renderiza_tarjetas_de_patron():
    bloque = bloque_sugerencias(ANALISIS)

    assert bloque is not None

    texto = str(bloque)

    assert "grafica-sugerida" in texto
    assert "suggestion-card principal" in texto
    assert "Sugerencias para tu archivo" in texto


def test_bloque_vacio_sin_analisis():
    assert bloque_sugerencias(None) == []


def test_indice_resuelve_la_misma_sugerencia():
    sugerencias = sugerir_graficas(ANALISIS)

    for indice, esperada in enumerate(sugerencias):
        assert _sugerencia_por_indice(ANALISIS, indice) == esperada

    assert _sugerencia_por_indice(ANALISIS, 99) is None
    assert _sugerencia_por_indice(ANALISIS, "no-numero") is None


def test_callback_espejo_repinta(sesion_autenticada):
    bloque = actualizar_sugerencias(ANALISIS)

    assert "grafica-sugerida" in str(bloque)


def test_callback_sin_archivo_no_dibuja(sesion_autenticada):
    with pytest.raises(PreventUpdate):
        grafica_sugerida(
            ANALISIS,
            {"display": "none"},
            [],
            None,
            "{}",
            "archivo.xlsx",
            None,
            None,
            None,
            None,
            None,
        )
