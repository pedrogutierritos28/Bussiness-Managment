"""
Punto de entrada de la aplicación Dash.

Este archivo quedó deliberadamente pequeño; sus responsabilidades están
distribuidas así:

    config.py               <- constantes del entorno y logger
    app_instance.py         <- instancia Dash, SECRET_KEY, singletons
    core/security.py        <- is_authenticated, require_session,
                               require_role, require_vista, matriz de
                               vistas por rol (única fuente)
    core/helpers.py         <- user_facing_error, restore_column_types
    components/login.py     <- layout de la pantalla de login
    components/sidebar.py   <- barra lateral de navegación (items por rol)
    components/shell.py     <- shell de vista: sidebar + vista activa
    components/analyzer.py  <- layout del analizador (vista principal)
    components/analyzer_state.py <- estado visual de un archivo analizado
    components/reportes.py  <- vista "Reportes" (plantilla del PDF;
                               gráficas asignadas desde la Bóveda; la
                               entrada por analizador se retiró)
    components/boveda.py    <- vista "Bóveda" (archivos, gráficas y PDF
                               personales persistidos en Supabase)
    components/compartidos.py <- vista de archivos compartidos
    callbacks/              <- todos los callbacks registrados con
                               @app.callback al importarse los módulos
                               (rango.py: intervalo de filas; boveda.py:
                               acciones de la Bóveda)

Las re-exportaciones de abajo mantienen funcionando a quien hacía
`import app` y accedía a `app.process_excel`, `app.authenticate`, etc.
(en particular, la suite de tests).
"""

from dash import dcc, html

from config import (  # noqa: F401
    ALLOWED_UPLOAD_EXTENSIONS,
    DEBUG_MODE,
    MAX_FILE_SIZE_BYTES,
    MAX_FILE_SIZE_MB,
    logger,
)
from app_instance import analyzer, app, chart_generator  # noqa: F401
from components.login import login_layout  # noqa: F401
from core.helpers import restore_column_types, user_facing_error  # noqa: F401
from core.security import is_authenticated, require_role, require_session  # noqa: F401
from services import supabase_client  # noqa: F401

# Importar el paquete `callbacks` registra todos los decoradores
# @app.callback (el registro ocurre al importar los módulos).
from callbacks import (  # noqa: F401
    admin,
    auth,
    boveda,
    calidad,
    chart,
    chart_controls,
    navigation,
    rango,
    report,
    resumen,
    shared,
    sugerencias,
    tabs,
    upload,
)
from callbacks.admin import (  # noqa: F401
    abrir_formulario_usuario,
    abrir_modal_eliminacion,
    alternar_estado_usuario,
    confirmar_eliminacion_usuario,
    guardar_usuario,
    regenerar_contrasena_usuario,
)
from callbacks.auth import authenticate, cerrar_sesion  # noqa: F401
from callbacks.boveda import (  # noqa: F401
    abrir_boveda_item,
    descargar_boveda_item,
    eliminar_boveda_item,
    filtrar_boveda,
    guardar_grafica_boveda,
    renderizar_png as renderizar_png_boveda,
)
from callbacks.chart import generate_chart  # noqa: F401
from callbacks.chart_controls import (  # noqa: F401
    update_advanced_controls,
    update_chart_types,
)
from callbacks.rango import aplicar_rango, aplicar_rango_callback  # noqa: F401
from callbacks.navigation import navigate, navegar_a_vista  # noqa: F401
from callbacks.report import (  # noqa: F401
    descargar_reporte,
    descargar_reporte_callback,
    gestionar_reporte,
    recargar_ranuras,
    renderizar_lista_reporte,
    renderizar_png as renderizar_png_reporte,
)
from callbacks.shared import (  # noqa: F401
    abrir_archivo_compartido,
    cambiar_visibilidad_compartido,
    compartir_archivo,
    eliminar_archivo_compartido,
)
from callbacks.upload import (  # noqa: F401
    cambiar_hoja,
    process_excel,
    seleccionar_hoja,
)
from components.analyzer import analyzer_layout  # noqa: F401
from components.report import (  # noqa: F401
    construir_lista_reporte,
    normalizar_reporte,
)


# ============================================================
# LAYOUT RAÍZ
# ============================================================
# El layout raíz es un contenedor neutro cuyo único hijo se sustituye por
# los callbacks de autenticación y navegación: arranca mostrando el
# login y, tras validar credenciales, intercambia su contenido por el
# SHELL de la vista inicial del rol (lector -> "compartidos"; los
# demás roles -> "analizador"); desde ahí, el callback de navegación
# (callbacks/navigation.py) cambia entre vistas mediante el shell con
# sidebar (components/shell.py). La antigua pantalla home quedó
# eliminada (decisión del 2026-11-05): login -> vista inicial directa.

server = app.server

# Stores del analizador viven FUERA de #app-container a propósito
# (decisión de producto del 2026-10-26, que revoca la antigua decisión
# 7): EL ANALIZADOR SOBREVIVE LA NAVEGACIÓN. La navegación reemplaza
# #app-container (login/shell), pero estos stores son de la
# APLICACIÓN, no de la vista, así que al volver al analizador el
# callback de navegación los lee como State y repinta la vista con
# analyzer_state.estado_desde_stores().

app.layout = html.Div(
    [
        # Spinner GLOBAL: todo se pinta dentro de #app-container, así que
        # un solo dcc.Loading cubre login, navegación, subida/análisis,
        # gráficas, PDF, IA y Bóveda. `delay_show` evita el parpadeo en
        # acciones rápidas (filtros, búsquedas, blur de textos) y el
        # overlay impide dobles clics en operaciones lentas (kaleido/IA).
        # `fullscreen=True` (2026-11-29) fija el overlay al VIEWPORT:
        # sin él, el spinner se centraba en el alto total del contenido
        # y en vistas largas (analizador con muchas gráficas) aparecía
        # fuera de la pantalla, así que la app parecía congelada.
        dcc.Loading(
            id="app-loading",
            type="circle",
            color="#FF0F0F",
            delay_show=400,
            show_initially=False,
            fullscreen=True,
            children=html.Div(id="app-container", children=login_layout()),
        ),

        # Estado del reporte PDF. Vive FUERA de #app-container: debe
        # sobrevivir la navegación para poder agregar gráficas desde el
        # analizador y administrarlo/descargarlo en la vista "reportes".
        # Guarda las imágenes ya renderizadas en base64, así que la
        # descarga no usa kaleido.
        dcc.Store(id="report-store"),

        # Datos activos del analizador (JSON del DataFrame activo —
        # puede ser un subconjunto de filas si hay intervalo; el archivo
        # COMPLETO vive en excel-full-store).
        dcc.Store(id="excel-data-store"),
        dcc.Store(id="analysis-store"),
        dcc.Store(id="current-figure-store"),
        dcc.Store(id="chart-params-store"),
        dcc.Store(id="current-file-store"),
        # Copia del JSON COMPLETO del último archivo subido: la fuente
        # de "Intervalo de filas" (recortar nunca destruye el original).
        dcc.Store(id="excel-full-store"),
        # Contexto del archivo: intervalo {"desde", "hasta", "filas"},
        # sello "usuario" y, si vino de un libro multi-hoja, la llave
        # opcional "herramienta" con las tablas originales pre-extraídas
        # para "Cambiar de tabla" sin volver a subirlo (2026-11-30).
        dcc.Store(id="rango-filas-store"),

        # Buzón de notificaciones: los callbacks "espejo" (ver
        # callbacks/notifications.py) escriben aquí el toast a mostrar,
        # y un único callback lo materializa en #toast-container.
        dcc.Store(id="toast-inbox"),

        # Contenedor fijo de toasts (esquina superior derecha). Vive
        # FUERA de #app-container para seguir existiendo en el login y
        # no desaparecer con los cambios de pantalla.
        html.Div(id="toast-container", className="toast-container"),
    ]
)


if __name__ == "__main__":

    if DEBUG_MODE:
        logger.warning(
            "DASH_DEBUG=true: el debugger interactivo de Werkzeug está "
            "ACTIVO. No uses esta configuración en producción, ya que "
            "permite ejecución de código arbitrario desde el navegador."
        )

    app.run(
        debug=DEBUG_MODE
    )
