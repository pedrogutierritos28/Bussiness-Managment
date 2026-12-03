"""
Callback de navegación entre vistas.

Consume TODOS los componentes con id de patrón
{"type": "nav-item", "index": <vista>} — los items del sidebar
(components/sidebar.py) usan ese patrón (antes también las tarjetas
del home, hoy eliminado) — y reemplaza el contenido de
#app-container por el shell de la vista solicitada
(components/shell.py), o por la pantalla de login cuando la acción es
"Cerrar sesión".

PERSISTENCIA DEL ANALIZADOR (revoca la antigua decisión 7): los
stores del analizador viven en el LAYOUT RAÍZ (app.py) y sobreviven
la navegación. Este callback los lee como State y, al entrar a
"analizador", reconstruye el estado visual con
analyzer_state.estado_desde_stores(): el archivo cargado, la gráfica
activa y el intervalo de filas se repintan en la MISMA respuesta, sin
roundtrips. Al cerrar sesión los stores se limpian (nada de datos de
un usuario anterior en la misma pestaña), igual que el chequeo de
dueño (`rango-filas-store.usuario`) descarta datos de una sesión
previa distinta.

Seguridad:
    1. require_session() -> 401 sin sesión válida.
    2. require_vista(vista) -> 403 si el rol no puede visitar la vista
       (matriz VISTAS_PERMITIDAS_POR_ROL en core/security.py; p. ej.
       lector pidiendo "administracion").

Guard contra el "disparo fantasma" de Dash: al cambiar de vista, el
shell completo (sidebar incluido) se vuelve a montar y sus items
nacen con n_clicks=0, lo que dispara ESTE callback otra vez. Por eso
solo se actúa cuando el disparo trae un clic real (n_clicks > 0); en
cualquier otro caso se levanta PreventUpdate (mismo patrón que
authenticate/logout; ver AGENTS.md, "Trampas conocidas").

suppress_callback_exceptions: NO se activa, a propósito. La app ya
intercambia login -> home -> shell sin esa bandera: los callbacks
cuyos inputs no existen en el layout actual simplemente no se
disparan, y dejar la validación estricta detecta antes ids duplicados
o typos en los componentes.
"""

from dash import ALL, Input, Output, State, ctx, no_update
from dash.exceptions import PreventUpdate
from flask import session

from app_instance import app
from callbacks.auth import cerrar_sesion
from components.analyzer_state import estado_desde_stores
from components.shell import app_shell_layout
from core.security import require_session, require_vista
from services import boveda


def _vista_desde_disparo(triggered, triggered_id):
    """
    Traduce el disparo del callback a la vista solicitada.

    Devuelve None si el disparo NO fue un clic real: disparo
    fantasma al montarse los items con n_clicks=0, lista de
    disparos vacía, o un id que no es de patrón nav-item.
    Función pura para poder probarla sin el runtime de Dash.
    """

    disparo = triggered[0] if triggered else None

    if not disparo or not disparo.get("value"):
        return None

    if not isinstance(triggered_id, dict):
        return None

    return triggered_id.get("index")


def _estado_para_esta_sesion(
    excel_data, analysis, figura, params, filename, rango, excel_full=None
):
    """
    Estado del analizador SOLO si los stores pertenecen a la sesión
    actual: `rango.usuario` lo sella el callback que escribe los stores
    (upload, rango, abrir archivoss). Datos de un login previo distinto
    se descartan (el callback limpiará los stores).

    `excel_full` viaja para que el SELECTOR de un libro multi-hoja sin
    tabla elegida se repinte al volver a la vista (estado_desde_stores).
    """

    dueño = (rango or {}).get("usuario")
    actual = session.get("user_id")

    if dueño and actual and dueño != actual:
        return None

    return estado_desde_stores(
        excel_data,
        analysis,
        filename,
        figura=figura,
        params=params,
        rango=rango,
        excel_full=excel_full,
    )


def navegar_a_vista(
    vista,
    report_data=None,
    excel_data=None,
    analysis=None,
    figura=None,
    params=None,
    filename=None,
    rango=None,
    excel_full=None,
):
    """
    Lógica de navegación pura (invocable en tests sin el runtime de
    Dash):

    - "logout": cierra la sesión con el helper compartido cerrar_sesion()
      (callbacks/auth.py) y regresa al login con su toast de
      confirmación.
    - cualquier otra vista: valida sesión y permisos del rol y
      construye el shell. Para "analizador" reconstruye el estado
      desde los stores; para "boveda" SOLO consulta los items si el
      conseguió sesión (con consulta vacía si falla).

    Devuelve (shell de la vista, no_update) — el toast no cambia.
    """

    require_session()

    if vista == "logout":
        return cerrar_sesion()

    require_vista(vista)

    estado = None
    datos_boveda = None
    graficas_reporte = None

    if vista == "analizador":
        estado = _estado_para_esta_sesion(
            excel_data, analysis, figura, params, filename, rango,
            excel_full=excel_full,
        )

    if vista == "boveda":
        # La vista se autoriza con require_vista (el lector ya no puede
        # llegar aquí); el SERVICIO filtra los items por dueño.
        datos_boveda = boveda.listar_boveda(session.get("user_id"))

    if vista == "reportes":
        # Las gráficas de la Bóveda alimentan las opciones/miniaturas de
        # las ranuras de la plantilla Ejecutivo (con datos_base64 para
        # pintar la miniatura; el SERVICIO filtra por dueño).
        graficas_reporte = boveda.listar_graficas_con_datos(
            session.get("user_id")
        )

    return (
        app_shell_layout(
            vista,
            estado_analizador=estado,
            report_data=report_data,
            datos_boveda=datos_boveda,
            graficas_reporte=graficas_reporte,
        ),
        no_update,
    )


# ============================================================
# CALLBACK REGISTRADO
# ============================================================

# Outputs de los stores del analizador (se limpian al cerrar sesión).
_STORES_APP = (
    "excel-data-store",
    "analysis-store",
    "current-figure-store",
    "chart-params-store",
    "current-file-store",
    "rango-filas-store",
    "excel-full-store",
)


@app.callback(
    Output("app-container", "children", allow_duplicate=True),
    Output("toast-inbox", "data", allow_duplicate=True),
    *[Output(store_id, "data", allow_duplicate=True) for store_id in _STORES_APP],
    Input({"type": "nav-item", "index": ALL}, "n_clicks"),
    State("report-store", "data"),
    State("excel-data-store", "data"),
    State("analysis-store", "data"),
    State("current-figure-store", "data"),
    State("chart-params-store", "data"),
    State("current-file-store", "data"),
    State("rango-filas-store", "data"),
    State("excel-full-store", "data"),
    prevent_initial_call=True,
)
def navigate(
    _clicks,
    report_data=None,
    excel_data=None,
    analysis=None,
    figura=None,
    params=None,
    filename=None,
    rango=None,
    excel_full=None,
):
    """
    Punto de entrada registrado en Dash: extrae la vista del item que
    disparó (con el guard anti-disparo-fantasma) y delega en
    navegar_a_vista(). Es deliberadamente delgado: la lógica vive en
    funciones puras para que los tests no dependan del contexto
    interno de Dash.

    Además de (shell, toast) devuelve los 7 stores: solo cambian al
    cerrar sesión (limpia y evita la fuga de datos de la sesión anterior en
    la misma pestaña) o cuando el dueño sellado en `rango.usuario`
    ya no coincide (login distinto). En cualquier otro caso: no_update.
    """

    vista = _vista_desde_disparo(ctx.triggered, ctx.triggered_id)

    if vista is None:
        raise PreventUpdate

    # Seguridad anti-fuga: si los stores pertenecen a OTRO usuario
    # (login previo distinto en esta pestaña), se descartan ANTES de
    # construir ninguna vista y se limpian.
    dueño = (rango or {}).get("usuario")
    actual = session.get("user_id")

    if dueño and actual and dueño != actual:
        excel_data = analysis = figura = params = filename = rango = None
        excel_full = None

    shell, toast = navegar_a_vista(
        vista,
        report_data=report_data,
        excel_data=excel_data,
        analysis=analysis,
        figura=figura,
        params=params,
        filename=filename,
        rango=rango,
        excel_full=excel_full,
    )

    if vista == "logout":
        stores = (None,) * len(_STORES_APP)
    else:
        stores = (no_update,) * len(_STORES_APP)

    return (shell, toast, *stores)
