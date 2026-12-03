"""
Vista "Bóveda": carpeta personal del usuario.

Persistencia estrictamente PERSONAL (services/boveda.py filtra por
user_id en la CONSULTA): archivos analizados (auto-save al subirlos),
gráficas guardadas desde el analizador y reportes PDF guardados.

Acciones (el servidor re-valida el dueño en cada una):
    - Ver (todos los tipos): gráficas y PDF abren su vista previa; los
      archivos muestran una muestra de solo lectura de sus primeras
      filas (components/vista_previa_archivo.py) con "Abrir en
      analizador" dentro del modal.
    - Abrir (tipo 'archivo'): monta el analizador precargado.
    - Editar: renombra (archivo/gráfica) o COMPARTIR (todos los tipos
      desde 2026-11-11: gráficas y PDF van a Archivos compartidos;
      el PDF abre el modal en modo "solo compartir").
    - Descargar (gráfica -> PNG; pdf -> PDF).
    - Eliminar: confirmación inline de DOS pasos (mismo patrón que
      Archivos compartidos).

La lista llega del SERVIDOR (navegación o filtro): aquí no se decide
visibilidad. El título de la vista ("Bóveda") lo aporta INFO_VISTAS
(components/shell.py): aquí no hay título propio. Los ids de patrón
({"type": "open-boveda-item", "index": <uuid>}, {"type":
"download-boveda-item", ...}, {"type": "delete-boveda-item", ...} y
{"type": "boveda-filtro", ...}) los consume callbacks/boveda.py.
"""

from dash import dcc, html

from components.compartidos import (
    ETIQUETAS_TIPO,
    ICONOS_TIPO,
    _fecha_legible as fecha_corta,
)
from services.boveda import peso_legable

# Filtros del encabezado: (texto, valor). "" = todos.
FILTROS = (
    ("Todos", "todos"),
    ("Archivos", "archivo"),
    ("Gráficas", "grafica"),
    ("PDF", "pdf"),
)


def tarjetas_boveda(items, pendiente=None):
    """
    Tarjetas de los items de la Bóveda. La usan el render inicial
    (navegación), el filtro y el refresco tras eliminar: un solo camino
    de render.
    """

    items = items or []

    if not items:
        return [
            html.Div(
                "Tu Bóveda está vacía. Los archivos que subes al "
                "analizador se guardan aquí automáticamente, y las "
                "gráficas que confirmes con «Guardar gráfica en "
                "Bóveda» también.",
                className="shared-empty",
            )
        ]

    return [
        crear_tarjeta_item(item, pendiente=pendiente)
        for item in items
    ]


def crear_tarjeta_item(item, pendiente=None):
    """
    Tarjeta de un item de la Bóveda: tipo, nombre, metadatos y
    acciones. Estructura idéntica a crear_tarjeta_archivo
    (components/compartidos.py) para reutilizar el CSS existente.
    """

    item_id = item.get("id")
    nombre = item.get("nombre") or "Elemento sin nombre"
    tipo = item.get("tipo") or "archivo"

    fecha = fecha_corta(item.get("fecha_creacion"))
    peso = peso_legable(item.get("tamano_bytes"))

    chips = [
        html.Span(ETIQUETAS_TIPO.get(tipo, "Elemento"), className="shared-chip")
    ]

    if peso:
        chips.append(html.Span(peso, className="shared-chip"))

    if fecha:
        chips.append(html.Span(fecha, className="shared-chip"))

    acciones = []

    # Botón Editar: renombrar (archivo/gráfica) o compartir (todos los
    # tipos; el PDF abre el modal en modo "solo compartir", sin
    # renombrar: su nombre se define en la vista Reportes, 2026-11-06).
    acciones.append(
        html.Button(
            "✏️ Editar",
            id={"type": "editar-boveda-item", "index": item_id},
            n_clicks=0,
            className="shared-card-button",
        )
    )

    # Ver (todos los tipos desde 2026-11-26): gráficas y PDF abren su
    # vista previa; los ARCHIVOS muestran una muestra de solo lectura de
    # sus primeras filas (misma vista que Archivos compartidos), con
    # "Abrir en analizador" dentro del modal para el análisis completo.
    acciones.append(
        html.Button(
            "👁️ Ver",
            id={"type": "ver-boveda-item", "index": item_id},
            n_clicks=0,
            className="shared-card-button",
        )
    )

    if tipo == "archivo":
        acciones.append(
            html.Button(
                "Abrir en analizador",
                id={"type": "open-boveda-item", "index": item_id},
                n_clicks=0,
                className="shared-card-button",
            )
        )

    if tipo in ("grafica", "pdf"):
        acciones.append(
            html.Button(
                "Descargar" if tipo == "grafica" else "Descargar PDF",
                id={"type": "download-boveda-item", "index": item_id},
                n_clicks=0,
                className="shared-card-button",
            )
        )

    en_confirmacion = pendiente == item_id

    acciones.append(
        html.Button(
            "Confirmar eliminación" if en_confirmacion else "Eliminar",
            id={"type": "delete-boveda-item", "index": item_id},
            n_clicks=0,
            className=(
                "shared-card-button danger"
                if en_confirmacion
                else "shared-card-button"
            ),
        )
    )

    return html.Div(
        className="shared-card",
        children=[
            html.Div(
                className="shared-card-header",
                children=[
                    html.Div(
                        ICONOS_TIPO.get(tipo, "📦"),
                        className="shared-card-icon",
                    ),
                    html.Div(
                        className="shared-card-identidad",
                        children=[
                            html.H3(nombre, className="shared-card-name"),
                            html.P(
                                "En tu Bóveda",
                                className="shared-card-author",
                            ),
                        ],
                    ),
                ],
            ),
            html.Div(className="shared-card-chips", children=chips),
            html.Div(className="shared-card-actions", children=acciones),
        ],
    )


def _render_filtros(filtro_actual):
    """
    Renderiza el label "Filtrar:" + los botones con el estado activo.

    El label vive AQUÍ (no en el layout) porque el callback
    `filtrar_boveda` re-escribe los children COMPLETOS del toolbar:
    si el label fuera solo del layout, desaparecía al filtrar.
    """

    return [
        html.Span("Filtrar:", className="boveda-filtro-label"),
        *[
            html.Button(
                texto,
                id={"type": "boveda-filtro", "index": valor},
                className=(
                    "boveda-filtro-button activo"
                    if valor == filtro_actual
                    else "boveda-filtro-button"
                ),
                n_clicks=0,
            )
            for texto, valor in FILTROS
        ],
    ]


def boveda_layout(items=None, filtro="todos"):
    """
    Vista completa. La lista ya llega del SERVIDOR (navegación) — el
    filtro no decide visibilidad, solo pide otra consulta al servicio
    (que siempre filtra por dueño).
    """

    return html.Div(
        className="boveda-container",
        children=[
            html.Div(
                id="boveda-toolbar",
                className="boveda-toolbar",
                children=[
                    html.Div(
                        id="boveda-filtros",
                        className="boveda-filtros",
                        children=_render_filtros(filtro),
                    ),
                    dcc.Input(
                        id="boveda-buscar",
                        type="text",
                        placeholder="Buscar por nombre…",
                        debounce=True,
                        className="boveda-buscar",
                    ),
                ],
            ),
            html.Div(id="boveda-message", className="shared-message"),
            html.Div(
                id="boveda-lista",
                className="shared-files-container",
                children=tarjetas_boveda(items),
            ),
            # Stores para el refresco sin nueva consulta completa (el
            # eliminar los reescribe con la lista restante).
            dcc.Store(id="boveda-items-store", data=items or []),
            dcc.Store(id="boveda-filtro-store", data=filtro or "todos"),
            dcc.Store(id="boveda-confirm-store", data={"pendiente": None}),
            # Store para el modal de edición
            dcc.Store(id="boveda-edit-store", data=None),
            dcc.Download(id="download-boveda"),
            # Modal de VISTA PREVIA (Ver): imágenes de gráficas y PDF
            # embebido, con descarga de respaldo.
            html.Div(
                id="boveda-preview-modal",
                className="modal oculto",
                children=[
                    html.Div(
                        className="modal-contenido modal-preview",
                        children=[
                            html.Div(
                                className="modal-preview-encabezado",
                                children=[
                                    html.H3(
                                        "Vista previa",
                                        className="modal-titulo",
                                    ),
                                    html.Button(
                                        "✕ Cerrar",
                                        id="boveda-preview-cerrar",
                                        className="modal-boton",
                                        n_clicks=0,
                                    ),
                                ],
                            ),
                            html.Div(id="boveda-preview-contenido"),
                        ],
                    ),
                ],
            ),
            # Modal de edición de item
            html.Div(
                id="boveda-modal",
                className="modal oculto",
                children=[
                    html.Div(
                        className="modal-contenido modal-boveda",
                        children=[
                            html.H3(
                                "Editar elemento",
                                className="modal-titulo",
                            ),
                            dcc.Input(
                                id="boveda-edit-nombre",
                                type="text",
                                placeholder="Nombre del elemento",
                                className="modal-input",
                            ),
                            html.P(
                                "Al compartir, el elemento queda oculto "
                                "para lectores; puedes mostrarlo desde "
                                "su tarjeta en Archivos compartidos.",
                                className="preview-archivo-nota",
                            ),
                            html.Div(
                                id="boveda-edit-acciones",
                                className="modal-acciones",
                                children=[
                                    html.Button(
                                        "Compartir",
                                        id="boveda-edit-compartir",
                                        className="modal-boton primario",
                                        n_clicks=0,
                                    ),
                                    html.Button(
                                        "Guardar",
                                        id="boveda-edit-guardar",
                                        className="modal-boton",
                                        n_clicks=0,
                                    ),
                                    html.Button(
                                        "Cancelar",
                                        id="boveda-edit-cancelar",
                                        className="modal-boton",
                                        n_clicks=0,
                                    ),
                                ],
                            ),
                        ],
                    ),
                ],
            ),
        ],
    )
