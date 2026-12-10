"""
Pestañas del analizador (2026-12-07).

El analizador crecía en scroll vertical cada vez que se le agregaba una
función. La solución: repartir la vista en PESTAÑAS por función —
"Análisis", "Gráficas", "Resumen por" y "Calidad" — montando SIEMPRE
los cuatro paneles y alternando su visibilidad con `display`. Es el
mismo patrón que usan las páginas del Reporte (`report-page-block`):
ningún callback existente deja de encontrar sus ids, y los contratos de
`process_excel`/`aplicar_rango` no cambian.

Este módulo es de PRESENTACIÓN PURA (sin Dash): concentra los nombres,
la pestaña inicial y los estilos/clases que comparten el layout
(components/analyzer.py) y el callback de cambio de pestaña
(callbacks/tabs.py). Así no se duplica la regla en dos lados.
"""

# Orden de las pestañas (una función por pestaña).
PESTANAS = ("analisis", "graficas", "resumen", "calidad")

ETIQUETAS = {
    "analisis": "Análisis",
    "graficas": "Gráficas",
    "resumen": "Resumen por",
    "calidad": "Calidad",
}

ICONOS = {
    "analisis": "📋",
    "graficas": "📈",
    "resumen": "🧮",
    "calidad": "🧪",
}

HIDDEN = {"display": "none"}
SHOWN = {}


def tiene_archivo(file_info_style) -> bool:
    """
    ¿La vista tiene un archivo realmente cargado?

    Se lee del estilo de `file-info`: el estado vacío, el duplicado
    pendiente y el selector multi-hoja lo dejan oculto; un archivo
    cargado lo muestra. Es la MISMA señal que usan los callbacks, sin
    agregar Outputs a ningún contrato.
    """

    return (file_info_style or {}).get("display") != "none"


def pestana_inicial(file_info_style, figura) -> str:
    """
    Pestaña con la que nace (o se repinta) la vista:

    - Sin archivo: "Análisis" (el cajón de importar vive ahí).
    - Con archivo y una gráfica activa: "Gráficas" (no se esconde el
      trabajo hecho al volver de otra vista).
    - Con archivo y sin gráfica: "Análisis" (primera impresión del
      archivo recién subido).
    """

    if not tiene_archivo(file_info_style):
        return "analisis"

    return "graficas" if figura else "analisis"


def estilo_barra(file_info_style) -> dict:
    """La barra de pestañas solo existe cuando hay archivo."""

    return SHOWN if tiene_archivo(file_info_style) else HIDDEN


def estilos_paneles(activa) -> dict:
    """Estilo de cada panel: visible solo el de la pestaña activa."""

    return {
        pestana: (SHOWN if pestana == activa else HIDDEN)
        for pestana in PESTANAS
    }


def clases_pestanas(activa) -> list:
    """
    Lista de className en el ORDEN de PESTANAS (el mismo en que el
    layout monta los botones): Dash resuelve `index=ALL` en orden de
    aparición.
    """

    return [
        "analyzer-tab active" if pestana == activa else "analyzer-tab"
        for pestana in PESTANAS
    ]
