import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
from plotly.subplots import make_subplots

from services.normalization import to_numeric


# ============================================================
# ESTILO DE MARCA (decisión 2026-11-05): las gráficas de la app
# llevan la paleta del logo CA Y LI — rojo vivo #FF0F0F como
# color principal, gris #525252 como neutro — y la misma pila
# tipográfica del CSS (Segoe UI). Rejilla gris tenue y sin los
# bordes superiores/derechos que delatan el estilo "de fábrica".
#
# NOTA DE CODIFICACIÓN (2026-11-08): este archivo fue reescrito
# porque quedó guardado con doble codificación (UTF-8 re-leído
# como Latin-1/Windows-1252): los literales nacían mojibake
# ("Ã³", "ðŸ“Š") y se veían corruptos en la UI y en el PDF.
# Si otro archivo muestra ese síntoma, corregir su codificación
# en origen; no "parchear" la cadena a mano en runtime.
# ============================================================

FUENTE_MARCA = "Segoe UI, Helvetica Neue, Arial, sans-serif"
COLOR_MARCA = "#FF0F0F"        # barras/línea/puntos/porciones jefe
COLOR_TITULO = "#1f2937"       # título de la gráfica
COLOR_TEXTO = "#525252"        # ejes, ticks y leyenda
COLOR_REJILLA = "#e5e7eb"      # rejilla horizontal tenue
COLOR_EJE = "#d1d5db"          # línea del eje X
COLOR_TENDENCIA = "#525252"    # recta de ajuste (gris: no compite con
                               # los puntos rojos de mis dispersas)

# Paleta para gráficas con varias porciones/series: rojo solo para la
# categoría líder, el resto en grises (estilo consultora, no arcoíris).
PALETA_MARCA = (
    COLOR_MARCA,
    "#525252",
    "#9CA3AF",
    "#D1D5DB",
    "#374151",
    "#6B7280",
    "#A1A1AA",
    "#737373",
)


def _aplicar_estilo_marca(figure: go.Figure, tipo: str) -> None:
    """
    Uniformiza el aspecto de cualquier figura antes de entregarla: color
    del protagonista en la marca, título alineado a la izquierda,
    rejilla discreta y tooltip oscuro. `tipo` decide el retoque por
    familia de gráfica.
    """

    figure.update_layout(
        font=dict(family=FUENTE_MARCA, size=12, color=COLOR_TEXTO),
        title=dict(
            x=0,
            xanchor="left",
            font=dict(family=FUENTE_MARCA, size=17, color=COLOR_TITULO),
        ),
        paper_bgcolor="white",
        plot_bgcolor="white",
        margin=dict(l=60, r=30, t=64, b=48),
        hovermode="closest",
        hoverlabel=dict(
            bgcolor="#1f2937",
            font=dict(color="white", family=FUENTE_MARCA),
        ),
    )

    # Ejes: rejilla horizontal suave, sin cajas cerradas arriba/derecha.
    figure.update_xaxes(
        showgrid=False,
        linecolor=COLOR_EJE,
    )
    figure.update_yaxes(
        showgrid=True,
        gridcolor=COLOR_REJILLA,
        zeroline=False,
        showline=False,
    )

    if tipo == "bar":
        figure.update_traces(marker_color=COLOR_MARCA)

    elif tipo == "line":
        figure.update_traces(
            line=dict(color=COLOR_MARCA),
            marker=dict(color=COLOR_MARCA),
        )

    elif tipo in ("pie", "donut"):
        # Una porción por categoría: la primera (la de mayor conteo, ya
        # que value_counts ordena descendente) va en rojo de marca y el
        # resto descienden en la escala de grises.
        etiquetas = figure.data[0].labels
        cantidad = len(etiquetas) if etiquetas is not None else 0
        figure.update_traces(
            marker=dict(
                colors=[PALETA_MARCA[i % len(PALETA_MARCA)]
                        for i in range(max(cantidad, 1))],
            ),
        )

    elif tipo == "funnel":
        etiquetas = figure.data[0].y
        cantidad = len(etiquetas) if etiquetas is not None else 0
        figure.update_traces(
            marker=dict(
                color=[PALETA_MARCA[i % len(PALETA_MARCA)]
                       for i in range(max(cantidad, 1))],
            ),
        )

    elif tipo == "waterfall":
        # Subidas en rojo de marca, bajadas en gris y el total en gris
        # oscuro (el estilo consultora de siempre, sin arcoíris).
        figure.update_traces(
            increasing=dict(marker=dict(color=COLOR_MARCA)),
            decreasing=dict(marker=dict(color="#9CA3AF")),
            totals=dict(marker=dict(color=COLOR_TENDENCIA)),
        )

    elif tipo == "combo":
        # Barras en rojo de marca + línea en gris oscuro.
        figure.update_traces(
            marker_color=COLOR_MARCA,
            selector=dict(type="bar"),
        )
        figure.update_traces(
            line=dict(color=COLOR_TENDENCIA, width=2),
            marker=dict(color=COLOR_TENDENCIA),
            selector=dict(type="scatter"),
        )

    elif tipo in ("scatter", "bubbles"):
        figure.update_traces(
            marker=dict(color=COLOR_MARCA, opacity=0.75),
        )



class ChartGenerator:
    """
    Genera gráficas a partir de un DataFrame de Pandas.
    """

    # ============================================================
    # TIPOS DE GRÁFICAS DISPONIBLES
    # ============================================================

    CHART_TYPES = {
        "bar": "Barras",
        "line": "Línea",
        "pie": "Pastel",
        "donut": "Anillo",
        "combo": "Barras + línea",
        "funnel": "Embudo",
        "waterfall": "Cascada",
        "scatter": "Dispersión",
        "bubbles": "Burbujas",
    }

    # Rangos de agrupación temporal disponibles para series de fechas.
    # Frecuencias válidas para pd.Series.dt.to_period en pandas 3.x
    TIME_GROUPS = {
        "D": "Diario",
        "W": "Semanal",
        "M": "Mensual",
        "Q": "Trimestral",
        "Y": "Anual",
    }

    # ============================================================
    # OBTENER GRÁFICAS COMPATIBLES
    # ============================================================

    def get_available_charts(self, column_type: str) -> list[dict]:
        """
        Devuelve las gráficas apropiadas según el tipo de columna.
        """

        if column_type == "numeric":
            return [
                {
                    "value": "bar",
                    "label": "📊 Barras"
                },
                {
                    "value": "line",
                    "label": "📈 Línea"
                },
                {
                    "value": "combo",
                    "label": "📊📈 Barras + línea"
                },
                {
                    "value": "scatter",
                    "label": "✦ Dispersión"
                },
                {
                    "value": "bubbles",
                    "label": "🫧 Burbujas"
                },
            ]

        if column_type == "categorical":
            return [
                {
                    "value": "bar",
                    "label": "📊 Barras"
                },
                {
                    "value": "pie",
                    "label": "🍰 Pastel"
                },
                {
                    "value": "donut",
                    "label": "🍩 Anillo"
                },
                {
                    "value": "funnel",
                    "label": "🔻 Embudo"
                },
                {
                    "value": "waterfall",
                    "label": "🌊 Cascada"
                },
            ]

        if column_type == "date":
            return [
                {
                    "value": "line",
                    "label": "📈 Línea"
                },
                {
                    "value": "bar",
                    "label": "📊 Barras"
                },
            ]

        if column_type == "boolean":
            return [
                {
                    "value": "bar",
                    "label": "📊 Barras"
                },
                {
                    "value": "pie",
                    "label": "🍰 Pastel"
                },
                {
                    "value": "donut",
                    "label": "🍩 Anillo"
                },
                {
                    "value": "funnel",
                    "label": "🔻 Embudo"
                },
            ]

        # Texto libre
        return [
            {
                "value": "bar",
                "label": "📊 Barras"
            }
        ]

    # ============================================================
    # GENERAR GRÁFICA
    # ============================================================

    def generate(
        self,
        dataframe: pd.DataFrame,
        column: str,
        chart_type: str,
        period: str | None = None,
        secondary_column: str | None = None,
        size_column: str | None = None,
    ) -> go.Figure:
        """
        Genera una gráfica utilizando la columna seleccionada.

        Parámetros opcionales:
        - period: frecuencia de agrupación ('D', 'W', 'M', 'Q', 'Y')
          para series temporales. Si no se indica, se infiere del rango.
        - secondary_column: segunda columna numérica (eje Y de la
          dispersión/burbujas y línea de la combinada).
        - size_column: tercera columna numérica que define el tamaño de
          la burbuja.
        """

        if column not in dataframe.columns:
            raise ValueError(
                f"La columna '{column}' no existe."
            )

        if secondary_column and secondary_column not in dataframe.columns:
            raise ValueError(
                f"La columna '{secondary_column}' no existe."
            )

        if size_column and size_column not in dataframe.columns:
            raise ValueError(
                f"La columna '{size_column}' no existe."
            )

        if chart_type not in self.CHART_TYPES:
            raise ValueError(
                f"Tipo de gráfica no soportado: {chart_type}"
            )

        series = dataframe[column]

        # ========================================================
        # BARRAS
        # ========================================================

        if chart_type == "bar":

            if pd.api.types.is_numeric_dtype(series):

                # BARRAS VERTICALES (decisión 2026-11-08): el eje X son
                # las filas del archivo (numeración 1-based, rotuladas
                # "Fila") y el eje Y el valor de la columna — la MISMA
                # convención de la gráfica de línea. Sustituye las
                # barras horizontales de fábrica (fila en Y, valor en
                # X), cuya barra crecía hacia la derecha y leía mal.
                figure = px.bar(
                    dataframe,
                    x=dataframe.index + 1,
                    y=column,
                    title=f"Distribución de {column}",
                    labels={"x": "Fila"},
                )

            else:

                counts = (
                    series
                    .value_counts()
                    .reset_index()
                )

                counts.columns = [
                    column,
                    "Cantidad"
                ]

                figure = px.bar(
                    counts,
                    x=column,
                    y="Cantidad",
                    title=f"Distribución de {column}"
                )

        # ========================================================
        # LÍNEA
        # ========================================================

        elif chart_type == "line":

            if pd.api.types.is_datetime64_any_dtype(series):

                # Periodo configurable o inferido según el rango de datos
                period = period or self._infer_time_period(
                    series.astype("datetime64[ns]")
                )

                grouped = (
                    series
                    .astype("datetime64[ns]")
                    .dt.to_period(period)
                    .dt.to_timestamp()
                    .value_counts()
                    .sort_index()
                    .reset_index()
                )

                grouped.columns = [
                    column,
                    "Cantidad"
                ]

                figure = px.line(
                    grouped,
                    x=column,
                    y="Cantidad",
                    markers=True,
                    title=f"Registros por {column} ({self.TIME_GROUPS.get(period, period)})"
                )

            else:

                figure = px.line(
                    dataframe,
                    x=dataframe.index + 1,
                    y=column,
                    markers=True,
                    title=f"Evolución de {column}",
                    labels={"x": "Fila"}
                )

        # ========================================================
        # PASTEL / ANILLO
        # ========================================================

        elif chart_type in ("pie", "donut"):

            counts = (
                series
                .value_counts()
                .reset_index()
            )

            counts.columns = [
                column,
                "Cantidad"
            ]

            figure = px.pie(
                counts,
                names=column,
                values="Cantidad",
                hole=0.55 if chart_type == "donut" else None,
                title=f"Distribución de {column}"
            )

        # ========================================================
        # COMBINADA (barras + línea)
        # ========================================================

        elif chart_type == "combo":

            if not secondary_column:
                raise ValueError(
                    "Para la gráfica combinada elige una segunda "
                    "columna numérica (la línea)."
                )

            barras = self._as_numeric(dataframe[column])
            linea = self._as_numeric(dataframe[secondary_column])

            if barras.isna().all() or linea.isna().all():
                raise ValueError(
                    f"Las columnas '{column}' y '{secondary_column}' "
                    "deben tener datos numéricos válidos."
                )

            filas = dataframe.index + 1

            figure = make_subplots(
                specs=[[{"secondary_y": True}]]
            )

            figure.add_trace(
                go.Bar(
                    x=filas,
                    y=barras,
                    name=column,
                ),
                secondary_y=False,
            )

            figure.add_trace(
                go.Scatter(
                    x=filas,
                    y=linea,
                    name=secondary_column,
                    mode="lines+markers",
                ),
                secondary_y=True,
            )

            figure.update_layout(
                title=f"{column} (barras) y {secondary_column} (línea)",
                xaxis_title="Fila",
                yaxis_title=column,
                yaxis2_title=secondary_column,
                legend=dict(
                    orientation="h",
                    yanchor="bottom",
                    y=1.02,
                    x=0,
                ),
            )

        # ========================================================
        # EMBUDO
        # ========================================================

        elif chart_type == "funnel":

            if pd.api.types.is_numeric_dtype(series):
                raise ValueError(
                    "El embudo se usa con columnas de categoría "
                    "(cada categoría es una etapa)."
                )

            conteos = self._top_conteos(series)

            if conteos.empty:
                raise ValueError(
                    f"La columna '{column}' no tiene datos para el "
                    "embudo."
                )

            figure = go.Figure(
                go.Funnel(
                    y=[str(etiqueta) for etiqueta in conteos.index],
                    x=[int(valor) for valor in conteos.values],
                    textinfo="value+percent initial",
                )
            )
            figure.update_layout(title=f"Embudo de {column}")

        # ========================================================
        # CASCADA
        # ========================================================

        elif chart_type == "waterfall":

            if pd.api.types.is_numeric_dtype(series):
                raise ValueError(
                    "La cascada se usa con columnas de categoría "
                    "(cada categoría aporta al total)."
                )

            conteos = self._top_conteos(series)

            if conteos.empty:
                raise ValueError(
                    f"La columna '{column}' no tiene datos para la "
                    "cascada."
                )

            etiquetas = [str(etiqueta) for etiqueta in conteos.index]
            valores = [int(valor) for valor in conteos.values]

            figure = go.Figure(
                go.Waterfall(
                    x=[*etiquetas, "Total"],
                    y=[*valores, int(conteos.sum())],
                    measure=["relative"] * len(etiquetas) + ["total"],
                    textposition="outside",
                )
            )
            figure.update_layout(title=f"Cascada de {column}")

        # ========================================================
        # DISPERSIÓN
        # ========================================================

        elif chart_type == "scatter":

            # Dispersión de dos variables numéricas con línea de tendencia
            if secondary_column:

                x_series = self._as_numeric(dataframe[column])
                y_series = self._as_numeric(dataframe[secondary_column])

                # Validar que ambas series tengan datos numericos validos
                if x_series.isna().all() or y_series.isna().all():
                    raise ValueError(
                        f"Las columnas '{column}' y '{secondary_column}' "
                        "deben contener datos numericos validos para dispersion."
                    )

                figure = px.scatter(
                    x=x_series,
                    y=y_series,
                    title=f"{column} vs {secondary_column}",
                    labels={"x": column, "y": secondary_column}
                )

                self._add_trend_line(
                    figure,
                    x_series,
                    y_series
                )

            # Dispersión simple de una variable (orden de filas)
            else:

                y_series = self._as_numeric(series)

                figure = px.scatter(
                    x=dataframe.index + 1,
                    y=y_series,
                    title=f"Dispersión de {column}",
                    labels={"x": "Fila", "y": column}
                )

        # ========================================================
        # BURBUJAS (dispersión con tamaño)
        # ========================================================

        elif chart_type == "bubbles":

            if not secondary_column or not size_column:
                raise ValueError(
                    "Para las burbujas elige la segunda columna (eje Y) "
                    "y la columna del tamaño."
                )

            x_series = self._as_numeric(dataframe[column])
            y_series = self._as_numeric(dataframe[secondary_column])
            size_series = self._as_numeric(dataframe[size_column]).abs()

            validos = (
                x_series.notna()
                & y_series.notna()
                & size_series.notna()
            )

            if not validos.any():
                raise ValueError(
                    f"Las columnas '{column}', '{secondary_column}' y "
                    f"'{size_column}' deben contener datos numéricos "
                    "válidos para las burbujas."
                )

            x_validos = x_series[validos]
            y_validos = y_series[validos]
            tamanos = size_series[validos]

            tamano_maximo = float(tamanos.max())

            marcador = dict(
                size=tamanos,
                sizemode="area",
                sizemin=4,
                color=COLOR_MARCA,
                opacity=0.65,
                line=dict(width=1, color="white"),
            )

            # Escala el área para que la burbuja mayor no tape la
            # gráfica (referencia de Plotly: 40 px de diámetro máximo).
            if tamano_maximo > 0:
                marcador["sizeref"] = 2.0 * tamano_maximo / (40.0 ** 2)

            figure = go.Figure(
                go.Scatter(
                    x=x_validos,
                    y=y_validos,
                    mode="markers",
                    marker=marcador,
                    customdata=tamanos,
                    hovertemplate=(
                        f"{column}: %{{x}}<br>"
                        f"{secondary_column}: %{{y}}<br>"
                        f"{size_column}: %{{customdata}}<extra></extra>"
                    ),
                )
            )

            figure.update_layout(
                title=(
                    f"{column} vs {secondary_column} "
                    f"(tamaño: {size_column})"
                ),
                xaxis_title=column,
                yaxis_title=secondary_column,
            )

        else:

            raise ValueError(
                f"No se pudo generar la gráfica: {chart_type}"
            )

        # ========================================================
        # CONFIGURACIÓN GENERAL (estilo de marca)
        # ========================================================

        _aplicar_estilo_marca(figure, chart_type)

        return figure

    def _infer_time_period(self, series: pd.Series) -> str:
        """
        Infiere la unidad de agrupación temporal idónea para una serie
        de fechas, basándose en el rango de tiempo abarcado.

        Devuelve una frecuencia válida para pd.to_period
        ('D', 'W', 'M', 'Q', 'Y').
        """

        if series.empty:
            return "M"

        try:
            days = (series.max() - series.min()).days

            if days <= 45:
                return "D"
            if days <= 180:
                return "W"
            if days <= 800:
                return "M"
            if days <= 1500:
                return "Q"
            return "Y"
        except (TypeError, ValueError):
            return "M"

    def _as_numeric(self, series: pd.Series) -> pd.Series:
        """
        Convierte una serie a numérica, limpiando previamente
        separadores de miles y símbolos de moneda.
        """

        return to_numeric(series)

    def _top_conteos(
        self, series: pd.Series, tope: int = 15
    ) -> pd.Series:
        """
        Conteos por categoría ordenados de mayor a menor, con un tope
        para que el embudo/cascada no se vuelvan una tira ilegible: las
        categorías que sobran se agrupan en "Otros" (suma de sus
        conteos). El total no se pierde.
        """

        conteos = series.value_counts(dropna=True)

        if len(conteos) <= tope:
            return conteos

        cabeza = conteos.iloc[:tope]
        resto = conteos.iloc[tope:]

        if resto.empty:
            return cabeza

        otros = pd.Series({"Otros": int(resto.sum())})

        return pd.concat([cabeza, otros])

    def _add_trend_line(
        self,
        figure: go.Figure,
        x: pd.Series,
        y: pd.Series
    ) -> None:
        """
        Añade una recta de tendencia (regresión lineal simple) a un gráfico
        de dispersión usando numpy, sin dependencias adicionales.
        """

        clean = pd.concat([x, y], axis=1).dropna()

        if len(clean) < 2:
            return

        xv = clean.iloc[:, 0].astype(float).to_numpy()
        yv = clean.iloc[:, 1].astype(float).to_numpy()

        slope, intercept = np.polyfit(xv, yv, 1)

        x_range = np.linspace(xv.min(), xv.max(), 50)

        figure.add_trace(
            go.Scatter(
                x=x_range,
                y=slope * x_range + intercept,
                mode="lines",
                name="Tendencia",
                line={
                    "color": COLOR_TENDENCIA,
                    "dash": "dash",
                    "width": 2,
                },
                hovertemplate="y = %{y:.2f}<extra>Tendencia</extra>",
            )
        )
