"""
Callbacks de la vista "Archivos compartidos" y del botón "Compartir" del
analizador.

Contrato común con el resto de callbacks sensibles:
    1. Guarda de sesión/rol como PRIMERA línea:
         - abrir:      require_vista("analizador")  -> 403 al lector
                       ANTES de consultar la base de datos.
         - descargar:  require_session() (el SERVICIO re-filtra la fila
                       por rol: el lector solo recibe las visibles).
         - eliminar:   require_session() (el dueño/admin+ se re-valida
                       en services/shared_files.delete_shared_file).
         - compartir:  require_role("superadmin", "admin", "usuario").
    2. Guard anti-disparo-fantasma: los botones se montan dinámicamente
       (al entrar a la vista o al refrescar tarjetas) y Dash los dispara
       una vez con n_clicks=0. Solo se actúa ante un clic real (mismo
       patrón que navigate/authenticate/logout; ver AGENTS.md).

Diseño para tests: cada callback registrado es un wrapper delgado que
extrae el disparo con ctx (solo existe en una ejecución real) y delega
en funciones puras (_abrir_archivo_compartido, _eliminar_archivo,
_compartir_archivo), invocables directamente.
"""

import base64
import re

from dash import ALL, Input, Output, State, ctx, html, no_update
from dash.exceptions import PreventUpdate
from flask import session

from app_instance import app
from components.compartidos import (
    _render_filtros_compartidos,
    tarjetas_archivos,
)
from components.analyzer_state import (
    autor_desde_archivo,
    deserializar_archivo_compartido,
)
from components.vista_previa_archivo import (
    FILAS_VISTA_PREVIA,
    ICONOS_COLUMNA,
    panel_archivo,
)
from components.shell import (
    IDS_STORES_ANALIZADOR,
    analizador_desde_fila,
    app_shell_layout,
    autor_y_mensaje_archivo,
)
from config import logger
from core.security import (
    ROLES_QUE_COMPARTEN,
    obtener_rol_usuario,
    require_role,
    require_session,
    require_vista,
)
from services import shared_files
from services.descargas_nativas import entregar_descarga


# ============================================================
# GUARDS (puros, testeables sin el runtime de Dash)
# ============================================================

def _id_desde_disparo(triggered, triggered_id):
    """
    Traduce el disparo de un botón de patrón al id del archivo objetivo.
    None si no fue un clic real (n_clicks=0) o el id no es de patrón.
    Mismo guard que callbacks/navigation.py::_vista_desde_disparo.
    """

    disparo = triggered[0] if triggered else None

    if not disparo or disparo.get("value", 0) == 0:
        return None

    if not isinstance(triggered_id, dict):
        return None

    return triggered_id.get("index")


def _mensaje(texto, clase):
    """Construye el mensaje inline (los callbacks espejo lo tuestan)."""

    return html.Div(texto, className=clase)


# ============================================================
# ABRIR UN ARCHIVO COMPARTIDO EN EL ANALIZADOR
# ============================================================

def _abrir_archivo_compartido(archivo_id, report_data=None):
    """
    Lógica pura: obtiene la fila (el servicio filtra por rol) y monta
    el analizador precargado SEMBRANDO los stores raíz (ver
    components/shell.py::analizador_desde_fila). Si el servicio
    devuelve None (no existe, o no es visible para el lector), se
    informa sin confirmar si existe.

    Devuelve (shell, *stores, mensaje) — el orden casa con el
    decorador: app-container, los 7 stores del analizador,
    shared-message.
    """

    archivo = shared_files.get_shared_file_by_id(
        archivo_id, obtener_rol_usuario()
    )

    if archivo is None:
        return (
            no_update,
            *_no_update_stores(),
            _mensaje(
                "El archivo ya no está disponible o no tienes acceso a él.",
                "warning-message",
            ),
        )

    shell, stores = analizador_desde_fila(
        archivo,
        autor_y_mensaje_archivo(archivo, "compartido por"),
        session.get("user_id"),
        report_data=report_data,
    )

    return (shell, *stores, no_update)


def _no_update_stores():
    """no_update para los stores que no toca la acción fallida."""

    return (no_update,) * len(IDS_STORES_ANALIZADOR)


# ============================================================
# DESCARGAR UN ARCHIVO COMPARTIDO (XLSX reconstruido)
# ============================================================

def _nombre_con_extension(nombre_original, extension):
    """
    Nombre del archivo de descarga: el nombre original sin su
    extensión, saneado de caracteres prohibidos en Windows, y SIEMPRE
    con la extensión pedida (xlsx/png/pdf).
    """

    base = str(nombre_original or "").strip()

    if "." in base:
        base = base.rsplit(".", 1)[0]

    limpio = re.sub(r'[\\/:*?"<>|]+', "_", base).strip()

    return f"{limpio or 'archivo'}.{extension}"


def _descargar_compartido(archivo_id):
    """
    Lógica pura: devuelve (data_para_dcc.Download, mensaje).

    El SERVICIO re-filtra la fila por rol (get_shared_file_by_id
    devuelve None para un archivo oculto al lector, sin confirmar si
    existe). La descarga se ramifica por tipo:

        - 'grafica' -> el PNG guardado en datos_base64.
        - 'pdf'     -> los bytes del reporte en datos_base64.
        - 'archivo' -> XLSX RECONSTRUIDO desde dataframe_json (el
          binario original nunca se guardó al compartir).
    """

    archivo = shared_files.get_shared_file_by_id(
        archivo_id, obtener_rol_usuario()
    )

    if archivo is None:
        return (
            no_update,
            _mensaje(
                "El archivo ya no está disponible o no tienes acceso a él.",
                "warning-message",
            ),
        )

    tipo = archivo.get("tipo") or "archivo"

    if tipo in ("grafica", "pdf"):
        datos_base64 = archivo.get("datos_base64")

        if not datos_base64:
            return (
                no_update,
                _mensaje(
                    "El elemento no tiene contenido descargable.",
                    "error-message",
                ),
            )

        try:
            datos = base64.b64decode(datos_base64, validate=True)
        except ValueError:
            logger.warning(
                "datos_base64 ilegible para el compartido %r", archivo_id
            )

            return (
                no_update,
                _mensaje(
                    "El elemento está dañado y no se puede descargar. "
                    "Inténtalo de nuevo.",
                    "error-message",
                ),
            )

        if tipo == "grafica":
            nombre = _nombre_con_extension(
                archivo.get("nombre_archivo"), "png"
            )
            filtro = ("Imagen PNG (*.png)",)
        else:
            nombre = _nombre_con_extension(
                archivo.get("nombre_archivo"), "pdf"
            )
            filtro = ("Documento PDF (*.pdf)",)

        data = entregar_descarga(datos, nombre, filtro)

        return data, _mensaje(
            "Elemento descargado correctamente.",
            "success-message",
        )

    # ----------------------------------------------------------------
    # tipo 'archivo': XLSX reconstruido (camino de siempre).
    # ----------------------------------------------------------------

    try:
        dataframe, _analisis, nombre = deserializar_archivo_compartido(archivo)
    except ValueError as error:
        logger.warning(
            "Archivo compartido %r sin datos utilizables: %s",
            archivo_id,
            error,
        )

        return (
            no_update,
            _mensaje(
                "El archivo no tiene datos descargables y no se puede "
                "reconstruir.",
                "error-message",
            ),
        )

    datos = shared_files.generar_xlsx(dataframe)

    if not datos:
        return (
            no_update,
            _mensaje(
                "No se pudo generar el archivo Excel. Inténtalo de nuevo.",
                "error-message",
            ),
        )

    nombre_xlsx = _nombre_con_extension(nombre, "xlsx")

    data = entregar_descarga(
        datos,
        nombre_xlsx,
        ("Hoja de cálculo de Excel (*.xlsx)",),
    )

    return data, _mensaje(
        "Archivo Excel descargado correctamente.",
        "success-message",
    )


@app.callback(
    Output("download-shared", "data", allow_duplicate=True),
    Output("shared-message", "children", allow_duplicate=True),
    Input({"type": "download-shared-file", "index": ALL}, "n_clicks"),
    prevent_initial_call=True,
)
def descargar_archivo_compartido(_clicks):
    """
    Todos los roles con sesión (el lector incluido: es su vía de
    consulta). La fila la re-filtra el SERVICIO: no se confía en la UI.
    """

    require_session()

    archivo_id = _id_desde_disparo(ctx.triggered, ctx.triggered_id)

    if archivo_id is None:
        raise PreventUpdate

    return _descargar_compartido(archivo_id)


# ============================================================
# VER UN ELEMENTO COMPARTIDO (gráfica -> img; pdf -> iframe;
# archivo -> muestra de solo lectura)
# ============================================================

MODAL_CERRADO = "modal oculto"
MODAL_ABIERTO = "modal"

# La vista previa de ARCHIVOS vive en components/vista_previa_archivo.py:
# la comparten esta vista y la Bóveda (misma muestra de FILAS_VISTA_PREVIA
# filas recortadas en servidor). FILAS_VISTA_PREVIA/ICONOS_COLUMNA se
# re-exportan aquí porque la suite los consulta en este módulo.


def _panel_archivo(archivo):
    """Vista de solo lectura de un archivo compartido (Fase 2)."""

    return panel_archivo(archivo)


def _ver_compartido(item_id):
    """
    Lógica pura de "Ver": la fila la re-filtra el SERVICIO (visibilidad
    por rol). Gráficas (img data-URI) y PDF (iframe data-URI) con la
    misma maqueta que el preview de la Bóveda; los ARCHIVOS muestran
    una vista de solo lectura con sus primeras filas (Fase 2).
    """

    archivo = shared_files.get_shared_file_by_id(
        item_id, obtener_rol_usuario()
    )

    if archivo is None:
        return (
            MODAL_CERRADO,
            _mensaje(
                "El elemento ya no está disponible o no tienes acceso a él.",
                "warning-message",
            ),
        )

    tipo = archivo.get("tipo") or "archivo"

    if tipo == "archivo":
        return _panel_archivo(archivo)

    if tipo not in ("grafica", "pdf"):
        return (
            MODAL_CERRADO,
            _mensaje(
                "Este elemento no se puede previsualizar.",
                "warning-message",
            ),
        )

    datos_base64 = archivo.get("datos_base64")

    try:
        base64.b64decode(datos_base64 or "", validate=True)
    except ValueError:
        return (
            MODAL_CERRADO,
            _mensaje(
                "El elemento está dañado y no se puede previsualizar. "
                "Descárgalo e inténtalo de nuevo.",
                "error-message",
            ),
        )

    if tipo == "grafica":
        contenido = html.Img(
            src=f"data:image/png;base64,{datos_base64}",
            className="boveda-preview-imagen",
        )
    else:
        contenido = html.Div(
            [
                html.Iframe(
                    src=f"data:application/pdf;base64,{datos_base64}",
                    className="boveda-preview-pdf",
                ),
            ],
            className="boveda-preview-pdf-zona",
        )

    return MODAL_ABIERTO, contenido


@app.callback(
    Output("shared-preview-modal", "className", allow_duplicate=True),
    Output("shared-preview-contenido", "children", allow_duplicate=True),
    Input({"type": "ver-shared-item", "index": ALL}, "n_clicks"),
    prevent_initial_call=True,
)
def ver_item_compartido(_clicks):
    require_session()

    item_id = _id_desde_disparo(ctx.triggered, ctx.triggered_id)

    if item_id is None:
        raise PreventUpdate

    return _ver_compartido(item_id)


@app.callback(
    Output("shared-preview-modal", "className", allow_duplicate=True),
    Output("shared-preview-contenido", "children", allow_duplicate=True),
    Input("shared-preview-cerrar", "n_clicks"),
    prevent_initial_call=True,
)
def cerrar_preview_compartido(n_clicks):
    require_session()

    if not n_clicks:
        raise PreventUpdate

    return MODAL_CERRADO, None


# ============================================================
# BUSCADOR Y FILTROS DE LA VISTA
# ============================================================

def _filtrar_archivos(archivos, tipo, texto):
    """
    Lógica pura del buscador: filtra por tipo ("todos" = sin filtro) y
    por texto en nombre o autor, sin distinguir mayúsculas. La lista de
    entrada ya viene del SERVICIO (visibilidad por rol).
    """

    tipo = (tipo or "todos").strip().lower()
    consulta = (texto or "").strip().casefold()
    resultado = []

    for archivo in archivos or []:
        if tipo != "todos" and (archivo.get("tipo") or "archivo") != tipo:
            continue

        if consulta:
            nombre = str(archivo.get("nombre_archivo") or "").casefold()
            autor = autor_desde_archivo(archivo).casefold()

            if consulta not in nombre and consulta not in autor:
                continue

        resultado.append(archivo)

    return resultado


@app.callback(
    Output("shared-files-container", "children", allow_duplicate=True),
    Output("shared-files-store", "data", allow_duplicate=True),
    Output("shared-filtros", "children", allow_duplicate=True),
    Output("shared-filtro-store", "data", allow_duplicate=True),
    Input({"type": "shared-filtro", "index": ALL}, "n_clicks"),
    Input("shared-buscar", "value"),
    State("shared-filtro-store", "data"),
    prevent_initial_call=True,
)
def filtrar_compartidos(_clicks, texto, filtro_actual):
    """
    Re-consulta el SERVICIO en cada filtrado (la visibilidad NUNCA se
    decide en la UI) y filtra por tipo + texto. El store recibe la
    lista YA filtrada: eliminar/refrescar no resucita tarjetas ocultas.
    """

    require_session()

    disparo = ctx.triggered_id
    tipo = filtro_actual or "todos"

    if isinstance(disparo, dict):
        clic = ctx.triggered[0].get("value") if ctx.triggered else 0

        if not clic:
            # Guard anti-disparo-fantasma: los botones se remontan al
            # re-renderizar el toolbar y nacen con n_clicks=0.
            raise PreventUpdate

        tipo = disparo.get("index") or "todos"

    elif disparo != "shared-buscar":
        raise PreventUpdate

    archivos = shared_files.list_shared_files(obtener_rol_usuario())
    filtrados = _filtrar_archivos(archivos, tipo, texto)

    if filtrados:
        tarjetas = tarjetas_archivos(filtrados)
    elif archivos:
        tarjetas = [
            html.Div(
                "No hay coincidencias con tu búsqueda.",
                className="shared-empty",
            )
        ]
    else:
        tarjetas = tarjetas_archivos([])

    return (
        tarjetas,
        filtrados,
        _render_filtros_compartidos(tipo),
        tipo,
    )


@app.callback(
    Output("app-container", "children", allow_duplicate=True),
    *[Output(sid, "data", allow_duplicate=True) for sid in IDS_STORES_ANALIZADOR],
    Output("shared-message", "children", allow_duplicate=True),
    Input({"type": "open-shared-file", "index": ALL}, "n_clicks"),
    State("report-store", "data"),
    prevent_initial_call=True,
)
def abrir_archivo_compartido(_clicks, report_data=None):
    """
    Solo roles que pueden visitar el analizador (no lector). La guarda
    corre ANTES de tocar la base de datos.
    """

    require_vista("analizador")

    archivo_id = _id_desde_disparo(ctx.triggered, ctx.triggered_id)

    if archivo_id is None:
        raise PreventUpdate

    return _abrir_archivo_compartido(archivo_id, report_data)


# ============================================================
# ELIMINAR UN ARCHIVO COMPARTIDO (confirmación de dos pasos)
# ============================================================

def _eliminar_archivo(archivo_id, pendiente, archivos):
    """
    Lógica pura de la eliminación:
    - Primer clic (pendiente != id): marca confirmación y re-renderiza
      la tarjeta con "Confirmar eliminación".
    - Segundo clic (pendiente == id): delega en el servicio, que valida
      dueño/admin+ contra la base de datos antes de borrar.
    """

    archivos = archivos or []

    if not any(archivo.get("id") == archivo_id for archivo in archivos):
        raise PreventUpdate

    if pendiente != archivo_id:
        return (
            tarjetas_archivos(archivos, pendiente=archivo_id),
            archivos,
            {"pendiente": archivo_id},
            no_update,
        )

    resultado = shared_files.delete_shared_file(
        archivo_id,
        session.get("user_id"),
        obtener_rol_usuario(),
    )

    if not resultado.get("success"):
        return (
            tarjetas_archivos(archivos),
            archivos,
            {"pendiente": None},
            _mensaje(resultado.get("error"), "error-message"),
        )

    restantes = [
        archivo for archivo in archivos if archivo.get("id") != archivo_id
    ]

    return (
        tarjetas_archivos(restantes),
        restantes,
        {"pendiente": None},
        _mensaje("Archivo eliminado correctamente.", "success-message"),
    )


@app.callback(
    Output("shared-files-container", "children", allow_duplicate=True),
    Output("shared-files-store", "data", allow_duplicate=True),
    Output("shared-confirm-store", "data", allow_duplicate=True),
    Output("shared-message", "children", allow_duplicate=True),
    Input({"type": "delete-shared-file", "index": ALL}, "n_clicks"),
    State("shared-confirm-store", "data"),
    State("shared-files-store", "data"),
    prevent_initial_call=True,
)
def eliminar_archivo_compartido(_clicks, confirmacion, archivos):
    require_session()

    archivo_id = _id_desde_disparo(ctx.triggered, ctx.triggered_id)

    if archivo_id is None:
        raise PreventUpdate

    pendiente = (confirmacion or {}).get("pendiente")

    return _eliminar_archivo(archivo_id, pendiente, archivos)


# ============================================================
# CAMBIAR LA VISIBILIDAD SIN BORRAR (un clic, no destructivo)
# ============================================================

def _cambiar_visibilidad(archivo_id, archivos):
    """
    Lógica pura: invierte `visible_para_lectores` del elemento y
    refresca su tarjeta. El SERVICIO re-valida dueño/admin+ contra la
    base de datos; la lista que llega es la que el servidor ya filtró
    por rol.
    """

    archivos = archivos or []

    fila = next(
        (a for a in archivos if a.get("id") == archivo_id), None
    )

    if fila is None:
        raise PreventUpdate

    nuevo_visible = not bool(fila.get("visible_para_lectores"))

    resultado = shared_files.update_shared_visibility(
        archivo_id,
        session.get("user_id"),
        obtener_rol_usuario(),
        nuevo_visible,
    )

    if not resultado.get("success"):
        return (
            no_update,
            no_update,
            _mensaje(resultado.get("error"), "error-message"),
        )

    actualizados = [
        (
            {**archivo, "visible_para_lectores": nuevo_visible}
            if archivo.get("id") == archivo_id
            else archivo
        )
        for archivo in archivos
    ]

    return (
        tarjetas_archivos(actualizados),
        actualizados,
        _mensaje(
            (
                "Ahora los lectores pueden ver este elemento."
                if nuevo_visible
                else "Este elemento quedó oculto para los lectores."
            ),
            "success-message",
        ),
    )


@app.callback(
    Output("shared-files-container", "children", allow_duplicate=True),
    Output("shared-files-store", "data", allow_duplicate=True),
    Output("shared-message", "children", allow_duplicate=True),
    Input({"type": "toggle-shared-visible", "index": ALL}, "n_clicks"),
    State("shared-files-store", "data"),
    prevent_initial_call=True,
)
def cambiar_visibilidad_compartido(_clicks, archivos):
    require_session()

    archivo_id = _id_desde_disparo(ctx.triggered, ctx.triggered_id)

    if archivo_id is None:
        raise PreventUpdate

    return _cambiar_visibilidad(archivo_id, archivos)


# ============================================================
# COMPARTIR EL ARCHIVO ABIERTO EN EL ANALIZADOR
# ============================================================

def _compartir_archivo(json_data, analysis, filename, visible, user_id):
    """
    Lógica pura: guarda el archivo actual del analizador en
    shared_files con la visibilidad EXACTA que eligió el usuario.
    """

    if not json_data or not analysis:
        return _mensaje(
            "Primero carga un archivo Excel para poder compartirlo.",
            "warning-message",
        )

    resultado = shared_files.save_shared_file(
        json_data,
        analysis,
        filename or "archivo.xlsx",
        user_id,
        analysis.get("rows"),
        analysis.get("columns"),
        visible_para_lectores=bool(visible),
    )

    if not resultado.get("success"):
        return _mensaje(resultado.get("error"), "error-message")

    return _mensaje(
        "Archivo compartido correctamente. Ya está disponible en "
        "Archivos compartidos.",
        "success-message",
    )


@app.callback(
    Output("share-message", "children"),
    Input("share-file-button", "n_clicks"),
    State("excel-data-store", "data"),
    State("analysis-store", "data"),
    State("current-file-store", "data"),
    State("share-visible-checkbox", "value"),
    prevent_initial_call=True,
)
def compartir_archivo(n_clicks, json_data, analysis, filename, visible):
    require_role(*ROLES_QUE_COMPARTEN)

    if not n_clicks:
        raise PreventUpdate

    return _compartir_archivo(
        json_data,
        analysis,
        filename,
        visible,
        session.get("user_id"),
    )
