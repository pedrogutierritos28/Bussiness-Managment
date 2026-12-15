"""
Vista "Reportes" del menú lateral: MAQUETA EDITABLE del reporte PDF.

La vista reproduce el armado del PDF elegido (segregación en secciones
como la plantilla real) con inputs EN SU LUGAR: no es un editor
WYSIWYG — es la misma maqueta con controles editables que guardan al
desenfoque (mismo patrón que título/resumen: n_blur + persistencia en
el store raíz `report-store`).

Plantilla "ejecutivo" (Ejecutivo Dashboard):

    [ Barra de edición FUERA de la hoja:
      ‹ Página N de M ›  ·  ➕ Nueva página  ·  🗑️ Eliminar página
      ·  ⚡ Autocompletar ]

    [ HOJA (reproduce el documento, UNA página a la vez):
        [ Página 1: encabezado, título, metadatos, origen/alcance,
          Introducción y ranuras 1-2 ]
        [ Páginas 2..N: título opcional, "Continuación" y su par de
          ranuras ]
        [ Conclusiones y Acción recomendada: cierran la última página
          CON contenido (la nueva nace vacía) ]
        [ Pie decorativo: empresa · fecha · "Página N de M" ] ]

    Las acciones de cada sección ("↺ automático", "✨ Redactar con IA")
    viven en la cabecera de la sección, no flotando en las esquinas; las
    pistas quedan FUERA del textarea para que no parezcan contenido.

Cada página muestra hasta 2 ranuras. Las páginas se guardan en el
store (`total_ranuras`, `ranuras`, `paginas_extra` y `pagina_actual`):
añadir una página la crea VACÍA y salta a ella; eliminar la actual
conserva el trabajo de las demás. El tope es solo técnico
(`MAX_PAGINAS_REPORTE`), no una regla de producto. En el PDF cada
continuación arranca en hoja nueva y Conclusiones cierra la última.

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
    indice_pagina_cierre,
    normalizar_reporte,
    paginas_de,
)
from config import logger, NOMBRE_EMPRESA, RUTA_LOGO
from services import llm
from services.reporte_plantillas import (
    MAX_PAGINAS_REPORTE,
    RANURAS_EJECUTIVO,
)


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


def _pie_maqueta(pagina=1, total=1) -> html.Div:
    """Pie decorativo: firma corporativa + numeración de la página."""

    return html.Div(
        className="reporte-maqueta-pie",
        children=[
            html.Span(
                f"Documento elaborado por {NOMBRE_EMPRESA}",
                className="reporte-maqueta-empresa-pie",
            ),
            html.Span(
                f"Página {pagina} de {total}",
                className="reporte-maqueta-paginas",
            ),
        ],
    )


def _paginador_paginas(estado) -> html.Div:
    """Paginador: ‹ Página N de M ›.

    Las flechas son icónicas (`title` + `aria-label`) y se deshabilitan
    en los extremos. El contador anuncia los cambios (`aria-live`) sin
    robar el foco. La navegación NO remonta los campos: el callback
    solo cambia la visibilidad de los bloques.
    """

    paginas = paginas_de(estado)
    actual = int(estado.get("pagina_actual") or 1)

    return html.Div(
        className="reporte-paginas",
        children=[
            html.Span("Páginas", className="reporte-paginas-etiqueta"),
            html.Div(
                className="reporte-stepper",
                children=[
                    html.Button(
                        "‹",
                        id="report-prev-page",
                        className="reporte-stepper-boton",
                        title="Página anterior",
                        **{"aria-label": "Página anterior"},
                        n_clicks=0,
                        disabled=actual <= 1,
                    ),
                    html.Span(
                        f"Página {actual} de {paginas}",
                        id="report-pages-label",
                        className="reporte-stepper-contador",
                        **{"aria-live": "polite"},
                    ),
                    html.Button(
                        "›",
                        id="report-next-page",
                        className="reporte-stepper-boton reporte-stepper-sumar",
                        title="Página siguiente",
                        **{"aria-label": "Página siguiente"},
                        n_clicks=0,
                        disabled=actual >= paginas,
                    ),
                ],
            ),
        ],
    )


def _barra_edicion(estado) -> html.Div:
    """Barra de edición FUERA de la hoja: paginador, páginas y autocompletar.

    La hoja blanca solo reproduce el documento; estos controles no se
    imprimen en el PDF y por eso no viven dentro de la maqueta.
    """

    paginas = paginas_de(estado)
    actual = int(estado.get("pagina_actual") or 1)

    return html.Div(
        className="reporte-barra",
        children=[
            html.Div(
                className="reporte-barra-fila",
                children=[
                    _paginador_paginas(estado),
                    html.Div(
                        className="reporte-barra-acciones",
                        children=[
                            html.Button(
                                "➕ Nueva página",
                                id="report-add-page",
                                className="export-button reporte-boton-neutro",
                                title="Añade una página y salta a ella",
                                n_clicks=0,
                                disabled=paginas >= MAX_PAGINAS_REPORTE,
                            ),
                            html.Button(
                                "🗑️ Eliminar página",
                                id="report-remove-page",
                                className=(
                                    "export-button reporte-boton-eliminar"
                                ),
                                title=(
                                    "Elimina la página actual y conserva "
                                    "sus gráficas y textos"
                                ),
                                n_clicks=0,
                                disabled=actual <= 1,
                            ),
                            html.Button(
                                "⚡ Autocompletar",
                                id="report-autofill",
                                className="export-button reporte-boton-neutro",
                                title=(
                                    "Rellena las ranuras visibles con tus "
                                    "últimas gráficas de la Bóveda."
                                ),
                                n_clicks=0,
                            ),
                        ],
                    ),
                ],
            ),
            html.Small(
                "Cada página muestra hasta 2 gráficas. Las páginas que "
                "añadas conservan su trabajo y Conclusiones cierra la "
                "última que tenga gráficas o texto.",
                className="reporte-nota-paginas",
            ),
        ],
    )


def _seccion_texto(
    id_campo,
    etiqueta,
    valor,
    placeholder,
    pista=None,
    acciones=None,
    filas=3,
    cierre=False,
) -> html.Div:
    """Sección de texto de la hoja: listón corto + etiqueta + campo.

    Las acciones ("↺ automático", "✨ Redactar con IA") viven en la
    cabecera, alineadas a la derecha: ya no flotan en las esquinas del
    cuadro. La pista queda FUERA del textarea para que no parezca
    contenido del reporte. `cierre` cambia el listón a gris (la Acción
    recomendada es el cierre, no un hallazgo).
    """

    return html.Div(
        className=(
            "reporte-seccion reporte-seccion-cierre"
            if cierre
            else "reporte-seccion"
        ),
        children=[
            html.Div(
                className="reporte-seccion-cabecera",
                children=[
                    html.Div(
                        className="reporte-seccion-titulo",
                        children=[
                            html.Span(
                                className="reporte-seccion-liston",
                                **{"aria-hidden": "true"},
                            ),
                            etiqueta,
                        ],
                    ),
                    html.Div(
                        className="reporte-seccion-acciones",
                        children=acciones or [],
                    ),
                ],
            ),
            dcc.Textarea(
                id=id_campo,
                value=valor,
                rows=filas,
                placeholder=placeholder,
                className="reporte-seccion-campo",
                n_blur=0,
            ),
            html.Small(pista, className="reporte-seccion-pista")
            if pista
            else None,
        ],
    )


def _encabezado_pagina_extra(estado, indice) -> html.Div:
    """
    Título y texto de continuación de una página extra.

    La página nace VACÍA (sin títulos fijos, 2026-12-05) y su caja de
    texto es una CONTINUACIÓN del reporte, no una nueva introducción.
    """

    pagina = estado["paginas_extra"][indice]

    # Acciones de la página de continuación: hoy solo la IA (prototipo
    # 2026-12-07). El botón SOLO nace si la llave del LLM está
    # configurada; sin ella la página es idéntica a siempre.
    acciones = []

    if llm.disponible():
        acciones.append(
            html.Button(
                "✨ Redactar con IA",
                id={"type": "report-page-ia", "index": indice},
                className="reporte-boton-ia",
                title=(
                    "Redacta esta página con voz de director a partir "
                    "de sus gráficas"
                ),
                n_clicks=0,
            )
        )

    return html.Div(
        className="reporte-pagina-encabezado",
        children=[
            html.Div(
                f"Página {indice + 2}",
                className="reporte-pagina-etiqueta",
            ),
            dcc.Input(
                id={"type": "report-page-title", "index": indice},
                type="text",
                value=pagina["titulo"],
                placeholder="Título de la página (opcional)…",
                className="reporte-pagina-titulo",
                n_blur=0,
            ),
            html.Div(
                className="reporte-pagina-rotulo",
                children=[
                    html.Span(
                        "Continuación",
                        className="reporte-pagina-campo-etiqueta",
                    ),
                    html.Div(
                        className="reporte-seccion-acciones",
                        children=acciones,
                    ),
                ],
            ),
            dcc.Textarea(
                id={"type": "report-page-comment", "index": indice},
                value=pagina["texto"],
                placeholder="Continúa aquí el reporte…",
                rows=2,
                className="reporte-pagina-comentario",
                n_blur=0,
            ),
        ],
    )


def _acciones_intro() -> list:
    """Acciones de la cabecera de Introducción ("↺ automático" e IA)."""

    acciones = [
        html.Button(
            "↺ automático",
            id="report-auto-intro",
            className="reporte-boton-auto",
            title="Propone la introducción con reglas a partir de tus gráficas",
            n_clicks=0,
        ),
    ]

    # El botón de IA (prototipo 2026-11-10) se monta SIEMPRE y solo se
    # oculta sin llave (display: none). NUNCA dejar de montarlo: es un
    # Input FIJO de `gestionar_reporte` y, si falta UNO solo de sus
    # Inputs fijos mientras el resto sigue en pantalla, Dash lanza
    # ReferenceError y NO ejecuta el callback completo. Así se cayó la
    # vista Reportes en la web (15-dic-2026: Render sin
    # LLM_NVIDIA_API_KEY): asignar, autocompletar, "↺ automático" y
    # "Vaciar" dejaron de responder aunque la paginación seguía viva.
    # Lo blinda tests/test_callback_layouts.py.
    if llm.disponible():
        estilo_ia = None
    else:
        estilo_ia = {"display": "none"}

    acciones.append(
        html.Button(
            "✨ Redactar con IA",
            id="report-auto-ia",
            className="reporte-boton-ia",
            title="Redacta introducción y conclusiones con voz de director",
            n_clicks=0,
            style=estilo_ia,
        )
    )

    return acciones


def _titulo_y_contexto(estado, linea_origen, alcance) -> html.Div:
    """Título, metadatos y contexto (origen/alcance) de la página 1."""

    return html.Div(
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
            html.Div(
                className="reporte-meta",
                children=[
                    html.Div(
                        className="reporte-meta-campo",
                        children=[
                            html.Span(
                                "Preparado para",
                                className="reporte-meta-etiqueta",
                            ),
                            dcc.Input(
                                id="report-para-input",
                                type="text",
                                value=estado["preparado_para"],
                                placeholder="Cliente o área…",
                                className="reporte-meta-input",
                                n_blur=0,
                            ),
                        ],
                    ),
                    html.Span(
                        "·", className="reporte-meta-separador"
                    ),
                    html.Div(
                        className="reporte-meta-campo",
                        children=[
                            html.Span(
                                "Periodo",
                                className="reporte-meta-etiqueta",
                            ),
                            dcc.Input(
                                id="report-periodo-input",
                                type="text",
                                value=estado["periodo"],
                                placeholder="Ene–Dic 2026…",
                                className="reporte-meta-input",
                                n_blur=0,
                            ),
                        ],
                    ),
                ],
            ),
            html.Div(
                className="reporte-contexto",
                children=[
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
                        style={"display": "none"}
                        if not alcance
                        else None,
                    ),
                ],
            ),
        ],
    )


def _seccion_cierre(estado) -> list:
    """Conclusiones + Acción recomendada: cierre de la ÚLTIMA página."""

    return [
        _seccion_texto(
            "report-conclusiones-input",
            "Conclusiones",
            estado["texto_conclusiones"],
            "Escribe las conclusiones…",
            "«↺ automático» resume los comentarios de las "
            "gráficas asignadas.",
            [
                html.Button(
                    "↺ automático",
                    id="report-auto-conclusiones",
                    className="reporte-boton-auto",
                    title=(
                        "Resume los comentarios de tus gráficas "
                        "asignadas"
                    ),
                    n_clicks=0,
                )
            ],
            filas=4,
        ),
        # Acción recomendada: cierre accionable separado de los
        # hallazgos (listón gris, no rojo).
        _seccion_texto(
            "report-accion-input",
            "Acción recomendada",
            estado["accion_recomendada"],
            "¿Qué debe hacer el lector con estos hallazgos? "
            "(opcional)",
            None,
            None,
            filas=2,
            cierre=True,
        ),
    ]


def _bloque_pagina(
    estado, indice, tarjetas, acciones_intro, linea_origen, alcance
) -> html.Div:
    """Una página completa de la hoja (solo una se ve a la vez).

    La página 1 trae encabezado, título, metadatos, Introducción y sus
    dos primeras ranuras. Las continuaciones traen su título opcional,
    el texto "Continuación" y su par de ranuras. La página CIERRE (la
    última con gráficas o texto) aloja Conclusiones y Acción
    recomendada, igual que el PDF: una página recién añadida nace en
    blanco y el cierre salta a ella cuando recibe contenido.
    """

    paginas = paginas_de(estado)
    hijos = []

    if indice == 0:
        hijos.append(_encabezado_maqueta())
        hijos.append(_titulo_y_contexto(estado, linea_origen, alcance))
        hijos.append(
            _seccion_texto(
                "report-intro-input",
                "Introducción",
                estado["texto_intro"],
                "Escribe la introducción del reporte…",
                "«↺ automático» propone un texto con reglas; "
                "puedes editarlo.",
                acciones_intro,
                filas=3,
            )
        )
    else:
        hijos.append(_encabezado_pagina_extra(estado, indice - 1))

    inicio = indice * RANURAS_EJECUTIVO
    hijos.append(
        html.Div(
            className="reporte-ranuras",
            children=tarjetas[inicio:inicio + RANURAS_EJECUTIVO],
        )
    )

    if indice == indice_pagina_cierre(estado):
        hijos.extend(_seccion_cierre(estado))

    hijos.append(_pie_maqueta(indice + 1, paginas))

    return html.Div(
        id={"type": "report-page-block", "index": indice},
        className="reporte-pagina-bloque",
        style={
            "display": "flex"
            if indice + 1 == int(estado.get("pagina_actual") or 1)
            else "none"
        },
        children=hijos,
    )


def bloques_paginas(estado, graficas=None) -> list:
    """Bloques de TODAS las páginas, con solo la actual visible.

    Lo usan el render inicial (reportes_layout) y los callbacks que
    reconstruyen la hoja al añadir/eliminar una página o al vaciar el
    reporte: un solo camino para que no puedan divergir.
    """

    tarjetas = construir_ranuras(estado, graficas)
    linea_origen = _linea_origen(estado, graficas)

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
    acciones_intro = _acciones_intro()

    return [
        _bloque_pagina(
            estado, indice, tarjetas, acciones_intro, linea_origen, alcance
        )
        for indice in range(paginas_de(estado))
    ]


def _panel_ejecutivo(estado, graficas) -> html.Div:
    """Maqueta editable de la plantilla Ejecutivo Dashboard.

    La barra de edición (paginador + páginas + autocompletar) vive
    FUERA de `.reporte-maqueta`: la hoja blanca solo reproduce el
    documento. El id del panel y su `style` siguen siendo los mismos.
    """

    return html.Div(
        id="report-panel-ejecutivo",
        className="reporte-panel",
        style={"display": "block"}
        if estado["plantilla"] == "ejecutivo"
        else {"display": "none"},
        children=[
            _barra_edicion(estado),

            # ---- La HOJA: solo el documento que se imprime en el PDF.
            #      Un único bloque visible a la vez. ----
            html.Div(
                className="reporte-maqueta",
                children=[
                    html.Div(
                        id="report-paginas-container",
                        className="reporte-paginas-contenedor",
                        children=bloques_paginas(estado, graficas),
                    ),
                ],
            ),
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
