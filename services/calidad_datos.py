"""
Revisión de CALIDAD de datos para la pestaña "Calidad" (2026-12-07).

Capa PURA (sin Dash, sin red). Señala, no edita: la app nunca modifica
celdas del Excel; dice qué conviene corregir en el archivo y volver a
subirlo.

Se calcula UNA vez, dentro de `ExcelAnalyzer.analyze` (que tiene el
DataFrame), y viaja dentro del propio análisis (`result["calidad"]`).
Así también está disponible al reabrir un archivo desde la Bóveda o
Compartidos, sin recalcular al navegar. Los análisis viejos que no
traen ese bloque degradan al subconjunto que sale de `quality_summary`
y `column_info` (ver `desde_analisis`).

Todo el módulo es tolerante a fallos: un chequeo que no aplica o que
falla se omite; nunca tumba el análisis del archivo.
"""

import pandas as pd

from services.normalization import to_numeric


# Verdes/amarillos/rojos por completitud global.
UMBRAL_VERDE = 95.0
UMBRAL_AMARILLO = 80.0

ORDEN_SEVERIDAD = {"alta": 0, "media": 1, "baja": 2}

# Un valor es atípico si cae fuera de 1.5 veces el rango intercuartílico
# (la misma regla de la caja y bigotes que dibuja Plotly).
IQR_FACTOR = 1.5

# Con menos de estas observaciones válidas el rango intercuartílico no
# dice nada.
MIN_OBS_ATIPICOS = 8

# Si "fuera de rango" hay más de esta fracción, no son atípicos: es la
# forma de la distribución.
MAX_FRACCION_ATIPICOS = 0.25


def semaforo(puntaje) -> str:
    """verde / amarillo / rojo según la completitud global."""

    try:
        puntaje = float(puntaje)
    except (TypeError, ValueError):
        return "rojo"

    if puntaje >= UMBRAL_VERDE:
        return "verde"

    if puntaje >= UMBRAL_AMARILLO:
        return "amarillo"

    return "rojo"


def _estado_columna(pct_lleno) -> str:
    """Estado visual de una columna según su porcentaje lleno."""

    if pct_lleno >= 98:
        return "ok"

    if pct_lleno >= 85:
        return "media"

    return "baja"


def _resumen_columna(columna) -> dict:
    total = int(columna.get("total") or 0)
    vacios = int(columna.get("total_missing") or 0)

    pct_lleno = round(100 * (total - vacios) / total, 1) if total else 100.0

    return {
        "nombre": str(columna.get("name") or ""),
        "tipo": columna.get("type") or "text",
        "vacios": vacios,
        "pct_lleno": pct_lleno,
        "estado": _estado_columna(pct_lleno),
    }


def _hallazgo(titulo, detalle, severidad="media", columna=None) -> dict:
    return {
        "titulo": titulo,
        "detalle": detalle,
        "severidad": severidad,
        "columna": columna,
    }


def _hallazgos_del_analisis(result) -> list:
    """
    Chequeos que salen del análisis ya calculado (no necesitan el
    DataFrame): duplicados, columnas vacías, plantillas en cero y
    folios repetidos.
    """

    hallazgos = []

    quality = result.get("quality_summary") or {}
    filas = int(result.get("rows") or 0)

    duplicados = int(quality.get("duplicate_rows") or 0)

    if duplicados > 0:
        proporcion = (duplicados / filas) if filas else 1.0

        hallazgos.append(
            _hallazgo(
                "Filas duplicadas",
                (
                    f"{duplicados:,} fila(s) están repetidas completas "
                    f"({proporcion * 100:.1f}% del archivo). Revisa si "
                    "son capturas dobles."
                ),
                severidad="alta" if proporcion >= 0.05 else "media",
            )
        )

    for columna in result.get("column_info") or []:

        nombre = str(columna.get("name") or "")
        total = int(columna.get("total") or 0)
        vacios = int(columna.get("total_missing") or 0)

        if total and vacios >= total:
            hallazgos.append(
                _hallazgo(
                    f"Columna vacía: {nombre}",
                    (
                        f"«{nombre}» no tiene ningún dato. Si era un "
                        "encabezado de sección de tu formato, no es un "
                        "problema."
                    ),
                    severidad="media",
                    columna=nombre,
                )
            )

        estadisticas = columna.get("statistics") or {}

        if (
            columna.get("type") == "numeric"
            and estadisticas.get("min") == 0
            and estadisticas.get("max") == 0
        ):
            hallazgos.append(
                _hallazgo(
                    f"Plantilla sin capturas: {nombre}",
                    (
                        f"Todos los valores de «{nombre}» son 0. La "
                        "columna existe, pero todavía no tiene datos "
                        "reales."
                    ),
                    severidad="media",
                    columna=nombre,
                )
            )

        if columna.get("identifier"):

            # `total` cuenta TODAS las filas (incluidas las vacías) y
            # `unique` solo los valores presentes: sin descontar los
            # huecos, una columna de folios con UNA fila en blanco
            # (p. ej. la fila "Total") aparecía como "folios
            # repetidos". Se compara contra los valores realmente
            # capturados.
            unicos = int(columna.get("unique") or 0)
            presentes = max(0, total - vacios)

            if presentes and unicos < presentes:
                hallazgos.append(
                    _hallazgo(
                        f"Folios repetidos: {nombre}",
                        (
                            f"«{nombre}» parece un identificador/folio, "
                            f"pero hay {presentes - unicos:,} valor(es) "
                            "repetidos."
                        ),
                        severidad="media",
                        columna=nombre,
                    )
                )

    return hallazgos


def _atipicos(dataframe, columnas) -> list:
    """Valores fuera de 1.5 IQR por columna numérica (hasta 3 avisos)."""

    hallazgos = []

    for columna in columnas:

        if len(hallazgos) >= 3:
            break

        if columna.get("type") != "numeric" or columna.get("identifier"):
            continue

        nombre = str(columna.get("name") or "")

        if nombre not in dataframe.columns:
            continue

        try:
            valores = to_numeric(dataframe[nombre]).dropna()

            if len(valores) < MIN_OBS_ATIPICOS:
                continue

            q1 = float(valores.quantile(0.25))
            q3 = float(valores.quantile(0.75))
            iqr = q3 - q1

            if iqr <= 0:
                continue

            limite_bajo = q1 - IQR_FACTOR * iqr
            limite_alto = q3 + IQR_FACTOR * iqr

            fuera = valores[
                (valores < limite_bajo) | (valores > limite_alto)
            ]

            cantidad = int(len(fuera))

            if cantidad == 0 or cantidad > len(valores) * MAX_FRACCION_ATIPICOS:
                continue

            hallazgos.append(
                _hallazgo(
                    f"Valores atípicos: {nombre}",
                    (
                        f"{cantidad:,} valor(es) de «{nombre}» están "
                        "muy por fuera de lo típico. Confírmalos antes "
                        "de sacar promedios."
                    ),
                    severidad="media",
                    columna=nombre,
                )
            )

        except Exception:
            continue

    return hallazgos


def _categorias_inconsistentes(dataframe, columnas) -> list:
    """
    El mismo valor escrito de varias formas ("Cliente A", "cliente a",
    " Cliente A"). Solo en categóricas acotadas.
    """

    hallazgos = []

    for columna in columnas:

        if columna.get("type") not in ("categorical", "text"):
            continue

        if columna.get("identifier"):
            continue

        if int(columna.get("unique") or 0) > 100:
            continue

        nombre = str(columna.get("name") or "")

        if nombre not in dataframe.columns:
            continue

        try:
            crudo = dataframe[nombre].dropna().astype(str).str.strip()
            crudo = crudo[crudo != ""]

            if crudo.empty:
                continue

            normal = crudo.str.casefold()
            variantes = crudo.groupby(normal).nunique()

            conflictivas = variantes[variantes > 1]

            if conflictivas.empty:
                continue

            grupo = conflictivas.index[0]
            ejemplo = sorted(set(crudo[normal == grupo]))[:3]

            hallazgos.append(
                _hallazgo(
                    f"Categorías inconsistentes: {nombre}",
                    (
                        f"En «{nombre}» el mismo valor aparece escrito "
                        "de más de una forma: "
                        + ", ".join(f"«{texto}»" for texto in ejemplo)
                        + ". Al agrupar se cuentan por separado."
                    ),
                    severidad="media",
                    columna=nombre,
                )
            )

        except Exception:
            continue

        if len(hallazgos) >= 3:
            break

    return hallazgos


def _negativos(dataframe, columnas) -> list:
    """Columnas numéricas con valores negativos (aviso informativo)."""

    hallazgos = []

    for columna in columnas:

        if len(hallazgos) >= 2:
            break

        if columna.get("type") != "numeric" or columna.get("identifier"):
            continue

        nombre = str(columna.get("name") or "")

        if nombre not in dataframe.columns:
            continue

        try:
            valores = to_numeric(dataframe[nombre]).dropna()
            cantidad = int((valores < 0).sum())

            if cantidad <= 0:
                continue

            hallazgos.append(
                _hallazgo(
                    f"Valores negativos: {nombre}",
                    (
                        f"«{nombre}» trae {cantidad:,} valor(es) "
                        "negativos. Si son devoluciones o ajustes, "
                        "está bien; si no, revisa la captura."
                    ),
                    severidad="baja",
                    columna=nombre,
                )
            )

        except Exception:
            continue

    return hallazgos


def evaluar(dataframe, result) -> dict:
    """
    Informe de calidad completo. `dataframe` puede ser None: entonces
    solo se calculan los chequeos basados en el análisis (sin atípicos,
    categorías ni negativos).
    """

    result = result or {}
    columnas_info = result.get("column_info") or []

    columnas = [_resumen_columna(columna) for columna in columnas_info]
    columnas.sort(key=lambda columna: columna["pct_lleno"])

    hallazgos = _hallazgos_del_analisis(result)

    if dataframe is not None:
        try:
            hallazgos += _atipicos(dataframe, columnas_info)
            hallazgos += _categorias_inconsistentes(dataframe, columnas_info)
            hallazgos += _negativos(dataframe, columnas_info)
        except Exception:
            pass

    hallazgos.sort(
        key=lambda hallazgo: ORDEN_SEVERIDAD.get(hallazgo["severidad"], 9)
    )

    quality = result.get("quality_summary") or {}

    try:
        puntaje = float(quality.get("completeness_score"))
    except (TypeError, ValueError):
        puntaje = 0.0

    color = semaforo(puntaje)

    if color == "verde" and not hallazgos:
        resumen = "Tu archivo se ve bien para reportar."
    elif color == "verde":
        resumen = (
            "Tu archivo se ve bien; hay "
            f"{len(hallazgos)} detalle(s) menores por revisar."
        )
    elif color == "amarillo":
        resumen = (
            "Hay detalles que conviene revisar antes de mandar el "
            "reporte."
        )
    else:
        resumen = (
            "Hay varios problemas de calidad; revísalos antes de sacar "
            "conclusiones."
        )

    return {
        "puntaje": puntaje,
        "semaforo": color,
        "resumen": resumen,
        "hallazgos": hallazgos,
        "columnas": columnas,
        "total_registros": int(result.get("rows") or 0),
        "total_columnas": int(result.get("columns") or len(columnas_info)),
        "duplicados": int(quality.get("duplicate_rows") or 0),
    }


def desde_analisis(analysis) -> dict:
    """
    Degradado para análisis viejos sin `result["calidad"]`: el mismo
    informe, solo con los chequeos que no necesitan el DataFrame.
    """

    return evaluar(None, analysis)
