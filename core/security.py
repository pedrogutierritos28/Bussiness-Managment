"""
Guardas de seguridad para los callbacks de Dash.

`require_session()`, `require_role()` y `require_vista()` se llaman al
inicio de cada callback sensible para rechazar peticiones sin sesión
válida (401) o sin el rol necesario (403) ANTES de procesar nada.

Este módulo es también la ÚNICA fuente del rol del usuario
(`obtener_rol_usuario()`), de qué vistas puede visitar cada rol
(`VISTAS_PERMITIDAS_POR_ROL`) y de quién puede compartir/eliminar
archivos compartidos (`ROLES_QUE_COMPARTEN`,
`ROLES_QUE_ELIMINAN_ARCHIVOS_AJENOS`): tanto el sidebar (qué items
mostrar) como el callback de navegación (qué autorizar) y la vista de
archivos compartidos leen de aquí. No dupliques estas reglas ni la
lectura del rol en otros módulos.
"""

from flask import abort, session

from config import logger


def is_authenticated() -> bool:
    """
    True si la petición actual trae una cookie de sesión válida creada
    por un login exitoso (ver callback `authenticate`).
    """

    return bool(session.get("authenticated"))


def require_session() -> None:
    """
    Corta la ejecución de un callback con un 401 si no hay sesión
    autenticada. Se llama al inicio de cada callback que lee, genera o
    exporta datos del Excel cargado.

    Se usa `abort()` (no un simple `return`) a propósito: así el
    servidor rechaza la petición HTTP en sí, en vez de devolver una
    respuesta 200 "vacía" que igual confirmaría que el callback existe
    y procesó algo.
    """

    if not is_authenticated():
        logger.warning(
            "Intento de acceso a un callback protegido sin sesión válida."
        )
        abort(401)


def require_role(*roles_permitidos: str) -> None:
    """
    Igual que `require_session()`, pero además exige que el rol del
    usuario (guardado en `session["role"]` durante el login, a partir
    de la columna `rol` de la tabla public.profiles) esté dentro de
    `roles_permitidos`.

    - Sin sesión autenticada -> 401 (igual que require_session()).
    - Sesión con un rol no permitido -> 403.

    El 403 comunica algo distinto al 401: "sé quién eres, pero tu rol
    no te autoriza a hacer esto". Como con require_session(), se usa
    `abort()` para rechazar la petición HTTP completa en vez de
    devolver una respuesta 200 vacía.
    """

    if not is_authenticated():
        logger.warning(
            "Intento de acceso a un callback protegido sin sesión válida."
        )
        abort(401)

    rol = session.get("role")

    if rol not in roles_permitidos:
        logger.warning(
            "Acceso denegado (403): rol %r no está en %s.",
            rol,
            roles_permitidos,
        )
        abort(403)


# ============================================================
# ROL Y PERMISOS DE NAVEGACIÓN (sidebar / cambio de vista)
# ============================================================

def normalizar_rol(rol) -> str:
    """
    Normaliza un rol tal como viene de la base de datos: sin espacios
    y en minúsculas. Rol ausente/None -> "" (rol no reconocido).
    """

    return (rol or "").strip().lower()


def obtener_rol_usuario() -> str:
    """
    Única fuente del rol del usuario logueado: lee `session["role"]`
    (guardado durante el login a partir de public.profiles) y lo
    devuelve NORMALIZADO. Sin sesión o con rol desconocido -> "".
    """

    return normalizar_rol(session.get("role"))


# Vistas a las que cada rol puede navegar. "logout" no aparece aquí a
# propósito: no es una vista sino una acción siempre permitida que
# maneja callbacks/navigation.py con el helper compartido
# cerrar_sesion() de callbacks/auth.py.
#
#   - analizador:     crear y visualizar gráficas (no para lector).
#   - reportes:       administrar y descargar el reporte PDF del usuario
#                     (las gráficas se AGREGAN en el analizador).
#   - boveda:         archivos/gráficas/PDF guardados por el propio
#                     usuario; estrictamente personal (el filtro por
#                     dueño lo aplica en el servidor services/boveda.py).
#   - compartidos:    archivos compartidos (única vista del lector).
#   - administracion: gestión de usuarios y permisos (solo admin+).
#
# Historial de producto: el reporte PDF vivió dentro del analizador
# (decisión anterior, revocada el 2026-10-26): ahora es una vista
# "reportes" y el panel quedó como sección "Agregar al reporte" en el
# analizador. La vista "editor" (edición de celdas) NUNCA se construyó:
# se retiró de la matriz el 2026-11-27 para no dejar un permiso muerto.
VISTAS_PERMITIDAS_POR_ROL = {
    "superadmin": {
        "analizador", "reportes", "boveda",
        "compartidos", "administracion",
    },
    "admin": {
        "analizador", "reportes", "boveda",
        "compartidos", "administracion",
    },
    "usuario": {"analizador", "reportes", "boveda", "compartidos"},
    "lector": {"compartidos"},
}


def require_vista(vista: str) -> None:
    """
    Guarda de navegación: exige sesión válida (401, igual que
    require_session) y que el rol actual pueda entrar a `vista`
    (403 si no). La usan los cambios de vista del shell; ver
    callbacks/navigation.py.

    Un rol desconocido ("") no tiene ninguna vista permitida: recibe
    403. Igual que con los otros guardas, se usa `abort()` para
    rechazar la petición HTTP completa, no un return "vacío".
    """

    require_session()

    rol = obtener_rol_usuario()

    if vista not in VISTAS_PERMITIDAS_POR_ROL.get(rol, frozenset()):
        logger.warning(
            "Acceso denegado (403): el rol %r no puede navegar a %r.",
            rol,
            vista,
        )
        abort(403)


# ============================================================
# JERARQUÍA DE ADMINISTRACIÓN DE USUARIOS (vista "administracion")
# ============================================================

# Qué roles puede GESTIONAR un operador (editar / desactivar / activar
# / eliminar) y a cuáles puede ASIGNAR al dar de alta o editar:
#     - admin: solo "usuario" y "lector" (nunca admins/superadmins).
#     - superadmin: a todos.
# La UI (dropdown del formulario) se limita con esta matriz, y
# services/user_admin.py la RE-VALIDA en servidor leyendo el rol real
# de la base de datos: lo que manda el navegador no se confía.
ROLES_GESTIONABLES_POR_ROL = {
    "superadmin": {"superadmin", "admin", "usuario", "lector"},
    "admin": {"usuario", "lector"},
}


def puede_gestionar_usuario(rol_operador: str, rol_objetivo: str) -> bool:
    """
    True si `rol_operador` puede gestionar a un usuario con
    `rol_objetivo` (un admin no toca a otros admins ni superadmins).
    """

    return rol_objetivo in ROLES_GESTIONABLES_POR_ROL.get(rol_operador, frozenset())


# ============================================================
# ARCHIVOS COMPARTIDOS (vista "compartidos")
# ============================================================

# El lector es SIEMPRE de solo lectura: ve el listado (filtrado en el
# servidor por shared_files.visible_para_lectores) y no puede abrir,
# compartir ni eliminar nada.
ROLES_QUE_COMPARTEN = frozenset({"superadmin", "admin", "usuario"})

# Eliminar un archivo ajeno es exclusivo de admin+; el dueño siempre
# puede eliminar el suyo (ver puede_eliminar_archivo). Esta regla se
# re-valida en services/shared_files.py antes de borrar.
ROLES_QUE_ELIMINAN_ARCHIVOS_AJENOS = frozenset({"superadmin", "admin"})


def puede_compartir(rol: str) -> bool:
    """True si `rol` puede compartir archivos (lector: False)."""

    return rol in ROLES_QUE_COMPARTEN


def puede_eliminar_archivo(rol: str, user_id, uploaded_by) -> bool:
    """
    True si quien opera puede eliminar el archivo: admin/superadmin
    pueden con cualquiera; el resto solo con los que subió (comparando
    identificadores como texto, porque uno puede venir de la sesión y
    el otro de la base de datos).
    """

    if rol in ROLES_QUE_ELIMINAN_ARCHIVOS_AJENOS:
        return True

    return bool(user_id) and bool(uploaded_by) and str(user_id) == str(uploaded_by)


def puede_cambiar_visibilidad(rol: str, user_id, uploaded_by) -> bool:
    """
    True si quien opera puede cambiar `visible_para_lectores` de un
    elemento compartido sin borrarlo (2026-11-29): MISMA regla que
    eliminar (dueño o admin+). Se re-valida en
    services/shared_files.update_shared_visibility; la UI solo oculta
    el botón a quien no puede.
    """

    return puede_eliminar_archivo(rol, user_id, uploaded_by)
