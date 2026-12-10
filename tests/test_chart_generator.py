import pandas as pd
from plotly.graph_objects import Figure

from services.chart_generator import ChartGenerator


def create_test_dataframe():
    return pd.DataFrame({
        "Departamento": [
            "Sistemas",
            "Recursos Humanos",
            "Sistemas",
            "Ventas",
            "Ventas"
        ],

        "Edad": [
            25,
            31,
            28,
            35,
            29
        ],

        "Salario": [
            12000,
            15000,
            13500,
            18000,
            14500
        ]
    })


def test_numeric_chart_options():

    generator = ChartGenerator()

    charts = generator.get_available_charts(
        "numeric"
    )

    values = [
        chart["value"]
        for chart in charts
    ]

    assert "bar" in values
    assert "line" in values
    assert "combo" in values
    assert "scatter" in values
    assert "bubbles" in values
    # 2026-12-08: histograma y caja se retiraron del catálogo.
    assert "histogram" not in values
    assert "box" not in values


def test_categorical_chart_options():

    generator = ChartGenerator()

    charts = generator.get_available_charts(
        "categorical"
    )

    values = [
        chart["value"]
        for chart in charts
    ]

    assert "bar" in values
    assert "pie" in values
    assert "donut" in values
    assert "funnel" in values
    assert "waterfall" in values


def test_generate_bar_chart():

    generator = ChartGenerator()

    dataframe = create_test_dataframe()

    figure = generator.generate(
        dataframe,
        "Departamento",
        "bar"
    )

    assert figure is not None


def test_generate_bar_numeric_vertical():
    """
    Barras VERTICALES para columna numérica (decisión 2026-11-08): las
    filas van en el eje X (rotuladas "Fila", numeración 1-based) y el
    valor de la columna en el eje Y — la misma convención que la gráfica
    de línea. NO restaurar las barras horizontales de fábrica (fila en
    Y, valor en X).
    """

    generator = ChartGenerator()

    dataframe = create_test_dataframe()

    figure = generator.generate(
        dataframe,
        "Salario",
        "bar"
    )

    assert figure is not None
    # El eje X debe decir "Fila", no "index"
    assert figure.layout.xaxis.title.text == "Fila"
    # Numeración 1-based: la primera fila de datos es Fila 1
    first_row = figure.data[0].x[0]
    assert first_row == 1
    # El VALOR de la columna vive en el eje Y (vertical)
    assert figure.data[0].y[0] == 12000


def test_generate_pie_chart():

    generator = ChartGenerator()

    dataframe = create_test_dataframe()

    figure = generator.generate(
        dataframe,
        "Departamento",
        "pie"
    )

    assert figure is not None


def test_generate_donut_has_hole():

    generator = ChartGenerator()

    dataframe = create_test_dataframe()

    figure = generator.generate(
        dataframe,
        "Departamento",
        "donut"
    )

    assert figure is not None
    assert figure.data[0].hole > 0


def test_generate_combo_uses_secondary_axis():

    generator = ChartGenerator()

    dataframe = create_test_dataframe()

    figure = generator.generate(
        dataframe,
        "Salario",
        "combo",
        secondary_column="Edad",
    )

    assert figure is not None
    assert len(figure.data) == 2
    assert figure.layout.yaxis2.title.text == "Edad"


def test_generate_combo_without_secondary_raises():

    generator = ChartGenerator()

    dataframe = create_test_dataframe()

    try:
        generator.generate(dataframe, "Salario", "combo")
    except ValueError as error:
        assert "segunda" in str(error).lower()
    else:
        raise AssertionError("La combinada sin segunda columna debe fallar")


def test_generate_funnel_from_categories():

    generator = ChartGenerator()

    dataframe = create_test_dataframe()

    figure = generator.generate(
        dataframe,
        "Departamento",
        "funnel"
    )

    assert figure is not None
    # value_counts descendente: Ventas y Sistemas empatan arriba.
    assert set(figure.data[0].y) == {
        "Sistemas", "Recursos Humanos", "Ventas"
    }


def test_generate_waterfall_sums_the_total():

    generator = ChartGenerator()

    dataframe = create_test_dataframe()

    figure = generator.generate(
        dataframe,
        "Departamento",
        "waterfall"
    )

    assert figure is not None
    assert list(figure.data[0].measure)[-1] == "total"
    assert figure.data[0].y[-1] == 5


def test_generate_bubbles_with_size_column():

    generator = ChartGenerator()

    dataframe = create_test_dataframe()

    figure = generator.generate(
        dataframe,
        "Salario",
        "bubbles",
        secondary_column="Edad",
        size_column="Edad",
    )

    assert figure is not None
    assert figure.data[0].marker.size is not None
    assert figure.layout.xaxis.title.text == "Salario"


def test_generate_bubbles_without_size_raises():

    generator = ChartGenerator()

    dataframe = create_test_dataframe()

    try:
        generator.generate(
            dataframe, "Salario", "bubbles", secondary_column="Edad"
        )
    except ValueError as error:
        assert "tamaño" in str(error).lower()
    else:
        raise AssertionError("Las burbujas sin tamaño deben fallar")


def test_generate_histogram_is_not_supported_anymore():

    generator = ChartGenerator()

    try:
        generator.generate(create_test_dataframe(), "Salario", "histogram")
    except ValueError:
        pass
    else:
        raise AssertionError("El histograma ya no debe existir")


def test_numeric_scatter_chart_option():

    generator = ChartGenerator()

    charts = generator.get_available_charts(
        "numeric"
    )

    values = [
        chart["value"]
        for chart in charts
    ]

    assert "scatter" in values


def test_generate_scatter_with_secondary_column():

    generator = ChartGenerator()

    dataframe = create_test_dataframe()

    figure = generator.generate(
        dataframe,
        "Salario",
        "scatter",
        secondary_column="Edad"
    )

    assert figure is not None
    assert len(figure.data) == 2


def test_generate_scatter_simple_uses_row_label():

    generator = ChartGenerator()

    dataframe = create_test_dataframe()

    figure = generator.generate(
        dataframe,
        "Salario",
        "scatter"
    )

    assert figure is not None
    # El eje X debe decir "Fila", no "index"/"Índice"
    assert figure.layout.xaxis.title.text == "Fila"
    # Numeración 1-based: la primera fila de datos es Fila 1
    first_row = figure.data[0].x[0]
    assert first_row == 1


def test_generate_line_numeric_uses_row_label():

    generator = ChartGenerator()

    dataframe = create_test_dataframe()

    figure = generator.generate(
        dataframe,
        "Salario",
        "line"
    )

    assert figure is not None
    # El eje X debe decir "Fila", no "index"
    assert figure.layout.xaxis.title.text == "Fila"
    # Numeración 1-based: la primera fila de datos es Fila 1
    first_row = figure.data[0].x[0]
    assert first_row == 1


def test_date_offers_line_and_bar_only():

    generator = ChartGenerator()

    charts = generator.get_available_charts(
        "date"
    )

    values = [
        chart["value"]
        for chart in charts
    ]

    assert "line" in values
    assert "bar" in values
    assert "histogram" not in values


def test_infer_time_period_daily():

    generator = ChartGenerator()

    series = pd.Series(
        pd.to_datetime(["2026-01-01", "2026-01-15", "2026-02-01"])
    ).astype("datetime64[ns]")

    assert generator._infer_time_period(series) == "D"


def test_infer_time_period_monthly():

    generator = ChartGenerator()

    series = pd.Series(
        pd.to_datetime(["2026-01-01", "2026-03-01", "2026-08-01"])
    ).astype("datetime64[ns]")

    assert generator._infer_time_period(series) == "M"