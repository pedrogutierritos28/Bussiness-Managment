"""
Consistencia entre el LAYOUT y los callbacks (regresión del 15-dic-2026).

Dash NO ejecuta un callback cuando falta UNO SOLO de sus Inputs/States
fijos y el resto sí está en pantalla: el renderer lanza
`ReferenceError` (dash_renderer: `fillVals` -> `refErr`) y no corre el
cuerpo. Solo se ignora el callback cuando faltan TODOS sus ids fijos.

Así se cayó la vista "Reportes" en la versión WEB: el botón
`report-auto-ia` nacía únicamente con `LLM_NVIDIA_API_KEY` configurada
(Render no la tiene), y `gestionar_reporte` dejó de responder en TODAS
sus acciones (asignar ranura, "↺ automático", "⚡ Autocompletar" y
"Vaciar") mientras `gestionar_paginas_reporte` seguía viva. La suite no
lo veía porque invoca los callbacks DIRECTOS, sin navegador.

Regla que se blinda aquí: si una vista tiene ALGUNOS de los ids fijos de
un callback, debe tenerlos TODOS (los ids de patrón y los stores del
layout raíz no aplican: los primeros los resuelve Dash y los segundos
viven en `app.layout`, fuera de `#app-container`).
"""

import pytest
from flask import session

import app as appmod  # noqa: F401  (registra todos los callbacks)
import config
from app_instance import app
from components.shell import app_shell_layout
from services import shared_files, user_admin

VISTAS = ("analizador", "reportes", "boveda", "administracion", "compartidos")

# La llave del LLM decide si nacen o no componentes que los callbacks
# usan: se prueban LAS DOS caras (la web vive sin llave).
ESTADOS_LLAVE = ("", "nvapi-prueba")


def _ids_del_arbol(arbol, detener=()):
    """
    Todos los ids string del árbol de componentes.

    `detener` corta el recorrido en esos ids (no cuenta su interior): se
    usa para NO contar el login como parte del layout raíz.
    """

    encontrados = set()

    pendientes = [arbol]

    while pendientes:

        nodo = pendientes.pop()

        if isinstance(nodo, (list, tuple)):
            pendientes.extend(nodo)
            continue

        if nodo is None or isinstance(nodo, (str, bytes, int, float, bool)):
            continue

        identificador = getattr(nodo, "id", None)

        if isinstance(identificador, str):
            encontrados.add(identificador)

        if identificador in detener:
            continue

        hijos = getattr(nodo, "children", None)

        if isinstance(hijos, (list, tuple)):
            pendientes.extend(hijos)

        elif hijos is not None and not isinstance(
            hijos, (str, bytes, int, float, bool)
        ):
            pendientes.append(hijos)

    return encontrados


def _ids_raiz():
    """
    Ids del layout RAÍZ (fuera de `#app-container`): los 8 stores, el
    contenedor de toasts y el spinner. El login NO cuenta: solo está
    montado antes de autenticarse.
    """

    return _ids_del_arbol(app.layout, detener=("app-container",))


def _fijos(dependencias):
    """Ids fijos (string, NO patrón) de una lista de Inputs/States."""

    fijos = set()

    for dependencia in dependencias or []:

        identificador = dependencia.get("id")

        if isinstance(identificador, str) and not identificador.startswith("{"):
            fijos.add(identificador)

    return fijos


def _ids_fijos(entrada):
    """Ids fijos de Inputs y States de un callback (para aserciones)."""

    return _fijos(entrada.get("inputs")) | _fijos(entrada.get("state"))


def _ids_de_la_vista(vista):
    """
    Ids disponibles con esa vista montada: layout RAÍZ (stores, toasts)
    más el shell de la vista (sidebar + contenido).
    """

    with app.server.test_request_context("/"):

        session["user_id"] = "u-test"
        session["role"] = "usuario"

        shell = app_shell_layout(vista)

    return _ids_raiz() | _ids_del_arbol(shell)


def _entrada_de_gestionar_reporte():
    """El callback de la vista Reportes que recibe `report-autofill`."""

    for clave, entrada in app.callback_map.items():

        ids = {dep.get("id") for dep in entrada.get("inputs") or []}

        if "report-autofill" in ids:
            return clave, entrada

    raise AssertionError("No se encontró el callback gestionar_reporte")


@pytest.fixture(autouse=True)
def _sin_red(monkeypatch):
    """
    Las vistas de Administración y Compartidos consultan Supabase al
    montarse: la suite NUNCA toca red, así que se sustituyen por listas
    vacías (mismo patrón que test_admin.py / test_compartidos.py).
    """

    monkeypatch.setattr(
        user_admin, "listar_usuarios", lambda *a, **k: {"success": True, "usuarios": []}
    )
    monkeypatch.setattr(shared_files, "list_shared_files", lambda rol: [])


@pytest.mark.parametrize("vista", VISTAS)
def test_si_una_vista_tiene_algun_input_de_un_callback_deben_estar_todos(
    vista, monkeypatch
):
    """
    La vista que muestra UNO de los ids fijos que DISPARAN un callback
    debe mostrar TODOS ellos (y sus States); si no, Dash cancela el
    callback completo y la acción de la vista muere en silencio.

    Quedan fuera los callbacks que se disparan desde un store del layout
    raíz (los "espejo" de toasts/calidad/sugerencias): pueden vivir fuera
    de su vista y Dash los ignora sin romper nada visible.
    """

    raiz = _ids_raiz()

    for llave in ESTADOS_LLAVE:

        monkeypatch.setattr(config, "LLM_NVIDIA_API_KEY", llave)

        presentes = _ids_de_la_vista(vista)

        problemas = []

        for clave, entrada in app.callback_map.items():

            inputs = _fijos(entrada.get("inputs"))
            estados = _fijos(entrada.get("state"))

            if not inputs or inputs & raiz:
                continue

            if not (inputs & presentes):
                continue

            faltan = (inputs | estados) - presentes

            if faltan:
                problemas.append(
                    {
                        "callback": clave.split("@")[0],
                        "faltan": sorted(faltan),
                    }
                )

        assert not problemas, (
            f"Con llave={llave!r} la vista {vista!r} deja Inputs a medias "
            f"(Dash cancelaría el callback completo): {problemas}"
        )


def test_los_inputs_de_gestionar_reporte_viven_en_la_vista_sin_llave(
    monkeypatch,
):
    """
    Regresión directa del 15-dic-2026: SIN llave del LLM, todos los ids
    fijos de `gestionar_reporte` (incluido `report-auto-ia`, oculto con
    display: none) siguen existiendo, así que la vista Reportes responde.
    """

    monkeypatch.setattr(config, "LLM_NVIDIA_API_KEY", "")

    _, entrada = _entrada_de_gestionar_reporte()

    faltan = _ids_fijos(entrada) - _ids_de_la_vista("reportes")

    assert not faltan, (
        "Sin llave del LLM, `gestionar_reporte` no puede quedar con Inputs "
        f"ausentes del layout: {sorted(faltan)}"
    )
