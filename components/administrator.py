"""
Vista de Administración (solo superadmin / admin): gestión de usuarios.

Estado actual:
    - Listado de usuarios en tarjetas (nombre, correo, rol, puesto,
      estado), cargado al entrar a la vista vía services/user_admin.py.
    - Crear usuario con CONTRASEÑA GENERADA por la app (revoca la
      antigua invitación por correo, inviable por los límites de SMTP
      del free tier): al guardar, el servicio crea al usuario ya
      confirmado y el formulario muestra la contraseña en el recuadro
      "user-password-box" con botón Copiar para compartirla. El
      formulario NO tiene campo de contraseña manual.
    - Editar usuario: el MISMO formulario global se rellena con los
      datos del objetivo; los cambios se guardan directo. Y en modo
      editar aparece el botón "Regenerar contraseña" (nunca se muestra
      ni cambia la vieja: se genera una nueva aleatoria y se asigna;
      la anterior vive hasheada en auth.users).
    - Activar/Desactivar: confirmación inline de dos pasos (el botón
      cambia a "Confirmar..." y el segundo clic aplica).
    - Eliminar: modal que pide la contraseña del PROPIO operador
      (re-autenticación server-side), nunca la de otra persona.

Reglas de jerarquía (core/security.py, ROLES_GESTIONABLES_POR_ROL):
el admin solo gestiona/asigna "usuario"/"lector"; el superadmin a
todos. El dropdown de rol ya se limita con esto por operador, y el
servicio lo RE-VALIDA leyendo el rol real de la base de datos.

Notas de integración (ver AGENTS.md):
    - Esta vista se monta dentro del shell; el título "Administración"
      lo aporta INFO_VISTAS (components/shell.py): aquí NO hay título
      propio para no duplicarlo.
    - Índices de botones por UUID (auth.users.id), NO por correo: el
      correo es mutable y PII; el id es estable.
    - El formulario es ÚNICO y global (modal): ids fijos serían un
      problema si el formulario se renderizara por tarjeta (ids
      duplicados rompen Dash). El modo (crear/editar) y el objetivo
      viven en dcc.Store.
    - Los ids de patrón {"type": "nav-item", "index": "logout"} de la
      navegación NO se usan aquí; estos botones usan sus propios
      patrones, consumidos por callbacks/admin.py.
    - Render con datos: administrador_layout() consulta el servicio
      durante la petición del callback navigate (la vista solo es
      alcanzable pasando require_vista, que ya limita a admin+). Las
      acciones posteriores refrescan las tarjetas desde callbacks/
      admin.py.
    - REQUIERE migrations/001_panel_administracion.sql aplicada; sin
      ella el listado degrada y las escrituras de perfil fallan con
      un mensaje claro.
"""

from dash import dcc, html

from core.security import ROLES_GESTIONABLES_POR_ROL, obtener_rol_usuario
from services import user_admin

# Orden de aparición de los roles en el dropdown.
ORDEN_ROLES = ("superadmin", "admin", "usuario", "lector")

# Estilos del modal: oculto por defecto; los callbacks de callbacks/
# admin.py los muestran/ocultan.
MODAL_OCULTO = {"display": "none"}
MODAL_VISIBLE = {"display": "flex"}

# Recuadro de la contraseña generada y botón "Regenerar contraseña".
# Ocultos por defecto; los callbacks los muestran tras crear/regenerar.
PASSWORD_BOX_VISIBLE = {"display": "block"}
REGEN_VISIBLE = {"display": "inline-block"}


def administrador_layout():
    """
    Construye la vista completa: acciones, mensaje inline (espejo de
    toasts), tarjetas de usuarios, formulario modal (crear/editar) y
    modal de eliminación con re-autenticación.
    """

    resultado = user_admin.listar_usuarios()
    usuarios = resultado.get("usuarios", []) if resultado.get("success") else []

    return html.Div(
        className="admin-container",
        children=[
            html.Div(
                className="admin-actions",
                children=[
                    html.Button(
                        "Crear nuevo usuario",
                        id="create-user-button",
                        n_clicks=0,
                        className="create-user-button",
                    ),
                ],
            ),

            # Mensajes inline de las acciones (los callbacks espejo de
            # notifications.py lo replican como toast).
            html.Div(id="admin-message", className="admin-message"),

            html.Div(
                id="user-cards-container",
                className="user-cards-container",
                children=tarjetas_usuarios(usuarios),
            ),

            # Lista actual de usuarios: los callbacks la leen para
            # prellenar el formulario y refrescar tarjetas sin
            # re-consultar.
            dcc.Store(id="admin-users-store", data=usuarios),

            # Modo del formulario: {"modo": "crear"} o
            # {"modo": "editar", "objetivo": <uuid>}.
            dcc.Store(
                id="user-form-mode-store",
                data={"modo": "crear", "objetivo": None},
            ),

            # UUID pendiente de confirmación de dos pasos (activar/
            # desactivar).
            dcc.Store(id="admin-confirm-store", data={"pendiente": None}),

            # UUID objetivo de la eliminación en curso.
            dcc.Store(id="delete-target-store", data=None),

            _formulario_usuario_modal(),
            _modal_eliminacion(),
        ],
    )


# ============================================================
# TARJETAS DE USUARIOS
# ============================================================

def tarjetas_usuarios(usuarios, pendiente=None):
    """
    Construye las tarjetas del listado. `pendiente` es el UUID en
    confirmación de dos pasos: su botón de activar/desactivar se
    muestra como "Confirmar..." (estado peligroso).
    """

    if not usuarios:
        return [html.Div(
            "Aún no hay usuarios para mostrar.",
            className="admin-empty",
        )]

    return [
        crear_tarjeta_usuario(usuario, pendiente=pendiente)
        for usuario in usuarios
    ]


def crear_tarjeta_usuario(usuario, pendiente=None):
    """
    Tarjeta de un usuario. Los botones de acción llevan ids de patrón
    con el UUID (auth.users.id) como index — no el correo, que puede
    cambiar y es PII.
    """

    user_id = usuario.get("id")
    nombre = usuario.get("nombre") or usuario.get("email") or "Sin nombre"
    correo = usuario.get("email") or ""
    rol = usuario.get("rol") or "usuario"
    puesto = usuario.get("puesto") or ""
    estado = usuario.get("estado") or "activo"

    esta_inactivo = estado == "inactivo"
    en_confirmacion = pendiente == user_id

    if en_confirmacion:
        accion_estado = (
            "Confirmar activación" if esta_inactivo else "Confirmar desactivación"
        )
        clase_estado = "user-card-button danger"
    else:
        accion_estado = "Activar" if esta_inactivo else "Desactivar"
        clase_estado = "user-card-button"

    children = [
        html.Div(
            className="user-card-header",
            children=[
                html.Div(
                    (nombre[:1] or "?").upper(),
                    className=f"user-card-avatar"
                    + (" inactivo" if esta_inactivo else ""),
                ),
                html.Div(
                    className="user-card-identidad",
                    children=[
                        html.H3(nombre, className="user-card-name"),
                        html.P(correo, className="user-card-email"),
                    ],
                ),
            ],
        ),
        html.Div(
            className="user-card-chips",
            children=[
                html.Span(rol.capitalize(), className="user-chip user-chip-rol"),
                html.Span(
                    "Activo" if not esta_inactivo else "Inactivo",
                    className=(
                        "user-chip user-chip-activo"
                        if not esta_inactivo
                        else "user-chip user-chip-inactivo"
                    ),
                ),
            ],
        ),
    ]

    if puesto:
        children.append(html.P(f"Puesto: {puesto}", className="user-card-puesto"))

    children.append(
        html.Div(
            className="user-card-actions",
            children=[
                html.Button(
                    "Editar",
                    id={"type": "edit-user-button", "index": user_id},
                    n_clicks=0,
                    className="user-card-button",
                ),
                html.Button(
                    accion_estado,
                    id={"type": "toggle-status-user-button", "index": user_id},
                    n_clicks=0,
                    className=clase_estado,
                ),
                html.Button(
                    "Eliminar",
                    id={"type": "delete-user-button", "index": user_id},
                    n_clicks=0,
                    className="user-card-button danger",
                ),
            ],
        )
    )

    return html.Div(className="user-card", children=children)


# ============================================================
# FORMULARIO MODAL (crear / editar)
# ============================================================

def _formulario_usuario_modal():
    return html.Div(
        id="user-form-container",
        className="admin-modal-backdrop",
        style=MODAL_OCULTO,
        children=[
            html.Div(
                className="admin-modal",
                children=[
                    html.H3(id="user-form-title", children="Crear nuevo usuario"),
                    html.Div(
                        className="admin-modal-field",
                        children=[
                            html.Label("Nombre"),
                            dcc.Input(
                                id="user-name-input",
                                type="text",
                                className="admin-modal-input",
                            ),
                        ],
                    ),
                    html.Div(
                        className="admin-modal-field",
                        children=[
                            html.Label("Correo electrónico"),
                            dcc.Input(
                                id="user-email-input",
                                type="email",
                                className="admin-modal-input",
                            ),
                        ],
                    ),
                    html.Div(
                        className="admin-modal-field",
                        children=[
                            html.Label("Rol"),
                            dcc.Dropdown(
                                id="user-role-dropdown",
                                options=opciones_roles_operador(),
                                className="admin-modal-dropdown",
                                clearable=False,
                            ),
                        ],
                    ),
                    html.Div(
                        className="admin-modal-field",
                        children=[
                            html.Label("Puesto en la empresa"),
                            dcc.Input(
                                id="user-position-input",
                                type="text",
                                className="admin-modal-input",
                            ),
                        ],
                    ),
                    # Contraseña GENERADA por la app al crear (o al
                    # regenerar en modo editar): visible aquí con botón
                    # Copiar. Nunca hay campo manual de contraseña.
                    html.Div(
                        id="user-password-box",
                        className="user-password-box",
                        style=MODAL_OCULTO,
                        children=[
                            html.Label(
                                "Contraseña generada — cópiala y "
                                "compártela con la persona:"
                            ),
                            dcc.Input(
                                id="user-generated-password-input",
                                type="text",
                                readOnly=True,
                                className="admin-modal-input",
                            ),
                            dcc.Clipboard(
                                id="user-password-copy",
                                title="Copiar contraseña",
                                className="user-password-copy",
                                content="",
                                children="Copiar",
                                style={"alignSelf": "flex-start"},
                            ),
                        ],
                    ),
                    # Solo en modo editar: una contraseña olvidada se
                    # recupera regenerándola (la anterior no es
                    # consultable en Supabase).
                    html.Button(
                        "Regenerar contraseña",
                        id="regen-password-button",
                        n_clicks=0,
                        className="admin-modal-regen",
                        style=MODAL_OCULTO,
                    ),
                    html.Div(
                        className="admin-modal-buttons",
                        children=[
                            html.Button(
                                "Cancelar",
                                id="cancel-user-button",
                                n_clicks=0,
                                className="admin-modal-secondary",
                            ),
                            html.Button(
                                "Guardar",
                                id="save-user-button",
                                n_clicks=0,
                                className="admin-modal-primary",
                            ),
                        ],
                    ),
                    html.Div(id="user-form-message", className="admin-message"),
                ],
            )
        ],
    )


def opciones_roles_operador(rol_operador=None):
    """
    Opciones del dropdown de rol, limitadas por la jerarquía del
    operador de la sesión: un admin solo puede asignar usuario/lector.
    El servicio re-valida esto en servidor (no se confía en el UI).
    """

    if rol_operador is None:
        rol_operador = obtener_rol_usuario()

    asignables = ROLES_GESTIONABLES_POR_ROL.get(rol_operador, frozenset())

    return [
        {"label": rol.capitalize(), "value": rol}
        for rol in ORDEN_ROLES
        if rol in asignables
    ]


# ============================================================
# MODAL DE ELIMINACIÓN (re-autenticación del operador)
# ============================================================

def _modal_eliminacion():
    return html.Div(
        id="delete-confirm-modal",
        className="admin-modal-backdrop",
        style=MODAL_OCULTO,
        children=[
            html.Div(
                className="admin-modal",
                children=[
                    html.H3("Eliminar usuario"),
                    html.P(
                        "Esta acción no se puede deshacer. Escribe TU "
                        "contraseña para confirmar.",
                        className="admin-modal-warning",
                    ),
                    html.P(id="delete-modal-text"),
                    dcc.Input(
                        id="delete-password-input",
                        type="password",
                        className="admin-modal-input",
                        placeholder="Tu contraseña",
                    ),
                    html.Div(
                        className="admin-modal-buttons",
                        children=[
                            html.Button(
                                "Cancelar",
                                id="cancel-delete-button",
                                n_clicks=0,
                                className="admin-modal-secondary",
                            ),
                            html.Button(
                                "Eliminar definitivamente",
                                id="confirm-delete-button",
                                n_clicks=0,
                                className="admin-modal-danger",
                            ),
                        ],
                    ),
                    # Mensajes del modal (solo inline; NO se replican
                    # como toast: son errores de la operación en curso).
                    html.Div(id="delete-modal-message", className="admin-message"),
                ],
            )
        ],
    )
