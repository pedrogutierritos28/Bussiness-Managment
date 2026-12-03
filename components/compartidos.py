"""
Vista "Archivos compartidos".

Muestra los archivos que los usuarios han compartido desde el analizador.
El LISTADO ya viene filtrado por el servidor según el rol
(services/shared_files.py: el lector solo recibe filas con
visible_para_lectores = true); aquí no se decide visibilidad.

Acciones por rol (core/security.py — única fuente):
    - Descargar (XLSX reconstruido desde los datos): TODOS los roles,
      incluido el lector (es su vía de consulta; el callback vuelve a
      validar en servidor la visibilidad que ya filtró el listado).
    - Abrir en el analizador: todos menos el lector (y el callback
      `abrir_archivo_compartido` vuelve a validarlo en servidor).
    - Eliminar: el dueño del archivo o admin/superadmin (la UI oculta el
      botón a quien no puede; services/shared_files.delete_shared_file
      lo RE-VALIDA antes de borrar).
    - Cambiar visibilidad (visible/oculto para lectores) SIN borrar:
      dueño o admin+ (services/shared_files.update_shared_visibility lo
      re-valida contra la BD; 2026-11-29).

La vista se monta dentro del shell; el título "Archivos compartidos" lo
aporta INFO_VISTAS (components/shell.py): aquí NO hay título propio.
Los ids de patrón ({"type": "open-shared-file", "index": <uuid>},
{"type": "download-shared-file", "index": <uuid>},
{"type": "ver-shared-item", "index": <uuid>} y
{"type": "delete-shared-file", "index": <uuid>}) los consume
callbacks/shared.py.
"""

from dash import dcc, html
from flask import session

from components.analyzer_state import autor_desde_archivo
from core.security import (
    VISTAS_PERMITIDAS_POR_ROL,
    obtener_rol_usuario,
    puede_cambiar_visibilidad,
    puede_eliminar_archivo,
)
from services import shared_files

# Etiquetas e íconos por tipo de elemento (migración 006: shared_files
# también sostiene gráficas y PDF). La Bóveda los reutiliza.
ETIQUETAS_TIPO = {
    "archivo": "Archivo analizado",
    "grafica": "Gráfica",
    "pdf": "Reporte PDF",
}

ICONOS_TIPO = {
    "archivo": "📄",
    "grafica": "📊",
    "pdf": "📕",
}

# Filtros por tipo de la vista "Archivos compartidos": (texto, valor).
FILTROS_COMPARTIDOS = (
    ("Todos", "todos"),
    ("Archivos", "archivo"),
    ("Gráficas", "grafica"),
    ("PDF", "pdf"),
)


def _render_filtros_compartidos(filtro_actual="todos"):
    """
    Botones de filtro por tipo con su estado activo. Viven en su propio
    contenedor (`shared-filtros`) porque el callback de filtrado los
    re-escribe completos; el buscador queda FUERA para no perder el
    texto ni el foco al filtrar.
    """

    return [
        html.Span("Filtrar:", className="boveda-filtro-label"),
        *[
            html.Button(
                texto,
                id={"type": "shared-filtro", "index": valor},
                className=(
                    "boveda-filtro-button activo"
                    if valor == filtro_actual
                    else "boveda-filtro-button"
                ),
                n_clicks=0,
            )
            for texto, valor in FILTROS_COMPARTIDOS
        ],
    ]


def compartidos_layout():
    """
    Construye la vista completa: mensaje inline (espejo de toasts),
    tarjetas de archivos y los stores que usan los callbacks.
    """

    rol = obtener_rol_usuario()
    archivos = shared_files.list_shared_files(rol)

    return html.Div(
        className="shared-container",
        children=[
            # Buscador + filtros por tipo. El contenedor de filtros se
            # re-escribe en cada filtrado; el buscador NO (conserva el
            # texto y el foco).
            html.Div(
                className="shared-toolbar boveda-toolbar",
                children=[
                    html.Div(
                        id="shared-filtros",
                        className="boveda-filtros",
                        children=_render_filtros_compartidos("todos"),
                    ),
                    dcc.Input(
                        id="shared-buscar",
                        type="text",
                        placeholder="Buscar por nombre o autor…",
                        debounce=True,
                        className="boveda-buscar",
                    ),
                ],
            ),

            html.Div(id="shared-message", className="shared-message"),

            # Destino del Output del callback de descarga (XLSX
            # reconstruido desde dataframe_json).
            dcc.Download(id="download-shared"),

            html.Div(
                id="shared-files-container",
                className="shared-files-container",
                children=tarjetas_archivos(archivos, rol=rol),
            ),

            # Lista actual (ya filtrada) de archivos: los callbacks la
            # leen para refrescar tarjetas y validar el objetivo sin
            # re-consultar.
            dcc.Store(id="shared-files-store", data=archivos),

            # Tipo activo del filtro (sobrevive al re-render de botones).
            dcc.Store(id="shared-filtro-store", data="todos"),

            # UUID pendiente de confirmación de dos pasos (eliminar).
            dcc.Store(id="shared-confirm-store", data={"pendiente": None}),

            # Modal de vista previa (Ver): gráficas (img) y PDF (iframe)
            # — misma maqueta y CSS que el preview de la Bóveda.
            html.Div(
                id="shared-preview-modal",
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
                                        id="shared-preview-cerrar",
                                        className="modal-boton",
                                        n_clicks=0,
                                    ),
                                ],
                            ),
                            html.Div(id="shared-preview-contenido"),
                        ],
                    ),
                ],
            ),
        ],
    )


def tarjetas_archivos(archivos, rol=None, pendiente=None):
    """
    Construye todas las tarjetas. `pendiente` es el UUID del archivo en
    confirmación de dos pasos: su botón de eliminar se muestra como
    "Confirmar eliminación".
    """

    if not archivos:
        texto = (
            "Aún no hay archivos compartidos visibles para ti."
            if (rol or obtener_rol_usuario()) == "lector"
            else "Aún no hay archivos compartidos."
        )

        return [html.Div(texto, className="shared-empty")]

    return [
        crear_tarjeta_archivo(archivo, rol=rol, pendiente=pendiente)
        for archivo in archivos
    ]


def crear_tarjeta_archivo(archivo, rol=None, pendiente=None):
    """
    Tarjeta de un archivo compartido: nombre, autor, metadatos y las
    acciones permitidas para el rol de la sesión.
    """

    if rol is None:
        rol = obtener_rol_usuario()

    archivo_id = archivo.get("id")
    nombre = archivo.get("nombre_archivo") or "Archivo sin nombre"
    autor = autor_desde_archivo(archivo)

    tipo = archivo.get("tipo") or "archivo"
    filas = archivo.get("filas")
    columnas = archivo.get("columnas")
    fecha = _fecha_legible(archivo.get("fecha_creacion"))
    visible_para_lectores = bool(archivo.get("visible_para_lectores"))

    puede_abrir = (
        tipo == "archivo"
        and "analizador" in VISTAS_PERMITIDAS_POR_ROL.get(rol, frozenset())
    )

    puede_eliminar = puede_eliminar_archivo(
        rol, session.get("user_id"), archivo.get("uploaded_by")
    )

    puede_visibilidad = puede_cambiar_visibilidad(
        rol, session.get("user_id"), archivo.get("uploaded_by")
    )

    # ============================================================
    # CHIPS DE METADATOS
    # ============================================================

    chips = [
        html.Span(
            ETIQUETAS_TIPO.get(tipo, "Elemento"),
            className="shared-chip",
        )
    ]

    if filas is not None:
        chips.append(
            html.Span(f"{filas:,} filas", className="shared-chip")
        )

    if columnas is not None:
        chips.append(
            html.Span(f"{columnas} columnas", className="shared-chip")
        )

    if fecha:
        chips.append(html.Span(fecha, className="shared-chip"))

    if visible_para_lectores:
        chips.append(
            html.Span(
                "Visible para lectores",
                className="shared-chip shared-chip-visible",
            )
        )
    else:
        chips.append(
            html.Span(
                "Oculto para lectores",
                className="shared-chip shared-chip-oculto",
            )
        )

    if not puede_abrir and not puede_eliminar:
        chips.append(
            html.Span("Solo lectura", className="shared-chip shared-chip-lector")
        )

    # ============================================================
    # ACCIONES
    # ============================================================

    acciones = []

    # Ver: TODOS los tipos. Gráficas (img) y PDF (iframe) en el modal
    # de vista previa; los ARCHIVOS muestran una vista de solo lectura
    # (metadatos + tipos de columna + primeras filas) para que el
    # lector pueda consultar el contenido sin descargarlo (Fase 2).
    acciones.append(
        html.Button(
            "👁️ Ver",
            id={"type": "ver-shared-item", "index": archivo_id},
            n_clicks=0,
            className="shared-card-button",
        )
    )

    if puede_abrir:
        acciones.append(
            html.Button(
                "Abrir en analizador",
                id={"type": "open-shared-file", "index": archivo_id},
                n_clicks=0,
                className="shared-card-button",
            )
        )

    # Descargar es para TODOS los roles (la consulta del lector): el
    # XLSX se reconstruye en servidor desde dataframe_json. El servicio
    # vuelve a filtrar la fila por rol antes de entregar nada.
    acciones.append(
        html.Button(
            "⬇️ Descargar",
            id={"type": "download-shared-file", "index": archivo_id},
            n_clicks=0,
            className="shared-card-button",
        )
    )

    # Cambiar la visibilidad SIN borrar y volver a compartir (2026-11-29):
    # dueño o admin+ (services/shared_files.update_shared_visibility lo
    # re-valida contra la BD). Un solo clic: no es destructivo.
    if puede_visibilidad:
        acciones.append(
            html.Button(
                (
                    "🙈 Ocultar a lectores"
                    if visible_para_lectores
                    else "👁️ Mostrar a lectores"
                ),
                id={"type": "toggle-shared-visible", "index": archivo_id},
                n_clicks=0,
                className="shared-card-button",
            )
        )

    if puede_eliminar:
        en_confirmacion = pendiente == archivo_id

        acciones.append(
            html.Button(
                (
                    "Confirmar eliminación"
                    if en_confirmacion
                    else "Eliminar"
                ),
                id={"type": "delete-shared-file", "index": archivo_id},
                n_clicks=0,
                className=(
                    "shared-card-button danger"
                    if en_confirmacion
                    else "shared-card-button"
                ),
            )
        )

    children = [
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
                            f"Compartido por {autor}",
                            className="shared-card-author",
                        ),
                    ],
                ),
            ],
        ),
        html.Div(className="shared-card-chips", children=chips),
    ]

    if acciones:
        children.append(
            html.Div(className="shared-card-actions", children=acciones)
        )

    return html.Div(className="shared-card", children=children)


def _fecha_legible(valor):
    """
    Convierte una fecha ISO ("2026-10-23T01:04:33+00:00") al formato
    dd/mm/yyyy. Si el valor no tiene forma ISO, se muestra tal cual.
    """

    texto = str(valor or "").strip()

    if len(texto) >= 10 and texto[4] == "-" and texto[7] == "-":
        anio, mes, dia = texto[:10].split("-")
        return f"{dia}/{mes}/{anio}"

    return texto
