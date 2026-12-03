"""
Shell de vistas internas: sidebar + encabezado de la vista + contenido.

Todas las vistas de la aplicación (Analizador, Reportes, Bóveda,
Archivos compartidos, Administración) se renderizan
dentro de este shell — la única pantalla completa sin sidebar es la de
login (la antigua pantalla de home quedó eliminada). La marca "CA&LI Analyzer"
aparece SOLO arriba del sidebar; el área de contenido muestra el
título y la descripción de la vista correspondiente, definidos en
INFO_VISTAS (el ÚNICO lugar).

ESTADO DEL ANALIZADOR (persistencia entre vistas): los stores del
analizador viven en el LAYOUT RAÍZ (app.py) y sobreviven la
navegación. La navegación (callbacks/navigation.py) los lee como
State, reconstruye el estado visual con analyzer_state.
estado_desde_stores() y lo entrega aquí vía `estado_analizador` — el
archivo, la gráfica activa y el intervalo de filas se repintan en la
MISMA respuesta del callback, sin roundtrips.

El mapa vista -> contenido vive aquí (composición de UI); la
AUTORIZACIÓN de cada vista vive en core/security.py
(VISTAS_PERMITIDAS_POR_ROL + require_vista) y la orquesta
callbacks/navigation.py.
"""

from dash import html
from flask import session

from components.administrator import administrador_layout
from components.analyzer import analyzer_layout
from components.boveda import boveda_layout
from components.compartidos import compartidos_layout
from components.reportes import reportes_layout
from components.sidebar import sidebar_layout
from config import logger


# Encabezado de cada vista: {vista: (título, descripción)}.
# ÚNICO lugar donde se definen los títulos y descripciones que el
# shell muestra en el área de contenido (la marca de la app vive solo
# arriba del sidebar; el analizador no trae título propio). Al estrenar
# una vista nueva, agrega su entrada aquí.
INFO_VISTAS = {
    "analizador": (
        "Analizador",
        "Importa un archivo Excel y genera gráficas",
    ),
    "reportes": (
        "Reportes",
        "Elige la plantilla del reporte y arma tu PDF con gráficas de tu Bóveda",
    ),
    "boveda": (
        "Bóveda",
        "Archivos, gráficas y PDF guardados en tu espacio personal",
    ),
    "compartidos": (
        "Archivos compartidos",
        "Archivos que el equipo ha compartido",
    ),
    "administracion": (
        "Administración",
        "Gestión de usuarios y roles",
    ),
}


def construir_contenido_vista(
    vista,
    estado_analizador=None,
    report_data=None,
    datos_boveda=None,
    graficas_reporte=None,
):
    """
    Devuelve el layout de la vista solicitada.

    - "analizador": pinta el estado reconstruido de los stores raíz
      (o uno vacío si la sesión no trae archivo).
    - "reportes": administra el reporte (store raíz `report-store`);
      `graficas_reporte` alimenta las ranuras de la plantilla Ejecutivo.
    - "boveda": lista los items personales de la sesión.
    - Vista desconocida (que require_vista() ya debería haber
      rechazado): mensaje neutro en vez de romper.

    `report_data` se pasa a "reportes" para nacer con la vista pintada
    (State de la navegación, sin roundtrip extra).
    """

    if vista == "analizador":
        return analyzer_layout(estado_analizador)

    if vista == "reportes":
        return reportes_layout(
            report_data, session.get("user_id"), graficas=graficas_reporte
        )

    if vista == "boveda":
        return boveda_layout(items=datos_boveda or [])

    if vista == "administracion":
        return administrador_layout()

    if vista == "compartidos":
        return compartidos_layout()

    # Defensivo: require_vista() ya rechazó cualquier vista desconocida.
    return html.Div(
        "Vista no disponible.",
        className="error-message",
    )


def app_shell_layout(
    vista_activa,
    estado_analizador=None,
    report_data=None,
    datos_boveda=None,
    graficas_reporte=None,
):
    """
    Estructura común de las vistas internas: sidebar (con `vista_activa`
    marcada) + encabezado de la vista (título/descripción de
    INFO_VISTAS) + contenido de esa vista.
    """

    titulo, descripcion = INFO_VISTAS.get(
        vista_activa, ("Vista no disponible", "")
    )

    return html.Div(
        className="app-shell",
        children=[
            sidebar_layout(vista_activa),
            html.Div(
                className="shell-content",
                children=[
                    html.Div(
                        className="view-header",
                        children=[
                            html.H1(titulo, className="view-title"),
                            html.P(descripcion, className="view-description"),
                        ],
                    ),
                    construir_contenido_vista(
                        vista_activa,
                        estado_analizador,
                        report_data,
                        datos_boveda,
                        graficas_reporte,
                    ),
                ],
            ),
        ],
    )


# ============================================================
# ABRA: ANALIZADOR PRECARGADO (archivos compartidos y Bóveda)
# ============================================================

# Ids de los stores del analizador que este helper siembra.
IDS_STORES_ANALIZADOR = (
    "excel-data-store",
    "analysis-store",
    "current-figure-store",
    "chart-params-store",
    "current-file-store",
    "rango-filas-store",
    "excel-full-store",
)


def analizador_desde_fila(archivo, mensaje, user_id, report_data=None):
    """
    Shell del analizador PRECARGADO con una fila de la base de datos
    (archivo compartido o item 'archivo' de la Bóveda) + stores a
    sembrar en la MISMA respuesta.

    Por qué: los stores del analizador viven en el layout RAÍZ
    (app.py), así que montar la vista precargada también debe ESCRIBIR
    los stores (Output allow_duplicate en el callback que abre); si no,
    la siguiente navegación repintaría un analizador vacío.

    Devuelve (shell, stores_tuple-para-IDS_STORES_ANALIZADOR). Si la
    fila trae datos corruptos, degrada a un analizador vacío con el
    mensaje de error (mismo comportamiento del layout precargado
    antiguo).
    """

    from components.analyzer_state import (
        autor_desde_archivo,
        empty_upload_state,
        estado_desde_fila_archivo,
    )

    try:
        estado = estado_desde_fila_archivo(
            archivo,
            html.Div(
                [
                    html.Span("✓ ", className="success-icon"),
                    html.Span(mensaje),
                ],
                className="success-message",
            ),
        )

        estado_ok = True
    except Exception as error:
        estado_ok = False

        # El error REAL va al log: degradar sin registrarlo impedia
        # diagnosticar "Abrir en analizador" (Bóveda/compartidos).
        logger.error(
            "No se pudo reconstruir el analizador desde la fila de la "
            "BD (nombre=%r): %s",
            (archivo or {}).get("nombre_archivo"),
            error,
            exc_info=True,
        )

    if not estado_ok:
        estado = empty_upload_state(
            html.Div(
                "❌ No se pudo abrir el archivo. Inténtalo de nuevo o "
                "pide que lo vuelvan a compartir.",
                className="error-message",
            )
        )

        return (
            app_shell_layout(
                "analizador",
                estado_analizador=estado,
                report_data=report_data,
            ),
            (None, None, None, None, None, {"usuario": user_id}, None),
        )

    filas = (estado.rango_filas or {}).get("filas")
    rango = {
        "desde": None,
        "hasta": None,
        "filas": filas,
        "usuario": user_id,
    }

    estado.rango_filas = rango

    shell = app_shell_layout(
        "analizador",
        estado_analizador=estado,
        report_data=report_data,
    )

    stores = (
        estado.excel_data,
        estado.analysis,
        None,
        None,
        estado.file_name,
        rango,
        estado.excel_data,
    )

    return shell, stores


def autor_y_mensaje_archivo(archivo, verbo="compartido por"):
    """
    Mensaje de estado del analizador precargado, con el autor si es un
    archivo compartido ("compartido por Nombre (correo)") o el nombre
    del elemento en la Bóveda.
    """

    from components.analyzer_state import autor_desde_archivo

    nombre = (archivo or {}).get("nombre_archivo") or "archivo.xlsx"

    return f"{nombre} — {verbo} {autor_desde_archivo(archivo)}"
