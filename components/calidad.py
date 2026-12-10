"""
Pestaña "Calidad" del analizador (2026-12-07).

Presentación pura del informe que calcula services/calidad_datos.py y
que viaja dentro de `analysis-store` (ExcelAnalyzer.analyze lo guarda en
`result["calidad"]`). La pestaña SEÑALA, no edita: la app nunca toca el
Excel original; dice qué conviene corregir en el archivo y volver a
subirlo.

Degradación: un análisis viejo (guardado antes de esta versión) no trae
el bloque `calidad`; en ese caso se recalcula el subconjunto que sale de
`quality_summary` y `column_info` con `desde_analisis`, sin DataFrame.
"""

from dash import html

from services import calidad_datos

ICONOS_SEVERIDAD = {
    "alta": "🔴",
    "media": "🟠",
    "baja": "🔵",
}

ETIQUETAS_SEVERIDAD = {
    "alta": "Revisar ya",
    "media": "Conviene revisar",
    "baja": "Nota",
}


def _chip(etiqueta, valor):
    return html.Div(
        [
            html.Span(valor, className="calidad-chip-valor"),
            html.Span(etiqueta, className="calidad-chip-etiqueta"),
        ],
        className="calidad-chip",
    )


def _fila_completitud(columna):
    pct = float(columna.get("pct_lleno") or 0)

    return html.Div(
        [
            html.Div(
                [
                    html.Span(
                        columna.get("nombre") or "—",
                        className="calidad-columna-nombre",
                    ),
                    html.Span(
                        f"{pct:.0f}% lleno · {int(columna.get('vacios') or 0):,} vacíos",
                        className="calidad-columna-detalle",
                    ),
                ],
                className="calidad-columna-texto",
            ),
            html.Div(
                html.Div(
                    className=(
                        "calidad-barra-relleno "
                        f"calidad-barra-{columna.get('estado') or 'baja'}"
                    ),
                    style={"width": f"{max(pct, 2):.0f}%"},
                ),
                className="calidad-barra",
                **{"aria-hidden": "true"},
            ),
        ],
        className="calidad-fila",
    )


def _tarjeta_hallazgo(hallazgo):
    severidad = hallazgo.get("severidad") or "media"

    return html.Div(
        [
            html.Span(
                ICONOS_SEVERIDAD.get(severidad, "🟠"),
                className="calidad-hallazgo-icono",
                **{"aria-hidden": "true"},
            ),
            html.Div(
                [
                    html.Div(
                        [
                            html.Span(
                                hallazgo.get("titulo") or "Hallazgo",
                                className="calidad-hallazgo-titulo",
                            ),
                            html.Span(
                                ETIQUETAS_SEVERIDAD.get(severidad, ""),
                                className=(
                                    "calidad-hallazgo-chip "
                                    f"calidad-sev-{severidad}"
                                ),
                            ),
                        ],
                        className="calidad-hallazgo-cabecera",
                    ),
                    html.P(
                        hallazgo.get("detalle") or "",
                        className="calidad-hallazgo-detalle",
                    ),
                ],
                className="calidad-hallazgo-cuerpo",
            ),
        ],
        className=f"calidad-hallazgo calidad-sev-{severidad}",
    )


def bloque_calidad(analysis):
    """
    Contenido completo de la pestaña Calidad. Lista vacía sin análisis
    (la vista sin archivo no muestra la barra de pestañas).
    """

    if not analysis:
        return []

    informe = analysis.get("calidad") or calidad_datos.desde_analisis(analysis)

    color = informe.get("semaforo") or "rojo"
    puntaje = float(informe.get("puntaje") or 0)
    hallazgos = informe.get("hallazgos") or []
    columnas = informe.get("columnas") or []

    hallazgos_ui = (
        [
            _tarjeta_hallazgo(hallazgo)
            for hallazgo in hallazgos
        ]
        if hallazgos
        else [
            html.Div(
                "✓ No encontramos problemas de captura en este archivo.",
                className="success-message",
            )
        ]
    )

    return html.Div(
        className="calidad-wrap",
        children=[
            # ------------------------------------------------
            # SEMÁFORO GLOBAL
            # ------------------------------------------------
            html.Section(
                className="calidad-resumen-section",
                children=[
                    html.Div(
                        [
                            html.Span(
                                f"{puntaje:.0f}%",
                                className="calidad-puntaje",
                            ),
                            html.Span(
                                "completitud",
                                className="calidad-puntaje-etiqueta",
                            ),
                        ],
                        className=f"calidad-semaforo calidad-{color}",
                    ),
                    html.Div(
                        [
                            html.H2(
                                "¿Puedo confiar en estos datos?",
                                className="section-title",
                            ),
                            html.P(
                                informe.get("resumen") or "",
                                className="calidad-resumen-texto",
                            ),
                            html.Div(
                                [
                                    _chip(
                                        "registros",
                                        f"{int(informe.get('total_registros') or 0):,}",
                                    ),
                                    _chip(
                                        "columnas",
                                        f"{int(informe.get('total_columnas') or 0):,}",
                                    ),
                                    _chip(
                                        "filas duplicadas",
                                        f"{int(informe.get('duplicados') or 0):,}",
                                    ),
                                ],
                                className="calidad-chips",
                            ),
                        ],
                        className="calidad-resumen-cuerpo",
                    ),
                ],
            ),

            # ------------------------------------------------
            # COMPLETITUD POR COLUMNA
            # ------------------------------------------------
            html.Section(
                className="calidad-bloque",
                children=[
                    html.H3(
                        "Completitud por columna",
                        className="calidad-bloque-titulo",
                    ),
                    html.P(
                        "Las columnas con menos datos aparecen primero: "
                        "son las que más pueden sesgar un total.",
                        className="calidad-bloque-descripcion",
                    ),
                    html.Div(
                        [_fila_completitud(columna) for columna in columnas],
                        className="calidad-columnas",
                    ),
                ]
                if columnas
                else [],
            ),

            # ------------------------------------------------
            # HALLAZGOS
            # ------------------------------------------------
            html.Section(
                className="calidad-bloque",
                children=[
                    html.H3(
                        "Hallazgos",
                        className="calidad-bloque-titulo",
                    ),
                    html.P(
                        "La app solo señala: corrige en el Excel y vuelve "
                        "a subirlo cuando quieras.",
                        className="calidad-bloque-descripcion",
                    ),
                    html.Div(
                        hallazgos_ui,
                        className="calidad-hallazgos",
                    ),
                ],
            ),
        ],
    )
