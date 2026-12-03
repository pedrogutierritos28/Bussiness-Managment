"""
Lógica de administración de usuarios para la vista de Administración
(solo superadmin / admin).

Contrato (mismo estilo que supabase_client.sign_in): NUNCA lanza
excepciones hacia quien llama; devuelve dicts con "success" y "error".
Los mensajes de REGLA DE NEGOCIO (p. ej. "No puedes eliminar a un
superadmin") ya vienen listos para mostrarse al usuario; los fallos
técnicos de Supabase se reemplazan por un mensaje genérico y el
detalle queda solo en el log.

Autorización en dos capas:
    1. Los callbacks (callbacks/admin.py) validan sesión y rol con
       require_role("superadmin", "admin") ANTES de llegar aquí
       (mismo contrato que shared_files.py).
    2. La JERARQUÍA vive en core/security.py
       (ROLES_GESTIONABLES_POR_ROL): admin solo gestiona/asigna
       "usuario"/"lector", superadmin a todos. Aquí se re-valida
       leyendo el rol REAL del objetivo desde la base de datos —
       nunca se confía en el rol que manda el navegador.

Autoprotecciones que SIEMPRE aplican:
    - Nadie se elimina ni se desactiva a sí mismo.
    - Nadie cambia su propio rol (evita auto-escalarse o degradarse).

Flujo de ALTA (revoca la antigua "invitación por correo", decisión del
2026-11-05): la app GENERA una contraseña aleatoria server-side
(secrets) y crea al usuario YA CONFIRMADO con la Admin API de Supabase
(auth.admin.create_user, email_confirm=True). NUNCA se envía correo:
el SMTP integrado del free tier permite solo unos pocos correos por
hora (HTTP 429 "email rate limit exceeded") y el flujo de link por
correo resultó inviable. El operador ve la contraseña en el formulario
y la comparte con el colaborador. La fila de profiles la crea el
trigger handle_new_user (migrations/005); después este servicio le
hace upsert con los datos reales (nombre/rol/puesto).

REGENERACIÓN (vista Administración, botón "Regenerar contraseña" del
formulario en modo editar): genera una nueva contraseña aleatoria y la
asigna con auth.admin.update_user_by_id. La anterior NO es
consultable: vive hasheada en auth.users (estándar empresarial).

Todas las consultas usan get_admin_client() (service_role key,
server-side): esa key NUNCA llega al navegador. La verificación de
contraseña para eliminaciones (re-autenticación del operador) usa un
cliente DESECHABLE con la anon key, para no pisar el estado de sesión
del cliente singleton compartido (ver docstring de get_admin_client).

REQUIERE las columnas del esquema REAL de public.profiles: nombre y
correo son NOT NULL sin default (services/user_admin.py siempre los
manda), rol/estado tienen default. La migración
migrations/005_handle_new_user_trigger.sql documenta el trigger
handle_new_user (aplicado a mano en este proyecto el 27-oct-2026):
crea la fila de profiles al dar de alta el usuario y el servicio
completa/upsert el resto; sin trigger, el upsert del servicio la
crea. Sin las columnas puesto/estado (001), el listado degrada y las
escrituras caen al reintento mínimo (servicio funciona igual).
"""

import os
import secrets

from supabase import create_client

from config import logger
from core.security import puede_gestionar_usuario
from services.supabase_client import get_admin_client

# Roles válidos al dar de alta / editar (fuente: core/security.py ya
# define la jerarquía; aquí solo los nombres canónicos para validar).
ROLES_VALIDOS = {"superadmin", "admin", "usuario", "lector"}

# Estados válidos de un usuario (columna profiles.estado).
ESTADOS_VALIDOS = {"activo", "inactivo"}

# Tope de páginas al listar usuarios de auth (200 por página = hasta
# 2000 usuarios). Suficiente hoy; revisar si la empresa crece.
MAX_PAGINAS_LISTADO = 10
USUARIOS_POR_PAGINA = 200

# Contraseñas generadas por la app (alta y regeneración): sin caracteres
# ambiguos (0/O, 1/l/I) para que se puedan dictar o copiar sin
# equivocarse. Criptográficamente seguras vía secrets.
ALFABETO_CONTRASENA = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnpqrstuvwxyz23456789"
LARGO_CONTRASENA = 14


def generar_contrasena() -> str:
    """Contraseña aleatoria (secrets) del largo y alfabeto definidos."""

    return "".join(
        secrets.choice(ALFABETO_CONTRASENA) for _ in range(LARGO_CONTRASENA)
    )


# ============================================================
# LECTURAS
# ============================================================

def listar_usuarios() -> dict:
    """
    Lista todos los usuarios: fusiona auth.users (id, correo) con
    public.profiles (nombre, rol, puesto, estado), por id.

    Usuarios sin fila en profiles degradan con los mismos defaults que
    usa el login (rol "usuario", estado "activo").
    """

    try:
        usuarios_auth = _listar_usuarios_auth()
    except Exception as error:
        logger.warning("listar_usuarios: fallo leyendo auth.users: %s", error)
        return {
            "success": False,
            "usuarios": [],
            "error": "No se pudo cargar la lista de usuarios.",
        }

    perfiles = _leer_perfiles()

    usuarios = []
    for usuario in usuarios_auth:
        perfil = perfiles.get(getattr(usuario, "id", None), {})
        usuarios.append({
            "id": getattr(usuario, "id", None),
            "email": getattr(usuario, "email", None) or "",
            "nombre": perfil.get("nombre") or "",
            "rol": perfil.get("rol") or "usuario",
            "puesto": perfil.get("puesto") or "",
            "estado": perfil.get("estado") or "activo",
        })

    return {"success": True, "usuarios": usuarios, "error": None}


def _listar_usuarios_auth():
    """
    Página a página hasta que llegue una página corta (o el tope).
    list_users devuelve una lista de usuarios por página.
    """

    cliente = get_admin_client()
    usuarios = []

    for pagina in range(1, MAX_PAGINAS_LISTADO + 1):
        lote = cliente.auth.admin.list_users(
            page=pagina, per_page=USUARIOS_POR_PAGINA
        )

        if not lote:
            break

        usuarios.extend(lote)

        if len(lote) < USUARIOS_POR_PAGINA:
            break

    return usuarios


def _leer_perfiles() -> dict:
    """
    Lee public.profiles como dict {id: fila}. Si la migración aún no se
    aplicó (no existen nombre/puesto/estado), reintenta solo con rol
    para que el listado siga funcionando degradado.
    """

    try:
        respuesta = (
            get_admin_client()
            .table("profiles")
            .select("id, nombre, rol, puesto, estado")
            .execute()
        )
        filas = getattr(respuesta, "data", None) or []
    except Exception as error:
        logger.warning(
            "Lectura completa de profiles falló (¿falta la migración "
            "001?): %s. Se reintenta solo con 'rol'.",
            error,
        )
        respuesta = (
            get_admin_client()
            .table("profiles")
            .select("id, rol")
            .execute()
        )
        filas = getattr(respuesta, "data", None) or []

    return {fila["id"]: fila for fila in filas if fila.get("id")}


def _leer_perfil_usuario(user_id: str) -> dict | None:
    """Lee la fila de profiles del usuario, o None si no existe."""

    try:
        respuesta = (
            get_admin_client()
            .table("profiles")
            .select("id, nombre, rol, puesto, estado")
            .eq("id", user_id)
            .limit(1)
            .execute()
        )
        filas = getattr(respuesta, "data", None) or []
    except Exception as error:
        logger.warning("Lectura de perfil de %s falló: %s", user_id, error)
        return None

    return filas[0] if filas else None


def _correo_actual_usuario(user_id: str) -> str | None:
    """Correo actual del usuario según auth.users (fuente autoritativa)."""

    try:
        respuesta = get_admin_client().auth.admin.get_user_by_id(user_id)
        usuario = getattr(respuesta, "user", None)
        return getattr(usuario, "email", None) if usuario else None
    except Exception as error:
        logger.warning("Lectura de auth de %s falló: %s", user_id, error)
        return None


# ============================================================
# ALTA (contraseña generada por la app; SIN correos)
# ============================================================

def crear_usuario(nombre, correo, rol_asignado, puesto, rol_operador) -> dict:
    """
    Crea al usuario YA CONFIRMADO con una contraseña generada por la
    app (sin correo: ver docstring del módulo). Guarda su perfil
    (nombre/rol/puesto/estado) en public.profiles y devuelve
    {"success", "contrasena"} para que la UI la muestre al operador.
    """

    nombre = (nombre or "").strip()
    correo = (correo or "").strip().lower()
    puesto = (puesto or "").strip()

    if not nombre or not correo or not rol_asignado:
        return _fallo("Completa el nombre, el correo y el rol.")

    if "@" not in correo or "." not in correo:
        return _fallo("El correo no parece válido.")

    if rol_asignado not in ROLES_VALIDOS:
        return _fallo("El rol seleccionado no es válido.")

    if not puede_gestionar_usuario(rol_operador, rol_asignado):
        # Anti-escalada: un admin intentando crear un admin/superadmin.
        logger.warning(
            "Anti-escalada: el rol %r intentó asignar el rol %r.",
            rol_operador,
            rol_asignado,
        )
        return _fallo("No puedes asignar ese rol.")

    try:
        contrasena = generar_contrasena()

        # Alta YA CONFIRMADA (email_confirm=True): el usuario puede
        # iniciar sesión en el acto con la contraseña entregada al
        # operador. create_user NO envía correo (no hay rate limit).
        respuesta = get_admin_client().auth.admin.create_user({
            "email": correo,
            "password": contrasena,
            "email_confirm": True,
        })

        # create_user devuelve el user directamente (gotrue >= 2.5);
        # aceptamos también la envoltura {user} por robustez.
        usuario = getattr(respuesta, "user", None) or respuesta
        user_id = getattr(usuario, "id", None)

        if not user_id:
            return _fallo("No se pudo crear el usuario. Inténtalo de nuevo.")

        _guardar_perfil(user_id, nombre, correo, rol_asignado, puesto, "activo")

    except Exception as error:
        if "already" in str(error).lower():
            return _fallo("Ya existe un usuario con ese correo.")

        logger.warning("crear_usuario falló para %r: %s", correo, error)
        return _fallo("No se pudo crear el usuario. Inténtalo de nuevo.")

    logger.info(
        "Usuario creado: %r con rol %r y contraseña generada "
        "(operador %r).",
        correo,
        rol_asignado,
        rol_operador,
    )

    return {"success": True, "error": None, "contrasena": contrasena}


def regenerar_password(user_id, rol_operador, operador_id) -> dict:
    """
    Genera una NUEVA contraseña aleatoria y la asigna al usuario
    (Admin API). La anterior no es consultable (vive hasheada en
    auth.users): regenerar es la única forma de recuperarla.

    Jerarquía y autoprotecciones iguales que el resto del servicio:
    nadie regenera su propia contraseña y un admin no toca a
    admins/superadmins (roles revalidados contra la base de datos).
    """

    if user_id == operador_id:
        return _fallo("No puedes regenerar tu propia contraseña.")

    perfil = _leer_perfil_usuario(user_id)

    if perfil is None:
        return _fallo("El usuario ya no existe.")

    if not puede_gestionar_usuario(rol_operador, perfil.get("rol") or "usuario"):
        logger.warning(
            "Anti-escalada: el rol %r intentó regenerar la contraseña "
            "de un usuario con rol %r.",
            rol_operador,
            perfil.get("rol"),
        )
        return _fallo(
            "No puedes regenerar la contraseña de un usuario con ese rol."
        )

    try:
        nueva = generar_contrasena()
        get_admin_client().auth.admin.update_user_by_id(
            user_id, {"password": nueva}
        )
    except Exception as error:
        logger.warning(
            "regenerar_password falló para %s: %s", user_id, error
        )
        return _fallo("No se pudo regenerar la contraseña. Inténtalo de nuevo.")

    logger.info(
        "Contraseña regenerada para %s (operador %r).", user_id, rol_operador
    )

    return {"success": True, "error": None, "contrasena": nueva}


def _guardar_perfil(user_id, nombre, correo, rol, puesto, estado) -> None:
    """
    Upsert del perfil (on_conflict="id" explícito: el trigger
    handle_new_user ya puede haber creado la fila; sin ese target el
    upsert degradaba a INSERT y chocaba con la violación de llave).

    SIEMPRE manda nombre y correo: en el esquema REAL de profiles son
    NOT NULL SIN default (verificado el 2026-11-05 con
    information_schema); omitirlos nulifica la fila (23502). Si las
    columnas de la migración 001 aún no existen (puesto/estado
    ausentes), reintenta con lo indispensable (id/nombre/correo/rol)
    para no dejar al usuario creado sin rol.
    """

    try:
        (
            get_admin_client()
            .table("profiles")
            .upsert({
                "id": user_id,
                "nombre": nombre,
                "correo": correo,
                "rol": rol,
                "puesto": puesto,
                "estado": estado,
            }, on_conflict="id")
            .execute()
        )
    except Exception as error:
        logger.warning(
            "Upsert completo de perfil falló (¿faltan columnas de la "
            "migración 001?): %s. Se reintenta con lo indispensable.",
            error,
        )
        (
            get_admin_client()
            .table("profiles")
            .upsert({
                "id": user_id,
                "nombre": nombre,
                "correo": correo,
                "rol": rol,
            }, on_conflict="id")
            .execute()
        )


# ============================================================
# EDICIÓN
# ============================================================

def actualizar_usuario(
    user_id, nombre, correo, rol_asignado, puesto, rol_operador, operador_id
) -> dict:
    """
    Actualiza nombre/rol/puesto en profiles y el correo en auth.users
    (si cambió). Jerarquía y autoprotecciones validadas contra la base
    de datos, no contra lo que manda el navegador.
    """

    nombre = (nombre or "").strip()
    correo = (correo or "").strip().lower()
    puesto = (puesto or "").strip()

    if not nombre or not correo or not rol_asignado:
        return _fallo("Completa el nombre, el correo y el rol.")

    if "@" not in correo or "." not in correo:
        return _fallo("El correo no parece válido.")

    perfil = _leer_perfil_usuario(user_id)

    if perfil is None:
        return _fallo("El usuario ya no existe.")

    rol_actual = perfil.get("rol") or "usuario"

    if not puede_gestionar_usuario(rol_operador, rol_actual):
        logger.warning(
            "Anti-escalada: el rol %r intentó editar a un usuario con "
            "rol %r.",
            rol_operador,
            rol_actual,
        )
        return _fallo("No puedes editar a un usuario con ese rol.")

    if not puede_gestionar_usuario(rol_operador, rol_asignado):
        logger.warning(
            "Anti-escalada: el rol %r intentó asignar el rol %r.",
            rol_operador,
            rol_asignado,
        )
        return _fallo("No puedes asignar ese rol.")

    if user_id == operador_id and rol_asignado != rol_actual:
        return _fallo("No puedes cambiar tu propio rol.")

    try:
        correo_actual = _correo_actual_usuario(user_id)

        if correo_actual and correo and correo != correo_actual:
            # La admin API exige email_confirm=True al cambiar correo;
            # si no, el usuario tendría que confirmarlo él mismo.
            get_admin_client().auth.admin.update_user_by_id(
                user_id, {"email": correo, "email_confirm": True}
            )

        _guardar_perfil(
            user_id, nombre, correo, rol_asignado, puesto,
            perfil.get("estado") or "activo",
        )

    except Exception as error:
        logger.warning("actualizar_usuario falló para %s: %s", user_id, error)
        return _fallo("No se pudo guardar los cambios. Inténtalo de nuevo.")

    logger.info(
        "Usuario %s actualizado (operador %r, rol %r).",
        user_id,
        rol_operador,
        rol_asignado,
    )

    return {"success": True, "error": None}


# ============================================================
# ACTIVAR / DESACTIVAR (dos pasos en la UI; aquí solo aplica)
# ============================================================

def cambiar_estado_usuario(
    user_id, estado_nuevo, rol_operador, operador_id
) -> dict:
    """
    Cambia profiles.estado entre 'activo' e 'inactivo'. Un usuario
    inactivo NO puede iniciar sesión (sign_in lo rechaza).
    """

    if estado_nuevo not in ESTADOS_VALIDOS:
        return _fallo("Estado no válido.")

    if user_id == operador_id:
        return _fallo("No puedes desactivar tu propia cuenta.")

    perfil = _leer_perfil_usuario(user_id)

    if perfil is None:
        return _fallo("El usuario ya no existe.")

    if not puede_gestionar_usuario(rol_operador, perfil.get("rol") or "usuario"):
        logger.warning(
            "Anti-escalada: el rol %r intentó cambiar el estado de un "
            "usuario con rol %r.",
            rol_operador,
            perfil.get("rol"),
        )
        return _fallo("No puedes modificar a un usuario con ese rol.")

    try:
        (
            get_admin_client()
            .table("profiles")
            .update({"estado": estado_nuevo})
            .eq("id", user_id)
            .execute()
        )
    except Exception as error:
        logger.warning(
            "cambiar_estado_usuario falló para %s: %s (¿falta la "
            "migración 001?).",
            user_id,
            error,
        )
        return _fallo(
            "No se pudo cambiar el estado del usuario. Verifica que la "
            "migración de la base de datos esté aplicada."
        )

    logger.info(
        "Usuario %s ahora está %r (operador %r).",
        user_id,
        estado_nuevo,
        rol_operador,
    )

    return {"success": True, "error": None}


# ============================================================
# ELIMINACIÓN (con re-autenticación en el callback)
# ============================================================

def eliminar_usuario(user_id, rol_operador, operador_id) -> dict:
    """
    Elimina el usuario de auth.users y su fila de profiles.

    La re-autenticación (contraseña del operador) la valida el
    callback ANTES de llegar aquí (verificar_password_operador); este
    servicio asume llamador ya re-autenticado, pero re-valida la
    jerarquía contra la base de datos.
    """

    if user_id == operador_id:
        return _fallo("No puedes eliminar tu propia cuenta.")

    perfil = _leer_perfil_usuario(user_id)

    if perfil is None:
        # Sin fila en profiles igual es un usuario de auth: se elimina.
        rol_objetivo = "usuario"
    else:
        rol_objetivo = perfil.get("rol") or "usuario"

    if not puede_gestionar_usuario(rol_operador, rol_objetivo):
        logger.warning(
            "Anti-escalada: el rol %r intentó eliminar a un usuario "
            "con rol %r.",
            rol_operador,
            rol_objetivo,
        )
        return _fallo("No puedes eliminar a un usuario con ese rol.")

    try:
        get_admin_client().auth.admin.delete_user(user_id)
    except Exception as error:
        logger.warning("eliminar_usuario falló para %s: %s", user_id, error)
        return _fallo("No se pudo eliminar el usuario. Inténtalo de nuevo.")

    try:
        # Limpieza del perfil: si la FK ya tiene ON DELETE CASCADE esto
        # es un no-op inofensivo; si no, evita dejar la fila huérfana.
        (
            get_admin_client()
            .table("profiles")
            .delete()
            .eq("id", user_id)
            .execute()
        )
    except Exception as error:
        # El usuario ya se eliminó de auth; el perfil huérfano es
        # cosmético pero se reporta en el log.
        logger.warning(
            "Usuario %s eliminado de auth, pero su fila de profiles no "
            "pudo borrarse: %s",
            user_id,
            error,
        )

    logger.info(
        "Usuario %s eliminado (operador %r).",
        user_id,
        rol_operador,
    )

    return {"success": True, "error": None}


# ============================================================
# RE-AUTENTICACIÓN DEL OPERADOR (para eliminaciones)
# ============================================================

def verificar_password_operador(email, password) -> dict:
    """
    Verifica la contraseña del PROPIO usuario que opera (re-auth) sin
    usar el cliente singleton get_client(): ese cliente es compartido
    por todo el proceso y su estado de sesión no debe pisarse en cada
    confirmación (ver docstring de get_admin_client). Aquí se crea un
    cliente DESECHABLE solo para esta verificación.
    """

    url = os.getenv("SUPABASE_URL")
    anon_key = os.getenv("SUPABASE_ANON_KEY")

    if not url or not anon_key:
        logger.warning("verificar_password: faltan variables de entorno.")
        return {"success": False}

    if not email or not password:
        return {"success": False}

    try:
        cliente = create_client(url, anon_key)
        resultado = cliente.auth.sign_in_with_password(
            {"email": email, "password": password}
        )
        exitoso = bool(resultado and getattr(resultado, "user", None))
    except Exception as error:
        logger.info("Re-autenticación fallida para %r: %s", email, error)
        exitoso = False

    if exitoso:
        logger.info("Re-autenticación exitosa para %r.", email)

    return {"success": exitoso}


def _fallo(mensaje: str) -> dict:
    """Respuesta de fracaso con mensaje listo para la UI."""

    return {"success": False, "error": mensaje}
