"""
Pruebas de services/report_summary.py: las frases del resumen se generan
con datos fijos, sin red, sin navegador y sin kaleido.

El punto de estas pruebas no es solo "no explota": es fijar el contenido
de cada regla (qué se afirma y qué NO se afirma) y la equivalencia de
cuartiles con Plotly.
"""

import pandas as pd
import pytest

from services.chart_generator import ChartGenerator
from services.report_summary import (
    TIPOS_SOPORTADOS,
    componer_resumen,
    descripcion_figura,
    encabezado_archivo,
    estadisticas_caja,
    resumen_grafica,
)


# ================================================================
# FIXTURES
# ================================================================

@pytest.fixture
def categorica():
    return pd.DataFrame(
        {
            "Region": ["Norte", "Sur", "Norte", "Este", "Sur", "Norte"],
            "Ventas": [100, 200, 300, 400, 500, 600],
        }
    )


@pytest.fixture
def temporal():
    return pd.DataFrame(
        {
            "Fecha": pd.to_datetime(
                ["2026-01-05", "2026-01-20", "2026-02-10", "2026-03-01"]
            ),
            "Importe": [10, 20, 30, 40],
        }
    )


# ================================================================
# CONTRATO GENERAL
# ================================================================

def test_tipos_soportados_coinciden_con_el_generador_de_graficas():
    assert set(TIPOS_SOPORTADOS) == set(ChartGenerator.CHART_TYPES)


def test_la_columna_se_nombra_tal_cual_entre_comillas(categorica):
    frase = resumen_grafica(categorica, tipo="bar", columna="Region")

    assert '"Region"' in frase


def test_nombres_de_columna_con_acentos_y_simbolos_no_se_alteran():
    dataframe = pd.DataFrame({"Año / Mes": ["ene", "feb", "ene"]})

    frase = resumen_grafica(dataframe, tipo="bar", columna="Año / Mes")

    assert '"Año / Mes"' in frase


def test_las_frases_no_interpretan_el_significado_de_las_columnas(categorica):
    """
    Solo hechos. Nada de causalidad ni recomendaciones: no sabemos qué
    significa "Region" en el negocio del usuario.
    """

    prohibidas = (
        "porque",
        "debido a",
        "se debe",
        "conviene",
        "recomienda",
        "mejor que",
        "peor que",
    )

    for tipo in ("bar", "pie", "histogram", "box", "scatter"):
        frase = resumen_grafica(categorica, tipo=tipo, columna="Ventas")

        for palabra in prohibidas:
            assert palabra not in frase.lower(), (tipo, frase)


def test_columna_inexistente_devuelve_frase_sin_romper(categorica):
    frase = resumen_grafica(categorica, tipo="bar", columna="NoExiste")

    assert "No se encontró la columna" in frase
    assert '"NoExiste"' in frase


def test_dataframe_vacio_devuelve_frase_sin_datos():
    vacio = pd.DataFrame({"Region": [], "Ventas": []})

    assert "No hay datos suficientes" in resumen_grafica(
        vacio, tipo="bar", columna="Region"
    )


def test_columna_toda_nula_devuelve_frase_sin_datos():
    dataframe = pd.DataFrame({"Region": [None, None], "Ventas": [None, None]})

    assert "No hay datos suficientes" in resumen_grafica(
        dataframe, tipo="bar", columna="Region"
    )


def test_tipo_desconocido_no_lanza_excepcion(categorica):
    assert "No hay datos suficientes" in resumen_grafica(
        categorica, tipo="radar", columna="Region"
    )


# ================================================================
# BARRAS / PASTEL SOBRE CATEGÓRICAS
# ================================================================

def test_barras_categoricas_reporta_frecuencia_y_porcentaje(categorica):
    frase = resumen_grafica(categorica, tipo="bar", columna="Region")

    assert "3 valores distintos" in frase
    assert "6 registros con dato" in frase
    assert '"Norte", con 3 registros (50.0 %)' in frase
    assert '"Sur" (2; 33.3 %)' in frase


def test_barras_categoricas_reporta_empate_en_la_frecuencia_maxima():
    dataframe = pd.DataFrame({"Region": ["Norte", "Sur", "Este", "Sur", "Norte"]})

    frase = resumen_grafica(dataframe, tipo="bar", columna="Region")

    assert "empate" in frase
    assert '"Norte"' in frase and '"Sur"' in frase


def test_barras_una_sola_categoria_no_inventa_un_segundo_lugar():
    dataframe = pd.DataFrame({"Region": ["Norte", "Norte", "Norte"]})

    frase = resumen_grafica(dataframe, tipo="bar", columna="Region")

    assert "1 valores distintos" in frase or "1 valor distinto" in frase
    assert "Le siguen" not in frase


def test_pastel_agrega_la_concentracion_del_80_por_ciento(categorica):
    frase = resumen_grafica(categorica, tipo="pie", columna="Region")

    assert "concentran el 80 %" in frase


def test_las_celdas_vacias_no_cuentan_como_categoria():
    dataframe = pd.DataFrame({"Region": ["Norte", "", " ", "Sur", "Norte"]})

    frase = resumen_grafica(dataframe, tipo="bar", columna="Region")

    assert "2 valores distintos" in frase
    assert "3 registros con dato" in frase


def test_barras_sobre_columna_numerica_resume_minimo_maximo_y_media(categorica):
    frase = resumen_grafica(categorica, tipo="bar", columna="Ventas")

    assert "de 100 a 600" in frase
    assert "media 350" in frase


def test_una_columna_de_texto_numerico_se_describe_como_la_grafica_la_dibuja():
    """
    Con "$1,200" la columna sigue siendo texto: `chart_generator` la
    grafica como categórica (cuenta cada valor distinto), así que el
    resumen debe decir lo mismo que la imagen, no inventar estadísticas.
    """

    dataframe = pd.DataFrame({"Ventas": ["$1,200", "$2,400", "$3,600"]})

    frase = resumen_grafica(dataframe, tipo="bar", columna="Ventas")

    assert "3 valores distintos" in frase
    assert '"$1,200"' in frase


def test_numeros_grandes_se_formatean_con_separador_de_miles():
    dataframe = pd.DataFrame({"Ventas": [1200, 2400, 3600]})

    frase = resumen_grafica(dataframe, tipo="bar", columna="Ventas")

    assert "de 1,200 a 3,600" in frase
    assert "media 2,400" in frase


# ================================================================
# LÍNEA
# ================================================================

def test_linea_con_fechas_reporta_periodos_y_variacion(temporal):
    frase = resumen_grafica(temporal, tipo="line", columna="Fecha")

    assert "periodos semanales" in frase
    assert "05/01/2026" in frase and "01/03/2026" in frase


def test_linea_con_una_sola_fecha_lo_dice_en_vez_de_inventar_periodos():
    dataframe = pd.DataFrame({"Fecha": pd.to_datetime(["2026-01-05"] * 3)})

    frase = resumen_grafica(dataframe, tipo="line", columna="Fecha")

    assert "un solo periodo" in frase


def test_linea_numerica_reporta_inicio_fin_minimo_y_maximo(categorica):
    frase = resumen_grafica(categorica, tipo="line", columna="Ventas")

    assert "empieza en 100" in frase
    assert "termina en 600" in frase


def test_linea_con_un_solo_valor_no_afirma_tendencia():
    dataframe = pd.DataFrame({"Ventas": [100]})

    assert "No hay datos suficientes" in resumen_grafica(
        dataframe, tipo="line", columna="Ventas"
    )


# ================================================================
# HISTOGRAMA
# ================================================================

def test_histograma_no_afirma_cual_barra_tiene_mas_registros(categorica):
    """
    En Plotly `nbins` es una sugerencia: el número real de barras lo
    decide el navegador. Cualquier frase sobre "la barra más alta"
    podría no coincidir con la imagen.
    """

    frase = resumen_grafica(
        categorica, tipo="histogram", columna="Ventas", nbins=25
    )

    assert "barra más alta" not in frase.lower()
    assert "intervalo con más" not in frase.lower()
    assert "25 barras solicitadas" in frase


def test_histograma_sin_nbins_dice_barras_automaticas(categorica):
    frase = resumen_grafica(categorica, tipo="histogram", columna="Ventas")

    assert "barras automáticas" in frase


def test_histograma_reporta_media_mediana_y_dispersion(categorica):
    frase = resumen_grafica(categorica, tipo="histogram", columna="Ventas")

    assert "media 350" in frase
    assert "mediana 350" in frase
    assert "desviación estándar" in frase


def test_histograma_con_un_solo_valor_no_reporta_desviacion():
    dataframe = pd.DataFrame({"Ventas": [100]})

    frase = resumen_grafica(dataframe, tipo="histogram", columna="Ventas")

    assert "desviación estándar" not in frase


# ================================================================
# CAJA Y BIGOTES: equivalencia con Plotly
# ================================================================

# Caso fijo verificado contra una caja renderizada por Plotly
# (quartilemethod="linear", el default): q1=3.25, mediana=5.5, q3=7.75
# y exactamente 1 atípico (15). Con la regla 3 x IQR, 15 NO sería
# atípico (límite 19.75), así que este caso distingue ambas reglas.
VALORES_CAJA = [1, 2, 3, 4, 5, 6, 7, 8, 9, 15]


def _caja(valores=VALORES_CAJA):
    return estadisticas_caja(pd.Series(valores))


def test_cuartiles_coinciden_con_plotly_en_el_caso_fijo():
    datos = _caja()

    assert datos["q1"] == pytest.approx(3.25)
    assert datos["mediana"] == pytest.approx(5.5)
    assert datos["q3"] == pytest.approx(7.75)
    assert datos["iqr"] == pytest.approx(4.5)


def test_bigotes_usan_1_5_por_el_rango_intercuartilico():
    datos = _caja()

    assert datos["limite_inferior"] == pytest.approx(-3.5)
    assert datos["limite_superior"] == pytest.approx(14.5)


def test_atipicos_coinciden_con_LOS_puntos_que_dibuja_plotly():
    """
    Plotly dibuja 1 punto atípico para este caso fijo (15 > 14.5). La
    regla 3 x IQR, que NO usamos, dejaría el límite en 21.25 y marcaría
    0 puntos: por eso este caso distingue ambas reglas.
    """

    assert _caja()["atipicos"] == 1


def test_caja_sin_atipicos_lo_dice_explicitamente():
    frase = resumen_grafica(
        pd.DataFrame({"Ventas": [1, 2, 3, 4, 5]}), tipo="box", columna="Ventas"
    )

    assert "Ningún valor queda fuera de los bigotes" in frase


def test_caja_reporta_cuartiles_y_extremos():
    dataframe = pd.DataFrame({"Ventas": VALORES_CAJA})

    frase = resumen_grafica(dataframe, tipo="box", columna="Ventas")

    assert "primer cuartil 3.25" in frase
    assert "mediana 5.5" in frase
    assert "tercer cuartil 7.75" in frase
    assert "rango intercuartílico 4.5" in frase
    assert "El mínimo es 1 y el máximo 15" in frase


def test_caja_con_valores_repetidos_no_divide_entre_cero():
    dataframe = pd.DataFrame({"Ventas": [5, 5, 5, 5]})

    frase = resumen_grafica(dataframe, tipo="box", columna="Ventas")

    assert "rango intercuartílico 0" in frase


# ================================================================
# DISPERSIÓN
# ================================================================

def test_dispersion_con_dos_columnas_reporta_pearson_y_rangos():
    dataframe = pd.DataFrame(
        {"X": [1, 2, 3, 4], "Y": [10, 20, 30, 40]}
    )

    frase = resumen_grafica(
        dataframe, tipo="scatter", columna="X", secundaria="Y"
    )

    assert "4 pares con dato" in frase
    assert "es 1 (correlación lineal positiva muy alta)" in frase
    assert '"X" va de 1 a 4' in frase


def test_dispersion_correlacion_negativa_se_etiqueta_como_negativa():
    dataframe = pd.DataFrame({"X": [1, 2, 3, 4], "Y": [40, 30, 20, 10]})

    frase = resumen_grafica(
        dataframe, tipo="scatter", columna="X", secundaria="Y"
    )

    assert "negativa" in frase
    assert "es -1 " in frase or "es -1 (" in frase


def test_dispersion_sin_segunda_columna_usa_el_numero_de_fila(categorica):
    frase = resumen_grafica(categorica, tipo="scatter", columna="Ventas")

    assert "el número de fila" in frase


def test_dispersion_con_serie_constante_no_divide_entre_cero():
    dataframe = pd.DataFrame({"X": [5, 5, 5], "Y": [1, 2, 3]})

    frase = resumen_grafica(
        dataframe, tipo="scatter", columna="X", secundaria="Y"
    )

    assert "no es calculable" in frase


def test_dispersion_con_un_solo_par_no_afirma_correlacion():
    dataframe = pd.DataFrame({"X": [1], "Y": [2]})

    assert "No hay datos suficientes" in resumen_grafica(
        dataframe, tipo="scatter", columna="X", secundaria="Y"
    )


# ================================================================
# TIPOS NUEVOS (2026-12-08): anillo, embudo, cascada, combinada y
# burbujas. Los textos de histograma/caja siguen arriba solo por
# compatibilidad con payloads viejos de la Bóveda.
# ================================================================

def test_anillo_usa_el_texto_del_pastel(categorica):
    anillo = resumen_grafica(categorica, tipo="donut", columna="Region")
    pastel = resumen_grafica(categorica, tipo="pie", columna="Region")

    assert anillo == pastel


def test_embudo_reporta_etapa_mas_y_menos_frecuente(categorica):
    frase = resumen_grafica(categorica, tipo="funnel", columna="Region")

    assert "más frecuente" in frase
    assert "menos frecuente" in frase
    assert '"Norte"' in frase


def test_cascada_reporta_el_total_y_el_aporte_del_lider(categorica):
    frase = resumen_grafica(categorica, tipo="waterfall", columna="Region")

    assert "suma 6 registros" in frase
    assert "50" in frase


def test_combinada_compara_las_dos_series(categorica):
    frase = resumen_grafica(
        categorica, tipo="combo", columna="Ventas", secundaria="Ventas"
    )

    assert "barras" in frase
    assert "línea" in frase
    assert "de 100 a 600" in frase


def test_burbujas_usan_el_resumen_de_dispersion():
    dataframe = pd.DataFrame(
        {"X": [1, 2, 3, 4], "Y": [10, 20, 30, 40]}
    )

    frase = resumen_grafica(
        dataframe, tipo="bubbles", columna="X", secundaria="Y"
    )

    assert "pares con dato" in frase


def test_descripcion_de_la_combinada_nombra_las_dos_columnas():
    assert (
        descripcion_figura("combo", "Ventas", secundaria="Margen")
        == 'Barras + línea — "Ventas" y "Margen"'
    )


def test_descripcion_de_burbujas_usa_vs():
    assert (
        descripcion_figura("bubbles", "Ventas", secundaria="Margen")
        == 'Burbujas — "Ventas" vs "Margen"'
    )


# ================================================================
# ENCABEZADO Y COMPOSICIÓN
# ================================================================

def test_encabezado_reporta_registros_y_columnas_sin_metricas_de_calidad(
    categorica,
):
    frase = encabezado_archivo("ventas.xlsx", categorica)

    assert '"ventas.xlsx"' in frase
    assert "6 registros" in frase
    assert "2 columnas" in frase

    # Fuera de alcance: tabla/ métricas de calidad.
    for prohibida in ("completitud", "duplicados", "vacíos", "calidad"):
        assert prohibida not in frase.lower()


def test_componer_resumen_une_encabezado_y_comentarios():
    texto = componer_resumen("Encabezado.", ["Frase 1.", "Frase 2."])

    assert texto == "Encabezado.\nFrase 1.\nFrase 2."


def test_componer_resumen_ignora_partes_vacias():
    assert componer_resumen("Encabezado.", ["", None]) == "Encabezado."


# ================================================================
# DESCRIPCIÓN DE LA FIGURA
# ================================================================

def test_descripcion_figura_nombra_el_tipo_y_la_columna():
    assert descripcion_figura("bar", "Región") == 'Barras — "Región"'


def test_descripcion_figura_de_dispersion_incluye_la_segunda_columna():
    assert (
        descripcion_figura("scatter", "Peso", secundaria="Altura")
        == 'Dispersión — "Peso" vs "Altura"'
    )


def test_descripcion_figura_de_linea_incluye_el_periodo():
    assert (
        descripcion_figura("line", "Fecha", periodo="M")
        == 'Línea — "Fecha" (mensual)'
    )


# ================================================================
# PARIDAD CON EL GENERADOR DE GRÁFICAS
# ================================================================

@pytest.mark.parametrize(
    "inicio, dias",
    [
        ("2026-01-01", 10),
        ("2026-01-01", 120),
        ("2026-01-01", 400),
        ("2026-01-01", 1000),
        ("2026-01-01", 3000),
    ],
)
def test_periodo_inferido_coincide_con_el_del_generador(inicio, dias):
    """
    Si alguien cambia la inferencia en ChartGenerator, este test avisa
    de que el resumen empezaría a hablar de "mensual" donde la gráfica
    dice "semanal".
    """

    from services.report_summary import _periodo_inferido

    serie = pd.Series(pd.date_range(inicio, periods=2, freq=f"{dias}D"))

    generador = ChartGenerator()

    assert _periodo_inferido(serie) == generador._infer_time_period(serie)
