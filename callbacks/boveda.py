"""
Callbacks de la vista "Bóveda" y del guardado de gráficas desde el
analizador.

Contrato común con el resto de callbacks sensibles:
    1. Guarda de sesión/rol como PRIMERA línea:
         - abrir item 'archivo': require_vista("analizador") (el lector
           ni siquiera puede llegar a la vista, pero el callback lo
           re-valida antes de tocar la BD).
         - eliminar: require_session() (el servicio re-valida el dueño
           en la BD: la Bóveda es personal, NADIE borra lo ajeno).
         - guardar gráfica: require_session() + destino usuario propio.
    2. Guard anti-disparo-fantasma: los botones se montan dinámicamente
       (al entrar a la vista o al cambiar de filtro) y Dash los dispara
       una vez con n_clicks=0. Solo se actúa ante un clic real.

El guardado de gráficas es de DOS pasos inline (mismo patrón que
eliminar archivos compartidos): el primer clic muestra "Confirmar";
el segundo renderiza el PNG de la gráfica ACTIVA (reutilizando la
indirección renderizar_png de callbacks/report, igual de
monkeypatcheable para que la suite no arraque kaleido) y lo guarda en
la Bóveda del usuario con sus parámetros/comentario.
"""

import base64
import os

from dash import ALL, Input, Output, State, ctx, dcc, html, no_update
from dash.exceptions import PreventUpdate
from flask import session

from app_instance import app
from callbacks.upload import estado_limpio_analizador
from components.boveda import _render_filtros, tarjetas_boveda
from components.vista_previa_archivo import panel_archivo
from components.shell import (
    IDS_STORES_ANALIZADOR,
    analizador_desde_fila,
    app_shell_layout,
)
from components.analyzer_state import (
    HIDDEN_SECTION,
    SHOWN_SECTION,
    estado_desde_stores,
    empty_upload_state,
)
from config import logger
from core.helpers import user_facing_error
from core.security import require_session, require_vista
from services import boveda, shared_files
from services.descargas_nativas import entregar_descarga


def _mensaje(texto, clase):
    return html.Div(texto, className=clase)


def _no_update_stores():
    return (no_update,) * len(IDS_STORES_ANALIZADOR)


# ============================================================
# ABRIR UN ITEM 'archivo' EN EL ANALIZADOR
# ============================================================

def _shell_precargado_con_error(mensaje, report_data=None):
    """
    Shell del analizador VACÍO con el mensaje de error DENTRO de su
    barra de estado (file-status). Respuesta uniforme con el caso de
    éxito: el callback SIEMPRE devuelve un shell completo de
    analizador, así ninguna salida depende de la vista que muere al
    reemplazarse (el mensaje en `boveda-message` era un componente de
    la vista que el mismo update eliminaba).
    """

    estado = empty_upload_state(mensaje)

    return (
        app_shell_layout(
            "analizador",
            estado_analizador=estado,
            report_data=report_data,
        ),
        (None, None, None, None, None, {"usuario": session.get("user_id")}, None),
    )


def _abrir_item(item_id, report_data=None):
    """
    Lógica pura: lee el item (el servicio filtra por dueño), y si es
    tipo 'archivo' monta el analizador precargado SEMBRANDO los stores
    raíz (components/shell.py::analizador_desde_fila).

    Devuelve SIEMPRE (shell_de_analizador, *7 stores, no_update): los
    casos de error montan un analizador vacío cuyo file-status muestra
    el motivo (ver _shell_precargado_con_error) — nada queda
    dependiendo de la vista que se está reemplazando.
    """

    item = boveda.obtener_item(item_id, session.get("user_id"))

    if item is None:
        shell, stores = _shell_precargado_con_error(
            html.Div(
                "El elemento ya no está disponible en tu Bóveda.",
                className="warning-message",
            ),
            report_data=report_data,
        )
        return (shell, *stores, no_update)

    if item.get("tipo") != "archivo":
        shell, stores = _shell_precargado_con_error(
            html.Div(
                "Este elemento no es un archivo: solo los archivos se "
                "abren en el analizador.",
                className="warning-message",
            ),
            report_data=report_data,
        )
        return (shell, *stores, no_update)

    fila = {
        "nombre_archivo": item.get("nombre"),
        "dataframe_json": (item.get("payload") or {}).get("dataframe_json"),
        "analysis_json": (item.get("payload") or {}).get("analysis_json"),
    }

    # Aseguramos que el shell se construya con la vista "analizador"
    # y que los stores se siembren correctamente.
    shell, stores = analizador_desde_fila(
        fila,
        f"{item.get('nombre') or 'archivo.xlsx'} — desde tu Bóveda",
        session.get("user_id"),
        report_data=report_data,
    )

    # Retornamos el shell y los 7 stores del analizador + el mensaje
    return (shell, *stores, no_update)


@app.callback(
    Output("app-container", "children", allow_duplicate=True),
    *[Output(sid, "data", allow_duplicate=True) for sid in IDS_STORES_ANALIZADOR],
    Output("boveda-message", "children", allow_duplicate=True),
    Input({"type": "open-boveda-item", "index": ALL}, "n_clicks"),
    Input({"type": "abrir-preview-boveda", "index": ALL}, "n_clicks"),
    State("report-store", "data"),
    prevent_initial_call=True,
)
def abrir_boveda_item(_clicks, _clicks_preview, report_data=None):
    require_vista("analizador")

    item_id = _id_desde_disparo(ctx.triggered, ctx.triggered_id)

    if item_id is None:
        raise PreventUpdate

    return _abrir_item(item_id, report_data)


def _id_desde_disparo(triggered, triggered_id):
    """
    Traduce el disparo de un botón de patrón al id del item objetivo.
    None si no fue un clic real (n_clicks=0) o el id no es de patrón.
    Mismo guard que callbacks/shared.py::_id_desde_disparo.
    """

    disparo = triggered[0] if triggered else None

    if not disparo or disparo.get("value", 0) == 0:
        return None

    if not isinstance(triggered_id, dict):
        return None

    return triggered_id.get("index")


# ============================================================
# FILTRAR LA LISTA
# ============================================================

def _filtrar_items(items, texto):
    """
    Lógica pura del buscador de la Bóveda: filtra por nombre, sin
    distinguir mayúsculas. La lista ya viene del SERVICIO (solo items
    del dueño); el buscador no decide visibilidad.
    """

    consulta = (texto or "").strip().casefold()

    if not consulta:
        return list(items or [])

    return [
        item
        for item in (items or [])
        if consulta in str(item.get("nombre") or "").casefold()
    ]


@app.callback(
    Output("boveda-filtros", "children", allow_duplicate=True),
    Output("boveda-lista", "children", allow_duplicate=True),
    Output("boveda-items-store", "data", allow_duplicate=True),
    Output("boveda-filtro-store", "data", allow_duplicate=True),
    Input({"type": "boveda-filtro", "index": ALL}, "n_clicks"),
    Input("boveda-buscar", "value"),
    State("boveda-filtro-store", "data"),
    prevent_initial_call=True,
)
def filtrar_boveda(_clicks, texto, filtro_actual):
    """
    Re-consulta la Bóveda con el tipo elegido y aplica el buscador por
    nombre: la visibilidad NUNCA se decide en la UI — el filtro pide
    otra consulta al SERVICIO (que solo devuelve items de la sesión).

    Además actualiza los botones de filtro para mostrar el estado activo.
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

    elif disparo != "boveda-buscar":
        raise PreventUpdate

    tipo_consulta = None if tipo == "todos" else tipo

    items = boveda.listar_boveda(session.get("user_id"), tipo_consulta)
    filtrados = _filtrar_items(items, texto)

    if filtrados:
        lista = tarjetas_boveda(filtrados)
    elif items:
        lista = [
            html.Div(
                "No hay coincidencias con tu búsqueda.",
                className="shared-empty",
            )
        ]
    else:
        lista = tarjetas_boveda([])

    return (
        _render_filtros(tipo),
        lista,
        filtrados,
        tipo,
    )


# ============================================================
# DESCARGAR UN ITEM (gráfica -> PNG; pdf -> PDF)
# ============================================================

def _descargar_item_puro(item_id):
    """
    Lógica pura: devuelve (data_para_dcc.Download, mensaje).
    Los bytes salen de datos_base64 (PNG o PDF según el tipo), que el
    SERVICIO ya validó que pertenece a la sesión.
    """

    item = boveda.obtener_item(item_id, session.get("user_id"))

    if item is None:
        return (
            no_update,
            _mensaje(
                "El elemento ya no está disponible en tu Bóveda.",
                "warning-message",
            ),
        )

    datos_base64 = item.get("datos_base64")

    if not datos_base64:
        return (
            no_update,
            _mensaje(
                "Este elemento no tiene datos descargables.",
                "warning-message",
            ),
        )

    try:
        datos = base64.b64decode(datos_base64, validate=True)
    except Exception as error:
        logger.warning(
            "datos_base64 ilegible para el item %r: %s", item_id, error
        )

        return (
            no_update,
            _mensaje(
                "El elemento está dañado y no se puede descargar. "
                "Inténtalo de nuevo.",
                "error-message",
            ),
        )

    tipo = item.get("tipo")
    nombre = item.get("nombre") or "elemento"

    if tipo == "grafica":
        filtro = ("Imagen PNG (*.png)",)
        if not nombre.lower().endswith(".png"):
            nombre = f"{nombre}.png"
    else:
        filtro = ("Documento PDF (*.pdf)",)
        if not nombre.lower().endswith(".pdf"):
            nombre = f"{nombre}.pdf"

    data = entregar_descarga(datos, nombre, filtro)

    mensajes = {
        "grafica": _mensaje(
            "Gráfica guardada correctamente.", "success-message"
        ),
        "pdf": _mensaje(
            "Reporte PDF guardado correctamente.", "success-message"
        ),
    }

    return data, mensajes.get(tipo, mensajes["grafica"])


@app.callback(
    Output("download-boveda", "data", allow_duplicate=True),
    Output("boveda-message", "children", allow_duplicate=True),
    Input({"type": "download-boveda-item", "index": ALL}, "n_clicks"),
    prevent_initial_call=True,
)
def descargar_boveda_item(_clicks):
    require_session()

    item_id = _id_desde_disparo(ctx.triggered, ctx.triggered_id)

    if item_id is None:
        raise PreventUpdate

    data, mensaje = _descargar_item_puro(item_id)

    # entregar_descarga devolvió None: guardado nativo hecho en el
    # servidor (el dcc.Download no cambia).
    return data, mensaje


# ============================================================
# ELIMINAR UN ITEM (confirmación de dos pasos)
# ============================================================

def _eliminar_item_puro(item_id, pendiente, items):
    """
    Lógica pura de eliminación:
    - Primer clic (pendiente != id): marca la confirmación.
    - Segundo clic: elimina con re-validación de dueño en el SERVICIO.
    """

    items = items or []

    if not any(item.get("id") == item_id for item in items):
        raise PreventUpdate

    if pendiente != item_id:
        return (
            tarjetas_boveda(items, pendiente=item_id),
            items,
            {"pendiente": item_id},
            no_update,
        )

    resultado = boveda.eliminar_item(item_id, session.get("user_id"))

    if not resultado.get("success"):
        return (
            tarjetas_boveda(items),
            items,
            {"pendiente": None},
            _mensaje(resultado.get("error"), "error-message"),
        )

    restantes = [
        item for item in items if item.get("id") != item_id
    ]

    return (
        tarjetas_boveda(restantes),
        restantes,
        {"pendiente": None},
        _mensaje(
            "Elemento eliminado de la Bóveda correctamente.",
            "success-message",
        ),
    )


@app.callback(
    Output("boveda-lista", "children", allow_duplicate=True),
    Output("boveda-items-store", "data", allow_duplicate=True),
    Output("boveda-confirm-store", "data", allow_duplicate=True),
    Output("boveda-message", "children", allow_duplicate=True),
    Input({"type": "delete-boveda-item", "index": ALL}, "n_clicks"),
    State("boveda-confirm-store", "data"),
    State("boveda-items-store", "data"),
    prevent_initial_call=True,
)
def eliminar_boveda_item(_clicks, confirmacion, items):
    require_session()

    item_id = _id_desde_disparo(ctx.triggered, ctx.triggered_id)

    if item_id is None:
        raise PreventUpdate

    pendiente = (confirmacion or {}).get("pendiente")

    return _eliminar_item_puro(item_id, pendiente, items)


# ============================================================
# GUARDAR LA GRÁFICA ACTIVA EN LA BÓVEDA (dos pasos)
# ============================================================

def renderizar_png(figura_dict) -> bytes:
    """
    Renderiza la figura del analizador a PNG. Indirección para los
    tests (la suite la monkeypatchea; no abre kaleido) — misma
    mecánica que callbacks/report.py.
    """

    from callbacks.report import renderizar_png as _render

    return _render(figura_dict)


def _guardar_grafica_puro(
    figura,
    params,
    archivo,
    user_id,
    confirmado,
    con_estado=False,
):
    """
    Lógica pura del guardado de dos pasos:
    - confirmado False: muestra el botón de confirmación (paso 1).
    - confirmado True: renderiza el PNG (o reutiliza) y lo guarda en la
      Bóveda del usuario con los params/comentarios de la gráfica.

    `con_estado=True` agrega un tercer valor booleano (éxito real del
    guardado) para que el callback de "Guardar y crear otra" reinicie la
    gráfica SOLO si se guardó. El contrato histórico de 2 valores se
    conserva por defecto para los tests y llamadas existentes.
    """

    def _respuesta(estilo, mensaje, exitoso=False):
        if con_estado:
            return estilo, mensaje, exitoso

        return estilo, mensaje

    if confirmado:
        # Paso 2: guardar la gráfica para la sesión real.
        if not figura or not params:
            return _respuesta(
                {"display": "none"},
                _mensaje(
                    "Genera una gráfica antes de guardarla en la Bóveda.",
                    "warning-message",
                ),
            )

        descripcion = (
            params.get("descripcion")
            or f"{params.get('tipo') or 'gráfica'} {params.get('columna') or ''}"
        ).strip() or "Gráfica"

        imagen_b64 = None

        try:
            from services.chart_image import es_png_valido

            imagen = renderizar_png(figura)

            if es_png_valido(imagen):
                imagen_b64 = base64.b64encode(imagen).decode("ascii")
        except Exception as error:
            return _respuesta(
                {"display": "none"},
                user_facing_error(
                    "No se pudo preparar la imagen de la gráfica",
                    error,
                    technical_hint=(
                        "verificar kaleido y su navegador headless"
                    ),
                ),
            )

        if not imagen_b64:
            return _respuesta(
                {"display": "none"},
                _mensaje(
                    "❌ La imagen de la gráfica no se pudo generar "
                    "correctamente. Inténtalo de nuevo.",
                    "error-message",
                ),
            )

        resultado = boveda.guardar_grafica(
            imagen_b64,
            {**params, "archivo": archivo},
            archivo,
            user_id,
        )

        if not resultado.get("success"):
            return _respuesta(
                {"display": "none"},
                _mensaje(
                    resultado.get("error"),
                    "error-message",
                ),
            )

        return _respuesta(
            {"display": "none"},
            _mensaje(
                f"Gráfica «{descripcion}» guardada en tu Bóveda.",
                "success-message",
            ),
            exitoso=True,
        )

    # Sin confirmación: primer clic, se muestra el botón de confirmar.
    return _respuesta({}, no_update)


@app.callback(
    Output("boveda-save-confirmar", "style", allow_duplicate=True),
    Output("boveda-message", "children", allow_duplicate=True),
    # La opción "Guardar y crear otra" se muestra junto a Confirmar en
    # el paso 1 y usa el MISMO guardado; solo añade el reinicio final.
    Output("boveda-save-next", "style"),
    Output("current-figure-store", "data", allow_duplicate=True),
    Output("chart-output", "figure", allow_duplicate=True),
    Output("chart-output", "style", allow_duplicate=True),
    Output("chart-placeholder", "style", allow_duplicate=True),
    Output("chart-params-store", "data", allow_duplicate=True),
    Output("chart-message", "children", allow_duplicate=True),
    Input("boveda-save", "n_clicks"),
    Input("boveda-save-confirmar", "n_clicks"),
    State("current-figure-store", "data"),
    State("chart-params-store", "data"),
    State("current-file-store", "data"),
    # Input nuevo AL FINAL: las llamadas posicionales anteriores siguen
    # siendo válidas; el valor real se consulta en ctx.triggered.
    Input("boveda-save-next", "n_clicks"),
    prevent_initial_call=True,
)
def guardar_grafica_boveda(
    _save, _confirm, figura, params, archivo, _next=None
):
    require_session()

    disparo = ctx.triggered_id

    # Guard anti-fantasma para los tres botones (nacen con n_clicks=0 al
    # remontar el analizador). Guardar nunca debe ocurrir sin un clic.
    if (
        (disparo == "boveda-save" and not _save)
        or (disparo == "boveda-save-confirmar" and not _confirm)
        or (disparo == "boveda-save-next" and not _next)
        or disparo not in (
            "boveda-save", "boveda-save-confirmar", "boveda-save-next"
        )
    ):
        raise PreventUpdate

    estilo, mensaje, exitoso = _guardar_grafica_puro(
        figura,
        params,
        archivo,
        session.get("user_id"),
        confirmado=disparo in ("boveda-save-confirmar", "boveda-save-next"),
        con_estado=True,
    )

    reinicio = (no_update,) * 6

    if disparo == "boveda-save-next" and exitoso:
        # Se conservan TODOS los controles (tipo, columnas y filtros) y
        # el archivo; solo muere la gráfica activa para preparar otra.
        reinicio = (
            None,
            {},
            HIDDEN_SECTION,
            SHOWN_SECTION,
            None,
            _mensaje(
                "🔁 Configuración conservada. Ajusta lo que necesites "
                "y pulsa «Generar gráfica» para crear la siguiente.",
                "info-message",
            ),
        )

    return estilo, mensaje, estilo, *reinicio


# ============================================================
# AUTO-SAVE DEL PDF: guardar una copia al descargarlo
# ============================================================

def guardar_pdf_en_boveda(pdf_bytes, nombre, user_id):
    """
    Best-effort: guarda una copia del PDF en la Bóveda del usuario.
    NUNCA interrumpe la descarga; bajo pytest NO hace nada (la suite
    no toca la red ni kaleido).
    """

    if os.environ.get("PYTEST_CURRENT_TEST"):
        return

    resultado = boveda.guardar_pdf(pdf_bytes, nombre, user_id)

    if not resultado.get("success"):
        logger.warning(
            "No se pudo guardar el PDF en la Bóveda: %s",
            resultado.get("error"),
        )


# ============================================================
# VISTA PREVIA (Ver): gráficas -> <img>; pdf -> <iframe>
# ============================================================

def _previsualizar_item_puro(item_id):
    """
    Lógica pura de "Ver": lee el item (el servicio filtra por dueño) y
    devuelve (className del modal, children del contenido).

    - Gráficas: <img> data-URI.
    - PDF: <iframe> data-URI con ancla de descarga de respaldo por si
      WebView2 no lo embebe.
    - Archivos (2026-11-26): muestra de solo lectura de las primeras
      filas (components/vista_previa_archivo.py, la misma que Archivos
      compartidos) con "Abrir en analizador" dentro del modal.
    """

    item = boveda.obtener_item(item_id, session.get("user_id"))

    if item is None:
        return MODAL_CERRADO, _mensaje(
            "El elemento ya no está disponible en tu Bóveda.",
            "warning-message",
        )

    tipo = item.get("tipo")

    if tipo == "archivo":
        return panel_archivo(
            item,
            boton_abrir_id={
                "type": "abrir-preview-boveda",
                "index": item_id,
            },
        )

    if tipo not in ("grafica", "pdf"):
        return MODAL_CERRADO, _mensaje(
            "Este elemento no se puede previsualizar.",
            "warning-message",
        )

    datos_base64 = item.get("datos_base64")

    try:
        base64.b64decode(datos_base64 or "", validate=True)
    except ValueError:
        return MODAL_CERRADO, _mensaje(
            "El elemento está dañado y no se puede previsualizar. "
            "Descárgalo e inténtalo de nuevo.",
            "error-message",
        )

    nombre = item.get("nombre") or "elemento"

    if tipo == "grafica":
        contenido = html.Img(
            src=f"data:image/png;base64,{datos_base64}",
            className="boveda-preview-imagen",
        )
    else:
        if not nombre.lower().endswith(".pdf"):
            nombre = f"{nombre}.pdf"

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
    Output("boveda-preview-modal", "className", allow_duplicate=True),
    Output("boveda-preview-contenido", "children", allow_duplicate=True),
    Input({"type": "ver-boveda-item", "index": ALL}, "n_clicks"),
    prevent_initial_call=True,
)
def previsualizar_boveda_item(_clicks):
    require_session()

    item_id = _id_desde_disparo(ctx.triggered, ctx.triggered_id)

    if item_id is None:
        raise PreventUpdate

    return _previsualizar_item_puro(item_id)


@app.callback(
    Output("boveda-preview-modal", "className", allow_duplicate=True),
    Output("boveda-preview-contenido", "children", allow_duplicate=True),
    Input("boveda-preview-cerrar", "n_clicks"),
    prevent_initial_call=True,
)
def cerrar_preview(n_clicks):
    require_session()

    if not n_clicks:
        raise PreventUpdate

    return MODAL_CERRADO, []


# ============================================================
# MODAL DE EDICIÓN (nombre + compartir)
# ============================================================

MODAL_CERRADO = "modal oculto"
MODAL_ABIERTO = "modal"

_BOTON_GUARDAR = html.Button(
    "Guardar",
    id="boveda-edit-guardar",
    className="modal-boton",
    n_clicks=0,
)

_BOTON_CANCELAR = html.Button(
    "Cancelar",
    id="boveda-edit-cancelar",
    className="modal-boton",
    n_clicks=0,
)

_BOTON_COMPARTIR = html.Button(
    "Compartir",
    id="boveda-edit-compartir",
    className="modal-boton primario",
    n_clicks=0,
)


def _acciones_modal(tipo_item):
    """
    Botones del modal. "Compartir" existe para TODOS los tipos
    (2026-11-11: gráficas y PDF también comparten por shared_files).
    "Guardar" (renombrar) solo para archivo/gráfica: el nombre de un
    PDF se define en la vista Reportes (decisión 2026-11-06) — su
    modal es de "solo compartir".
    """

    if (tipo_item or "archivo") == "pdf":
        return [_BOTON_COMPARTIR, _BOTON_CANCELAR]

    return [_BOTON_COMPARTIR, _BOTON_GUARDAR, _BOTON_CANCELAR]


def _abrir_modal_puro(item_id, items, tipo_servicio=None):
    """
    Lógica pura del primer clic en "Editar": llena el input con el
    nombre actual, guarda el id en el store y muestra el modal con los
    botones que corresponden al tipo del item.

    `tipo_servicio` es el tipo AUTÉNTICO del item leído en servidor
    (el callback lo trae de boveda.obtener_item: el store del navegador
    no se confía, dec. 13). Los PDF van SIN modal de edición (2026-11-06):
    su nombre se establece en la vista Reportes. None conserva el tipo
    del store (compatibilidad de tests).
    """

    item = next(
        (i for i in (items or []) if i.get("id") == item_id),
        None,
    )

    if item is None:
        return (
            MODAL_CERRADO,
            no_update,
            None,
            no_update,
            _mensaje(
                "El elemento ya no está en tu Bóveda.",
                "warning-message",
            ),
        )

    tipo = (
        tipo_servicio
        if tipo_servicio is not None
        else item.get("tipo") or "archivo"
    )

    if tipo == "pdf":
        # Modo "solo compartir": SIN renombrar (el nombre del PDF se
        # definió en la vista Reportes). El input muestra el nombre
        # guardado como referencia; el compartir usa SIEMPRE el nombre
        # del item en la Bóveda, no el texto del input.
        return (
            MODAL_ABIERTO,
            item.get("nombre") or "",
            {"id": item_id, "tipo": tipo},
            _acciones_modal(tipo),
            no_update,
        )

    return (
        MODAL_ABIERTO,
        item.get("nombre") or "",
        {"id": item_id, "tipo": tipo},
        _acciones_modal(tipo),
        no_update,
    )


@app.callback(
    Output("boveda-modal", "className", allow_duplicate=True),
    Output("boveda-edit-nombre", "value", allow_duplicate=True),
    Output("boveda-edit-store", "data", allow_duplicate=True),
    Output("boveda-edit-acciones", "children", allow_duplicate=True),
    Output("boveda-message", "children", allow_duplicate=True),
    Input({"type": "editar-boveda-item", "index": ALL}, "n_clicks"),
    State("boveda-items-store", "data"),
    prevent_initial_call=True,
)
def abrir_modal_edicion(_clicks, items):
    require_session()

    item_id = _id_desde_disparo(ctx.triggered, ctx.triggered_id)

    if item_id is None:
        raise PreventUpdate

    # Tipo AUTÉNTICO en servidor: ni el botón oculto en la UI ni el
    # store del navegador deciden (dec. 13).
    item_servicio = boveda.obtener_item(item_id, session.get("user_id"))

    if item_servicio is None:
        return (
            MODAL_CERRADO,
            no_update,
            None,
            no_update,
            _mensaje(
                "El elemento ya no está en tu Bóveda.",
                "warning-message",
            ),
        )

    return _abrir_modal_puro(item_id, items, item_servicio.get("tipo"))


def _guardar_edicion_puro(edit, nombre, items):
    """
    Lógica pura de "Guardar" del modal: renombra en el SERVICIO (el
    update re-valida el dueño) y cierra el modal refrescando la lista.
    Fallo: el modal PERMANECE abierto con el mensaje de error.
    """

    edit = edit or {}

    resultado = boveda.renombrar_item(
        edit.get("id"),
        nombre,
        session.get("user_id"),
    )

    if not resultado.get("success"):
        return (
            MODAL_ABIERTO,
            edit,
            _mensaje(resultado.get("error"), "error-message"),
        )

    restantes = [
        {
            **item,
            "nombre": nombre,
        }
        if item.get("id") == edit.get("id")
        else item
        for item in (items or [])
    ]

    return (
        MODAL_CERRADO,
        None,
        _mensaje(
            "Elemento renombrado correctamente.",
            "success-message",
        ),
    )


def _lista_con_nombre(edit, nombre, items):
    """
    Copia de la lista de items con el nombre editado. Lógica pura
    (el servicio ya validó el cambio en la BD).
    """

    edit = edit or {}

    return [
        {**item, "nombre": nombre}
        if item.get("id") == edit.get("id")
        else item
        for item in (items or [])
    ]


@app.callback(
    Output("boveda-modal", "className", allow_duplicate=True),
    Output("boveda-edit-store", "data", allow_duplicate=True),
    Output("boveda-lista", "children", allow_duplicate=True),
    Output("boveda-items-store", "data", allow_duplicate=True),
    Output("boveda-message", "children", allow_duplicate=True),
    Input("boveda-edit-guardar", "n_clicks"),
    State("boveda-edit-store", "data"),
    State("boveda-edit-nombre", "value"),
    State("boveda-items-store", "data"),
    prevent_initial_call=True,
)
def guardar_edicion_modal(n_clicks, edit, nombre, items):
    require_session()

    if not n_clicks:
        raise PreventUpdate

    # Mismo saneo que el servicio: la lista refrescada debe mostrar el
    # nombre EXACTO que quedó en la BD.
    nombre = str(nombre or "").strip()

    nuevo_estado = _guardar_edicion_puro(edit, nombre, items)

    permanece_abierto = nuevo_estado[0] == MODAL_ABIERTO

    items_final = (
        items
        if permanece_abierto
        else _lista_con_nombre(edit or {}, nombre, items)
    )

    return (
        nuevo_estado[0],
        nuevo_estado[1],
        tarjetas_boveda(items_final) if not permanece_abierto else no_update,
        items_final,
        nuevo_estado[2],
    )


@app.callback(
    Output("boveda-modal", "className", allow_duplicate=True),
    Output("boveda-edit-store", "data", allow_duplicate=True),
    Input("boveda-edit-cancelar", "n_clicks"),
    prevent_initial_call=True,
)
def cancelar_modal_edicion(n_clicks):
    require_session()

    if not n_clicks:
        raise PreventUpdate

    return MODAL_CERRADO, None


def _compartir_item_puro(edit):
    """
    Lógica pura de "Compartir" del modal: revalida el item contra la
    Bóveda (dueño) y lo publica en Archivos compartidos (2026-11-11:
    TODOS los tipos comparten):

        - 'archivo': el mismo payload del compartir clásico (mismas
          reglas que callbacks/shared.py::save_shared_file).
        - 'grafica': el PNG ya renderizado (datos_base64) + params en
          payload (migración 006).
        - 'pdf': los bytes del reporte en datos_base64.

    La visibilidad se decide DESPUÉS, desde la tarjeta de Archivos
    compartidos ("Mostrar/Ocultar a lectores", 2026-11-29): el modal de
    la Bóveda ya no trae casilla y publica SIEMPRE oculto
    (`visible_para_lectores=False`, explícito). El nombre compartido es
    el GUARDADO en la Bóveda, nunca el texto del input (en el modo "solo
    compartir" del PDF el input es solo referencia).
    """

    edit = edit or {}

    item = boveda.obtener_item(edit.get("id"), session.get("user_id"))

    if item is None:
        return (
            MODAL_CERRADO,
            None,
            _mensaje(
                "El elemento ya no está en tu Bóveda.",
                "warning-message",
            ),
        )

    tipo = item.get("tipo") or "archivo"
    nombre = item.get("nombre") or ""
    visible = False

    if tipo == "archivo":
        payload = item.get("payload") or {}

        resultado = shared_files.save_shared_file(
            payload.get("dataframe_json"),
            payload.get("analysis_json") or {},
            nombre or "archivo.xlsx",
            session.get("user_id"),
            payload.get("filas") or 0,
            payload.get("columnas") or 0,
            visible,
        )

    elif tipo in ("grafica", "pdf"):
        resultado = shared_files.save_shared_item(
            tipo,
            nombre,
            session.get("user_id"),
            visible,
            datos_base64=item.get("datos_base64"),
            payload=item.get("payload") or {},
        )

    else:
        return (
            MODAL_CERRADO,
            None,
            _mensaje(
                "Tipo de elemento no soportado para compartir.",
                "warning-message",
            ),
        )

    if not resultado.get("success"):
        return (
            MODAL_ABIERTO,
            edit,
            _mensaje(resultado.get("error"), "error-message"),
        )

    return (
        MODAL_CERRADO,
        None,
        _mensaje(
            f"«{item.get('nombre')}» compartido en Archivos compartidos "
            "(oculto para lectores; puedes mostrarlo desde su tarjeta).",
            "success-message",
        ),
    )


@app.callback(
    Output("boveda-modal", "className", allow_duplicate=True),
    Output("boveda-edit-store", "data", allow_duplicate=True),
    Output("boveda-message", "children", allow_duplicate=True),
    Input("boveda-edit-compartir", "n_clicks"),
    State("boveda-edit-store", "data"),
    prevent_initial_call=True,
)
def compartir_item_modal(n_clicks, edit):
    require_session()

    if not n_clicks:
        raise PreventUpdate

    return _compartir_item_puro(edit)


# ============================================================
# RESOLVER DUPLICADO (Sobreescribir / Cancelar desde el analizador)
# ============================================================

def _salidas_analizador_cargado(
    full_json, analysis, nombre, mensaje, rango=None
):
    """
    Reconstruye el estado CARGADO del analizador desde excel-full-store
    (full_json) + analysis-store + nombre, con el MISMO helper que usa
    la navegación (estado_desde_stores), y devuelve las primeras 24
    salidas del contrato del resolver (hasta clear-file-button).

    `mensaje` reemplaza el cuadro de estado del estado reconstruido
    (el de "sigue cargado en esta sesión" no corresponde aquí).

    Devuelve None si los datos no son reconstruibles: quien llama
    degrada a no_update en todo el analizador.
    """

    if not full_json or not isinstance(analysis, dict):
        return None

    estado = estado_desde_stores(
        full_json, analysis, nombre, rango=rango
    )

    if estado.analysis is None:
        return None

    estado.file_status = mensaje

    return tuple(estado.as_outputs()[:24])


def resolver_duplicado_puro(
    accion,
    full_json,
    analysis,
    filename,
    user_id,
    rango=None,
):
    """
    Lógica pura de la barra de duplicado (ver components/
    analyzer_state.barra_duplicado). COMPORTAMIENTO decidido por el
    usuario (2026-11-08, revoca el del 7-nov): al subir un duplicado el
    analizador queda VACÍO (estado_pendiente_duplicado) y aquí se
    decide:

    - "sobreescribir": elimina el item viejo (el servicio re-valida el
      dueño EN SERVIDOR), guarda el archivo ACTIVO (excel-full-store +
      analysis-store + nombre de current-file-store) y RECONSTRUYE el
      estado cargado desde esos mismos stores: el cuadro de estado
      anuncia "guardado y cargado" y el analizador se repinta cargado
      en la MISMA respuesta (la barra se vacía: UN solo aviso).
      Si la reconstrucción
      falla, degrada: solo la
      barra avisa (el resto no_update) y el archivo queda accesible
      desde la Bóveda. Re-busca el duplicado POR NOMBRE en servidor:
      la barra no necesita recordar el id tras navegar.
    - "cancelar": NO toca la Bóveda (queda la versión previa) y LIMPIA
      el analizador ENTIERO — exactamente la misma tupla que
      callbacks/upload.py::clear_file (nada del archivo queda cargado,
      nada se guarda).

    Devuelve el tuple de 28 Outputs (mismo contrato que clear_file en
    callbacks/upload.py): 24 del analizador + barra + los 3 controles
    de gráfica como no_update (el encadenado update_chart_types los
    re-arma al ver las columnas repintadas). El item viejo perdido o
    el fallo del servicio se informa en la MISMA barra (mensaje de
    servicio listo para la UI) sin tocar el analizador.
    """

    # Cancelar (o disparo desconocido): analizador limpio y Bóveda
    # intacta.
    if accion != "sobreescribir":
        return estado_limpio_analizador()

    nombre = str(filename or "archivo.xlsx").strip()

    resultado_barra = ""
    salidas_analizador = (no_update,) * 24

    duplicado = boveda.buscar_archivo_por_nombre(user_id, nombre)

    if duplicado:
        resultado = boveda.eliminar_item(duplicado.get("id"), user_id)

        if not resultado.get("success"):
            resultado_barra = html.Div(
                resultado.get("error"),
                className="error-message",
            )

    if not resultado_barra:
        resultado = boveda.guardar_archivo(
            full_json,
            analysis or {},
            nombre,
            user_id,
        )

        if not resultado.get("success"):
            resultado_barra = html.Div(
                resultado.get("error"),
                className="error-message",
            )
        else:
            mensaje = html.Div(
                [
                    html.Span("✓ ", className="success-icon"),
                    html.Span(
                        f"«{nombre}» fue sobrescrito en tu Bóveda y "
                        "cargado en el analizador."
                    ),
                ],
                className="success-message",
            )

            repintado = _salidas_analizador_cargado(
                full_json, analysis, nombre, mensaje, rango=rango
            )

            if repintado is None:
                resultado_barra = html.Div(
                    f"✓ «{nombre}» se guardó en tu Bóveda, pero no se "
                    "pudo mostrar cargado en el analizador. Ábrelo "
                    "desde la Bóveda para seguir trabajando.",
                    className="warning-message",
                )
            else:
                salidas_analizador = repintado
                # UN SOLO aviso de éxito (2026-11-08): queda en el
                # cuadro de estado; la barra se muere para no duplicar
                # el mensaje en pantalla.
                resultado_barra = ""

    # Outputs 0-23 (analizador, reconstruido si se pudo), 24 (barra) y
    # 25-27 (controles de gráfica: no_update).
    return (
        salidas_analizador
        + (resultado_barra,)
        + (no_update,) * 3
    )


@app.callback(
    Output("file-status", "children", allow_duplicate=True),
    Output("file-info", "children", allow_duplicate=True),
    Output("data-preview", "children", allow_duplicate=True),
    Output("columns-section", "children", allow_duplicate=True),
    Output("column-selector", "options", allow_duplicate=True),
    Output("secondary-column-selector", "options", allow_duplicate=True),
    Output("excel-data-store", "data", allow_duplicate=True),
    Output("analysis-store", "data", allow_duplicate=True),
    Output("file-info", "style", allow_duplicate=True),
    Output("data-preview", "style", allow_duplicate=True),
    Output("columns-section", "style", allow_duplicate=True),
    Output("chart-builder-section", "style", allow_duplicate=True),
    Output("chart-result-section", "style", allow_duplicate=True),
    Output("share-section", "style", allow_duplicate=True),
    Output("current-file-store", "data", allow_duplicate=True),
    Output("current-figure-store", "data", allow_duplicate=True),
    Output("chart-output", "figure", allow_duplicate=True),
    Output("chart-output", "style", allow_duplicate=True),
    Output("chart-placeholder", "style", allow_duplicate=True),
    Output("chart-params-store", "data", allow_duplicate=True),
    Output("interval-section", "style", allow_duplicate=True),
    Output("rango-filas-store", "data", allow_duplicate=True),
    Output("excel-full-store", "data", allow_duplicate=True),
    Output("clear-file-button", "style", allow_duplicate=True),
    # La barra vive aquí (Output 24 de clear_file, índice 23).
    Output("boveda-duplicado-section", "children",
           allow_duplicate=True),
    Output("chart-type-selector", "options", allow_duplicate=True),
    Output("chart-type-selector", "disabled", allow_duplicate=True),
    Output("generate-chart", "disabled", allow_duplicate=True),
    Input("boveda-duplicado-sobreescribir", "n_clicks"),
    Input("boveda-duplicado-cancelar", "n_clicks"),
    State("excel-full-store", "data"),
    State("analysis-store", "data"),
    State("current-file-store", "data"),
    State("rango-filas-store", "data"),
    prevent_initial_call=True,
)
def resolver_duplicado_boveda(_sobreescribir, _cancelar, full_json,
                              analysis, filename, rango):
    require_session()

    # Guard anti-disparo fantasma (los botones nacen re-montados con
    # n_clicks=0 cada vez que process_excel repinta la barra).
    if not _sobreescribir and not _cancelar:
        raise PreventUpdate

    return resolver_duplicado_puro(
        (
            "sobreescribir"
            if ctx.triggered_id == "boveda-duplicado-sobreescribir"
            else "cancelar"
        ),
        full_json,
        analysis,
        filename,
        session.get("user_id"),
        rango=rango,
    )
