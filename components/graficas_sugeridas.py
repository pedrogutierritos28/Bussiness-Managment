"""
Tarjetas de "Gráficas sugeridas" para la pestaña Gráficas (2026-12-07).

Cada tarjeta es un `html.Button` de id de patrón
{"type": "grafica-sugerida", "index"}: lo consume
callbacks/sugerencias.py. La PRIMERA se dibuja sola al cargar el archivo
("híbrido"); las demás cambian la gráfica con un clic.

Solo presentación: las reglas de qué sugerir viven en
services/sugerencias_graficas.py (misma fuente que usa el callback para
resolver el índice clicado).
"""

from dash import html

from services.sugerencias_graficas import sugerir_graficas


def bloque_sugerencias(analysis):
    """
    Bloque completo de sugerencias o lista vacía si no hay nada que
    proponer (vista sin archivo, texto libre, etc.).
    """

    sugerencias = sugerir_graficas(analysis)

    if not sugerencias:
        return []

    tarjetas = []

    for indice, sugerencia in enumerate(sugerencias):
        es_principal = indice == 0

        tarjetas.append(
            html.Button(
                [
                    html.Span(
                        sugerencia.get("icono") or "📊",
                        className="suggestion-icon",
                        **{"aria-hidden": "true"},
                    ),
                    html.Div(
                        [
                            html.Span(
                                sugerencia["titulo"],
                                className="suggestion-title",
                            ),
                            html.Span(
                                sugerencia["descripcion"],
                                className="suggestion-description",
                            ),
                            html.Span(
                                (
                                    "Ver gráfica →"
                                    if es_principal
                                    else "Cambiar a esta →"
                                ),
                                className="suggestion-action",
                            ),
                        ],
                        className="suggestion-body",
                    ),
                ],
                id={"type": "grafica-sugerida", "index": indice},
                className=(
                    "suggestion-card principal"
                    if es_principal
                    else "suggestion-card"
                ),
                type="button",
                n_clicks=0,
                title=(
                    "Esta gráfica ya se dibujó; puedes volver a verla"
                    if es_principal
                    else f"Ver «{sugerencia['titulo']}»"
                ),
            )
        )

    return html.Section(
        className="suggestions-section",
        children=[
            html.Div(
                [
                    html.H2(
                        "Sugerencias para tu archivo",
                        className="section-title",
                    ),
                    html.P(
                        "Elegidas según los tipos de dato. Un clic para "
                        "cambiarlas.",
                    ),
                ],
                className="suggestions-heading",
            ),
            html.Div(tarjetas, className="suggestions-grid"),
        ],
    )
