"""
Pestaña "Resumen por" del analizador (2026-12-07).

Presentación de «agrupar y totalizar»: dimensión (por…), medida
(cuánto…) y agregación (suma/promedio/conteo). La lógica vive en
services/resumen_por.py; aquí solo se arma el esqueleto estático (los
controles existen SIEMPRE, aunque no haya archivo, para que los ids no
falten con `suppress_callback_exceptions` desactivado) y el render de la
tabla.

El `dcc.Graph` también es estático: el callback solo cambia su
`figure`, así nunca nace con ancho 0 al mostrarse la pestaña.
"""

from dash import dcc, html

from services.resumen_por import (
    AGREGACIONES,
    opciones_dimension,
    opciones_medida,
)


def _control(etiqueta, hijo):
    return html.Div(
        className="control-group",
        children=[
            html.Label(etiqueta, className="control-label"),
            hijo,
        ],
    )


def bloque_resumen_por(analysis=None):
    """
    Esqueleto completo del panel. Las opciones de dimensión/medida se
    siembran con el análisis vigente: al remontar la vista (navegación)
    el esqueleto nace ya lleno, sin depender del callback espejo.
    """

    return html.Section(
        className="resumen-section",
        children=[
            html.H2("Resumen por", className="section-title"),
            html.P(
                "Agrupa y totaliza: cuánto por cliente, cuántos registros "
                "por mes, promedio por región.",
                className="section-description",
            ),
            html.Div(
                className="chart-controls resumen-controls",
                children=[
                    _control(
                        "Por (cómo agrupar)",
                        dcc.Dropdown(
                            id="resumen-dimension",
                            options=opciones_dimension(analysis),
                            placeholder="Cliente, región, mes...",
                            clearable=False,
                        ),
                    ),
                    _control(
                        "Cuánto (medida)",
                        dcc.Dropdown(
                            id="resumen-medida",
                            options=opciones_medida(analysis),
                            placeholder="Monto, cantidad...",
                            clearable=False,
                        ),
                    ),
                    _control(
                        "Cómo (agregación)",
                        dcc.Dropdown(
                            id="resumen-agregacion",
                            options=[
                                {"label": etiqueta, "value": valor}
                                for valor, etiqueta in AGREGACIONES.items()
                            ],
                            value="suma",
                            clearable=False,
                        ),
                    ),
                    html.Button(
                        "🧮 Calcular resumen",
                        id="resumen-generar",
                        className="generate-button",
                        n_clicks=0,
                    ),
                ],
            ),
            html.Div(id="resumen-message", className="chart-message"),
            html.Div(
                id="resumen-resultado",
                children=[
                    html.Div(id="resumen-tabla"),
                    dcc.Graph(
                        id="resumen-grafica",
                        style={"display": "none"},
                        config={
                            "displaylogo": False,
                            "responsive": True,
                        },
                    ),
                ],
            ),
            html.Div(
                className="resumen-guardar-bar",
                children=[
                    html.Button(
                        "💾 Guardar en Bóveda",
                        id="resumen-guardar",
                        className="export-button",
                        n_clicks=0,
                        style={"display": "none"},
                    ),
                    html.Button(
                        "✔ Confirmar guardado",
                        id="resumen-guardar-confirmar",
                        className="export-button success",
                        n_clicks=0,
                        style={"display": "none"},
                    ),
                    html.Div(
                        id="resumen-boveda-message",
                        className="chart-message",
                    ),
                ],
            ),
            dcc.Store(id="resumen-figura-store"),
        ],
    )


def _formato(valor) -> str:
    """Número legible: miles con coma y hasta dos decimales."""

    texto = f"{float(valor):,.2f}"

    if texto.endswith(".00"):
        return texto[:-3]

    return texto


def tabla_resumen(resultado):
    """
    Tabla del ranking. La columna de participación solo aparece cuando
    la agregación es suma o conteo (un promedio no "participa" del
    total).
    """

    filas = (resultado or {}).get("filas") or []

    if not filas:
        return []

    etiqueta = resultado.get("etiqueta") or "Total"
    mostrar_participacion = resultado.get("agregacion") in ("suma", "conteo")
    total_global = float(resultado.get("total") or 0)

    encabezados = [
        html.Th("#", className="resumen-th-num"),
        html.Th(resultado.get("dimension") or ""),
        html.Th(etiqueta, className="resumen-th-num"),
    ]

    if mostrar_participacion:
        encabezados.append(
            html.Th("Participación", className="resumen-th-num")
        )

    cuerpo = []

    for posicion, fila in enumerate(filas, start=1):
        valor = float(fila.get("valor") or 0)

        celdas = [
            html.Td(str(posicion), className="resumen-td-num"),
            html.Td(str(fila.get("dimension") or "")),
            html.Td(_formato(valor), className="resumen-td-num"),
        ]

        if mostrar_participacion:
            pct = (valor / total_global * 100) if total_global else 0.0
            celdas.append(
                html.Td(f"{pct:.1f}%", className="resumen-td-num")
            )

        cuerpo.append(html.Tr(celdas))

    categorias = int(resultado.get("categorias") or len(filas))

    if categorias > len(filas):
        nota = (
            f"Mostrando las {len(filas)} categorías con mayor "
            f"{etiqueta.lower()} de {categorias}."
        )
    else:
        nota = f"{categorias} categorías en total."

    cierre = (
        f"Total del archivo: {_formato(total_global)}."
        if mostrar_participacion
        else f"Referencia global: {_formato(total_global)}."
    )

    return html.Div(
        [
            html.Table(
                [
                    html.Thead(html.Tr(encabezados)),
                    html.Tbody(cuerpo),
                ],
                className="resumen-tabla",
            ),
            html.P(
                f"{nota} {cierre}",
                className="section-hint resumen-nota",
            ),
        ],
        className="resumen-tabla-wrap",
    )
