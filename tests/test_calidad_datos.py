"""
Pruebas del informe de CALIDAD de datos (services/calidad_datos.py) y de
su integración en ExcelAnalyzer.analyze (pestaña "Calidad", 2026-12-07).

Sin red ni kaleido: solo lógica pura sobre DataFrames en memoria.
"""

import pandas as pd

from services import calidad_datos
from services.excel_analyzer import ExcelAnalyzer


def _dataframe():
    dataframe = pd.DataFrame(
        {
            "Cliente": [
                "ACME",
                "acme",
                "Beta",
                None,
                "Beta",
                "Gamma",
                "Delta",
                "Epsilon",
                "Zeta",
                "Eta",
            ],
            "Monto": [100.0, 200.0, -5.0, 0.0, 300.0, 400.0, 500.0, 600.0, 700.0, 10000.0],
            "Plantilla": [0.0] * 10,
            "Vacia": [None] * 10,
        }
    )

    # Una fila duplicada completa (captura doble).
    return pd.concat([dataframe, dataframe.iloc[[0]]], ignore_index=True)


def test_semaforo_por_completitud():
    assert calidad_datos.semaforo(99) == "verde"
    assert calidad_datos.semaforo(90) == "amarillo"
    assert calidad_datos.semaforo(50) == "rojo"
    assert calidad_datos.semaforo(None) == "rojo"


def test_evaluar_detecta_los_hallazgos_principales():
    dataframe = _dataframe()
    analisis = ExcelAnalyzer().analyze(dataframe)

    informe = calidad_datos.evaluar(dataframe, analisis)

    titulos = " | ".join(
        hallazgo["titulo"] for hallazgo in informe["hallazgos"]
    )

    assert "Filas duplicadas" in titulos
    assert "Columna vacía: Vacia" in titulos
    assert "Plantilla sin capturas: Plantilla" in titulos
    assert "Valores atípicos: Monto" in titulos
    assert "Categorías inconsistentes: Cliente" in titulos
    assert "Valores negativos: Monto" in titulos

    # Las columnas se ordenan de menor a mayor completitud.
    porcentajes = [columna["pct_lleno"] for columna in informe["columnas"]]
    assert porcentajes == sorted(porcentajes)

    assert informe["semaforo"] in ("verde", "amarillo", "rojo")
    assert 0 <= informe["puntaje"] <= 100


def test_analyze_guarda_el_bloque_de_calidad():
    analisis = ExcelAnalyzer().analyze(_dataframe())

    assert "calidad" in analisis
    assert "hallazgos" in analisis["calidad"]
    assert "columnas" in analisis["calidad"]
    assert analisis["calidad"]["total_registros"] == 11


def test_desde_analisis_degrada_sin_dataframe():
    analisis = ExcelAnalyzer().analyze(_dataframe())

    # Un análisis "viejo" no trae el bloque: se recalcula lo posible.
    viejo = {
        "rows": analisis["rows"],
        "columns": analisis["columns"],
        "column_info": analisis["column_info"],
        "quality_summary": analisis["quality_summary"],
    }

    informe = calidad_datos.desde_analisis(viejo)

    titulos = " | ".join(
        hallazgo["titulo"] for hallazgo in informe["hallazgos"]
    )

    # Los chequeos que no necesitan el DataFrame siguen disponibles...
    assert "Filas duplicadas" in titulos
    assert "Columna vacía: Vacia" in titulos

    # ...y los que sí lo necesitan no se inventan.
    assert "Valores atípicos: Monto" not in titulos
    assert "Categorías inconsistentes: Cliente" not in titulos


def test_archivo_limpio_no_tiene_hallazgos():
    limpio = pd.DataFrame(
        {
            "Cliente": ["Ana", "Beto", "Carla", "Dani", "Eva"],
            "Monto": [10.0, 20.0, 30.0, 40.0, 50.0],
        }
    )

    informe = calidad_datos.evaluar(limpio, ExcelAnalyzer().analyze(limpio))

    assert informe["hallazgos"] == []
    assert informe["semaforo"] == "verde"
