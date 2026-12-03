"""
Vista "Reportes" del menú lateral: MAQUETA EDITABLE del reporte PDF.

La vista reproduce el armado del PDF elegido (segregación en secciones
como la plantilla real) con inputs EN SU LUGAR: no es un editor
WYSIWYG — es la misma maqueta con controles editables que guardan al
desenfoque (mismo patrón que título/resumen: n_blur + persistencia en
el store raíz `report-store`).

Plantilla "ejecutivo" (Ejecutivo Dashboard):

    [Encabezado decorativo: logo · empresa · fecha]
    [ Páginas del reporte: ➕ Añadir / ➖ Quitar última ]
    [ ⚡ Autocompletar con gráficas recientes ]
    [ Título del reporte (input) ]
    [ Preparado para (input) + Periodo analizado (input) ]
    [ Línea de origen + línea de "Alcance: …" ]
    [ Introducción (textarea) + botón "↺ automático" ]
    [ Ranura 1 | Ranura 2 ]   <- dropdown + "Lectura clave"
    [ Página 2: título + comentario + ranuras 3-4 ]
    [ Página 3: título + comentario + ranuras 5-6 ]
    [ Conclusiones (textarea) + botón "↺ automático" ]
    [ Acción recomendada (textarea) ]
    [ Pie decorativo: empresa · fecha · página ]

Siempre se pintan 6 ranuras (`RANURAS_TOPE`) repartidas en tres
páginas de dos: las que quedan fuera se OCULTAN (bloques extra display
none) sin perder sus asignaciones del store — quitar una página y
volver a añadirla no borra trabajo. Cada página de continuación
arranca en hoja nueva en el PDF con su título y su comentario.

Plantilla "lista": herencia del reporte anterior (lista de gráficas +
resumen); SIN vía de entrada para reportes nuevos, solo visible en el
selector si el store ya trae esa plantilla (legacy descargable). Los
datos de las ranuras NO guardan imágenes: solo ids de
Bóveda, y la descarga re-lee la Bóveda en el servidor.

Este módulo es de PRESENTACIÓN pura; los callbacks viven en
callbacks/report.py. El título de la vista ("Reportes") lo aporta
INFO_VISTAS (components/shell.py).
"""

from dash import dcc, html

from components.report import (
    PLANTILLAS,
    componer_alcance,
    construir_lista_reporte,
    construir_ranuras,
    estilos_ranuras_extra,
    normalizar_reporte,
)
from config import logger, NOMBRE_EMPRESA, RUTA_LOGO
from services import llm
from services.reporte_plantillas import CANTIDADES_RANURAS, RANURAS_EJECUTIVO


def _logo_maqueta():
    """Logo del encabezado decorativo (si no existe, solo el nombre)."""

    try:
        if RUTA_LOGO.exists():
            return html.Img(
                src="/assets/logo.png",
                className="reporte-maqueta-logo",
            )
    except OSError:
        logger.warning("No se pudo leer el logo de la maqueta: %s", RUTA_LOGO)

    return html.Span("", className="reporte-maqueta-logo")


def _encabezado_maqueta() -> html.Div:
    """
    Encabezado DECORATIVO de la maqueta (logo + empresa + fecha): es lo
    que la plantilla estampa fijo en el PDF, así que aquí no es editable.
    """

    return html.Div(
        className="reporte-maqueta-encabezado",
        children=[
            _logo_maqueta(),
            html.Span(NOMBRE_EMPRESA, className="reporte-maqueta-empresa"),
            html.Span(
                "Cada PDF estampa la fecha del día de la descarga.",
                className="reporte-maqueta-fecha",
            ),
        ],
    )


def _linea_origen(estado, graficas) -> str:
    """
    Texto de la línea de origen ("Elaborado a partir del archivo …"),
    calculado de los payloads de las gráficas ASIGNADAS (los mismos
    datos que la descarga re-lee de la Bóveda). Sin asignaciones, "".
    """

    presentes = {
        g.get("id"): (g.get("payload") or {})
        for g in (graficas or [])
        if isinstance(g, dict) and g.get("id")
    }

    archivos = []

    for id_grafica in estado["ranuras"]:
        if not id_grafica:
            continue

        origen = str((presentes.get(id_grafica) or {}).get("archivo")
                     or "").replace("\\", "/").rsplit("/", 1)[-1]
        origen = origen.removesuffix(".png").removesuffix(".PNG").strip()

        if origen and origen not in archivos:
            archivos.append(origen)

    if not archivos:
        return ""

    if len(archivos) == 1:
        return f'Elaborado a partir del archivo "{archivos[0]}"'

    if len(archivos) == 2:
        lista = f'"{archivos[0]}" y "{archivos[1]}"'
    else:
        inicio = ", ".join(f'"{a}"' for a in archivos[:-1])
        lista = f'{inicio} y "{archivos[-1]}"'

    return f"Elaborado a partir de los archivos {lista}"


def _pie_maqueta() -> html.Div:
    """Pie decorativo: firma corporativa + numeración de páginas."""

    return html.Div(
        className="reporte-maqueta-pie",
        children=[
            html.Span(
                f"Documento elaborado por {NOMBRE_EMPRESA}",
                className="reporte-maqueta-empresa-pie",
            ),
            html.Span("Página 1 de N", className="reporte-maqueta-paginas"),
        ],
    )


def _eleccion_ranuras(estado) -> html.Div:
    """Controles de páginas: cada una ofrece dos ranuras (1 o 2 usables).

    Internamente se conserva `total_ranuras` (2/4/6), así no hay
    migración: añadir/quitar solo cambia ese conteo y ocultar una página
    no destruye gráficas ni textos.
    """

    total = estado["total_ranuras"]
    paginas = total // RANURAS_EJECUTIVO

    return html.Div(
        className="reporte-controles-ranuras",
        children=[
            html.Label(
                f"{paginas} {'página' if paginas == 1 else 'páginas'} "
                "del reporte",
                id="report-pages-label",
                className="control-label",
            ),
            html.Button(
                "➕ Añadir página",
                id="report-add-page",
                className="export-button",
                n_clicks=0,
                disabled=total >= max(CANTIDADES_RANURAS),
            ),
            html.Button(
                "➖ Quitar última página",
                id="report-remove-page",
                className="export-button",
                n_clicks=0,
                disabled=total <= RANURAS_EJECUTIVO,
            ),
            html.Small(
                "2 espacios por página; puedes usar solo uno. Quitar "
                "una página conserva sus gráficas y textos.",
                className="field-hint",
            ),
        ],
    )


def _encabezado_pagina_extra(estado, indice) -> html.Div:
    """Título y comentario editable de una página de continuación."""

    pagina = estado["paginas_extra"][indice]

    return html.Div(
        className="reporte-pagina-encabezado",
        children=[
            html.Div(
                f"Página {indice + 2} · Continuación",
                className="reporte-pagina-etiqueta",
            ),
            dcc.Input(
                id={"type": "report-page-title", "index": indice},
                type="text",
                value=pagina["titulo"],
                placeholder="Título de la página…",
                className="reporte-pagina-titulo",
                n_blur=0,
            ),
            dcc.Textarea(
                id={"type": "report-page-comment", "index": indice},
                value=pagina["texto"],
                placeholder=(
                    "Comentario o explicación de esta página (opcional)…"
                ),
                rows=2,
                className="reporte-pagina-comentario",
                n_blur=0,
            ),
        ],
    )


def _panel_ejecutivo(estado, graficas) -> html.Div:
    """Maqueta editable de la plantilla Ejecutivo Dashboard."""

    linea_origen = _linea_origen(estado, graficas)
    tarjetas = construir_ranuras(estado, graficas)
    estilos_extra = estilos_ranuras_extra(estado["total_ranuras"])

    por_id = {
        grafica.get("id"): grafica
        for grafica in (graficas or [])
        if isinstance(grafica, dict) and grafica.get("id")
    }
    items_visibles = [
        por_id.get(item_id)
        for item_id in estado["ranuras"][:estado["total_ranuras"]]
    ]
    alcance = componer_alcance(estado, items_visibles)

    return html.Div(
        id="report-panel-ejecutivo",
        className="reporte-maqueta",
        style={"display": "block"}
        if estado["plantilla"] == "ejecutivo"
        else {"display": "none"},
        children=[
            _encabezado_maqueta(),

            # ---- ¿Cuántas gráficas trae el reporte? ----
            _eleccion_ranuras(estado),

            # Atajo para el flujo recurrente: toma las gráficas más
            # recientes de la Bóveda (ya ordenadas por el servicio) y
            # rellena SOLO las ranuras visibles. Todo queda editable.
            html.Div(
                className="reporte-autocompletar",
                children=[
                    html.Button(
                        "⚡ Autocompletar con gráficas recientes",
                        id="report-autofill",
                        className="export-button",
                        n_clicks=0,
                    ),
                    html.Small(
                        "Rellena las ranuras visibles con tus últimas "
                        "gráficas; puedes cambiar cualquier elección "
                        "después.",
                        className="field-hint",
                    ),
                ],
            ),

            # ---- Título + línea roja (input editable) + destinatario
            #      y línea de origen (la maqueta reproduce lo que el
            #      PDF estampa bajo el título) ----
            html.Div(
                className="reporte-maqueta-titulo-zona",
                children=[
                    dcc.Input(
                        id="report-title",
                        type="text",
                        value=estado["titulo"],
                        placeholder="Título del reporte",
                        className="reporte-input-titulo",
                        n_blur=0,
                    ),
                    dcc.Input(
                        id="report-para-input",
                        type="text",
                        value=estado["preparado_para"],
                        placeholder="Preparado para (cliente)…",
                        className="reporte-input-para",
                        n_blur=0,
                    ),
                    dcc.Input(
                        id="report-periodo-input",
                        type="text",
                        value=estado["periodo"],
                        placeholder="Periodo analizado (opcional)…",
                        className="reporte-input-periodo",
                        n_blur=0,
                    ),
                    html.Div(
                        linea_origen,
                        className="reporte-maqueta-origen",
                        style={"display": "none"}
                        if not linea_origen
                        else None,
                    ),
                    html.Div(
                        alcance,
                        id="report-alcance",
                        className="reporte-maqueta-alcance",
                        style={"display": "none"} if not alcance else None,
                    ),
                ],
            ),

            # ---- Introducción (caja con listón rojo, textarea) ----
            html.Div(
                className="reporte-caja reporte-caja-intro",
                children=[
                    html.Div(
                        "Introducción",
                        className="reporte-caja-etiqueta",
                    ),
                    dcc.Textarea(
                        id="report-intro-input",
                        value=estado["texto_intro"],
                        rows=3,
                        placeholder=(
                            "Pulsa «↺ automático» para proponer un texto "
                            "o escríbelo tú mismo."
                        ),
                        className="reporte-textarea",
                        n_blur=0,
                    ),
                    html.Button(
                        "↺ automático",
                        id="report-auto-intro",
                        className="reporte-boton-auto",
                        n_clicks=0,
                    ),
                    # El botón de IA (prototipo 2026-11-10) SOLO nace
                    # si la llave LLM está configurada: sin ella la
                    # vista es idéntica a siempre (comportamiento por
                    # defecto, no una ausencia bloqueada).
                    *(
                        [
                            html.Button(
                                "✨ Redactar con IA",
                                id="report-auto-ia",
                                className="reporte-boton-ia",
                                n_clicks=0,
                            )
                        ]
                        if llm.disponible()
                        else []
                    ),
                ],
            ),

            # ---- Ranuras de gráficas (desde la Bóveda) ----
            # La página 1 siempre muestra 2; los pares extra (3-4 y 5-6)
            # son bloques con id de patrón cuyo display escribe el
            # callback según la cantidad elegida (2 oculta ambos,
            # 4 muestra el primero, 6 ambos): única via nueva de salida.
            html.Div(
                className="reporte-ranuras",
                children=[
                    *tarjetas[:RANURAS_EJECUTIVO],
                    html.Div(
                        id={"type": "report-ranuras-extra", "index": 0},
                        className="reporte-ranuras reporte-pagina-extra",
                        style=estilos_extra[0],
                        children=[
                            _encabezado_pagina_extra(estado, 0),
                            *tarjetas[
                                RANURAS_EJECUTIVO:RANURAS_EJECUTIVO * 2
                            ],
                        ],
                    ),
                    html.Div(
                        id={"type": "report-ranuras-extra", "index": 1},
                        className="reporte-ranuras reporte-pagina-extra",
                        style=estilos_extra[1],
                        children=[
                            _encabezado_pagina_extra(estado, 1),
                            *tarjetas[RANURAS_EJECUTIVO * 2:],
                        ],
                    ),
                ],
            ),

            # ---- Conclusiones ----
            html.Div(
                className="reporte-caja reporte-caja-conclusiones",
                children=[
                    html.Div(
                        "Conclusiones",
                        className="reporte-caja-etiqueta",
                    ),
                    dcc.Textarea(
                        id="report-conclusiones-input",
                        value=estado["texto_conclusiones"],
                        rows=5,
                        placeholder=(
                            "Pulsa «↺ automático» para proponer un texto "
                            "a partir de los comentarios de tus gráficas."
                        ),
                        className="reporte-textarea",
                        n_blur=0,
                    ),
                    html.Button(
                        "↺ automático",
                        id="report-auto-conclusiones",
                        className="reporte-boton-auto",
                        n_clicks=0,
                    ),
                ],
            ),

            # ---- Acción recomendada: el cierre accionable del reporte,
            #      separado de los hallazgos (2026-12-01) ----
            html.Div(
                className="reporte-caja reporte-caja-accion",
                children=[
                    html.Div(
                        "Acción recomendada",
                        className="reporte-caja-etiqueta",
                    ),
                    dcc.Textarea(
                        id="report-accion-input",
                        value=estado["accion_recomendada"],
                        rows=3,
                        placeholder=(
                            "¿Qué debe hacer el lector con estos "
                            "hallazgos? (opcional)"
                        ),
                        className="reporte-textarea",
                        n_blur=0,
                    ),
                ],
            ),

            _pie_maqueta(),
        ],
    )


def _panel_lista(estado, report_data, user_id) -> html.Div:
    """Panel de la plantilla "lista" (herencia del reporte anterior)."""

    return html.Div(
        id="report-panel-lista",
        className="report-section",
        style={"display": "block"}
        if estado["plantilla"] == "lista"
        else {"display": "none"},
        children=[
            html.Div(
                className="report-controls",
                children=[
                    html.Div(
                        className="control-group",
                        children=[
                            html.Label(
                                "Título del reporte",
                                className="control-label",
                                htmlFor="report-title-lista",
                            ),
                            dcc.Input(
                                id="report-title-lista",
                                type="text",
                                value=estado["titulo"],
                                placeholder="Reporte de análisis",
                                className="report-input",
                                n_blur=0,
                            ),
                        ],
                    ),
                    html.Div(
                        className="control-group",
                        children=[
                            html.Label(
                                "Resumen",
                                className="control-label",
                                htmlFor="report-summary-input",
                            ),
                            dcc.Textarea(
                                id="report-summary-input",
                                value=estado["resumen"],
                                rows=7,
                                className="report-textarea",
                                n_blur=0,
                            ),
                        ],
                    ),
                ],
            ),
            html.Div(
                id="report-items",
                className="report-items",
                children=construir_lista_reporte(report_data, user_id),
            ),
        ],
    )


def _selector_plantilla(estado) -> html.Div:
    """
    Dropdown para elegir la plantilla del reporte.

    La plantilla "lista" NO se oferta para reportes nuevos (2026-11-10):
    su vía de entrada murió con "Agregar al reporte" y una plantilla
    sin vía de entrada es un callejón sin salida en la UI. SOLO aparece
    si el store ya trae esa plantilla (stores viejos: la descarga
    legada sigue funcionando con su motor de paginación intacto).
    """

    opciones = [
        {"label": etiqueta, "value": clave}
        for clave, etiqueta in PLANTILLAS.items()
        if clave != "lista" or estado["plantilla"] == "lista"
    ]

    return html.Div(
        className="control-group reporte-selector",
        children=[
            html.Label(
                "Plantilla del PDF",
                className="control-label",
                htmlFor="report-plantilla",
            ),
            dcc.Dropdown(
                id="report-plantilla",
                options=opciones,
                value=estado["plantilla"],
                clearable=False,
                className="reporte-dropdown",
            ),
        ],
    )


def reportes_layout(report_data=None, user_id=None, graficas=None) -> html.Div:
    """
    Vista completa. `report_data` es el contenido actual de
    `report-store` (State de la navegación: nace pintado sin roundtrip
    extra). `graficas` es el listado de gráficas de la Bóveda del
    usuario (con datos_base64) para las opciones/miniaturas de ranuras.
    """

    estado = normalizar_reporte(report_data, user_id)

    return html.Div(
        className="reportes-container",
        children=[
            html.Section(
                id="report-section",
                className="report-section",
                children=[
                    html.P(
                        "Elige la plantilla, asigna las gráficas desde tu "
                        "Bóveda y edita los textos en su lugar: lo que ves "
                        "aquí es el armado del PDF. La descarga revalida "
                        "las gráficas contra la Bóveda en el servidor.",
                        className="section-description",
                    ),
                    _selector_plantilla(estado),
                    _panel_ejecutivo(estado, graficas),
                    _panel_lista(estado, report_data, user_id),
                    html.Div(
                        className="report-actions",
                        children=[
                            html.Div(
                                className="reporte-nombre-descarga",
                                children=[
                                    html.Label(
                                        "Nombre del archivo",
                                        className="control-label",
                                        htmlFor="report-nombre-input",
                                    ),
                                    dcc.Input(
                                        id="report-nombre-input",
                                        type="text",
                                        value=estado["nombre_descarga"],
                                        placeholder=(
                                            "reporte_"
                                            + (estado.get("archivo") or "datos")
                                        ),
                                        className="control-input",
                                        debounce=False,
                                    ),
                                    html.Small(
                                        "Nombre .pdf con el que se descarga "
                                        "(y se guarda en tu Bóveda). El "
                                        "sufijo .pdf se añade solo.",
                                        className="field-hint",
                                    ),
                                ],
                            ),
                            html.Button(
                                "🗑️ Vaciar reporte",
                                id="clear-report",
                                className="export-button",
                                n_clicks=0,
                            ),
                            html.Button(
                                "⬇️ Descargar PDF",
                                id="download-pdf-button",
                                className="export-button primario",
                                n_clicks=0,
                            ),
                        ],
                    ),
                    html.Div(id="report-message", className="chart-message"),
                ],
            ),
            dcc.Download(id="download-pdf"),
        ],
    )
