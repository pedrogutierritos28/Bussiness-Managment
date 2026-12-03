"""
Vista previa de solo lectura de un ARCHIVO (primeras filas).

La comparten "Archivos compartidos" (cualquier rol, incluido el lector)
y la "Bóveda" (usuario/admin/superadmin). El objetivo es un vistazo
rápido SIN cargar el analizador ni mandar el archivo completo al
navegador: se muestran metadatos, tipos de columna y las primeras
FILAS_VISTA_PREVIA filas, recortadas EN SERVIDOR.

Acepta dos formas de fila:
    - shared_files: dataframe_json/analysis_json en el nivel superior.
    - boveda_items: los mismos datos dentro de `payload`.

Nunca lanza: un payload dañado devuelve un mensaje de error y el modal
cerrado (quien llama solo devuelve la tupla).
"""

import pandas as pd

from dash import dash_table, html

from components.analyzer_state import (
    autor_desde_archivo,
    deserializar_archivo_compartido,
)
from components.compartidos import _fecha_legible
from config import logger


# Filas que se muestran en el vistazo: el navegador nunca recibe el
# archivo completo (un Excel de 20 MB puede traer miles de filas).
FILAS_VISTA_PREVIA = 20

ICONOS_COLUMNA = {
    "numeric": "🔢",
    "date": "📅",
    "categorical": "🏷️",
    "boolean": "☑️",
    "text": "📝",
}

ETIQUETAS_COLUMNA = {
    "numeric": "Numérico",
    "date": "Fecha",
    "categorical": "Categórico",
    "boolean": "Booleano",
    "text": "Texto",
}


def _normalizar_fila(fila):
    """
    Devuelve una fila con dataframe_json/analysis_json/nombre_archivo en
    el nivel superior, venga de shared_files o de la Bóveda (payload).
    """

    fila = fila or {}
    payload = fila.get("payload")

    if isinstance(payload, dict) and "dataframe_json" in payload:
        dataframe_json = payload.get("dataframe_json")
        analysis_json = payload.get("analysis_json")
    else:
        dataframe_json = fila.get("dataframe_json")
        analysis_json = fila.get("analysis_json")

    return {
        **fila,
        "dataframe_json": dataframe_json,
        "analysis_json": analysis_json,
        "nombre_archivo": (
            fila.get("nombre_archivo") or fila.get("nombre") or ""
        ),
    }


def _registros(dataframe):
    """Primeras filas como registros serializables (tipos de Python)."""

    muestra = dataframe.head(FILAS_VISTA_PREVIA).copy()
    muestra.columns = [str(columna) for columna in muestra.columns]

    for columna in muestra.columns:
        if pd.api.types.is_datetime64_any_dtype(muestra[columna]):
            muestra[columna] = muestra[columna].dt.strftime("%Y-%m-%d")

    registros = []

    for fila in muestra.itertuples(index=False):
        registro = {}

        for columna, valor in zip(muestra.columns, fila):
            if pd.isna(valor):
                registro[columna] = None
            elif hasattr(valor, "item"):
                # Escalares de numpy -> tipos nativos (JSON de Dash).
                registro[columna] = valor.item()
            else:
                registro[columna] = valor

        registros.append(registro)

    return registros


def panel_archivo(fila, boton_abrir_id=None):
    """
    Construye (className del modal, contenido) para un archivo.

    `boton_abrir_id` (opcional) es el id de un botón "Abrir en
    analizador" que se pinta al pie: la Bóveda pasa el id de patrón
    que ya consume su callback de apertura; así el vistazo rápido
    enlaza con el análisis completo sin callbacks nuevos.
    """

    normalizada = _normalizar_fila(fila)

    try:
        dataframe, analisis, _nombre = deserializar_archivo_compartido(
            normalizada
        )
    except (KeyError, TypeError, ValueError) as error:
        logger.warning(
            "Archivo sin datos para vista previa: %s", error
        )

        return (
            "modal oculto",
            html.Div(
                "El archivo no tiene datos que se puedan mostrar. "
                "Descárgalo e inténtalo de nuevo.",
                className="error-message",
            ),
        )

    total = len(dataframe)

    registros = _registros(dataframe)

    tipos = []

    for info in analisis.get("column_info") or []:
        tipo_columna = info.get("type")

        tipos.append(
            html.Span(
                f"{ICONOS_COLUMNA.get(tipo_columna, '📄')} "
                f"{info.get('name')} · "
                f"{ETIQUETAS_COLUMNA.get(tipo_columna, tipo_columna or '—')}",
                className="preview-tipo-chip",
            )
        )

    resumen = []

    # El autor solo tiene sentido en Archivos compartidos; en la Bóveda
    # el dueño es el propio usuario.
    if normalizada.get("profiles") or normalizada.get("uploaded_by"):
        resumen.append(
            html.Span(f"👤 {autor_desde_archivo(normalizada)}")
        )

    resumen.append(
        html.Span(f"📄 {total:,} filas · {len(dataframe.columns)} columnas")
    )

    fecha = _fecha_legible(normalizada.get("fecha_creacion"))

    if fecha:
        resumen.append(html.Span(f"📅 {fecha}"))

    children = [html.Div(resumen, className="preview-archivo-resumen")]

    if total > FILAS_VISTA_PREVIA:
        children.append(
            html.P(
                f"Mostrando las primeras {FILAS_VISTA_PREVIA} de "
                f"{total:,} filas.",
                className="preview-archivo-nota",
            )
        )

    if tipos:
        children.append(html.Div(tipos, className="preview-archivo-tipos"))

    columnas = [str(columna) for columna in dataframe.columns]

    children.append(
        dash_table.DataTable(
            data=registros,
            columns=[
                {"name": columna, "id": columna}
                for columna in columnas
            ],
            page_size=10,
            sort_action="native",
            style_table={
                "overflowX": "auto",
                "maxHeight": "45vh",
                "overflowY": "auto",
            },
            style_cell={
                "fontSize": "12px",
                "padding": "6px 10px",
                "textAlign": "left",
                "maxWidth": "220px",
                "overflow": "hidden",
                "textOverflow": "ellipsis",
            },
            style_header={
                "fontWeight": "600",
                "backgroundColor": "#f3f4f6",
            },
        )
    )

    if boton_abrir_id:
        children.append(
            html.Div(
                html.Button(
                    "Abrir en analizador",
                    id=boton_abrir_id,
                    n_clicks=0,
                    className="modal-boton primario",
                ),
                className="preview-archivo-acciones",
            )
        )

    return "modal", html.Div(children, className="preview-archivo")
