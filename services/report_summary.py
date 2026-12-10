"""
Resumen en texto del reporte PDF: frases en español generadas por reglas.

Este módulo NO sabe nada de Dash, de kaleido ni de PDF: recibe un
DataFrame y los parámetros de UNA gráfica, y devuelve una o dos frases
con hechos calculados. Es la capa que permite testear el texto sin
navegador ni red.

Reglas de redacción (deliberadas, no "mejorables" a gusto):

    - Las columnas se nombran TAL CUAL vienen del archivo, entre
      comillas. No se traducen ni se interpretan: si la columna se llama
      "Ventas_2", el texto dice "Ventas_2".
    - Solo se afirman hechos calculados sobre los datos. Nada de
      "aumentó porque", "se debe a", "conviene" ni comparaciones con
      otros archivos: no sabemos qué significan las columnas.
    - Con datos insuficientes se dice eso, no se inventa una frase.

Equivalencia de cuartiles con Plotly: Plotly dibuja la caja con
`quartilemethod="linear"` por defecto, que es la interpolación R-7 de
`numpy.percentile`. Verificado contra una caja renderizada por Plotly
(mismo caso fijo, ver tests/test_report_summary.py): Plotly ubica
q1=3.25, mediana=5.5 y q3=7.75 para [1..9, 15], y dibuja exactamente 1
atípico (15), el mismo que marca la regla 1.5 x IQR.
"""

import math

import pandas as pd

from services.normalization import to_numeric


# Tipos de gráfica que este módulo sabe describir. Debe coincidir con
# ChartGenerator.CHART_TYPES; hay un test que lo verifica.
# 2026-12-08: fuera histograma y caja, dentro anillo, combinada,
# embudo, cascada y burbujas. Los textos de histograma/caja se
# conservan más abajo solo para payloads VIEJOS guardados en la Bóveda
# (un reporte antiguo debe seguir abriendo).
TIPOS_SOPORTADOS = (
    "bar",
    "line",
    "pie",
    "donut",
    "combo",
    "funnel",
    "waterfall",
    "scatter",
    "bubbles",
)

NOMBRES_TIPO = {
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

NOMBRES_PERIODO = {
    "D": "diario",
    "W": "semanal",
    "M": "mensual",
    "Q": "trimestral",
    "Y": "anual",
}

NOMBRES_PERIODO_PLURAL = {
    "D": "diarios",
    "W": "semanales",
    "M": "mensuales",
    "Q": "trimestrales",
    "Y": "anuales",
}

SIN_DATOS = "No hay datos suficientes en {columna} para describir esta gráfica."


# ============================================================
# FORMATO
# ============================================================

def _numero(valor, decimales: int = 2) -> str:
    """Número en formato es-MX (1,234.56) sin depender del locale."""

    try:
        numero = float(valor)
    except (TypeError, ValueError):
        return "—"

    if math.isnan(numero) or math.isinf(numero):
        return "—"

    texto = f"{numero:,.{decimales}f}"

    if "." in texto:
        texto = texto.rstrip("0").rstrip(".")

    return texto


def _porcentaje(parte: float, total: float) -> str:
    """Porcentaje con un decimal ("37.5 %"); "—" si no es calculable."""

    if not total:
        return "—"

    return f"{100 * parte / total:.1f} %"


def _cita(nombre) -> str:
    """Nombre de columna o categoría, entre comillas, sin alterarlo."""

    return f'"{nombre}"'


def _plural(cantidad: int, singular: str, plural: str) -> str:
    """Concordancia mínima de número: "1 registro" / "2 registros"."""

    return f"{cantidad} {singular if cantidad == 1 else plural}"


# ============================================================
# PREPARACIÓN DE SERIES
# ============================================================

def _serie_valida(dataframe: pd.DataFrame, columna: str) -> pd.Series:
    """
    Serie de la columna sin nulos ni cadenas vacías (que en Excel suelen
    ser "celdas en blanco" y no una categoría real).
    """

    serie = dataframe[columna]

    serie = serie[serie.notna()]

    if pd.api.types.is_object_dtype(serie) or isinstance(
        serie.dtype, pd.StringDtype
    ):
        texto = serie.astype(str).str.strip()
        serie = serie[texto != ""]

    return serie


def _serie_numerica(dataframe: pd.DataFrame, columna: str) -> pd.Series:
    """
    Serie convertida a número con el mismo criterio que las gráficas
    (limpia separadores de miles y símbolos de moneda).
    """

    return to_numeric(dataframe[columna]).dropna()


def _es_fecha(serie: pd.Series) -> bool:
    return bool(pd.api.types.is_datetime64_any_dtype(serie))


def _periodo_inferido(serie: pd.Series) -> str:
    """
    Espejo de ChartGenerator._infer_time_period.

    Se duplica a propósito para que este módulo no dependa del generador
    de gráficas; hay un test que compara ambas implementaciones para
    distintos rangos de fechas.
    """

    if serie.empty:
        return "M"

    try:
        dias = (serie.max() - serie.min()).days

        if dias <= 45:
            return "D"
        if dias <= 180:
            return "W"
        if dias <= 800:
            return "M"
        if dias <= 1500:
            return "Q"
        return "Y"
    except (TypeError, ValueError):
        return "M"


def _conteos(serie: pd.Series) -> pd.Series:
    """Frecuencias ordenadas de mayor a menor."""

    return serie.value_counts()


# ============================================================
# DESCRIPCIÓN DE LA FIGURA (título de la tarjeta y del PDF)
# ============================================================

def descripcion_figura(
    tipo: str,
    columna: str,
    secundaria: str | None = None,
    periodo: str | None = None,
) -> str:
    """
    Etiqueta corta y estable de una gráfica: "Barras — "Región"".

    La usan la tarjeta del reporte y el encabezado de cada figura en el
    PDF, para que digan exactamente lo mismo.
    """

    nombre = NOMBRES_TIPO.get(tipo, tipo)

    descripcion = f'{nombre} — "{columna}"'

    if tipo in ("scatter", "bubbles") and secundaria:
        descripcion += f' vs "{secundaria}"'

    if tipo == "combo" and secundaria:
        descripcion += f' y "{secundaria}"'

    if tipo == "line" and periodo:
        descripcion += f" ({NOMBRES_PERIODO.get(periodo, periodo)})"

    return descripcion


# ============================================================
# REGLAS POR TIPO DE GRÁFICA
# ============================================================

def _resumen_categorias(serie: pd.Series, columna: str) -> str:
    """Barras/pastel sobre una columna categórica o de texto."""

    conteos = _conteos(serie)

    if conteos.empty:
        return SIN_DATOS.format(columna=_cita(columna))

    total = int(conteos.sum())
    distintas = len(conteos)
    maximo = int(conteos.iloc[0])

    empatadas = [valor for valor, cuenta in conteos.items() if cuenta == maximo]

    if len(empatadas) > 1:
        lista = ", ".join(_cita(valor) for valor in empatadas[:-1])
        ultima = _cita(empatadas[-1])
        apertura = (
            f"{_cita(columna)} tiene "
            f"{_plural(distintas, 'valor distinto', 'valores distintos')} "
            f"sobre {_plural(total, 'registro con dato', 'registros con dato')}. "
            f"Hay un empate en la frecuencia máxima entre {lista} y {ultima}, "
            f"con {_plural(maximo, 'registro cada uno', 'registros cada uno')} "
            f"({_porcentaje(maximo, total)})."
        )
    else:
        apertura = (
            f"{_cita(columna)} tiene "
            f"{_plural(distintas, 'valor distinto', 'valores distintos')} "
            f"sobre {_plural(total, 'registro con dato', 'registros con dato')}. "
            f"El más frecuente es {_cita(conteos.index[0])}, con "
            f"{_plural(maximo, 'registro', 'registros')} "
            f"({_porcentaje(maximo, total)})."
        )

    siguientes = conteos.iloc[1:3]

    if not siguientes.empty:
        detalle = ", ".join(
            f"{_cita(valor)} ({int(cuenta)}; {_porcentaje(cuenta, total)})"
            for valor, cuenta in siguientes.items()
        )
        apertura += f" Le siguen {detalle}."

    return apertura


def _resumen_concentracion(serie: pd.Series, columna: str) -> str:
    """Pastel: cuántas categorías concentran el 80 % de los registros."""

    conteos = _conteos(serie)

    if conteos.empty:
        return SIN_DATOS.format(columna=_cita(columna))

    total = int(conteos.sum())
    acumulado = 0
    necesarias = 0

    for cuenta in conteos:
        acumulado += int(cuenta)
        necesarias += 1

        if acumulado / total >= 0.8:
            break

    return (
        f"Las {necesarias} categorías más frecuentes de "
        f"{len(conteos)} concentran el 80 % de los "
        f"{_plural(total, 'registro', 'registros')} "
        f"({_porcentaje(acumulado, total)} exactamente)."
    )


def _resumen_numerica_simple(
    serie: pd.Series, columna: str, contexto: str
) -> str:
    """Barras/línea sobre una columna numérica."""

    if serie.empty:
        return SIN_DATOS.format(columna=_cita(columna))

    return (
        f"{contexto} {_cita(columna)} tiene "
        f"{_plural(len(serie), 'valor con dato', 'valores con dato')}, "
        f"de {_numero(serie.min())} a {_numero(serie.max())}, "
        f"con media {_numero(serie.mean())}."
    )


def _resumen_serie_temporal(serie: pd.Series, columna: str, periodo: str | None) -> str:
    """Línea sobre una columna de fecha: registros por periodo."""

    fechas = pd.to_datetime(serie, errors="coerce").dropna()

    if fechas.empty:
        return SIN_DATOS.format(columna=_cita(columna))

    periodo = periodo or _periodo_inferido(fechas)

    agrupado = fechas.dt.to_period(periodo).value_counts().sort_index()

    if len(agrupado) == 1:
        unico = agrupado.index[0]

        return (
            f"{_cita(columna)} abarca del {fechas.min():%d/%m/%Y} al "
            f"{fechas.max():%d/%m/%Y}, pero todos los registros "
            f"({int(agrupado.iloc[0])}) caen en un solo periodo "
            f"{NOMBRES_PERIODO.get(periodo, periodo)} ({unico})."
        )

    primero, ultimo = agrupado.index[0], agrupado.index[-1]
    valor_primero = int(agrupado.iloc[0])
    valor_ultimo = int(agrupado.iloc[-1])

    if valor_primero:
        variacion = (
            f"un cambio de {_porcentaje(valor_ultimo - valor_primero, valor_primero)}"
        )
    else:
        variacion = "una variación porcentual no calculable (el primer periodo es 0)"

    return (
        f"{_cita(columna)} abarca del {fechas.min():%d/%m/%Y} al "
        f"{fechas.max():%d/%m/%Y} y se agrupa en {len(agrupado)} periodos "
        f"{NOMBRES_PERIODO_PLURAL.get(periodo, periodo)}. El primero "
        f"({primero}) tiene "
        f"{_plural(valor_primero, 'registro', 'registros')} y el último "
        f"({ultimo}) {_plural(valor_ultimo, 'registro', 'registros')}: "
        f"{variacion}."
    )


def _resumen_histograma(serie: pd.Series, columna: str, nbins: int | None) -> str:
    """
    Histograma: distribución por rango y dispersión.

    NO se afirma qué barra tiene más registros: en Plotly `nbins` es una
    sugerencia y el número real de barras lo decide el navegador, así que
    cualquier afirmación sobre "la barra más alta" podría no coincidir con
    la imagen.
    """

    if serie.empty:
        return SIN_DATOS.format(columna=_cita(columna))

    barras = f"{nbins} barras solicitadas" if nbins else "barras automáticas"

    frase = (
        f"El histograma de {_cita(columna)} ({barras}) describe "
        f"{_plural(len(serie), 'valor', 'valores')} entre "
        f"{_numero(serie.min())} y "
        f"{_numero(serie.max())}, con media {_numero(serie.mean())} y "
        f"mediana {_numero(serie.median())}."
    )

    desviacion = serie.std()

    if len(serie) > 1 and pd.notna(desviacion) and desviacion > 0:
        dentro = serie.between(
            serie.mean() - desviacion, serie.mean() + desviacion
        ).sum()

        frase += (
            f" El {_porcentaje(dentro, len(serie))} de los valores queda a "
            f"menos de una desviación estándar de la media "
            f"({_numero(desviacion)})."
        )

    return frase


def estadisticas_caja(serie: pd.Series) -> dict:
    """
    Cuartiles, bigotes y atípicos con el criterio de Plotly
    (`quartilemethod="linear"` = interpolación R-7 de numpy) y la regla
    de 1.5 x IQR para los atípicos.

    Se expone aparte de `_resumen_caja` porque los tests la verifican
    contra el caso fijo que dibuja Plotly.
    """

    valores = serie.dropna()

    if valores.empty:
        return {}

    q1 = float(valores.quantile(0.25, interpolation="linear"))
    mediana = float(valores.quantile(0.5, interpolation="linear"))
    q3 = float(valores.quantile(0.75, interpolation="linear"))
    iqr = q3 - q1

    limite_inferior = q1 - 1.5 * iqr
    limite_superior = q3 + 1.5 * iqr

    atipicos = valores[
        (valores < limite_inferior) | (valores > limite_superior)
    ]

    return {
        "n": int(len(valores)),
        "q1": q1,
        "mediana": mediana,
        "q3": q3,
        "iqr": iqr,
        "limite_inferior": limite_inferior,
        "limite_superior": limite_superior,
        "atipicos": int(len(atipicos)),
        "minimo": float(valores.min()),
        "maximo": float(valores.max()),
    }


def _resumen_caja(serie: pd.Series, columna: str) -> str:
    datos = estadisticas_caja(serie)

    if not datos:
        return SIN_DATOS.format(columna=_cita(columna))

    if datos["atipicos"]:
        atipicos = (
            f"{datos['atipicos']} de esos valores quedan fuera de los "
            f"bigotes (por debajo de {_numero(datos['limite_inferior'])} o "
            f"por encima de {_numero(datos['limite_superior'])})."
        )
    else:
        atipicos = (
            "Ningún valor queda fuera de los bigotes "
            f"(límites {_numero(datos['limite_inferior'])} y "
            f"{_numero(datos['limite_superior'])})."
        )

    return (
        f"La caja de {_cita(columna)} resume "
        f"{_plural(datos['n'], 'valor', 'valores')}: primer "
        f"cuartil {_numero(datos['q1'])}, mediana {_numero(datos['mediana'])} "
        f"y tercer cuartil {_numero(datos['q3'])} (rango intercuartílico "
        f"{_numero(datos['iqr'])}). {atipicos} El mínimo es "
        f"{_numero(datos['minimo'])} y el máximo {_numero(datos['maximo'])}."
    )


def _etiqueta_correlacion(coeficiente: float) -> str:
    """Etiqueta convencional del |r| de Pearson (hecho, no interpretación)."""

    magnitud = abs(coeficiente)

    if magnitud < 0.2:
        grado = "muy baja"
    elif magnitud < 0.4:
        grado = "baja"
    elif magnitud < 0.6:
        grado = "moderada"
    elif magnitud < 0.8:
        grado = "alta"
    else:
        grado = "muy alta"

    sentido = "positiva" if coeficiente >= 0 else "negativa"

    return f"{sentido} {grado}"


def _resumen_dispersion(
    dataframe: pd.DataFrame, columna: str, secundaria: str | None
) -> str:
    x = _serie_numerica(dataframe, columna)

    if secundaria:
        y = _serie_numerica(dataframe, secundaria)
        nombre_y = _cita(secundaria)
    else:
        y = pd.Series(range(1, len(dataframe) + 1), index=dataframe.index)
        nombre_y = "el número de fila"

    pares = pd.concat([x, y], axis=1).dropna()

    if len(pares) < 2:
        return SIN_DATOS.format(columna=_cita(columna))

    x_validos = pares.iloc[:, 0]
    y_validos = pares.iloc[:, 1]

    # Con una serie constante la correlación no existe (0/0): se evita
    # el RuntimeWarning de numpy y se informa el hecho.
    if x_validos.std() == 0 or y_validos.std() == 0:
        correlacion = float("nan")
    else:
        correlacion = x_validos.corr(y_validos)

    if pd.isna(correlacion):
        correlacion_texto = (
            "El coeficiente de Pearson no es calculable (una de las series "
            "es constante)."
        )
    else:
        correlacion_texto = (
            f"El coeficiente de Pearson entre {_cita(columna)} y {nombre_y} "
            f"es {_numero(correlacion, 3)} (correlación lineal "
            f"{_etiqueta_correlacion(correlacion)})."
        )

    return (
        f"Se grafican {_plural(len(pares), 'par con dato', 'pares con dato')}. "
        f"{correlacion_texto} {_cita(columna)} va de "
        f"{_numero(x_validos.min())} a {_numero(x_validos.max())} y "
        f"{nombre_y} de {_numero(y_validos.min())} a "
        f"{_numero(y_validos.max())}."
    )


def _resumen_embudo(serie: pd.Series, columna: str) -> str:
    """Embudo: etapas por frecuencia, de la mayor a la menor."""

    conteos = _conteos(serie)

    if conteos.empty:
        return SIN_DATOS.format(columna=_cita(columna))

    total = int(conteos.sum())
    primera, ultima = conteos.index[0], conteos.index[-1]
    valor_primera, valor_ultima = int(conteos.iloc[0]), int(conteos.iloc[-1])

    cierre = (
        f"La etapa más frecuente es {_cita(primera)}, con "
        f"{_plural(valor_primera, 'registro', 'registros')}, y la menos "
        f"frecuente es {_cita(ultima)}, con "
        f"{_plural(valor_ultima, 'registro', 'registros')}."
    )

    if valor_primera > 0:
        cierre += (
            f" La última representa {_porcentaje(valor_ultima, valor_primera)} "
            f"de la primera sobre {_plural(total, 'registro', 'registros')}."
        )

    return _resumen_categorias(serie, columna) + " " + cierre


def _resumen_cascada(serie: pd.Series, columna: str) -> str:
    """Cascada: aporte de cada categoría al total de registros."""

    conteos = _conteos(serie)

    if conteos.empty:
        return SIN_DATOS.format(columna=_cita(columna))

    total = int(conteos.sum())
    lider = conteos.index[0]
    valor_lider = int(conteos.iloc[0])

    return (
        _resumen_categorias(serie, columna)
        + f" La cascada suma {_plural(total, 'registro', 'registros')} y "
        f"{_cita(lider)} aporta {_porcentaje(valor_lider, total)}."
    )


def _resumen_combinada(
    dataframe: pd.DataFrame, columna: str, secundaria: str | None
) -> str:
    """Barras + línea: dos series numéricas comparadas."""

    if not secundaria:
        return SIN_DATOS.format(columna=_cita(columna))

    barras = _serie_numerica(dataframe, columna)
    linea = _serie_numerica(dataframe, secundaria)

    if barras.empty or linea.empty:
        return SIN_DATOS.format(columna=_cita(columna))

    return (
        f"La gráfica combina {_cita(columna)} en barras (de "
        f"{_numero(barras.min())} a {_numero(barras.max())}) y "
        f"{_cita(secundaria)} en línea (de {_numero(linea.min())} a "
        f"{_numero(linea.max())}), sobre "
        f"{_plural(len(dataframe), 'registro', 'registros')}. "
        "Cada serie conserva su propia escala."
    )


# ============================================================
# API PÚBLICA
# ============================================================

def resumen_grafica(
    dataframe: pd.DataFrame,
    *,
    tipo: str,
    columna: str,
    secundaria: str | None = None,
    periodo: str | None = None,
    nbins: int | None = None,
) -> str:
    """
    Comentario del reporte para UNA gráfica.

    Nunca lanza excepción por datos: si falta la columna o no hay valores,
    devuelve una frase que lo dice. Un fallo del reporte no debe tumbar el
    análisis que el usuario ya tiene en pantalla.
    """

    if dataframe is None or columna not in getattr(dataframe, "columns", []):
        return SIN_DATOS.format(columna=_cita(columna)).replace(
            "No hay datos suficientes en", "No se encontró la columna"
        )

    serie = _serie_valida(dataframe, columna)

    if tipo == "bar":
        if _es_fecha(serie) or pd.api.types.is_numeric_dtype(serie):
            if pd.api.types.is_numeric_dtype(serie) and not _es_fecha(serie):
                numerica = _serie_numerica(dataframe, columna)

                return _resumen_numerica_simple(
                    numerica, columna, "La gráfica de barras de"
                )

            return _resumen_serie_temporal(serie, columna, periodo)

        return _resumen_categorias(serie, columna)

    if tipo == "pie":
        return (
            _resumen_categorias(serie, columna)
            + " "
            + _resumen_concentracion(serie, columna)
        )

    if tipo == "donut":
        # Mismo mensaje que el pastel: un anillo es un pastel con hueco.
        return (
            _resumen_categorias(serie, columna)
            + " "
            + _resumen_concentracion(serie, columna)
        )

    if tipo == "funnel":
        return _resumen_embudo(serie, columna)

    if tipo == "waterfall":
        return _resumen_cascada(serie, columna)

    if tipo == "combo":
        return _resumen_combinada(dataframe, columna, secundaria)

    if tipo == "line":
        if _es_fecha(serie):
            return _resumen_serie_temporal(serie, columna, periodo)

        numerica = _serie_numerica(dataframe, columna)

        if len(numerica) < 2:
            return SIN_DATOS.format(columna=_cita(columna))

        return (
            f"La línea de {_cita(columna)} recorre {len(numerica)} valores: "
            f"empieza en {_numero(numerica.iloc[0])} y termina en "
            f"{_numero(numerica.iloc[-1])}, con mínimo {_numero(numerica.min())} "
            f"y máximo {_numero(numerica.max())}."
        )

    if tipo == "scatter":
        return _resumen_dispersion(dataframe, columna, secundaria)

    if tipo == "bubbles":
        return _resumen_dispersion(dataframe, columna, secundaria)

    # Tipos retirados (histograma y caja): solo para payloads viejos de
    # la Bóveda. La UI ya no los ofrece.
    if tipo == "histogram":
        return _resumen_histograma(
            _serie_numerica(dataframe, columna), columna, nbins
        )

    if tipo == "box":
        return _resumen_caja(_serie_numerica(dataframe, columna), columna)

    return SIN_DATOS.format(columna=_cita(columna))


def encabezado_archivo(nombre_archivo: str, dataframe: pd.DataFrame) -> str:
    """
    Primera frase del resumen: contexto del archivo de origen.

    A propósito NO incluye métricas de calidad (completitud, duplicados,
    vacíos): el alcance del reporte es gráficas + texto, sin tabla de
    calidad.
    """

    filas = len(dataframe) if dataframe is not None else 0
    columnas = len(dataframe.columns) if dataframe is not None else 0

    nombre = (nombre_archivo or "el archivo").strip()

    return (
        f'El archivo "{nombre}" contiene '
        f"{_plural(filas, 'registro', 'registros')} y "
        f"{_plural(columnas, 'columna', 'columnas')}."
    )


def componer_resumen(encabezado: str, comentarios: list[str]) -> str:
    """Une el encabezado y los comentarios de las figuras en un texto."""

    partes = [parte for parte in [encabezado, *comentarios] if parte]

    return "\n".join(partes)


def introduccion_automatica(archivos, total_graficas: int) -> str:
    """
    Párrafo de introducción del reporte, por REGLAS (sin LLM ni red):
    dice qué se analiza y con cuántas gráficas. Igual que el resto del
    módulo, solo afirma hechos: los nombres de archivo van TAL CUAL,
    entre comillas; con varios archivos los lista todos (la mezcla es
    válida en la plantilla Ejecutivo).

    Sin gráficas devuelve "" para que la plantilla omita la sección.
    """

    if not total_graficas or total_graficas < 1:
        return ""

    a_n = _plural(int(total_graficas), "gráfica", "gráficas")
    archivos = [a for a in (archivos or []) if a]

    if len(archivos) == 1:
        return (
            f"El presente reporte sintetiza el análisis del archivo "
            f"{_cita(archivos[0])} en {a_n}."
        )

    if archivos:

        if len(archivos) == 2:
            lista = f"{_cita(archivos[0])} y {_cita(archivos[1])}"
        else:
            inicio = ", ".join(_cita(a) for a in archivos[:-1])
            lista = f"{inicio} y {_cita(archivos[-1])}"

        return (
            f"El presente reporte sintetiza el análisis de los archivos "
            f"{lista} en {a_n}."
        )

    return f"El presente reporte sintetiza {a_n} del análisis de datos."
