"""
Pruebas de la vista de Administración (Fase de gestión de usuarios).

Cubre, en capas:
    1. Jerarquía de roles (core/security.py, funciones puras).
    2. Vista (components/administrator.py): tarjetas, opciones de rol
       por operador, formulario con CONTRASEÑA GENERADA (alta sin
       correos) y botón "Regenerar contraseña" en modo editar.
    3. Servicio (services/user_admin.py): con clientes fake — NUNCA se
       hace una llamada de red real (los tests cargan .env, así que un
       mock olvidado dispararía peticiones reales contra Supabase).
    4. Login de cuentas desactivadas (sign_in + authenticate).
    5. Callbacks (callbacks/admin.py): guards 401/403 y lógica pura de
       los 6 callbacks (abrir/guardar/alternar/modal/confirmar/
       regenerar contraseña).

Las funciones que usan ctx son wrappers delgados; la lógica vive en
las funciones puras _*, invocables directamente (mismo patrón que
callbacks/navigation.py y tests/test_navigation.py).
"""

from types import SimpleNamespace

import pytest
from dash import no_update
from dash.exceptions import PreventUpdate
from flask import session
from werkzeug.exceptions import HTTPException

import app as appmod
from callbacks import admin as admin_cb
from components.administrator import (
    MODAL_OCULTO,
    MODAL_VISIBLE,
    administrador_layout,
    crear_tarjeta_usuario,
    opciones_roles_operador,
    PASSWORD_BOX_VISIBLE,
    REGEN_VISIBLE,
)
from core.security import puede_gestionar_usuario
from services import user_admin
import services.supabase_client as supabase_client


# ================================================================
# FIXTURES
# ================================================================

@pytest.fixture()
def sesion_con_rol():
    """
    Petición Flask YA autenticada; cada test asigna el rol que ocupa el
    OPERADOR de la sesión.
    """

    ctx = appmod.app.server.test_request_context()
    ctx.push()
    session["authenticated"] = True
    session["user_email"] = "admin@empresa.com"
    session["user_id"] = "operador-id"
    yield session
    ctx.pop()


def _sin_sesion(func, *args):
    """Ejecuta `func` en un contexto SIN sesión autenticada."""

    ctx = appmod.app.server.test_request_context()
    ctx.push()
    try:
        return func(*args)
    finally:
        ctx.pop()


def _cliente_bomba(monkeypatch):
    """
    Garantiza que el test NO consulta Supabase: si el servicio intenta
    crear el cliente, el test falla (los tests cargan .env, así que un
    get_admin_client() real SÍ haría una llamada de red).
    """

    def _explotar():
        raise AssertionError("Este test no debía consultar Supabase.")

    monkeypatch.setattr(user_admin, "get_admin_client", _explotar)


USUARIO_LECTOR = {
    "id": "u-lector",
    "email": "lector@empresa.com",
    "nombre": "Lucía",
    "rol": "lector",
    "puesto": "Revisión",
    "estado": "activo",
}


# ================================================================
# 1 · JERARQUÍA DE ROLES (core/security.py)
# ================================================================

def test_admin_solo_gestiona_usuario_y_lector():
    assert puede_gestionar_usuario("admin", "usuario")
    assert puede_gestionar_usuario("admin", "lector")
    assert not puede_gestionar_usuario("admin", "admin")
    assert not puede_gestionar_usuario("admin", "superadmin")


def test_superadmin_gestiona_a_todos():
    for objetivo in ("superadmin", "admin", "usuario", "lector"):
        assert puede_gestionar_usuario("superadmin", objetivo)


def test_rol_desconocido_no_gestiona_a_nadie():
    assert not puede_gestionar_usuario("", "usuario")
    assert not puede_gestionar_usuario("visitante", "lector")


# ================================================================
# 2 · VISTA (components/administrator.py)
# ================================================================

def test_opciones_roles_limitadas_por_operador():
    admin = [op["value"] for op in opciones_roles_operador("admin")]
    superadmin = [op["value"] for op in opciones_roles_operador("superadmin")]
    lector = [op["value"] for op in opciones_roles_operador("lector")]

    assert admin == ["usuario", "lector"]
    assert superadmin == ["superadmin", "admin", "usuario", "lector"]
    assert lector == []


def test_admin_layout_con_usuarios(sesion_con_rol, monkeypatch):
    session["role"] = "superadmin"

    usuarios = [
        USUARIO_LECTOR,
        {
            "id": "u-admin",
            "email": "jefe@empresa.com",
            "nombre": "Jorge",
            "rol": "admin",
            "puesto": "Gerencia",
            "estado": "inactivo",
        },
    ]

    monkeypatch.setattr(
        user_admin,
        "listar_usuarios",
        lambda: {"success": True, "usuarios": usuarios, "error": None},
    )

    layout = administrador_layout()
    texto = str(layout)

    assert "Lucía" in texto
    assert "lector@empresa.com" in texto
    assert "Jorge" in texto
    assert "Inactivo" in texto

    # Alta con CONTRASEÑA GENERADA: el formulario NO tiene campo de
    # contraseña (la app la genera server-side y la muestra en el
    # recuadro tras crear) ni dropdown de estado (la activación es una
    # acción con confirmación de dos pasos, no un campo del formulario).
    assert "user-password-input" not in texto
    assert "user-password-box" in texto
    assert "regen-password-button" in texto
    assert "user-status-dropdown" not in texto


def test_admin_layout_vacio_muestra_estado_vacio(sesion_con_rol, monkeypatch):
    session["role"] = "admin"

    monkeypatch.setattr(
        user_admin,
        "listar_usuarios",
        lambda: {"success": True, "usuarios": [], "error": None},
    )

    texto = str(administrador_layout())

    assert "Aún no hay usuarios" in texto
    assert "create-user-button" in texto


def test_admin_layout_error_de_listado_mantiene_estructura(
    sesion_con_rol, monkeypatch
):
    # Si el listado falla (red, migración pendiente), la vista sigue
    # renderizando su estructura: el admin puede reintentar entrando
    # de nuevo a la vista.
    session["role"] = "admin"

    monkeypatch.setattr(
        user_admin,
        "listar_usuarios",
        lambda: {"success": False, "usuarios": [], "error": "Fallo"},
    )

    layout = administrador_layout()

    assert "create-user-button" in str(layout)
    assert "user-cards-container" in str(layout)


def test_tarjeta_muestra_confirmacion_pendiente(sesion_con_rol):
    tarjeta = str(crear_tarjeta_usuario(USUARIO_LECTOR, pendiente="u-lector"))

    assert "Confirmar desactivación" in tarjeta
    assert "danger" in tarjeta

    sin_confirmar = str(crear_tarjeta_usuario(USUARIO_LECTOR))

    assert "Confirmar desactivación" not in sin_confirmar
    assert "Desactivar" in sin_confirmar


def test_tarjeta_inactiva_ofrece_activar(sesion_con_rol):
    inactivo = dict(USUARIO_LECTOR, estado="inactivo")

    texto = str(crear_tarjeta_usuario(inactivo))

    assert "Activar" in texto
    assert "Inactivo" in texto


# ================================================================
# 3 · SERVICIO (services/user_admin.py) — con clientes fake
# ================================================================

class _Usuario:
    def __init__(self, user_id, email):
        self.id = user_id
        self.email = email


class _RespuestaAuth:
    def __init__(self, usuario):
        self.user = usuario


class _RespuestaDB:
    def __init__(self, data=None):
        self.data = data if data is not None else []


class _AdminAuthFake:
    """
    Fake de client.auth.admin. Registra cada operación para poder
    asertar qué se llamó y con qué argumentos.
    """

    def __init__(self, usuarios_auth=None, correos=None, fallo_alta=None):
        self.usuarios_auth = usuarios_auth or []
        self.correos = correos or {}
        self.fallo_alta = fallo_alta
        self.creados = []
        self.actualizados = []
        self.eliminados = []

    def list_users(self, page=None, per_page=None):
        return self.usuarios_auth

    def create_user(self, opciones):
        if self.fallo_alta:
            raise RuntimeError(self.fallo_alta)
        self.creados.append(dict(opciones))
        return _Usuario("nuevo-id", opciones.get("email"))

    def get_user_by_id(self, uid):
        return _RespuestaAuth(
            _Usuario(uid, self.correos.get(uid, "viejo@empresa.com"))
        )

    def update_user_by_id(self, uid, atributos):
        self.actualizados.append((uid, atributos))

    def delete_user(self, uid):
        self.eliminados.append(uid)


class _TablaFake:
    """
    Fake de la cadena .table().select()/upsert()/update()/delete()/
    .eq().limit().execute() sobre public.profiles. eq/limit se ignoran
    (devuelven todas las filas). `fallar_columnas_nuevas` simula una
    base de datos SIN las columnas de la migración 001 (puesto/estado):
    en el esquema real nombre/correo/rol SIEMPRE existen (nombre y
    correo además NOT NULL sin default, ver el docstring de
    _guardar_perfil).
    """

    def __init__(self, filas=None, fallar_columnas_nuevas=False):
        self.filas = filas if filas is not None else []
        self.fallar_columnas_nuevas = fallar_columnas_nuevas
        self.upserts = []
        self.updates = []
        self.eliminados = 0
        self.conflicto = None

    def table(self, nombre):
        return self

    def select(self, *columnas, **kwargs):
        if self.fallar_columnas_nuevas and columnas and (
            "puesto" in columnas[0] or "estado" in columnas[0]
        ):
            raise RuntimeError('column "puesto" does not exist')
        return self

    def eq(self, *args, **kwargs):
        return self

    def limit(self, *args, **kwargs):
        return self

    def execute(self):
        return _RespuestaDB(self.filas)

    def upsert(self, fila, on_conflict=None):
        self.conflicto = on_conflict
        if self.fallar_columnas_nuevas and (
            "puesto" in fila or "estado" in fila
        ):
            raise RuntimeError('column "puesto" does not exist')
        self.upserts.append(dict(fila))
        return self

    def update(self, cambios):
        self.updates.append(cambios)
        return self

    def delete(self):
        self.eliminados += 1
        return self


class _ClienteFake:
    def __init__(self, auth_admin, tabla):
        self.auth = SimpleNamespace(admin=auth_admin)
        self._tabla = tabla

    def table(self, nombre):
        return self._tabla


def _mock_cliente(monkeypatch, auth_admin=None, tabla=None):
    cliente = _ClienteFake(auth_admin or _AdminAuthFake(), tabla or _TablaFake())
    monkeypatch.setattr(user_admin, "get_admin_client", lambda: cliente)
    return cliente


# ------------------------- listado -----------------------------

def test_listar_usuarios_fusiona_auth_y_perfiles(monkeypatch):
    auth = _AdminAuthFake(usuarios_auth=[
        _Usuario("u1", "ana@empresa.com"),
        _Usuario("u2", "beto@empresa.com"),
    ])
    tabla = _TablaFake(filas=[
        {"id": "u1", "nombre": "Ana", "rol": "admin", "puesto": "TI", "estado": "activo"},
    ])
    _mock_cliente(monkeypatch, auth, tabla)

    resultado = user_admin.listar_usuarios()

    assert resultado["success"] is True
    assert resultado["usuarios"][0] == {
        "id": "u1",
        "email": "ana@empresa.com",
        "nombre": "Ana",
        "rol": "admin",
        "puesto": "TI",
        "estado": "activo",
    }

    # Sin fila en profiles: defaults (mismos que usa el login).
    assert resultado["usuarios"][1]["rol"] == "usuario"
    assert resultado["usuarios"][1]["estado"] == "activo"
    assert resultado["usuarios"][1]["nombre"] == ""


def test_listar_usuarios_degrada_sin_migracion(monkeypatch):
    # Sin la migración 001: la lectura completa falla y se reintenta
    # solo con rol; el listado sigue funcionando (degradado).
    auth = _AdminAuthFake(usuarios_auth=[_Usuario("u1", "ana@empresa.com")])
    tabla = _TablaFake(
        filas=[{"id": "u1", "rol": "admin"}],
        fallar_columnas_nuevas=True,
    )
    _mock_cliente(monkeypatch, auth, tabla)

    resultado = user_admin.listar_usuarios()

    assert resultado["success"] is True
    assert resultado["usuarios"][0]["rol"] == "admin"
    assert resultado["usuarios"][0]["nombre"] == ""


def test_listar_usuarios_fallo_tecnico(monkeypatch):
    def _explotar():
        raise RuntimeError("Fallo de red simulado")

    monkeypatch.setattr(user_admin, "get_admin_client", _explotar)

    resultado = user_admin.listar_usuarios()

    assert resultado["success"] is False
    assert resultado["usuarios"] == []


# ------------------------- alta (contraseña generada) -----------

def test_generar_contrasena_sin_caracteres_ambiguos():
    for _ in range(50):
        clave = user_admin.generar_contrasena()

        assert len(clave) == user_admin.LARGO_CONTRASENA
        assert all(ch in user_admin.ALFABETO_CONTRASENA for ch in clave)

    # Varios llamados producen varias contraseñas distintas.
    assert len(set(user_admin.generar_contrasena() for _ in range(20))) > 1


def test_crear_usuario_valida_campos(monkeypatch):
    _cliente_bomba(monkeypatch)

    resultado = user_admin.crear_usuario("", "correo@empresa.com", "usuario", "", "admin")

    assert resultado["success"] is False
    assert "Completa" in resultado["error"]


def test_crear_usuario_admin_no_asigna_superadmin(monkeypatch):
    _cliente_bomba(monkeypatch)

    resultado = user_admin.crear_usuario(
        "Ana", "ana@empresa.com", "superadmin", "TI", "admin"
    )

    assert resultado["success"] is False
    assert "No puedes asignar" in resultado["error"]


def test_crear_usuario_crea_confirmado_y_guarda_perfil(monkeypatch):
    auth = _AdminAuthFake()
    tabla = _TablaFake()
    _mock_cliente(monkeypatch, auth, tabla)

    monkeypatch.setattr(
        user_admin, "generar_contrasena", lambda: "Kb3mMq7yQk5wZ9"
    )

    resultado = user_admin.crear_usuario(
        "Ana", "ana@empresa.com", "admin", "TI", "superadmin"
    )

    assert resultado["success"] is True
    assert resultado["contrasena"] == "Kb3mMq7yQk5wZ9"

    # Alta YA confirmada, con la contraseña generada, SIN correo.
    assert auth.creados == [{
        "email": "ana@empresa.com",
        "password": "Kb3mMq7yQk5wZ9",
        "email_confirm": True,
    }]
    assert tabla.upserts == [{
        "id": "nuevo-id",
        "nombre": "Ana",
        "correo": "ana@empresa.com",
        "rol": "admin",
        "puesto": "TI",
        "estado": "activo",
    }]
    # Causa raíz del 2026-11-05: sin on_conflict el upsert degradaba a
    # INSERT y chocaba con la fila ya creada por el trigger.
    assert tabla.conflicto == "id"


def test_crear_usuario_correo_duplicado_mensaje_claro(monkeypatch):
    auth = _AdminAuthFake(
        fallo_alta="A user with this email address has already been registered"
    )
    _mock_cliente(monkeypatch, auth)

    resultado = user_admin.crear_usuario(
        "Ana", "ana@empresa.com", "usuario", "", "admin"
    )

    assert resultado["success"] is False
    assert "Ya existe un usuario con ese correo" in resultado["error"]


def test_crear_usuario_reintenta_perfil_sin_migracion(monkeypatch):
    # Perfil completo falla (columnas de la migración 001 ausentes) pero
    # el usuario YA fue creado: se reintenta con lo indispensable.
    # nombre y correo son NOT NULL SIN default en el esquema REAL de
    # profiles (23502 verificado en producción el 2026-11-05): omisión
    # de los mismos dejó al usuario SIN perfil jugable.
    auth = _AdminAuthFake()
    tabla = _TablaFake(fallar_columnas_nuevas=True)
    _mock_cliente(monkeypatch, auth, tabla)

    resultado = user_admin.crear_usuario(
        "Ana", "ana@empresa.com", "usuario", "TI", "superadmin"
    )

    assert resultado["success"] is True
    assert tabla.upserts == [{
        "id": "nuevo-id",
        "nombre": "Ana",
        "correo": "ana@empresa.com",
        "rol": "usuario",
    }]


def test_regenerar_password_bloquea_a_si_mismo(monkeypatch):
    _cliente_bomba(monkeypatch)

    resultado = user_admin.regenerar_password(
        "yo", rol_operador="superadmin", operador_id="yo"
    )

    assert resultado["success"] is False
    assert "regenerar tu propia" in resultado["error"]


def test_regenerar_password_admin_no_toca_superadmin(monkeypatch):
    tabla = _TablaFake(filas=[
        {"id": "u-jefe", "nombre": "Jefe", "rol": "superadmin", "puesto": "", "estado": "activo"},
    ])
    auth = _AdminAuthFake()
    _mock_cliente(monkeypatch, auth, tabla)

    resultado = user_admin.regenerar_password(
        "u-jefe", rol_operador="admin", operador_id="operador-id"
    )

    assert resultado["success"] is False
    assert "No puedes regenerar" in resultado["error"]
    assert auth.actualizados == []


def test_regenerar_password_exitoso(monkeypatch):
    tabla = _TablaFake(filas=[
        {"id": "u1", "nombre": "Ana", "rol": "usuario", "puesto": "", "estado": "activo"},
    ])
    auth = _AdminAuthFake()
    _mock_cliente(monkeypatch, auth, tabla)

    resultado = user_admin.regenerar_password(
        "u1", rol_operador="superadmin", operador_id="operador-id"
    )

    assert resultado["success"] is True
    assert resultado["contrasena"]
    assert auth.actualizados == [
        ("u1", {"password": resultado["contrasena"]})
    ]
    # Regenerar NO toca el perfil.
    assert tabla.upserts == []


def test_regenerar_password_fallo_tecnico(monkeypatch):
    tabla = _TablaFake(filas=[
        {"id": "u1", "nombre": "Ana", "rol": "usuario", "puesto": "", "estado": "activo"},
    ])
    auth = _AdminAuthFake()

    def _explotar(uid, atributos):
        raise RuntimeError("Fallo de red simulado")

    auth.update_user_by_id = _explotar
    _mock_cliente(monkeypatch, auth, tabla)

    resultado = user_admin.regenerar_password(
        "u1", rol_operador="superadmin", operador_id="operador-id"
    )

    assert resultado["success"] is False
    assert "No se pudo regenerar" in resultado["error"]


# ------------------------- edición ------------------------------

def test_actualizar_usuario_admin_no_edita_superadmin(monkeypatch):
    tabla = _TablaFake(filas=[
        {"id": "u-jefe", "nombre": "Jefe", "rol": "superadmin", "puesto": "", "estado": "activo"},
    ])
    _mock_cliente(monkeypatch, tabla=tabla)

    resultado = user_admin.actualizar_usuario(
        "u-jefe", "Jefe", "jefe@empresa.com", "usuario", "",
        rol_operador="admin", operador_id="operador-id",
    )

    assert resultado["success"] is False
    assert "No puedes editar" in resultado["error"]
    assert tabla.upserts == []


def test_actualizar_usuario_cambia_correo_y_perfil(monkeypatch):
    tabla = _TablaFake(filas=[
        {"id": "u1", "nombre": "Ana", "rol": "usuario", "puesto": "", "estado": "activo"},
    ])
    auth = _AdminAuthFake(correos={"u1": "ana.vieja@empresa.com"})
    _mock_cliente(monkeypatch, auth, tabla)

    resultado = user_admin.actualizar_usuario(
        "u1", "Ana", "ana.nueva@empresa.com", "lector", "Ventas",
        rol_operador="superadmin", operador_id="operador-id",
    )

    assert resultado["success"] is True

    # El correo cambió: la admin API exige email_confirm=True.
    assert auth.actualizados == [
        ("u1", {"email": "ana.nueva@empresa.com", "email_confirm": True})
    ]
    assert tabla.upserts == [{
        "id": "u1",
        "nombre": "Ana",
        "correo": "ana.nueva@empresa.com",
        "rol": "lector",
        "puesto": "Ventas",
        "estado": "activo",
    }]


def test_actualizar_usuario_no_cambia_propio_rol(monkeypatch):
    tabla = _TablaFake(filas=[
        {"id": "yo", "nombre": "Yo", "rol": "admin", "puesto": "", "estado": "activo"},
    ])
    _mock_cliente(monkeypatch, tabla=tabla)

    resultado = user_admin.actualizar_usuario(
        "yo", "Yo", "yo@empresa.com", "superadmin", "",
        rol_operador="superadmin", operador_id="yo",
    )

    assert resultado["success"] is False
    assert "propio rol" in resultado["error"]


# --------------------- activar / desactivar ---------------------

def test_cambiar_estado_bloquea_auto_desactivacion(monkeypatch):
    _cliente_bomba(monkeypatch)

    resultado = user_admin.cambiar_estado_usuario(
        "yo", "inactivo", rol_operador="admin", operador_id="yo"
    )

    assert resultado["success"] is False
    assert "propia cuenta" in resultado["error"]


def test_cambiar_estado_aplica_el_cambio(monkeypatch):
    tabla = _TablaFake(filas=[
        {"id": "u1", "nombre": "Ana", "rol": "usuario", "puesto": "", "estado": "activo"},
    ])
    _mock_cliente(monkeypatch, tabla=tabla)

    resultado = user_admin.cambiar_estado_usuario(
        "u1", "inactivo", rol_operador="admin", operador_id="operador-id"
    )

    assert resultado["success"] is True
    assert tabla.updates == [{"estado": "inactivo"}]


def test_cambiar_estado_admin_no_toca_superadmin(monkeypatch):
    tabla = _TablaFake(filas=[
        {"id": "u-jefe", "nombre": "Jefe", "rol": "superadmin", "puesto": "", "estado": "activo"},
    ])
    _mock_cliente(monkeypatch, tabla=tabla)

    resultado = user_admin.cambiar_estado_usuario(
        "u-jefe", "inactivo", rol_operador="admin", operador_id="operador-id"
    )

    assert resultado["success"] is False
    assert tabla.updates == []


# ------------------------- eliminación --------------------------

def test_eliminar_usuario_bloquea_auto_eliminacion(monkeypatch):
    _cliente_bomba(monkeypatch)

    resultado = user_admin.eliminar_usuario(
        "yo", rol_operador="superadmin", operador_id="yo"
    )

    assert resultado["success"] is False
    assert "propia cuenta" in resultado["error"]


def test_eliminar_usuario_admin_no_elimina_superadmin(monkeypatch):
    tabla = _TablaFake(filas=[
        {"id": "u-jefe", "nombre": "Jefe", "rol": "superadmin", "puesto": "", "estado": "activo"},
    ])
    auth = _AdminAuthFake()
    _mock_cliente(monkeypatch, auth, tabla)

    resultado = user_admin.eliminar_usuario(
        "u-jefe", rol_operador="admin", operador_id="operador-id"
    )

    assert resultado["success"] is False
    assert auth.eliminados == []
    assert tabla.eliminados == 0


def test_eliminar_usuario_superadmin_elimina_lector(monkeypatch):
    tabla = _TablaFake(filas=[
        {"id": "u1", "nombre": "Ana", "rol": "lector", "puesto": "", "estado": "activo"},
    ])
    auth = _AdminAuthFake()
    _mock_cliente(monkeypatch, auth, tabla)

    resultado = user_admin.eliminar_usuario(
        "u1", rol_operador="superadmin", operador_id="operador-id"
    )

    assert resultado["success"] is True
    assert auth.eliminados == ["u1"]

    # Limpieza explícita de profiles (no-op si la FK ya hace CASCADE).
    assert tabla.eliminados == 1


# ------------------- re-autenticación del operador --------------

def test_verificar_password_correcta(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://x.supabase.co")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "anon")

    cliente = SimpleNamespace(
        auth=SimpleNamespace(
            sign_in_with_password=lambda creds: SimpleNamespace(user=object())
        )
    )
    monkeypatch.setattr(user_admin, "create_client", lambda url, key: cliente)

    resultado = user_admin.verificar_password_operador("admin@empresa.com", "clave")

    assert resultado["success"] is True


def test_verificar_password_incorrecta(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://x.supabase.co")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "anon")

    def _explotar(creds):
        raise RuntimeError("Invalid login credentials")

    cliente = SimpleNamespace(auth=SimpleNamespace(sign_in_with_password=_explotar))
    monkeypatch.setattr(user_admin, "create_client", lambda url, key: cliente)

    resultado = user_admin.verificar_password_operador("admin@empresa.com", "mala")

    assert resultado["success"] is False


def test_verificar_password_sin_entorno(monkeypatch):
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_ANON_KEY", raising=False)

    resultado = user_admin.verificar_password_operador("a@b.com", "clave")

    assert resultado["success"] is False


# ================================================================
# 4 · LOGIN VS CUENTAS DESACTIVADAS
# ================================================================

class _FakeAuthResult:
    def __init__(self, user):
        self.user = user


class _FakeQuery:
    """Cadena fake .table().select().eq().limit().execute()."""

    def __init__(self, rows):
        self._rows = rows

    def table(self, nombre):
        return self

    def select(self, *a, **k):
        return self

    def eq(self, *a, **k):
        return self

    def limit(self, *a, **k):
        return self

    def execute(self):
        return SimpleNamespace(data=self._rows)


def test_sign_in_rechaza_cuenta_desactivada(monkeypatch):
    supabase_client.get_client.cache_clear()
    supabase_client.get_admin_client.cache_clear()

    fake_client = SimpleNamespace(
        auth=SimpleNamespace(
            sign_in_with_password=lambda creds: _FakeAuthResult(
                SimpleNamespace(id="u1", email="ana@empresa.com")
            )
        )
    )
    monkeypatch.setattr(supabase_client, "get_client", lambda: fake_client)
    monkeypatch.setattr(
        supabase_client,
        "get_admin_client",
        lambda: _FakeQuery([{"rol": "admin", "estado": "inactivo"}]),
    )

    resultado = supabase_client.sign_in("ana@empresa.com", "clave-correcta")

    assert resultado["success"] is False
    assert resultado.get("cuenta_desactivada") is True


def test_sign_in_permite_cuenta_activa(monkeypatch):
    supabase_client.get_client.cache_clear()
    supabase_client.get_admin_client.cache_clear()

    fake_client = SimpleNamespace(
        auth=SimpleNamespace(
            sign_in_with_password=lambda creds: _FakeAuthResult(
                SimpleNamespace(id="u1", email="ana@empresa.com")
            )
        )
    )
    monkeypatch.setattr(supabase_client, "get_client", lambda: fake_client)
    monkeypatch.setattr(
        supabase_client,
        "get_admin_client",
        lambda: _FakeQuery([{"rol": "admin", "estado": "activo"}]),
    )

    resultado = supabase_client.sign_in("ana@empresa.com", "clave-correcta")

    assert resultado["success"] is True
    assert resultado["rol"] == "admin"


def test_authenticate_muestra_mensaje_de_desactivada(monkeypatch):
    monkeypatch.setattr(
        appmod.supabase_client,
        "sign_in",
        lambda email, password: {
            "success": False,
            "user": None,
            "error": "La cuenta está desactivada.",
            "cuenta_desactivada": True,
        },
    )

    ctx = appmod.app.server.test_request_context()
    ctx.push()
    try:
        card = appmod.authenticate(1, "ana@empresa.com", "clave")

        assert session.get("authenticated") is None
        assert "desactivada" in str(card)
    finally:
        ctx.pop()


# ================================================================
# 5 · CALLBACKS (guards + lógica pura)
# ================================================================

_LLAMADAS_CALLBACKS = [
    ("abrir_formulario_usuario", (1, [], 0, [])),
    ("guardar_usuario", (1, "Ana", "a@b.com", "usuario", "TI", {"modo": "crear"})),
    ("alternar_estado_usuario", ([], {"pendiente": None}, [])),
    ("abrir_modal_eliminacion", ([], 0, [])),
    ("confirmar_eliminacion_usuario", (1, "clave", "u1", [])),
]


@pytest.mark.parametrize("nombre, args", _LLAMADAS_CALLBACKS)
def test_callbacks_admin_rechazan_sin_sesion(nombre, args):
    with pytest.raises(HTTPException) as exc_info:
        _sin_sesion(getattr(appmod, nombre), *args)

    assert exc_info.value.code == 401


@pytest.mark.parametrize("nombre, args", _LLAMADAS_CALLBACKS)
def test_callbacks_admin_rechazan_rol_no_admin(sesion_con_rol, nombre, args):
    session["role"] = "usuario"

    with pytest.raises(HTTPException) as exc_info:
        getattr(appmod, nombre)(*args)

    assert exc_info.value.code == 403


def test_accion_desde_disparo():
    assert admin_cb._accion_desde_disparo("create-user-button") == {"tipo": "crear"}
    assert admin_cb._accion_desde_disparo("cancel-user-button") == {"tipo": "cancelar"}

    editar = {"type": "edit-user-button", "index": "u1"}
    assert admin_cb._accion_desde_disparo(editar) == {"tipo": "editar", "id": "u1"}

    # Ids que no son de este formulario: ignorados.
    assert admin_cb._accion_desde_disparo("otro-botón") is None
    assert admin_cb._accion_desde_disparo({"type": "toggle-status-user-button", "index": "u1"}) is None


def test_uuid_desde_disparo_ignora_fantasma():
    fantasma = [{"prop_id": "x.n_clicks", "value": 0}]

    assert admin_cb._uuid_desde_disparo([], None) is None
    assert admin_cb._uuid_desde_disparo(fantasma, {"type": "edit-user-button", "index": "u1"}) is None

    real = [{"prop_id": "x.n_clicks", "value": 1}]

    assert admin_cb._uuid_desde_disparo(real, {"type": "edit-user-button", "index": "u1"}) == "u1"


# --------------------- abrir/cerrar formulario ------------------

def test_abrir_formulario_crear(sesion_con_rol):
    session["role"] = "admin"

    (
        estilo, titulo, _, _, _, _, modo,
        estilo_box, contrasena, copia, estilo_regen,
    ) = admin_cb._abrir_formulario_usuario({"tipo": "crear"}, [])

    assert estilo == MODAL_VISIBLE
    assert titulo == "Crear nuevo usuario"
    assert modo == {"modo": "crear", "objetivo": None}

    # Recuadro de contraseña oculto hasta el alta; sin regeneración.
    assert estilo_box == MODAL_OCULTO
    assert contrasena == ""
    assert copia == ""
    assert estilo_regen == MODAL_OCULTO


def test_abrir_formulario_editar_prefilla(sesion_con_rol):
    session["role"] = "admin"

    respuesta = admin_cb._abrir_formulario_usuario(
        {"tipo": "editar", "id": "u-lector"}, [USUARIO_LECTOR]
    )

    (
        estilo, titulo, nombre, correo, rol, puesto, modo,
        estilo_box, _, _, estilo_regen,
    ) = respuesta

    assert estilo == MODAL_VISIBLE
    assert titulo == "Editar usuario"
    assert nombre == "Lucía"
    assert correo == "lector@empresa.com"
    assert rol == "lector"
    assert modo == {"modo": "editar", "objetivo": "u-lector"}

    # En modo editar disponible: "Regenerar contraseña" se vuelve
    # visible (la vieja no es consultable; se regenera).
    assert estilo_box == MODAL_OCULTO
    assert estilo_regen == REGEN_VISIBLE


def test_abrir_formulario_cancelar(sesion_con_rol):
    respuesta = admin_cb._abrir_formulario_usuario({"tipo": "cancelar"}, [])

    estilo, *resto = respuesta

    assert estilo == MODAL_OCULTO
    assert resto[-1] == MODAL_OCULTO  # botón Regenerar oculto
    assert resto[-4] == MODAL_OCULTO  # recuadro de contraseña oculto


def test_abrir_formulario_editar_objetivo_inexistente(sesion_con_rol):
    # El objetivo ya no está en la lista (p. ej. eliminado en otra
    # pestaña): se cierra el modal en vez de editar a ciegas.
    respuesta = admin_cb._abrir_formulario_usuario(
        {"tipo": "editar", "id": "desaparecido"}, []
    )

    estilo, *_ = respuesta

    assert estilo == MODAL_OCULTO


# --------------------------- guardar -----------------------------

def test_guardar_usuario_crea_con_contrasena_visible(sesion_con_rol, monkeypatch):
    session["role"] = "superadmin"

    llamadas = {}

    def _crear(nombre, correo, rol, puesto, rol_operador):
        llamadas["crear"] = (nombre, correo, rol, rol_operador)
        return {"success": True, "error": None, "contrasena": "Kb3mMq7yQk5wZ9"}

    monkeypatch.setattr(user_admin, "crear_usuario", _crear)
    monkeypatch.setattr(
        user_admin,
        "listar_usuarios",
        lambda: {"success": True, "usuarios": [USUARIO_LECTOR], "error": None},
    )

    respuesta = admin_cb._guardar_usuario(
        "Ana", "ana@empresa.com", "lector", "TI", {"modo": "crear", "objetivo": None}
    )

    (
        estilo, mensaje, tarjetas, usuarios, modo, mensaje_form,
        confirmacion, estilo_box, contrasena, copia, estilo_regen,
    ) = respuesta

    assert llamadas["crear"] == ("Ana", "ana@empresa.com", "lector", "superadmin")

    # El modal queda ABIERTO mostrando la contraseña generada (única
    # oportunidad de compartirla): recuadro visible, con Copiar.
    assert estilo is no_update
    assert "creado" in str(mensaje)
    assert usuarios == [USUARIO_LECTOR]
    assert modo == {"modo": "crear", "objetivo": None}
    assert "NO se envió ningún correo" in str(mensaje_form)
    assert confirmacion == {"pendiente": None}
    assert estilo_box == PASSWORD_BOX_VISIBLE
    assert contrasena == "Kb3mMq7yQk5wZ9"
    assert copia == "Kb3mMq7yQk5wZ9"
    assert estilo_regen == MODAL_OCULTO


def test_guardar_usuario_valida_campos(sesion_con_rol, monkeypatch):
    session["role"] = "admin"

    monkeypatch.setattr(
        user_admin,
        "crear_usuario",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("No debía llamar al servicio")),
    )

    respuesta = admin_cb._guardar_usuario("", "", None, "", {"modo": "crear"})

    (
        estilo, _, tarjetas, _, _, mensaje_form, _,
        estilo_box, contrasena, copia, estilo_regen,
    ) = respuesta

    assert estilo is no_update
    assert "Completa" in str(mensaje_form)
    assert tarjetas is no_update
    assert estilo_box is no_update
    assert contrasena is no_update
    assert copia is no_update
    assert estilo_regen is no_update


def test_guardar_usuario_error_mantiene_modal(sesion_con_rol, monkeypatch):
    session["role"] = "admin"

    monkeypatch.setattr(
        user_admin,
        "crear_usuario",
        lambda *a, **k: {"success": False, "error": "Ya existe un usuario con ese correo."},
    )

    respuesta = admin_cb._guardar_usuario(
        "Ana", "ana@empresa.com", "lector", "", {"modo": "crear"}
    )

    (
        estilo, _, _, _, _, mensaje_form, _,
        estilo_box, contrasena, copia, _,
    ) = respuesta

    assert estilo is no_update
    assert "Ya existe" in str(mensaje_form)
    assert estilo_box is no_update
    assert contrasena is no_update


def test_guardar_usuario_editar_cierra_modal(sesion_con_rol, monkeypatch):
    session["role"] = "superadmin"

    llamadas = {}

    def _actualizar(user_id, nombre, correo, rol, puesto, rol_operador, operador_id):
        llamadas["actualizar"] = (user_id, nombre, rol)
        return {"success": True, "error": None}

    monkeypatch.setattr(user_admin, "actualizar_usuario", _actualizar)
    monkeypatch.setattr(
        user_admin,
        "listar_usuarios",
        lambda: {"success": True, "usuarios": [USUARIO_LECTOR], "error": None},
    )

    respuesta = admin_cb._guardar_usuario(
        "Lucía", "lector@empresa.com", "lector", "Revisión",
        {"modo": "editar", "objetivo": "u-lector"},
    )

    (
        estilo, mensaje, _, _, _, _, _,
        estilo_box, contrasena, copia, estilo_regen,
    ) = respuesta

    assert llamadas["actualizar"] == ("u-lector", "Lucía", "lector")
    assert "actualizado" in str(mensaje)
    assert estilo == MODAL_OCULTO
    assert "NO se envió ningún correo" not in str(mensaje)

    # El recuadro de contraseña no es parte del flujo de editar.
    assert estilo_box == MODAL_OCULTO
    assert contrasena == ""
    assert copia == ""
    assert estilo_regen == MODAL_OCULTO


# ----------------- regenerar contraseña (callback) ---------------

def test_regenerar_contrasena_exitoso(sesion_con_rol, monkeypatch):
    session["role"] = "superadmin"

    monkeypatch.setattr(
        user_admin,
        "regenerar_password",
        lambda user_id, rol_operador, operador_id: {
            "success": True, "error": None, "contrasena": "NuevaClave14",
        },
    )

    mensaje, estilo_box, contrasena, copia = admin_cb._regenerar_contrasena_usuario(
        {"modo": "editar", "objetivo": "u-lector"}
    )

    assert "regenerada" in str(mensaje)
    assert estilo_box == PASSWORD_BOX_VISIBLE
    assert contrasena == "NuevaClave14"
    assert copia == "NuevaClave14"


def test_regenerar_contrasena_error_del_servicio(sesion_con_rol, monkeypatch):
    session["role"] = "admin"

    monkeypatch.setattr(
        user_admin,
        "regenerar_password",
        lambda user_id, rol_operador, operador_id: {
            "success": False,
            "error": "No puedes regenerar la contraseña de un usuario con ese rol.",
        },
    )

    mensaje, estilo_box, contrasena, copia = admin_cb._regenerar_contrasena_usuario(
        {"modo": "editar", "objetivo": "u-jefe"}
    )

    assert "No puedes regenerar" in str(mensaje)
    assert estilo_box == MODAL_OCULTO
    assert contrasena == ""
    assert copia == ""


# ------------------- activar/desactivar (dos pasos) -------------

def test_alternar_primer_clic_marca_confirmacion(sesion_con_rol, monkeypatch):
    session["role"] = "admin"

    monkeypatch.setattr(
        user_admin,
        "cambiar_estado_usuario",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("Primer clic no aplica")),
    )

    tarjetas, usuarios, confirmacion, mensaje = admin_cb._alternar_estado_usuario(
        "u-lector", None, [USUARIO_LECTOR]
    )

    assert "Confirmar desactivación" in str(tarjetas)
    assert confirmacion == {"pendiente": "u-lector"}


def test_alternar_segundo_clic_aplica(sesion_con_rol, monkeypatch):
    session["role"] = "admin"

    llamadas = {}

    def _cambiar(user_id, estado_nuevo, rol_operador, operador_id):
        llamadas["cambiar"] = (user_id, estado_nuevo)
        return {"success": True, "error": None}

    monkeypatch.setattr(user_admin, "cambiar_estado_usuario", _cambiar)

    tarjetas, usuarios, confirmacion, mensaje = admin_cb._alternar_estado_usuario(
        "u-lector", "u-lector", [USUARIO_LECTOR]
    )

    assert llamadas["cambiar"] == ("u-lector", "inactivo")
    assert usuarios[0]["estado"] == "inactivo"
    assert confirmacion == {"pendiente": None}
    assert "desactivado" in str(mensaje)
    assert "Confirmar" not in str(tarjetas)


def test_alternar_error_del_servicio(sesion_con_rol, monkeypatch):
    session["role"] = "admin"

    monkeypatch.setattr(
        user_admin,
        "cambiar_estado_usuario",
        lambda *a, **k: {"success": False, "error": "No puedes modificar a un usuario con ese rol."},
    )

    tarjetas, usuarios, confirmacion, mensaje = admin_cb._alternar_estado_usuario(
        "u-lector", "u-lector", [USUARIO_LECTOR]
    )

    assert "No puedes" in str(mensaje)
    assert confirmacion == {"pendiente": None}
    assert usuarios[0]["estado"] == "activo"


# ------------------- modal de eliminación ------------------------

def test_abrir_modal_eliminacion(sesion_con_rol):
    estilo, texto, objetivo, password, mensaje = admin_cb._abrir_modal_eliminacion(
        {"tipo": "abrir", "id": "u-lector"}, [USUARIO_LECTOR]
    )

    assert estilo == MODAL_VISIBLE
    assert "Lucía" in texto
    assert objetivo == "u-lector"


def test_abrir_modal_eliminacion_objetivo_inexistente(sesion_con_rol):
    with pytest.raises(PreventUpdate):
        admin_cb._abrir_modal_eliminacion({"tipo": "abrir", "id": "nadie"}, [])


def test_cerrar_modal_eliminacion(sesion_con_rol):
    estilo, texto, objetivo, password, mensaje = admin_cb._abrir_modal_eliminacion(
        {"tipo": "cancelar"}, []
    )

    assert estilo == MODAL_OCULTO
    assert objetivo is None


# ----------------- confirmar eliminación (re-auth) ---------------

def test_confirmar_eliminacion_sin_password(sesion_con_rol, monkeypatch):
    session["role"] = "admin"

    monkeypatch.setattr(
        user_admin,
        "verificar_password_operador",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("Sin password no se verifica")),
    )

    respuesta = admin_cb._confirmar_eliminacion_usuario("u-lector", "", [USUARIO_LECTOR])

    estilo, mensaje_modal, *_ = respuesta

    assert estilo is no_update
    assert "Escribe tu contraseña" in str(mensaje_modal)


def test_confirmar_eliminacion_password_incorrecta(sesion_con_rol, monkeypatch):
    session["role"] = "admin"

    monkeypatch.setattr(
        user_admin,
        "verificar_password_operador",
        lambda email, password: {"success": False},
    )
    monkeypatch.setattr(
        user_admin,
        "eliminar_usuario",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("No debía eliminar")),
    )

    respuesta = admin_cb._confirmar_eliminacion_usuario(
        "u-lector", "incorrecta", [USUARIO_LECTOR]
    )

    estilo, mensaje_modal, password, *_ = respuesta

    assert estilo is no_update
    assert "Contraseña incorrecta" in str(mensaje_modal)
    assert password == ""


def test_confirmar_eliminacion_feliz(sesion_con_rol, monkeypatch):
    session["role"] = "superadmin"

    eliminados = []

    monkeypatch.setattr(
        user_admin,
        "verificar_password_operador",
        lambda email, password: {"success": True},
    )

    def _eliminar(user_id, rol_operador, operador_id):
        eliminados.append(user_id)
        return {"success": True, "error": None}

    monkeypatch.setattr(user_admin, "eliminar_usuario", _eliminar)
    monkeypatch.setattr(
        user_admin,
        "listar_usuarios",
        lambda: {"success": True, "usuarios": [], "error": None},
    )

    respuesta = admin_cb._confirmar_eliminacion_usuario(
        "u-lector", "mi-clave", [USUARIO_LECTOR]
    )

    estilo, mensaje_modal, password, objetivo, tarjetas, usuarios, mensaje, confirmacion = (
        respuesta
    )

    assert eliminados == ["u-lector"]
    assert estilo == MODAL_OCULTO
    assert objetivo is None
    assert "eliminado correctamente" in str(mensaje)
    assert all(u["id"] != "u-lector" for u in usuarios)
    assert confirmacion == {"pendiente": None}


def test_confirmar_eliminacion_bloqueada_por_jerarquia(sesion_con_rol, monkeypatch):
    session["role"] = "admin"

    monkeypatch.setattr(
        user_admin,
        "verificar_password_operador",
        lambda email, password: {"success": True},
    )
    monkeypatch.setattr(
        user_admin,
        "eliminar_usuario",
        lambda *a, **k: {"success": False, "error": "No puedes eliminar a un usuario con ese rol."},
    )

    respuesta = admin_cb._confirmar_eliminacion_usuario(
        "u-jefe", "mi-clave", [USUARIO_LECTOR]
    )

    estilo, mensaje_modal, *_ = respuesta

    # La contraseña era correcta, pero la jerarquía bloquea: el modal
    # sigue abierto con el mensaje del servicio.
    assert estilo is no_update
    assert "No puedes eliminar" in str(mensaje_modal)
