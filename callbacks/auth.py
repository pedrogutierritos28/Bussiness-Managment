"""
Callbacks de autenticación y navegación: login (crea la sesión de
servidor, guarda el rol y muestra la vista inicial del rol) y logout
(limpia la sesión).

La antigua pantalla de home (components/home.py) ya NO existe: tras
autenticarse, el usuario entra DIRECTO a su vista según la matriz
VISTAS_PERMITIDAS_POR_ROL (core/security.py) — lector -> "compartidos";
los demás roles -> "analizador". Un rol NO reconocido no crea sesión.
"""

from dash import Input, Output, State, html
from dash.exceptions import PreventUpdate
from flask import session

from app_instance import app
from components.login import login_layout
from components.shell import app_shell_layout
from config import logger
from core.security import VISTAS_PERMITIDAS_POR_ROL, normalizar_rol
from services import supabase_client


# ============================================================
# CALLBACK 7
# AUTENTICACIÓN Y NAVEGACIÓN (login -> vista inicial; logout -> login)
# ============================================================

@app.callback(
    Output("app-container", "children"),
    Input("login-button", "n_clicks"),
    State("login-email", "value"),
    State("login-password", "value"),
    prevent_initial_call=True,
)
def authenticate(n_clicks, email, password):
    """
    Valida las credenciales contra Supabase Auth.

    Al autenticarse correctamente, crea la sesión de servidor (cookie
    firmada con SECRET_KEY) y sustituye el layout de login por el SHELL
    de la vista inicial del rol: el lector entra a "Archivos
    compartidos"; superadmin/admin/usuario entran al "Analizador"
    (la barra lateral permite navegar al resto de las vistas).

    Casos de rechazo SIN crear sesión (se devuelve el login con un
    mensaje visible y SIN revelar detalle técnico de Supabase — evita
    enumeración de usuarios y fugas de información interna):
        - Credenciales incorrectas.
        - Cuenta desactivada (profiles.estado = 'inactivo').
        - Rol no reconocido en VISTAS_PERMITIDAS_POR_ROL (sin vista
          inicial posible; requiere corrección por un admin).
    """

    # Mismo guard que en `logout`: el botón de login se vuelve a montar
    # dinámicamente después de un cierre de sesión (login_layout() se
    # reinserta como Output de `logout`), así que también es vulnerable
    # al disparo fantasma de Dash al insertarse un componente nuevo.
    if not n_clicks:
        raise PreventUpdate

    result = supabase_client.sign_in(email, password)

    if not result["success"]:
        # El detalle técnico (result["error"]) se registra en el log del
        # servidor únicamente; nunca se muestra al usuario.
        logger.info(
            "Intento de login fallido para %r: %s",
            email,
            result["error"],
        )

        # Cuenta desactivada desde la vista de Administración: mensaje
        # distinto al de credenciales incorrectas (no es un fallo de
        # contraseña, no tiene caso confundir al usuario).
        if result.get("cuenta_desactivada"):
            mensaje = "Tu cuenta está desactivada. Contacta a un administrador."
        else:
            mensaje = "Credenciales incorrectas. Verifica tu correo y contraseña."

        card = login_layout()
        card.children[0].children.append(
            html.Div(mensaje, className="error-message")
        )
        return card

    # El rol ya viene resuelto desde supabase_client.sign_in() (lee
    # public.profiles con el cliente admin). No se vuelve a consultar
    # aquí: hacerlo duplicaría la llamada de red en cada login y, si se
    # hiciera con el cliente de la anon key, dependería de políticas RLS
    # y de un cliente compartido entre sesiones concurrentes (ver
    # services/supabase_client.py).
    rol = normalizar_rol(result.get("rol"))

    if rol not in VISTAS_PERMITIDAS_POR_ROL:
        # Sin rol reconocido no hay vista inicial posible (la matriz de
        # VISTAS_PERMITIDAS_POR_ROL es única fuente): NO se crea sesión
        # (misma salida que un login fallido) y queda registrado para
        # que un administrador corrija el perfil.
        logger.warning(
            "Login con rol NO reconocido (%r) para %s; sesión NO creada.",
            result.get("rol"),
            result["user"]["email"],
        )

        card = login_layout()
        card.children[0].children.append(
            html.Div(
                "Tu cuenta no tiene un rol reconocido. "
                "Contacta a un administrador.",
                className="error-message",
            )
        )
        return card

    # Login válido: se crea la sesión de servidor. A partir de aquí,
    # is_authenticated() devuelve True para las peticiones que traigan
    # esta cookie, y los callbacks protegidos dejan de rechazarlas.
    session["authenticated"] = True
    session["user_email"] = result["user"]["email"]
    session["user_id"] = result["user"]["id"]
    session["role"] = rol

    logger.info("Inicio de sesión exitoso para %s", result["user"]["email"])

    # Vista inicial por rol (revoca el antiguo home, eliminado):
    # el lector de solo lectura entra a "Archivos compartidos";
    # cualquier otro rol al "Analizador", que es el corazón de la app.
    vista_inicial = "compartidos" if rol == "lector" else "analizador"

    return app_shell_layout(vista_inicial)


def cerrar_sesion():
    """
    Lógica compartida de cierre de sesión: limpia flask.session y arma
    la respuesta (pantalla de login + toast de confirmación).

    La usan tanto el botón "Cerrar sesión" del header del analizador
    (callback `logout` de este módulo) como el item del mismo nombre
    del sidebar (vía callbacks/navigation.py), para que no existan dos
    copias de esta lógica. Devuelve la tupla (layout, toast) que ambos
    callbacks regresan tal cual.

    Limpiar `flask.session` es lo que realmente importa: sin esto, la
    cookie seguiría siendo válida y los callbacks protegidos seguirían
    aceptando peticiones aunque la pantalla ya no muestre al usuario
    logueado.
    """

    user_email = session.get("user_email", "desconocido")
    session.clear()

    logger.info("Cierre de sesión para %s", user_email)

    return login_layout(), {
        "text": "Sesión cerrada correctamente.",
        "type": "success",
    }


# El cierre de sesión lo maneja el bloque de usuario del sidebar
    # (callbacks/navigation.py -> nav_item("logout") -> cerrar_sesion()).
