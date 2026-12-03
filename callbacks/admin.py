"""
Callbacks de la vista de Administración (gestión de usuarios).

Todos comparten el mismo contrato:
    1. `require_role("superadmin", "admin")` como PRIMERA línea: 401
       sin sesión, 403 para usuario/lector. Es el PRIMER uso real de
       require_role (antes existía pero no se aplicaba; ver AGENTS.md,
       decisión 2).
    2. Guard anti-disparo-fantasma: todos los botones se montan
       dinámicamente (al entrar a la vista o al refrescar tarjetas), y
       Dash dispara el callback una vez con n_clicks=0. Solo se actúa
       ante un clic real (mismo patrón que authenticate/logout/
       navigate; ver AGENTS.md, "Trampas conocidas").

Diseño para tests: cada callback es un wrapper DELGADO que extrae el
disparo con ctx (ctx solo existe dentro de una ejecución real de
callback) y delega en funciones puras (_accion_desde_disparo,
_abrir_formulario_usuario, etc.), invocables directamente. Mismo
patrón que callbacks/navigation.py.

Autorización en dos capas (ver services/user_admin.py): la jerarquía
de roles se re-valida en el servicio leyendo el rol real de la base
de datos; aquí solo se valida sesión/rol del operador.

Contraseñas (alta y regeneración, sin correos): al crear, el servicio
genera la contraseña y este módulo la muestra en el recuadro
"user-password-box" (con dcc.Clipboard para copiarla); el modal NO se
cierra hasta que el operador la copie. En modo editar, el botón
"regen-password-button" genera una nueva (la vieja no es consultable
en Supabase). Los outputs de ese recuadro/botón van SIEMPRE AL FINAL
de los callbacks 1 y 2 y del callback 6 (regeneración), por la regla
posicional de outputs (AGENTS.md, trampa de process_excel).
"""

from dash import ALL, Input, Output, State, ctx, html, no_update
from dash.exceptions import PreventUpdate
from flask import session

from app_instance import app
from components.administrator import (
    MODAL_OCULTO,
    MODAL_VISIBLE,
    PASSWORD_BOX_VISIBLE,
    REGEN_VISIBLE,
    tarjetas_usuarios,
)
from core.security import require_role
from services import user_admin

ROLES_ADMIN = ("superadmin", "admin")


# ============================================================
# GUARDS (puros, testeables sin el runtime de Dash)
# ============================================================

def _clic_real() -> bool:
    """True solo si el disparo actual fue un clic real (no fantasma)."""

    disparo = ctx.triggered[0] if ctx.triggered else None

    return bool(disparo and disparo.get("value"))


def _uuid_desde_disparo(triggered, triggered_id):
    """
    Traduce el disparo de un botón de patrón al UUID del usuario
    objetivo. None si no fue un clic real o el id no es de patrón.
    Mismo guard que callbacks/navigation.py::_vista_desde_disparo.
    """

    disparo = triggered[0] if triggered else None

    if not disparo or not disparo.get("value"):
        return None

    if not isinstance(triggered_id, dict):
        return None

    return triggered_id.get("index")


def _accion_desde_disparo(triggered_id):
    """
    Traduce el id del componente que disparó a una acción de
    formulario: {"tipo": "crear"}, {"tipo": "cancelar"} o
    {"tipo": "editar", "id": <uuid>}. None si el id no aplica.
    """

    if triggered_id == "create-user-button":
        return {"tipo": "crear"}

    if triggered_id == "cancel-user-button":
        return {"tipo": "cancelar"}

    if (
        isinstance(triggered_id, dict)
        and triggered_id.get("type") == "edit-user-button"
        and triggered_id.get("index")
    ):
        return {"tipo": "editar", "id": triggered_id["index"]}

    return None


# ============================================================
# HELPERS DE RESPUESTA
# ============================================================

def _refrescar_usuarios(fallback):
    """
    Re-lista usuarios tras una acción. Si el re-listado falla, usa el
    `fallback` (lista local previa) para que la UI no quede vacía por
    un fallo de lectura: la escritura ya se aplicó.
    """

    resultado = user_admin.listar_usuarios()

    if resultado.get("success"):
        return resultado["usuarios"], tarjetas_usuarios(resultado["usuarios"])

    return fallback, tarjetas_usuarios(fallback)


def _mensaje(texto, clase):
    """Construye el mensaje inline (los callbacks espejo lo tuestan)."""

    return html.Div(texto, className=clase)


# Las salidas NUEVAS del formulario (recuadro de contraseña, valor,
# texto a copiar y botón "Regenerar contraseña") se AGREGAN AL FINAL
# de los decorators y de las funciones puras: no reordenar los outputs
# de arriba, los tests usan índices fijos (misma regla de
# process_excel / aplicar_rango).
# ============================================================
# CALLBACK 1 · ABRIR/CERRAR FORMULARIO (crear/editar)
# ============================================================

def _abrir_formulario_usuario(accion, usuarios):
    """
    Lógica pura del formulario: dados una acción y la lista actual de
    usuarios, devuelve (estilo del modal, título, valores del
    formulario, modo del store, estilo del recuadro de contraseña,
    contraseña, texto a copiar y estilo del botón Regenerar).
    """

    if accion["tipo"] == "cancelar":
        return (
            MODAL_OCULTO,
            no_update,
            no_update,
            no_update,
            no_update,
            no_update,
            {"modo": "crear", "objetivo": None},
            MODAL_OCULTO,
            "",
            "",
            MODAL_OCULTO,
        )

    if accion["tipo"] == "crear":
        return (
            MODAL_VISIBLE,
            "Crear nuevo usuario",
            "",
            "",
            None,
            "",
            {"modo": "crear", "objetivo": None},
            # Recuadro oculto hasta el alta; la regeneración solo
            # aplica a usuarios existentes (modo editar).
            MODAL_OCULTO,
            "",
            "",
            MODAL_OCULTO,
        )

    # Editar: prellenar con los datos del objetivo (del store, que se
    # cargó desde la base de datos al renderizar la vista).
    objetivo = next(
        (u for u in (usuarios or []) if u.get("id") == accion["id"]), None
    )

    if objetivo is None:
        # El usuario ya no está en la lista (¿se eliminó en otra
        # pestaña?): no hay nada que editar.
        return (
            MODAL_OCULTO,
            no_update,
            no_update,
            no_update,
            no_update,
            no_update,
            {"modo": "crear", "objetivo": None},
            MODAL_OCULTO,
            "",
            "",
            MODAL_OCULTO,
        )

    return (
        MODAL_VISIBLE,
        "Editar usuario",
        objetivo.get("nombre") or "",
        objetivo.get("email") or "",
        objetivo.get("rol") or "usuario",
        objetivo.get("puesto") or "",
        {"modo": "editar", "objetivo": accion["id"]},
        MODAL_OCULTO,
        "",
        "",
        # Contraseñas olvidadas se recuperan REGENERÁNDOLA: solo en
        # modo editar.
        REGEN_VISIBLE,
    )


@app.callback(
    Output("user-form-container", "style"),
    Output("user-form-title", "children"),
    Output("user-name-input", "value"),
    Output("user-email-input", "value"),
    Output("user-role-dropdown", "value"),
    Output("user-position-input", "value"),
    Output("user-form-mode-store", "data"),
    Output("user-password-box", "style", allow_duplicate=True),
    Output("user-generated-password-input", "value", allow_duplicate=True),
    Output("user-password-copy", "content", allow_duplicate=True),
    Output("regen-password-button", "style", allow_duplicate=True),
    Input("create-user-button", "n_clicks"),
    Input({"type": "edit-user-button", "index": ALL}, "n_clicks"),
    Input("cancel-user-button", "n_clicks"),
    State("admin-users-store", "data"),
    prevent_initial_call=True,
)
def abrir_formulario_usuario(n_crear, n_editar, n_cancelar, usuarios):
    require_role(*ROLES_ADMIN)

    if not _clic_real():
        raise PreventUpdate

    accion = _accion_desde_disparo(ctx.triggered_id)

    if accion is None:
        raise PreventUpdate

    return _abrir_formulario_usuario(accion, usuarios)


# ============================================================
# CALLBACK 2 · GUARDAR (crear o editar)
# ============================================================

def _guardar_usuario(nombre, correo, rol, puesto, modo):
    """
    Lógica pura de guardado. Valida campos, decide crear/editar por
    el modo del store y delega en services/user_admin.py. Devuelve
    (estilo del modal, mensaje inline, tarjetas, usuarios, mensaje del
    formulario, confirmación, estilo del recuadro de contraseña,
    contraseña, texto a copiar, estilo del botón Regenerar).

    En crear con éxito el modal queda ABIERTO mostrando la contraseña
    generada (el operador debe copiarla y compartirla); en editar con
    éxito se cierra como siempre.
    """

    modo = modo or {}
    nombre = (nombre or "").strip()
    correo = (correo or "").strip()
    puesto = (puesto or "").strip()

    if not nombre or not correo or not rol:
        return (
            no_update,
            no_update,
            no_update,
            no_update,
            no_update,
            _mensaje("Completa el nombre, el correo y el rol.", "warning-message"),
            no_update,
            no_update,
            no_update,
            no_update,
            no_update,
        )

    rol_operador = session.get("role")
    operador_id = session.get("user_id")

    if modo.get("modo") == "editar" and modo.get("objetivo"):
        resultado = user_admin.actualizar_usuario(
            modo["objetivo"], nombre, correo, rol, puesto,
            rol_operador, operador_id,
        )
        accion = "actualizado"
    else:
        resultado = user_admin.crear_usuario(
            nombre, correo, rol, puesto, rol_operador
        )
        accion = "creado"

    if not resultado.get("success"):
        return (
            no_update,
            no_update,
            no_update,
            no_update,
            no_update,
            _mensaje(resultado.get("error"), "error-message"),
            no_update,
            no_update,
            no_update,
            no_update,
            no_update,
        )

    usuarios, tarjetas = _refrescar_usuarios([])

    if accion == "creado":
        # ALTA con contraseña generada: el modal permanece abierto
        # con el recuadro de contraseña (con Copiar) a la vista,
        # porque es única oportunidad de compartirla. NO se envió
        # correo: quien recibe la contraseña entra de inmediato.
        contrasena = resultado.get("contrasena") or ""

        return (
            # El modal YA estaba visible: solo el contenido cambia.
            no_update,
            _mensaje("Usuario creado correctamente.", "success-message"),
            tarjetas,
            usuarios,
            {"modo": "crear", "objetivo": None},
            _mensaje(
                "✓ Usuario creado. Copia la contraseña del recuadro y "
                "compártela con la persona; NO se envió ningún correo.",
                "success-message",
            ),
            {"pendiente": None},
            PASSWORD_BOX_VISIBLE,
            contrasena,
            contrasena,
            MODAL_OCULTO,
        )

    return (
        MODAL_OCULTO,
        _mensaje("Usuario actualizado correctamente.", "success-message"),
        tarjetas,
        usuarios,
        # Reset del modo: el próximo guardado vuelve a ser "crear" si no
        # se abre de nuevo en modo edición.
        {"modo": "crear", "objetivo": None},
        _mensaje(
            "✓ Usuario actualizado correctamente.", "success-message"
        ),
        # Las tarjetas se re-renderizaron: cualquier confirmación de
        # dos pasos pendiente queda invalidada (si no, el próximo clic
        # de "Desactivar" aplicaría el cambio sin confirmación).
        {"pendiente": None},
        MODAL_OCULTO,
        "",
        "",
        MODAL_OCULTO,
    )


@app.callback(
    Output("user-form-container", "style", allow_duplicate=True),
    Output("admin-message", "children"),
    Output("user-cards-container", "children"),
    Output("admin-users-store", "data"),
    Output("user-form-mode-store", "data", allow_duplicate=True),
    Output("user-form-message", "children"),
    Output("admin-confirm-store", "data", allow_duplicate=True),
    Output("user-password-box", "style", allow_duplicate=True),
    Output("user-generated-password-input", "value", allow_duplicate=True),
    Output("user-password-copy", "content", allow_duplicate=True),
    Output("regen-password-button", "style", allow_duplicate=True),
    Input("save-user-button", "n_clicks"),
    State("user-name-input", "value"),
    State("user-email-input", "value"),
    State("user-role-dropdown", "value"),
    State("user-position-input", "value"),
    State("user-form-mode-store", "data"),
    prevent_initial_call=True,
)
def guardar_usuario(n_clicks, nombre, correo, rol, puesto, modo):
    require_role(*ROLES_ADMIN)

    if not n_clicks:
        raise PreventUpdate

    return _guardar_usuario(nombre, correo, rol, puesto, modo)


# ============================================================
# CALLBACK 3 · ACTIVAR/DESACTIVAR (confirmación de dos pasos)
# ============================================================

def _alternar_estado_usuario(uuid, pendiente, usuarios):
    """
    Lógica pura del toggle de estado:
    - Primer clic (pendiente != uuid): marca confirmación y re-render
      con el botón en "Confirmar...".
    - Segundo clic (pendiente == uuid): aplica el cambio de estado.
    """

    usuarios = usuarios or []

    objetivo = next((u for u in usuarios if u.get("id") == uuid), None)

    if objetivo is None:
        raise PreventUpdate

    if pendiente != uuid:
        return (
            tarjetas_usuarios(usuarios, pendiente=uuid),
            usuarios,
            {"pendiente": uuid},
            no_update,
        )

    estado_actual = objetivo.get("estado") or "activo"
    estado_nuevo = "activo" if estado_actual == "inactivo" else "inactivo"

    resultado = user_admin.cambiar_estado_usuario(
        uuid,
        estado_nuevo,
        session.get("role"),
        session.get("user_id"),
    )

    if not resultado.get("success"):
        return (
            tarjetas_usuarios(usuarios),
            usuarios,
            {"pendiente": None},
            _mensaje(resultado.get("error"), "error-message"),
        )

    # Aplicar el cambio también en la lista local: si el re-listado
    # falla, la UI sigue siendo consistente con la base de datos.
    usuarios_actualizados = [
        dict(u, estado=estado_nuevo) if u.get("id") == uuid else u
        for u in usuarios
    ]

    return (
        tarjetas_usuarios(usuarios_actualizados),
        usuarios_actualizados,
        {"pendiente": None},
        _mensaje(
            "Usuario activado." if estado_nuevo == "activo"
            else "Usuario desactivado.",
            "success-message",
        ),
    )


@app.callback(
    Output("user-cards-container", "children", allow_duplicate=True),
    Output("admin-users-store", "data", allow_duplicate=True),
    Output("admin-confirm-store", "data", allow_duplicate=True),
    Output("admin-message", "children", allow_duplicate=True),
    Input({"type": "toggle-status-user-button", "index": ALL}, "n_clicks"),
    State("admin-confirm-store", "data"),
    State("admin-users-store", "data"),
    prevent_initial_call=True,
)
def alternar_estado_usuario(clicks, confirmacion, usuarios):
    require_role(*ROLES_ADMIN)

    uuid = _uuid_desde_disparo(ctx.triggered, ctx.triggered_id)

    if uuid is None:
        raise PreventUpdate

    pendiente = (confirmacion or {}).get("pendiente")

    return _alternar_estado_usuario(uuid, pendiente, usuarios)


# ============================================================
# CALLBACK 4 · ABRIR/CERRAR MODAL DE ELIMINACIÓN
# ============================================================

def _abrir_modal_eliminacion(accion, usuarios):
    """Lógica pura del modal: abrir con el objetivo, o cerrar."""

    if accion["tipo"] == "cancelar":
        return (
            MODAL_OCULTO,
            no_update,
            None,
            "",
            "",
        )

    objetivo = next(
        (u for u in (usuarios or []) if u.get("id") == accion["id"]), None
    )

    if objetivo is None:
        raise PreventUpdate

    nombre = objetivo.get("nombre") or objetivo.get("email") or "este usuario"

    return (
        MODAL_VISIBLE,
        f"Se eliminará la cuenta de {nombre} ({objetivo.get('email', '')}).",
        objetivo.get("id"),
        "",
        "",
    )


@app.callback(
    Output("delete-confirm-modal", "style"),
    Output("delete-modal-text", "children"),
    Output("delete-target-store", "data"),
    Output("delete-password-input", "value"),
    Output("delete-modal-message", "children"),
    Input({"type": "delete-user-button", "index": ALL}, "n_clicks"),
    Input("cancel-delete-button", "n_clicks"),
    State("admin-users-store", "data"),
    prevent_initial_call=True,
)
def abrir_modal_eliminacion(n_eliminar, n_cancelar, usuarios):
    require_role(*ROLES_ADMIN)

    if not _clic_real():
        raise PreventUpdate

    triggered_id = ctx.triggered_id

    if triggered_id == "cancel-delete-button":
        accion = {"tipo": "cancelar"}
    elif (
        isinstance(triggered_id, dict)
        and triggered_id.get("type") == "delete-user-button"
        and triggered_id.get("index")
    ):
        accion = {"tipo": "abrir", "id": triggered_id["index"]}
    else:
        raise PreventUpdate

    return _abrir_modal_eliminacion(accion, usuarios)


# ============================================================
# CALLBACK 5 · CONFIRMAR ELIMINACIÓN (re-autenticación)
# ============================================================

def _confirmar_eliminacion_usuario(objetivo_id, password, usuarios):
    """
    Lógica pura: re-autentica al operador con SU PROPIA contraseña
    (nunca la de otro), elimina el objetivo y refresca la lista.

    Devuelve (estilo del modal, mensaje del modal, password input,
    target store, tarjetas, usuarios, mensaje inline, confirmación
    pendiente).
    """

    if not objetivo_id:
        raise PreventUpdate

    if not password:
        return (
            no_update,
            _mensaje("Escribe tu contraseña para confirmar.", "warning-message"),
            no_update,
            no_update,
            no_update,
            no_update,
            no_update,
            no_update,
        )

    verificado = user_admin.verificar_password_operador(
        session.get("user_email"), password
    )

    if not verificado.get("success"):
        return (
            no_update,
            _mensaje("Contraseña incorrecta.", "error-message"),
            "",
            no_update,
            no_update,
            no_update,
            no_update,
            no_update,
        )

    resultado = user_admin.eliminar_usuario(
        objetivo_id,
        session.get("role"),
        session.get("user_id"),
    )

    if not resultado.get("success"):
        return (
            no_update,
            _mensaje(resultado.get("error"), "error-message"),
            "",
            no_update,
            no_update,
            no_update,
            no_update,
            no_update,
        )

    # El usuario ya no existe: filtrarlo de la lista local y refrescar.
    restantes = [u for u in (usuarios or []) if u.get("id") != objetivo_id]
    nuevos, tarjetas = _refrescar_usuarios(restantes)

    return (
        MODAL_OCULTO,
        "",
        "",
        None,
        tarjetas,
        nuevos,
        _mensaje("Usuario eliminado correctamente.", "success-message"),
        # Las tarjetas se re-renderizaron: invalidar cualquier
        # confirmación de dos pasos pendiente.
        {"pendiente": None},
    )


@app.callback(
    Output("delete-confirm-modal", "style", allow_duplicate=True),
    Output("delete-modal-message", "children", allow_duplicate=True),
    Output("delete-password-input", "value", allow_duplicate=True),
    Output("delete-target-store", "data", allow_duplicate=True),
    Output("user-cards-container", "children", allow_duplicate=True),
    Output("admin-users-store", "data", allow_duplicate=True),
    Output("admin-message", "children", allow_duplicate=True),
    Output("admin-confirm-store", "data", allow_duplicate=True),
    Input("confirm-delete-button", "n_clicks"),
    State("delete-password-input", "value"),
    State("delete-target-store", "data"),
    State("admin-users-store", "data"),
    prevent_initial_call=True,
)
def confirmar_eliminacion_usuario(n_clicks, password, objetivo_id, usuarios):
    require_role(*ROLES_ADMIN)

    if not n_clicks:
        raise PreventUpdate

    return _confirmar_eliminacion_usuario(objetivo_id, password, usuarios)


# ============================================================
# CALLBACK 6 · REGENERAR CONTRASEÑA (modo editar)
# ============================================================

def _regenerar_contrasena_usuario(modo):
    """
    Lógica pura de la regeneración: toma el objetivo del modo del
    formulario (modo editar), llama al servicio y muestra la NUEVA
    contraseña en el recuadro (con Copiar). La vieja no es consultable
    en Supabase: regenerar es la única ruta de recuperación.

    Devuelve (mensaje del formulario, estilo del recuadro, contraseña,
    texto a copiar).
    """

    objetivo = (modo or {}).get("objetivo")

    if not objetivo:
        raise PreventUpdate

    resultado = user_admin.regenerar_password(
        objetivo,
        session.get("role"),
        session.get("user_id"),
    )

    if not resultado.get("success"):
        return (
            _mensaje(resultado.get("error"), "error-message"),
            MODAL_OCULTO,
            "",
            "",
        )

    contrasena = resultado.get("contrasena") or ""

    return (
        _mensaje(
            "✓ Contraseña regenerada. Cópiala del recuadro y "
            "compártela con la persona.",
            "success-message",
        ),
        PASSWORD_BOX_VISIBLE,
        contrasena,
        contrasena,
    )


@app.callback(
    Output("user-form-message", "children", allow_duplicate=True),
    Output("user-password-box", "style", allow_duplicate=True),
    Output("user-generated-password-input", "value", allow_duplicate=True),
    Output("user-password-copy", "content", allow_duplicate=True),
    Input("regen-password-button", "n_clicks"),
    State("user-form-mode-store", "data"),
    prevent_initial_call=True,
)
def regenerar_contrasena_usuario(n_clicks, modo):
    require_role(*ROLES_ADMIN)

    if not n_clicks:
        raise PreventUpdate

    return _regenerar_contrasena_usuario(modo)
