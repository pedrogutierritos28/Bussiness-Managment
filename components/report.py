"""
Presentación del reporte PDF: normalización del store y componentes.

El reporte ya no es "una lista de gráficas adding desde el analizador":
es un DOCUMENTO con PLANTILLA decidida en la vista "Reportes"
(components/reportes.py):

    - "ejecutivo": la plantilla Ejecutivo Dashboard
      (services/reporte_plantillas.py) — título, introducción, PÁGINAS
      de dos RANURAS de gráfica cada una (tantas como el usuario añada)
      asignadas DESDE LA BÓVEDA del usuario, "lectura clave" por gráfica
      y conclusiones + acción recomendada. Véase AGENTS.md, decisión de
      plantillas (2026-11-05; páginas el 2026-12-01; navegación página
      por página el 2026-12-06).
    - "lista": el formato clásico, heredado. Sus gráficas viven en
      `items` (congelado): la vía de entrada antigua ("Agregar al
      reporte" en el analizador) se retiró y se re-sourced desde la
      Bóveda en una iteración posterior; los stores viejos siguen
      descargando.

El estado vive en el store RAÍZ `report-store` (app.py: sobrevive a la
navegación). Las IMÁGENES de las gráficas de las ranuras NO viajan en
el store: solo los ids de Bóveda. La descarga re-lee la Bóveda en el
SERVIDOR (services/boveda.py revalida el dueño), así que borrar el item
no corrompe el reporte y lo que manda el navegador no se confía.

Este módulo es de PRESENTACIÓN pura: normaliza y construye contenedores.
Los callbacks viven en callbacks/report.py.
"""

import base64
import re

from dash import dcc, html

from config import MAX_FIGURAS_REPORTE
from services.boveda import fecha_legible
from services.reporte_plantillas import (
    MAX_PAGINAS_REPORTE,
    RANURAS_EJECUTIVO,
    RANURAS_TOPE,
)


# Plantillas del reporte. La clave vive en el store y se revalida al
# normalizar (el navegador no decide).
PLANTILLAS = {
    "ejecutivo": "Ejecutivo Dashboard",
    "lista": "Analítico (lista de gráficas)",
}

PLANTILLA_PREDETERMINADA = "ejecutivo"

# Claves del item de la plantilla "lista" (herencia de la versión
# anterior del reporte; se mantiene para no perder stores viejos).
CAMPOS_ITEM = (
    "id",
    "tipo",
    "columna",
    "secundaria",
    "periodo",
    "nbins",
    "descripcion",
    "comentario",
    "archivo",
    "imagen_b64",
)


def _texto(valor) -> str:
    """Cadena segura: None y objetos raros se convierten en texto."""

    if valor is None:
        return ""

    return str(valor)


def _item_normalizado(item):
    """
    Copia validada de una gráfica de la plantilla "lista", o None si
    no sirve (solo se conservan los campos del esquema).
    """

    if not isinstance(item, dict):
        return None

    item_id = _texto(item.get("id")).strip()

    if not item_id:
        return None

    normalizado = {
        campo: _texto(item.get(campo))
        for campo in CAMPOS_ITEM
        if campo not in ("id", "nbins")
    }

    normalizado["id"] = item_id
    normalizado["nbins"] = item.get("nbins")

    return normalizado


def _total_ranuras_normalizado(valor) -> int:
    """
    Total de ranuras VISIBLES del reporte (2026-12-06: 2 por página).

    Acepta cualquier total PAR entre 2 y `RANURAS_TOPE`. Un valor raro
    cae al mínimo (2) y un total impar se redondea al siguiente par.
    El tope es TÉCNICO (MAX_PAGINAS_REPORTE), no una regla de producto:
    el usuario puede añadir tantas páginas como quiera hasta ese guard.
    """

    try:
        total = int(valor)
    except (TypeError, ValueError):
        return RANURAS_EJECUTIVO

    if total < RANURAS_EJECUTIVO:
        return RANURAS_EJECUTIVO

    if total % RANURAS_EJECUTIVO:
        total += RANURAS_EJECUTIVO - (total % RANURAS_EJECUTIVO)

    return min(total, RANURAS_TOPE)


def _ranuras_normalizadas(valor, total_ranuras) -> list:
    """
    Ranuras en forma canónica: EXACTAMENTE `total_ranuras` posiciones
    (2 por página) con un id de Bóveda (str) o None. Lo que llegue del
    navegador de más se descarta y lo que falte se rellena con None.
    """

    crudas = valor if isinstance(valor, (list, tuple)) else []

    limpias = [
        _texto(ranura).strip() or None
        for ranura in crudas[:total_ranuras]
    ]

    limpias += [None] * (total_ranuras - len(limpias))

    return limpias


def _paginas_extra_normalizadas(valor, total_ranuras) -> list:
    """
    Título y texto de continuación de las páginas 2..N.

    La longitud SIEMPRE es `total_ranuras // 2 - 1` (una entrada por
    página de continuación). Todas nacen VACÍAS (2026-12-05): la app no
    inventa rótulos; el usuario titula su página solo si quiere y el
    texto es una continuación del reporte, no una nueva introducción.
    """

    crudas = valor if isinstance(valor, (list, tuple)) else []
    paginas = []

    for indice in range(
        max(0, total_ranuras // RANURAS_EJECUTIVO - 1)
    ):
        cruda = crudas[indice] if indice < len(crudas) else None

        if not isinstance(cruda, dict):
            cruda = {}

        paginas.append({
            "titulo": _texto(cruda.get("titulo")).strip()[:200],
            "texto": _texto(cruda.get("texto"))[:4000],
        })

    return paginas


def _pagina_actual_normalizada(valor, total_ranuras) -> int:
    """Página visible (1..N) acotada al rango real del reporte."""

    paginas = max(1, total_ranuras // RANURAS_EJECUTIVO)

    try:
        actual = int(valor)
    except (TypeError, ValueError):
        return 1

    return max(1, min(actual, paginas))


def _lecturas_normalizadas(valor) -> dict:
    """Lecturas clave por id de Bóveda, editables solo en este reporte."""

    if not isinstance(valor, dict):
        return {}

    lecturas = {}

    for item_id, texto in valor.items():
        clave = _texto(item_id).strip()[:200]

        if clave:
            # La clave puede existir con texto vacío: así el usuario
            # puede ocultar deliberadamente el comentario automático.
            lecturas[clave] = _texto(texto).strip()[:4000]

    return lecturas


def normalizar_reporte(data, user_id) -> dict:
    """
    Estado del reporte listo para usar: esquema completo y dueño
    verificado.

    Si el store no es un diccionario, o pertenece a OTRA sesión (p. ej.
    el navegador conservó el reporte de un login anterior en la misma
    pestaña), devuelve un reporte vacío con el user_id actual: la vista
    nunca pinta datos ajenos.
    """

    vacio = {
        "titulo": "",
        "resumen": "",
        "resumen_auto": True,
        "user_id": user_id,
        "archivo": None,
        "encabezado": "",
        "plantilla": PLANTILLA_PREDETERMINADA,
        "texto_intro": "",
        "intro_auto": True,
        "texto_conclusiones": "",
        "conclusiones_auto": True,
        "accion_recomendada": "",
        "preparado_para": "",
        "nombre_descarga": "",
        "periodo": "",
        "total_ranuras": RANURAS_EJECUTIVO,
        "ranuras": [None] * RANURAS_EJECUTIVO,
        "paginas_extra": [],
        "pagina_actual": 1,
        "lecturas": {},
        "items": [],
    }

    if not isinstance(data, dict):
        return vacio

    if _texto(data.get("user_id")) != _texto(user_id):
        return vacio

    # `items` llega del navegador: si no es una lista (p. ej. un número
    # o un objeto), se ignora en vez de reventar al iterarlo.
    items_crudos = data.get("items")

    if not isinstance(items_crudos, (list, tuple)):
        items_crudos = []

    items = [
        normalizado
        for normalizado in (
            _item_normalizado(item) for item in items_crudos
        )
        if normalizado is not None
    ]

    plantilla = _texto(data.get("plantilla")).strip()
    total_ranuras = _total_ranuras_normalizado(
        data.get("total_ranuras")
    )

    return {
        "titulo": _texto(data.get("titulo")),
        "resumen": _texto(data.get("resumen")),
        "resumen_auto": bool(data.get("resumen_auto", True)),
        "user_id": user_id,
        "archivo": _texto(data.get("archivo")).strip() or None,
        "encabezado": _texto(data.get("encabezado")),
        "plantilla": (
            plantilla if plantilla in PLANTILLAS else PLANTILLA_PREDETERMINADA
        ),
        "texto_intro": _texto(data.get("texto_intro")),
        "intro_auto": bool(data.get("intro_auto", True)),
        "texto_conclusiones": _texto(data.get("texto_conclusiones")),
        "conclusiones_auto": bool(data.get("conclusiones_auto", True)),
        "accion_recomendada": _texto(data.get("accion_recomendada")).strip()[:4000],
        "preparado_para": _texto(data.get("preparado_para")).strip(),
        "nombre_descarga": _texto(data.get("nombre_descarga")).strip(),
        "periodo": _texto(data.get("periodo")).strip()[:200],
        "total_ranuras": total_ranuras,
        "ranuras": _ranuras_normalizadas(
            data.get("ranuras"), total_ranuras
        ),
        "paginas_extra": _paginas_extra_normalizadas(
            data.get("paginas_extra"), total_ranuras
        ),
        "pagina_actual": _pagina_actual_normalizada(
            data.get("pagina_actual"), total_ranuras
        ),
        "lecturas": _lecturas_normalizadas(data.get("lecturas")),
        "items": items[:MAX_FIGURAS_REPORTE],
    }


def reporte_tiene_items(data, user_id) -> bool:
    """True si el store trae al menos una gráfica de la plantilla lista."""

    return bool(normalizar_reporte(data, user_id)["items"])


def ranuras_asignadas(estado) -> list:
    """Los ids de Bóveda asignados (sin posiciones vacías), en orden."""

    return [id_grafica for id_grafica in estado["ranuras"] if id_grafica]


def ranuras_visibles(estado) -> list:
    """
    Los ids asignados en el INTERVALO VISIBLE (las primeras
    `total_ranuras` posiciones, sin huecos): lo que la descarga estampa
    en el PDF y la IA/reglas leen. Las asignaciones ocultas conservan
    su lugar en el store pero NO entran en el reporte.
    """

    visibles = estado["ranuras"][:estado["total_ranuras"]]

    return [id_grafica for id_grafica in visibles if id_grafica]


def paginas_de(estado) -> int:
    """Páginas del reporte (1..MAX_PAGINAS_REPORTE), derivadas del total."""

    total = int(estado.get("total_ranuras") or RANURAS_EJECUTIVO)

    return max(1, min(total // RANURAS_EJECUTIVO, MAX_PAGINAS_REPORTE))


def pagina_es_ultima(estado) -> bool:
    """True si la página visible es la última del reporte."""

    return int(estado.get("pagina_actual") or 1) >= paginas_de(estado)


def indice_pagina_cierre(estado) -> int:
    """
    Índice (base 0) de la página que aloja Conclusiones y Acción.

    Es la última página CON CONTENIDO —alguna gráfica asignada en sus
    ranuras o su texto de continuación no vacío— y coincide con el
    PDF, que omite las continuaciones vacías. Si ninguna continuación
    tiene contenido, cierra la página 1. Así una página recién añadida
    nace TOTALMENTE en blanco y el cierre salta a ella en cuanto recibe
    contenido (2026-12-07).
    """

    for indice in range(paginas_de(estado) - 1, 0, -1):

        if indice - 1 >= len(estado["paginas_extra"]):
            continue

        inicio = indice * RANURAS_EJECUTIVO
        ranuras = estado["ranuras"][inicio:inicio + RANURAS_EJECUTIVO]
        meta = estado["paginas_extra"][indice - 1]

        if any(ranuras) or str(meta.get("texto") or "").strip():
            return indice

    return 0


def estilos_paginas(estado) -> list[dict]:
    """
    Estilos display de TODOS los bloques de página (2026-12-06): solo
    la página visible va con `flex`; el resto con `none`.

    La maqueta (render estático) y el callback de navegación comparten
    ESTE helper para que los dos caminos no puedan divergir.
    """

    actual = int(estado.get("pagina_actual") or 1)

    return [
        {"display": "flex" if indice + 1 == actual else "none"}
        for indice in range(paginas_de(estado))
    ]


def lectura_para_ranura(id_asignado, item, lecturas=None):
    """
    Texto "Lectura clave" de una ranura. La edición del reporte tiene
    prioridad sobre el comentario original guardado en la Bóveda; una
    edición vacía es válida y oculta ese comentario.
    """

    if not id_asignado:
        return ""

    lecturas = lecturas or {}

    if id_asignado in lecturas:
        return lecturas[id_asignado]

    return str(((item or {}).get("payload") or {}).get("comentario") or "")


def componer_alcance(estado, items_ranuras) -> str:
    """
    Línea breve "Alcance: …" para la maqueta y el PDF.

    Solo afirma hechos disponibles: periodo escrito por el usuario,
    registros del encabezado de las gráficas, intervalo de filas y
    filtros guardados al generarlas. Los archivos ya tienen su propia
    línea de origen; no se repiten aquí.
    """

    partes = []
    periodo = str(estado.get("periodo") or "").strip()

    if periodo:
        partes.append(periodo)

    registros = []
    intervalos = []
    filtros = []

    for item in items_ranuras or []:
        if not item:
            continue

        payload = item.get("payload") or {}

        encabezado = str(payload.get("encabezado") or "")
        coincidencia = re.search(r"contiene\s+([\d.,]+)\s+registro", encabezado)

        if coincidencia:
            cantidad = coincidencia.group(1)

            if cantidad not in registros:
                registros.append(cantidad)

        rango = payload.get("rango")

        if isinstance(rango, dict) and rango.get("desde") and rango.get("hasta"):
            total = rango.get("filas")
            texto = f"Filas {rango['desde']}–{rango['hasta']}"

            if total:
                texto += f" de {total}"

            if texto not in intervalos:
                intervalos.append(texto)

        detalle = str(payload.get("filtros") or "").strip()

        if detalle and detalle not in filtros:
            filtros.append(detalle)

    if len(registros) == 1:
        partes.append(f"{registros[0]} registros por gráfica")

    partes.extend(intervalos)
    partes.extend(filtros)

    return f"Alcance: {' · '.join(partes)}" if partes else ""


# ============================================================
# COMPONENTES: lista clásica (plantilla "lista")
# ============================================================

def _fila(item: dict, posicion: int, total: int) -> html.Div:
    """
    Una gráfica de la lista: descripción, comentario y acciones.

    Los botones usan ids de patrón {"type": "report-*", "index": id} que
    consume callbacks/report.py. `disabled` en los extremos evita
    reordenar fuera de rango sin un viaje al servidor.
    """

    return html.Div(
        className="report-item",
        children=[
            html.Div(str(posicion + 1), className="report-item-index"),
            html.Div(
                className="report-item-body",
                children=[
                    html.Span(item["descripcion"], className="report-item-title"),
                    html.Small(
                        item["comentario"] or "Sin comentario.",
                        className="report-item-comment",
                    ),
                ],
            ),
            html.Div(
                className="report-item-actions",
                children=[
                    html.Button(
                        "↑",
                        id={"type": "report-up", "index": item["id"]},
                        className="report-item-button",
                        title="Subir",
                        disabled=posicion == 0,
                        n_clicks=0,
                    ),
                    html.Button(
                        "↓",
                        id={"type": "report-down", "index": item["id"]},
                        className="report-item-button",
                        title="Bajar",
                        disabled=posicion == total - 1,
                        n_clicks=0,
                    ),
                    html.Button(
                        "✕",
                        id={"type": "report-remove", "index": item["id"]},
                        className="report-item-button report-item-remove",
                        title="Quitar del reporte",
                        n_clicks=0,
                    ),
                ],
            ),
        ],
    )


def construir_lista_reporte(data, user_id) -> list:
    """
    Contenido del contenedor #report-items para un store dado
    (plantilla "lista": herencia del reporte anterior).

    Lo usa el layout de la vista "Reportes" (render inicial) y el
    callback que refresca la lista: una sola función para que ambos
    caminos pinten exactamente lo mismo.
    """

    estado = normalizar_reporte(data, user_id)
    items = estado["items"]

    if not items:
        return [
            html.Div(
                "Este reporte todavía no tiene gráficas. La lista "
                "clásica se alimenta desde versiones anteriores de la "
                "app; para un reporte nuevo usa la plantilla «Ejecutivo "
                "Dashboard», que asigna las gráficas desde tu Bóveda.",
                className="report-empty",
            )
        ]

    filas = [
        html.Div(
            f"{len(items)} de {MAX_FIGURAS_REPORTE} gráficas en el reporte.",
            className="report-counter",
        )
    ]

    filas.extend(
        _fila(item, posicion, len(items))
        for posicion, item in enumerate(items)
    )

    return filas


# ============================================================
# COMPONENTES: ranuras de la plantilla "ejecutivo"
# ============================================================

def _contenido_miniatura(item: dict) -> list:
    """
    Contenido de la miniatura de una gráfica asignada ([img, nombre,
    fecha]), SIN la envoltura: la envoltura la pone el div con id de
    patrón (report-slot-mini), re-pintable en caliente por el callback.
    """

    datos_base64 = item.get("datos_base64")

    try:
        base64.b64decode(datos_base64, validate=True)
    except (TypeError, ValueError):
        datos_base64 = None

    fecha = fecha_legible(item.get("fecha_creacion"))

    return [
        html.Img(
            src=f"data:image/png;base64,{datos_base64}"
            if datos_base64
            else "",
            className="reporte-slot-imagen",
        )
        if datos_base64
        else html.Div(
            "Vista previa no disponible.",
            className="reporte-slot-imagen-falta",
        ),
        html.Div(item.get("nombre") or "Gráfica", className="reporte-slot-nombre"),
        html.Small(f"Guardada el {fecha}" if fecha else "", className="reporte-slot-fecha"),
    ]


def miniatura_y_aviso(id_asignado, item):
    """
    (children de la miniatura, children del aviso) para UNA ranura.
    DRY: lo usan el render estático (construir_ranuras) y el callback
    de asignación en caliente (callbacks/report.py): los dos caminos
    NO pueden divergir (misma miniatura al asignar que al navegar).

    Reglas:
        - id None (ranura vacía) -> placeholder + texto de invitación.
        - id asignado pero el item NO existe ya en la Bóveda -> aviso
          "eliminada"; borrar el item no rompe el reporte.
        - item presente -> miniatura PNG + nombre + fecha, aviso limpio.
    """

    if id_asignado and item is None:
        return (
            html.Div("⚠️", className="reporte-slot-marcador"),
            html.Span(
                "⚠️ Esta gráfica ya no está en tu Bóveda. Elige otra.",
                className="reporte-aviso-texto",
            ),
        )

    if item:
        return _contenido_miniatura(item), None

    return (
        html.Div("Sin gráfica", className="reporte-slot-marcador"),
        html.Span(
            "Ranura vacía: selecciona una gráfica.",
            className="reporte-aviso-texto",
        ),
    )


def construir_ranuras(estado, graficas=None) -> list:
    """
    Tarjetas de las ranuras de la plantilla Ejecutivo: una por posición
    del store (2 por página). La maqueta las reparte en bloques de
    página y muestra solo la página actual.

    La miniatura y el aviso llevan IDS DE PATRÓN (report-slot-mini /
    report-slot-aviso): el callback de asignación los re-pinta EN
    CALIENTE en la misma respuesta (sin cambiar de pestaña). El render
    estático usa el MISMO helper (miniatura_y_aviso) que el callback:
    los dos caminos no pueden divergir.

    `graficas` es el listado de services/boveda.listar_graficas_con_datos
    (items tipo 'grafica' CON datos_base64). Si una ranura conserva un id
    que la Bóveda ya no tiene, se muestra la advertencia "eliminada" en
    vez de romper: borrar el item no debe romper el reporte.
    """

    graficas = listar_graficas_presentes(graficas)

    opciones = [
        {"label": g.get("nombre") or "Gráfica", "value": g.get("id")}
        for g in graficas
    ]

    por_id = {g.get("id"): g for g in graficas}

    ranuras = []

    for indice, id_asignado in enumerate(estado["ranuras"]):

        contenido_mini, contenido_aviso = miniatura_y_aviso(
            id_asignado, por_id.get(id_asignado)
        )

        ranuras.append(
            html.Div(
                className="reporte-slot",
                children=[
                    html.Div(
                        f"Ranura {indice + 1}",
                        className="reporte-slot-titulo",
                    ),
                    html.Div(
                        id={"type": "report-slot-mini", "index": indice},
                        className="reporte-slot-miniatura",
                        children=contenido_mini,
                    ),
                    html.Div(
                        className="reporte-slot-selector",
                        children=[
                            dcc.Dropdown(
                                id={"type": "report-slot", "index": indice},
                                options=opciones,
                                value=id_asignado,
                                placeholder="Gráfica de tu Bóveda…",
                                clearable=True,
                                className="reporte-slot-dropdown",
                            )
                        ],
                    ),
                    html.Div(
                        "Lectura clave",
                        className="reporte-slot-campo-etiqueta",
                    ),
                    dcc.Textarea(
                        id={"type": "report-slot-lectura", "index": indice},
                        value=lectura_para_ranura(
                            id_asignado,
                            por_id.get(id_asignado),
                            estado.get("lecturas"),
                        ),
                        placeholder=(
                            "¿Qué debe ver el lector en esta gráfica? "
                            "(opcional)"
                        ),
                        rows=2,
                        className="reporte-slot-lectura",
                        n_blur=0,
                    ),
                    html.Div(
                        id={"type": "report-slot-aviso", "index": indice},
                        className="reporte-slot-aviso",
                        children=contenido_aviso or [],
                    ),
                ],
            )
        )

    return ranuras


def listar_graficas_presentes(graficas) -> list:
    """Listado limpio de gráficas de la Bóveda (solo dicts con id)."""

    return [
        g
        for g in (graficas or [])
        if isinstance(g, dict) and g.get("id")
    ]
