"""
Pruebas de la Fase 1 de navegación: sidebar por rol y cambio de vista.

Siguiendo la convención de test_app_callbacks.py, se invoca
directamente la lógica de los callbacks (aquí: navegar_a_vista y
_vista_desde_disparo, funciones puras), sin el runtime de Dash.

El wrapper `navigate` registrado con @app.callback es deliberadamente
delgado (extrae el disparo con ctx y delega); ctx solo existe dentro
de una ejecución real de callback, así que su comportamiento se cubre
probando las dos funciones puras que lo componen.
"""

import pytest
from dash import no_update
from flask import session
from werkzeug.exceptions import HTTPException

import app as appmod
from callbacks.navigation import _vista_desde_disparo
from components.sidebar import ITEMS_MENU, VISTAS_PRONTO, sidebar_layout
from core.security import (
    VISTAS_PERMITIDAS_POR_ROL,
    normalizar_rol,
    obtener_rol_usuario,
)
from services import user_admin


# ================================================================
# FIXTURES Y HELPERS
# ================================================================

@pytest.fixture()
def sesion_con_rol():
    """
    Petición Flask YA autenticada (como la que deja un login exitoso);
    cada test asigna el rol que necesita en session["role"].
    """

    ctx = appmod.app.server.test_request_context()
    ctx.push()
    session["authenticated"] = True
    session["user_email"] = "test@example.com"
    session["user_id"] = "test-user-id"
    yield session
    ctx.pop()


def _sin_sesion(func, *args, **kwargs):
    """
    Ejecuta `func` dentro de un contexto de petición Flask SIN sesión
    autenticada: simula una petición directa al servidor que se salta
    el login (p. ej. curl contra /_dash-update-component).
    """

    ctx = appmod.app.server.test_request_context()
    ctx.push()
    try:
        return func(*args, **kwargs)
    finally:
        ctx.pop()


def _recorrer(tree):
    """
    Itera todos los nodos de un árbol de componentes Dash.
    """

    pendientes = [tree]

    while pendientes:
        nodo = pendientes.pop()
        yield nodo

        hijos = getattr(nodo, "children", None)

        if hijos is None:
            continue

        if isinstance(hijos, (list, tuple)):
            pendientes.extend(hijos)
        else:
            pendientes.append(hijos)


def _ids_nav_item(tree):
    """Devuelve el conjunto de vistas ("index") de los nav-item del árbol."""

    encontrados = set()

    for nodo in _recorrer(tree):
        nodo_id = getattr(nodo, "id", None)

        if isinstance(nodo_id, dict) and nodo_id.get("type") == "nav-item":
            encontrados.add(nodo_id.get("index"))

    return encontrados


def _buscar_nav_item(tree, vista):
    """Devuelve el componente nav-item de la vista dada, o None."""

    for nodo in _recorrer(tree):
        nodo_id = getattr(nodo, "id", None)

        if (
            isinstance(nodo_id, dict)
            and nodo_id.get("type") == "nav-item"
            and nodo_id.get("index") == vista
        ):
            return nodo

    return None


def _buscar_por_clase(tree, clase):
    """Devuelve el primer nodo del árbol con la clase CSS dada, o None."""

    for nodo in _recorrer(tree):
        if getattr(nodo, "className", None) == clase:
            return nodo

    return None


def _tiene_etiqueta_pronto(item):
    """True si el item del menú trae la etiqueta visual \"Pronto\"."""

    return any(
        getattr(nodo, "className", None) == "sidebar-item-badge"
        for nodo in _recorrer(item)
    )


def _login_falso(monkeypatch, rol):
    """
    Simula un login exitoso contra Supabase con el rol indicado
    (mismo patrón que los tests de login de test_app_callbacks.py).
    """

    monkeypatch.setattr(
        appmod.supabase_client,
        "sign_in",
        lambda email, password: {
            "success": True,
            "user": {"id": "abc123", "email": email},
            "rol": rol,
            "error": None,
        },
    )


# ================================================================
# MATRIZ DE PERMISOS (core/security.py)
# ================================================================

def test_lector_solo_puede_navegar_a_compartidos():
    assert VISTAS_PERMITIDAS_POR_ROL["lector"] == {"compartidos"}


def test_usuario_no_tiene_administracion():
    permitidas = VISTAS_PERMITIDAS_POR_ROL["usuario"]
    assert "administracion" not in permitidas
    assert {"analizador", "compartidos"} <= permitidas


def test_admin_y_superadmin_ven_todas_las_vistas():
    esperadas = {
        "analizador", "reportes", "boveda",
        "compartidos", "administracion",
    }

    for rol in ("admin", "superadmin"):
        assert VISTAS_PERMITIDAS_POR_ROL[rol] == esperadas

    for vista in ("reportes", "boveda"):
        assert vista in VISTAS_PERMITIDAS_POR_ROL["usuario"]

    for vista in ("reportes", "boveda"):
        assert vista not in VISTAS_PERMITIDAS_POR_ROL["lector"]


def test_la_vista_editor_muerta_ya_no_esta_en_la_matriz():
    """La feature de edición de celdas nunca se construyó: no debe
    quedar un permiso fantasma en ningún rol (2026-11-27)."""

    for vistas in VISTAS_PERMITIDAS_POR_ROL.values():
        assert "editor" not in vistas


def test_el_lector_no_ve_reportes_ni_boveda():
    # La Bóveda y los Reportes son personales de usuario+; el lector
    # es de solo lectura y su única vista sigue siendo compartidos.
    permitidas = VISTAS_PERMITIDAS_POR_ROL["lector"]

    assert permitidas == {"compartidos"}


def test_normalizar_rol_neutraliza_formato_de_la_bd():
    assert normalizar_rol("  Admin ") == "admin"
    assert normalizar_rol(None) == ""
    assert normalizar_rol("") == ""


def test_obtener_rol_usuario_normaliza_la_sesion(sesion_con_rol):
    session["role"] = "  LECTOR "

    assert obtener_rol_usuario() == "lector"


def test_obtener_rol_usuario_sin_rol_es_cadena_vacia(sesion_con_rol):
    assert obtener_rol_usuario() == ""


# ================================================================
# SIDEBAR: ITEMS SEGÚN ROL Y BLOQUE DE USUARIO (components/sidebar.py)
#
# "Cerrar sesión" ya NO es un item de la lista: es una acción que
# vive en el bloque de usuario al fondo del sidebar. Los tests de ids
# lo siguen encontrando porque recorren el árbol completo.
# ================================================================

def test_sidebar_lector_solo_muestra_compartidos_y_logout(sesion_con_rol):
    session["role"] = "lector"

    assert _ids_nav_item(sidebar_layout()) == {"compartidos", "logout"}


def test_sidebar_admin_muestra_todas_las_vistas(sesion_con_rol):
    session["role"] = "admin"

    esperadas = {
        "analizador", "reportes", "boveda",
        "compartidos", "administracion", "logout",
    }

    assert _ids_nav_item(sidebar_layout()) == esperadas


def test_sidebar_usuario_no_muestra_administracion(sesion_con_rol):
    session["role"] = "usuario"

    ids = _ids_nav_item(sidebar_layout())

    assert "administracion" not in ids
    assert ids == {
        "analizador", "reportes", "boveda", "compartidos", "logout"
    }


def test_sidebar_rol_desconocido_solo_muestra_logout(sesion_con_rol):
    session["role"] = ""

    assert _ids_nav_item(sidebar_layout()) == {"logout"}


def test_sidebar_marca_la_vista_activa(sesion_con_rol):
    session["role"] = "admin"

    layout = sidebar_layout(vista_activa="compartidos")

    activo = _buscar_nav_item(layout, "compartidos")
    inactivo = _buscar_nav_item(layout, "analizador")

    assert "active" in activo.className
    assert "active" not in inactivo.className


def test_reportes_y_boveda_son_items_del_menu():
    # El reporte PDF ahora es una vista real (decisión de producto del
    # 2026-10-26) junto con la Bóveda; ambos se listan DESPUÉS del
    # analizador.
    nombres = [nombre for nombre, _, _ in ITEMS_MENU]
    vistas = [vista for _, _, vista in ITEMS_MENU]

    assert "Reportes" in nombres
    assert "Bóveda" in nombres

    assert vistas.index("reportes") > vistas.index("analizador")
    assert vistas.index("boveda") > vistas.index("reportes")


def test_logout_no_es_item_del_menu():
    # "Cerrar sesión" es una acción del bloque de usuario, no un
    # destino de navegación de la lista.
    vistas = {vista for _, _, vista in ITEMS_MENU}

    assert "logout" not in vistas
    assert vistas == {
        "analizador", "reportes", "boveda",
        "compartidos", "administracion",
    }


def test_bloque_usuario_muestra_correo_y_rol(sesion_con_rol):
    session["role"] = "lector"

    bloque = _buscar_por_clase(sidebar_layout(), "sidebar-user")

    # El correo viene del fixture (session["user_email"]).
    assert "test@example.com" in str(bloque)
    assert "Lector" in str(bloque)


def test_avatar_muestra_la_inicial_del_correo(sesion_con_rol):
    session["role"] = "admin"

    avatar = _buscar_por_clase(sidebar_layout(), "sidebar-user-avatar")

    assert avatar.children == "T"


def test_bloque_usuario_contiene_logout_con_id_nav_item(sesion_con_rol):
    # El logout del bloque reutiliza el MISMO id de patrón nav-item:
    # lo consume callbacks/navigation.py -> cerrar_sesion(), sin
    # ningún callback nuevo.
    session["role"] = "lector"

    bloque = _buscar_por_clase(sidebar_layout(), "sidebar-user")

    assert _buscar_nav_item(bloque, "logout") is not None


def test_ningun_item_del_menu_lleva_etiqueta_pronto(sesion_con_rol):
    # La etiqueta "Pronto" acompaña SOLO a vistas que siguen como "En
    # construcción" (VISTAS_PRONTO en sidebar.py). Hoy todas las vistas
    # del menú son reales.
    session["role"] = "admin"

    layout = sidebar_layout()

    assert VISTAS_PRONTO == frozenset()

    for vista in ("analizador", "compartidos", "administracion"):
        assert not _tiene_etiqueta_pronto(_buscar_nav_item(layout, vista))


def _icono_de_item(item):
    """Devuelve el span del ícono decorativo del item, o None."""

    for nodo in _recorrer(item):
        clase = getattr(nodo, "className", None) or ""

        if isinstance(clase, str) and clase.startswith("sidebar-icon"):
            return nodo

    return None


def test_sidebar_usa_el_logo_de_la_empresa(sesion_con_rol):
    # La marca del sidebar es el logo de la empresa (assets/logo.png),
    # ya no el emoji 📊.
    session["role"] = "admin"

    logo = _buscar_por_clase(sidebar_layout(), "sidebar-brand-logo")

    assert logo is not None
    assert logo.src == "/assets/logo.png"


def test_iconos_de_items_son_decorativos(sesion_con_rol):
    # Íconos SVG propios (assets/icons/) pintados con CSS mask: en el
    # DOM son spans decorativos aria-hidden; el texto del item es lo
    # único que comunican los lectores de pantalla.
    session["role"] = "admin"

    layout = sidebar_layout()

    vistas_con_icono = (
        "analizador",
        "compartidos",
        "administracion",
        "logout",
    )

    for vista in vistas_con_icono:
        icono = _icono_de_item(_buscar_nav_item(layout, vista))

        assert icono is not None, f"El item {vista} no trae ícono"
        assert getattr(icono, "aria-hidden", None) == "true"


def test_items_focuseables_con_teclado(sesion_con_rol):
    # tabIndex=0 hace los items focuseables para que el :focus-visible
    # del CSS marque el foco de teclado (un html.Div no lo es solo).
    session["role"] = "admin"

    layout = sidebar_layout()

    for vista in ("analizador", "compartidos", "administracion", "logout"):
        item = _buscar_nav_item(layout, vista)

        assert getattr(item, "tabIndex", None) == 0


# ================================================================
# GUARD ANTI-DISPARO-FANTASMA (callbacks/navigation.py)
# ================================================================

def test_disparo_sin_clic_real_es_ignorado():
    # Montaje de items del sidebar: Dash dispara el callback con
    # n_clicks=0 (disparo fantasma). No debe navegar a nada.
    fantasma = [{"prop_id": '{"index":"analizador","type":"nav-item"}.n_clicks', "value": 0}]

    assert _vista_desde_disparo([], None) is None
    assert _vista_desde_disparo(fantasma, {"type": "nav-item", "index": "analizador"}) is None


def test_disparo_con_clic_real_devuelve_la_vista():
    disparo = [{"prop_id": '{"index":"analizador","type":"nav-item"}.n_clicks', "value": 1}]

    vista = _vista_desde_disparo(
        disparo, {"type": "nav-item", "index": "analizador"}
    )

    assert vista == "analizador"


def test_disparo_con_id_sin_patron_es_ignorado():
    disparo = [{"prop_id": "otro-componente.n_clicks", "value": 3}]

    assert _vista_desde_disparo(disparo, "otro-componente") is None


# ================================================================
# NAVEGACIÓN: SEGURIDAD (callbacks/navigation.py)
# ================================================================

def test_navegar_sin_sesion_devuelve_401():
    with pytest.raises(HTTPException) as exc_info:
        _sin_sesion(appmod.navegar_a_vista, "analizador")

    assert exc_info.value.code == 401


def test_lector_pidiendo_administracion_recibe_403(sesion_con_rol):
    session["role"] = "lector"

    with pytest.raises(HTTPException) as exc_info:
        appmod.navegar_a_vista("administracion")

    assert exc_info.value.code == 403


def test_usuario_pidiendo_administracion_recibe_403(sesion_con_rol):
    session["role"] = "usuario"

    with pytest.raises(HTTPException) as exc_info:
        appmod.navegar_a_vista("administracion")

    assert exc_info.value.code == 403


def test_vista_inexistente_recibe_403(sesion_con_rol):
    session["role"] = "admin"

    with pytest.raises(HTTPException) as exc_info:
        appmod.navegar_a_vista("vista-inventada")

    assert exc_info.value.code == 403


def test_lector_pidiendo_reportes_o_boveda_recibe_403(sesion_con_rol):
    # La Bóveda y los Reportes son personales de usuario+; el lector
    # es de solo lectura y su única vista sigue siendo compartidos.
    session["role"] = "lector"

    for vista in ("reportes", "boveda"):
        with pytest.raises(HTTPException) as exc_info:
            appmod.navegar_a_vista(vista)

        assert exc_info.value.code == 403


def test_rol_desconocido_recibe_403_en_cualquier_vista(sesion_con_rol):
    session["role"] = "no-existe"

    with pytest.raises(HTTPException) as exc_info:
        appmod.navegar_a_vista("analizador")

    assert exc_info.value.code == 403


# ================================================================
# NAVEGACIÓN: COMPORTAMIENTO
# ================================================================

def test_navegar_a_analizador_renderiza_shell_con_analizador(sesion_con_rol):
    session["role"] = "usuario"

    layout, toast = appmod.navegar_a_vista("analizador")

    # Shell con sidebar: la vista activa marcada es la solicitada y el
    # contenido es el analizador (su botón de carga vive ahí).
    assert "app-shell" in str(layout)
    assert "upload-excel" in str(layout)

    # Encabezado de la vista: título y descripción definidos en
    # INFO_VISTAS (components/shell.py).
    assert "Importa un archivo Excel y genera gráficas" in str(layout)
    # La marca ya no se repite en el área de contenido.
    assert str(layout).count("CA&LI Analyzer") == 1

    activo = _buscar_nav_item(layout, "analizador")

    assert "active" in activo.className
    assert toast is no_update


def test_admin_navega_a_administracion_con_vista_real(sesion_con_rol, monkeypatch):
    # La vista de Administración ya es real (gestión de usuarios):
    # tarjetas + botón de crear, no una vista vacía de relleno.
    session["role"] = "admin"

    monkeypatch.setattr(
        user_admin,
        "listar_usuarios",
        lambda: {"success": True, "usuarios": [], "error": None},
    )

    layout, toast = appmod.navegar_a_vista("administracion")

    assert "Administración" in str(layout)
    assert "en construcción" not in str(layout)
    assert "user-cards-container" in str(layout)
    assert "create-user-button" in str(layout)
    assert toast is no_update


def test_lector_navega_a_compartidos_con_vista_real(sesion_con_rol, monkeypatch):
    # "Archivos compartidos" ya es real y es la ÚNICA vista del lector:
    # el listado se carga filtrando por su rol en el servidor.
    session["role"] = "lector"

    roles_recibidos = []

    monkeypatch.setattr(
        "components.compartidos.shared_files.list_shared_files",
        lambda rol: roles_recibidos.append(rol) or [],
    )

    layout, toast = appmod.navegar_a_vista("compartidos")

    assert "shared-files-container" in str(layout)
    assert "en construcción" not in str(layout)
    assert roles_recibidos == ["lector"]
    assert toast is no_update


def test_logout_cierra_sesion_y_regresa_al_login(sesion_con_rol):
    session["role"] = "admin"

    layout, toast = appmod.navegar_a_vista("logout")

    assert session.get("authenticated") is None
    assert "login-container" in str(layout)
    assert toast == {"text": "Sesión cerrada correctamente.", "type": "success"}


# ================================================================
# LOGIN -> VISTA INICIAL (callbacks/auth.py)
# ================================================================

def test_login_exitoso_entra_directo_al_analizador(monkeypatch):
    # El antiguo home quedó eliminado: tras autenticarse, un rol con
    # vista completa entra DIRECTO al analizador (shell + sidebar).
    _login_falso(monkeypatch, "admin")

    ctx = appmod.app.server.test_request_context()
    ctx.push()
    try:
        layout = appmod.authenticate(1, "user@empresa.com", "clave-correcta")

        texto = str(layout)
        assert "app-shell" in texto
        assert "upload-excel" in texto  # sección del analizador
        assert "home-grid" not in texto
        # La vista activa del sidebar es el analizador
        assert session["role"] == "admin"
        assert session["authenticated"] is True
    finally:
        ctx.pop()


def test_login_de_lector_entra_directo_a_compartidos(monkeypatch):
    # El lector de solo lectura entra a su única vista: Archivos
    # compartidos (el listado lo carga el propio layout; se mockea
    # para que el test no toque la red).
    _login_falso(monkeypatch, "lector")

    roles_recibidos = []
    monkeypatch.setattr(
        "components.compartidos.shared_files.list_shared_files",
        lambda rol: roles_recibidos.append(rol) or [],
    )

    ctx = appmod.app.server.test_request_context()
    ctx.push()
    try:
        layout = appmod.authenticate(1, "user@empresa.com", "clave-correcta")

        texto = str(layout)
        assert "app-shell" in texto
        assert "shared-files-container" in texto
        assert "home-grid" not in texto
        assert session["role"] == "lector"
        assert session["authenticated"] is True
    finally:
        ctx.pop()


def test_login_con_rol_no_reconocido_no_crea_sesion(monkeypatch):
    # Un perfil con rol desconocido (o vacío) NO puede entrar: sin
    # sesión y con mensaje claro en el login.
    _login_falso(monkeypatch, "rol-inexistente")

    ctx = appmod.app.server.test_request_context()
    ctx.push()
    try:
        layout = appmod.authenticate(1, "user@empresa.com", "clave-correcta")

        texto = str(layout)
        assert "login-container" in texto
        assert "no tiene un rol reconocido" in texto
        assert session.get("authenticated") is None
        assert session.get("user_id") is None
    finally:
        ctx.pop()


# ================================================================
# LIBRO MULTI-HOJA: EL SELECTOR SOBREVIVE A LA NAVEGACIÓN (2026-11-29)
# ================================================================

HERRAMIENTA = {
    "herramienta": True,
    "archivo": "Herramienta Financiera México.xlsm",
    "tablas": [
        {
            "etiqueta": "Ventas Anuales",
            "hoja": "VENTAS",
            "filas": 10,
            "columnas": 4,
        },
        {
            "etiqueta": "Base de Datos",
            "hoja": "BASE",
            "filas": 20,
            "columnas": 6,
        },
    ],
}


def test_volver_al_analizador_repinta_el_selector_de_hojas(sesion_con_rol):
    """
    Si el usuario sube un libro multi-hoja, se va a otra vista SIN
    elegir tabla y vuelve, el selector se repinta desde
    `excel-full-store` (antes el analizador quedaba vacío y había que
    volver a subir el libro).
    """

    session["role"] = "admin"

    layout, toast = appmod.navegar_a_vista(
        "analizador", excel_full=HERRAMIENTA
    )

    texto = str(layout)

    assert "hoja-card" in texto
    assert "Ventas Anuales" in texto
    assert "Base de Datos" in texto
    assert "Este libro tiene 2 tablas" in texto
    assert toast is no_update


def test_selector_no_se_repinta_si_ya_hay_tabla_cargada(sesion_con_rol):
    """Cuando excel-full-store ya es el JSON de una tabla elegida
    (texto), el camino del selector NO aplica: sin datos en el store
    activo, degrada a analizador vacío como siempre (nunca a tarjetas)."""

    session["role"] = "admin"

    layout, _ = appmod.navegar_a_vista(
        "analizador", excel_full='{"columns": [], "data": []}'
    )

    assert "hoja-card" not in str(layout)
