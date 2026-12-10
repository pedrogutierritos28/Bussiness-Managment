"""
"Resumen por": agrupar y totalizar (pestaña del analizador, 2026-12-07).

Capa PURA (sin Dash). Responde la pregunta que el constructor de una
sola columna no puede: «¿cuánto vendí por cliente?», «¿cuántos
registros por mes?», «¿cuál es el promedio por región?».

Tres piezas:

- Dimensión: la columna por la que se agrupa (cliente, región, mes...).
- Medida: la columna que se suma/promedia (o "número de registros").
- Agregación: suma, promedio o conteo.

El resultado se acota a las categorías con mayor valor (el resto no se
descarta del cálculo de participantes, solo de la tabla y la gráfica):
con 200 clientes, una tabla de 200 filas no se lee.
"""

import pandas as pd
import plotly.express as px

from services.chart_generator import _aplicar_estilo_marca
from services.normalization import to_numeric

# Opción de medida que no requiere columna numérica.
OPCION_CONTEO = "__conteo__"

# Filas que se muestran (el resto del ranking no se dibuja).
TOPE_FILAS = 15

AGREGACIONES = {
    "suma": "Suma",
    "promedio": "Promedio",
    "conteo": "Conteo",
}

ETIQUETAS_MEDIDA = {
    "suma": "Total",
    "promedio": "Promedio",
    "conteo": "Registros",
}

TIPOS_DIMENSION = ("categorical", "text", "date", "boolean", "numeric")


def _nombre(columna) -> str:
    return str((columna or {}).get("name") or "")


def _columnas(analysis) -> list:
    return (analysis or {}).get("column_info") or []


def opciones_dimension(analysis) -> list[dict]:
    """
    Columnas por las que tiene sentido agrupar. Se omiten los
    identificadores/folios (agrupar por folio siempre da 1 por fila) y
    se ordenan primero las categóricas/texto/fecha.
    """

    orden = {"categorical": 0, "text": 1, "date": 2, "boolean": 3, "numeric": 4}

    columnas = [
        columna
        for columna in _columnas(analysis)
        if columna.get("type") in TIPOS_DIMENSION
        and not columna.get("identifier")
        and int(columna.get("unique") or 0) > 1
    ]

    columnas.sort(key=lambda columna: orden.get(columna.get("type"), 9))

    return [
        {"label": _nombre(columna), "value": _nombre(columna)}
        for columna in columnas
    ]


def opciones_medida(analysis) -> list[dict]:
    """
    Medidas disponibles: las columnas numéricas (no identificadores) y
    siempre "Número de registros" al final.
    """

    numericas = [
        columna
        for columna in _columnas(analysis)
        if columna.get("type") == "numeric" and not columna.get("identifier")
    ]

    opciones = [
        {"label": _nombre(columna), "value": _nombre(columna)}
        for columna in numericas
    ]

    opciones.append(
        {"label": "Número de registros", "value": OPCION_CONTEO}
    )

    return opciones


def _etiqueta_dimension(valor) -> str:
    """Texto legible de la categoría; agrupa vacíos en «(sin dato)»."""

    texto = str(valor).strip()

    if not texto or texto.lower() in ("nan", "none", "nat"):
        return "(sin dato)"

    return texto


def agregar(
    dataframe: pd.DataFrame,
    dimension: str,
    medida: str,
    agregacion: str = "suma",
) -> dict:
    """
    Agrupa `dataframe` por `dimension` y calcula `agregacion` sobre
    `medida`.

    Devuelve:

        {
          "dimension": str,
          "medida": str,
          "agregacion": str,
          "etiqueta": "Total" | "Promedio" | "Registros",
          "filas": [{"dimension": str, "valor": float}, ...],
          "total": float,            # suma/promedio global (no del top)
          "categorias": int,         # categorías reales antes del tope
        }

    Lanza ValueError con un mensaje de usuario si los parámetros no
    aplican al archivo (el callback lo muestra como warning sin destruir
    el resultado anterior).
    """

    if dataframe is None or dataframe.empty:
        raise ValueError("El archivo no tiene datos para resumir.")

    if dimension not in dataframe.columns:
        raise ValueError("Elige una columna válida para agrupar.")

    if medida != OPCION_CONTEO and medida not in dataframe.columns:
        raise ValueError("Elige una medida válida para totalizar.")

    agregacion = agregacion if agregacion in AGREGACIONES else "suma"

    etiquetas = dataframe[dimension].map(_etiqueta_dimension)

    trabajo = pd.DataFrame({"dimension": etiquetas})

    if medida == OPCION_CONTEO:
        # Contar registros: cada fila vale 1, sin importar la columna.
        trabajo["valor"] = 1.0
        agregacion = "conteo"
    else:
        trabajo["valor"] = to_numeric(dataframe[medida])

    trabajo = trabajo.dropna(subset=["valor"])

    if trabajo.empty:
        raise ValueError(
            "La medida elegida no tiene valores numéricos para totalizar."
        )

    if agregacion == "promedio":
        serie = trabajo.groupby("dimension")["valor"].mean()
        total_global = float(trabajo["valor"].mean())
    elif agregacion == "conteo":
        serie = trabajo.groupby("dimension")["valor"].count().astype(float)
        total_global = float(len(trabajo))
    else:
        serie = trabajo.groupby("dimension")["valor"].sum()
        total_global = float(trabajo["valor"].sum())

    serie = serie.sort_values(ascending=False)

    filas = [
        {"dimension": str(categoria), "valor": float(valor)}
        for categoria, valor in serie.head(TOPE_FILAS).items()
    ]

    return {
        "dimension": dimension,
        "medida": medida,
        "medida_etiqueta": (
            "Número de registros"
            if medida == OPCION_CONTEO
            else medida
        ),
        "agregacion": agregacion,
        "etiqueta": ETIQUETAS_MEDIDA.get(agregacion, "Total"),
        "filas": filas,
        "total": total_global,
        "categorias": int(len(serie)),
    }


def figura_resumen(resultado: dict):
    """
    Barras del ranking (la primera categoría es la de mayor valor). Con
    el mismo estilo de marca que el resto de las gráficas de la app.
    """

    filas = (resultado or {}).get("filas") or []

    if not filas:
        return None

    tabla = pd.DataFrame(filas)

    # La barra más alta arriba: orden ascendente en el eje Y.
    tabla = tabla.iloc[::-1]

    if resultado.get("medida") == OPCION_CONTEO:
        titulo = f"Registros por {resultado.get('dimension') or ''}"
    else:
        titulo = (
            f"{resultado.get('etiqueta') or 'Total'} de "
            f"{resultado.get('medida_etiqueta') or resultado.get('medida') or ''} "
            f"por {resultado.get('dimension') or ''}"
        )

    figura = px.bar(
        tabla,
        x="valor",
        y="dimension",
        orientation="h",
        title=titulo,
    )

    _aplicar_estilo_marca(figura, "bar")

    figura.update_layout(
        xaxis_title=resultado.get("etiqueta") or "Total",
        yaxis_title=resultado.get("dimension") or "",
        height=420,
    )

    figura.update_xaxes(showgrid=True, gridcolor="#eef0f3")
    figura.update_yaxes(showgrid=False)

    return figura
