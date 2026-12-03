"""
Componente sidebar.py: barra lateral de navegación de la aplicación.

Se renderiza dentro del shell (components/shell.py) en TODAS las vistas
internas; la única pantalla completa sin sidebar es la de login. Tras
autenticarse, el usuario entra DIRECTO a su vista inicial (callbacks/
auth.py): el antiguo home —que era la otra pantalla sin sidebar— quedó
eliminado.

Qué items ve cada rol NO se decide aquí: se lee de la matriz
VISTAS_PERMITIDAS_POR_ROL en core/security.py (única fuente de esta
autorización, también usada por require_vista() para rechazar en el
servidor).

Estructura del sidebar (de arriba abajo):

    - Marca de la app: logo de la empresa (assets/logo.png) y el
      nombre "CA&LI Analyzer" — el ÚNICO lugar donde aparece la
      marca junto al logo del sidebar; los títulos de cada vista los
      define INFO_VISTAS en components/shell.py.
    - Items de navegación: solo vistas (filtradas por rol).
    - Bloque de usuario: círculo con la inicial del correo, correo y
      rol de la sesión, y la acción "Cerrar sesión".

"Cerrar sesión" NO es un item de navegación (no es un destino): vive
en el bloque de usuario, visible para todos los roles, y reutiliza el
mecanismo existente — mismo id de patrón {"type": "nav-item",
"index": "logout"} que consume callbacks/navigation.py, que delega en
cerrar_sesion() (callbacks/auth.py). NO crear un callback de logout
nuevo.

La etiqueta "Pronto" que acompaña a los items de vistas aún sin
construir se controla con VISTAS_PRONTO: quitar la vista de esa
constante cuando la feature exista (es solo visual; no cambia
permisos ni navegación). Hoy todas las vistas del menú son reales.

Íconos: SVG propios en assets/icons/ (estilo línea, sin dependencias
nuevas). Cada item pinta el suyo con un html.Span decorativo
(aria-hidden="true") coloreado por CSS con mask + currentColor, así
el ícono hereda el estado del item (activo claro / inactivo gris /
hover). Para agregar uno nuevo: ver el paso a paso en AGENTS.md
("Decisiones de diseño", íconos del sidebar).

Nota sobre el "disparo fantasma": cada cambio de vista vuelve a montar
el sidebar completo, así que los items nacen con n_clicks=0. El
callback de navegación (callbacks/navigation.py) lo tiene en cuenta y
solo actúa ante clics reales; no cambiar los ids de patrón
{"type": "nav-item", "index": <vista>}: es el contrato del callback.
"""

from dash import html
from flask import session

from core.security import VISTAS_PERMITIDAS_POR_ROL, obtener_rol_usuario


# Items del menú en orden de aparición: (texto, icono, vista).
# - "icono" es el sufijo de la clase CSS .sidebar-icon-<icono>, que
#   apunta al SVG assets/icons/<icono>.svg vía mask (ver style.css).
# - "logout" NO va aquí: es una acción y vive en el bloque de usuario.
ITEMS_MENU = (
    ("Analizador", "analizador", "analizador"),
    ("Reportes", "reportes", "reportes"),
    ("Bóveda", "boveda", "boveda"),
    ("Archivos compartidos", "compartidos", "compartidos"),
    ("Administración", "administracion", "administracion"),
)


# Vistas cuya feature aún no existe: solo agrega la etiqueta visual
# "Pronto" al item del menú; NO afecta permisos ni navegación. Cuando
# una feature se estrene, quitarla de aquí. Hoy todas las vistas del
# menú son reales y el conjunto queda vacío a propósito.
VISTAS_PRONTO = frozenset()


def sidebar_layout(vista_activa=None):
    """
    Construye el sidebar para el rol de la sesión actual: items de
    navegación solo de las vistas permitidas, y el bloque de usuario
    (con "Cerrar sesión") siempre visible. `vista_activa` marca con la
    clase CSS "active" el item de la vista que se está viendo.
    """

    rol = obtener_rol_usuario()
    permitidas = VISTAS_PERMITIDAS_POR_ROL.get(rol, frozenset())

    items = [
        crear_item_menu(nombre, icono, vista, activo=vista == vista_activa)
        for nombre, icono, vista in ITEMS_MENU
        if vista in permitidas
    ]

    return html.Div(
        className="sidebar",
        children=[
            html.Div(
                className="sidebar-header",
                children=[
                    html.Img(
                        src="/assets/logo.png",
                        className="sidebar-brand-logo",
                        alt="",
                    ),
                    html.H1(
                        "CA&LI Analyzer",
                        className="sidebar-brand",
                    ),
                ],
            ),
            html.Div(
                className="sidebar-menu",
                children=items,
            ),
            bloque_usuario(),
        ],
    )


def crear_item_menu(nombre, icono, vista, activo=False):
    """
    Construye un item del menú lateral. El id de patrón
    {"type": "nav-item", "index": vista} lo consume el callback de
    navegación (callbacks/navigation.py). Si la vista sigue sin
    construirse (VISTAS_PRONTO), agrega la
    etiqueta visual "Pronto".

    tabIndex=0 hace el item focuseable con teclado (los html.Div no
    lo son por defecto) para que el :focus-visible del CSS tenga
    efecto; el ícono es decorativo (aria-hidden="true").
    """

    clases = "sidebar-menu-item"

    if activo:
        clases += " active"

    children = [
        html.Span(
            className=f"sidebar-icon sidebar-icon-{icono}",
            **{"aria-hidden": "true"},
        ),
        html.Span(nombre, className="sidebar-menu-text"),
    ]

    if vista in VISTAS_PRONTO:
        children.append(html.Span("Pronto", className="sidebar-item-badge"))

    return html.Div(
        className=clases,
        children=children,
        id={"type": "nav-item", "index": vista},
        n_clicks=0,
        tabIndex=0,
    )


def bloque_usuario():
    """
    Bloque al fondo del sidebar: círculo con la inicial del correo,
    correo y rol de la sesión (session["user_email"] y session["role"],
    el rol vía obtener_rol_usuario()), más la acción "Cerrar sesión"
    con el MISMO id de patrón nav-item que usaba el item de la lista:
    así reutiliza callbacks/navigation.py -> cerrar_sesion() sin
    ningún callback nuevo. No se lee ningún otro dato de profiles aquí.
    """

    correo = session.get("user_email") or ""
    rol = obtener_rol_usuario()

    inicial = (correo[:1] or "?").upper()
    rol_texto = rol.capitalize() if rol else "Sin rol"

    return html.Div(
        className="sidebar-user",
        children=[
            html.Div(
                className="sidebar-user-info",
                children=[
                    html.Div(inicial, className="sidebar-user-avatar"),
                    html.Div(
                        className="sidebar-user-details",
                        children=[
                            html.Span(correo, className="sidebar-user-email"),
                            html.Span(rol_texto, className="sidebar-user-role"),
                        ],
                    ),
                ],
            ),
            html.Div(
                className="sidebar-logout-item",
                children=[
                    html.Span(
                        className="sidebar-icon sidebar-icon-logout",
                        **{"aria-hidden": "true"},
                    ),
                    html.Span("Cerrar sesión", className="sidebar-menu-text"),
                ],
                id={"type": "nav-item", "index": "logout"},
                n_clicks=0,
                tabIndex=0,
            ),
        ],
    )
