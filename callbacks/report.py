"""
Callbacks del reporte PDF (vista "Reportes"): plantilla, textos,
RANURAS desde la Bóveda y descarga.

Flujo (decisión de producto 2026-11-05):

    - El usuario elige PLANTILLA en la vista. La "ejecutivo" (Ejecutivo
      Dashboard) asigna sus gráficas DESDE LA BÓVEDA (dropdowns de
      ranura): el store solo guarda IDS; la descarga RE-LEE la Bóveda
      en el SERVIDOR (revalida dueño y existencia). Borrar el item de
      la Bóveda NO rompe el reporte: solo deja la ranura "eliminada"
      hasta reasignar.
    - La "lista" es la herencia del reporte anterior: sus gráficas
      viven en `items` (congelado; la vía de entrada se retiró) y su
      descarga usa el generador clásico
      services/report_pdf.construir_pdf.
    - Intro y conclusiones: textarea editable en su lugar; "↺
      automático" los propone por REGLAS (services/report_summary.py:
      sin LLM y sin red). Editar a mano los vuelve manuales y deja de
      sobrescribirlos.
    - "⚡ Autocompletar" (2026-11-30) llena las ranuras visibles con
      las gráficas más recientes de la Bóveda, conserva las ocultas y
      regenera solo los textos que siguen en automático.
    - `report-store` guarda el `user_id` del dueño: el reporte de un
      login anterior no se pinta (normalizar_reporte).

Esta descarga NO renderiza nada (ni kaleido): el PNG de cada gráfica de
la Bóveda ya viene renderizado en datos_base64 y la plantilla lista usa
las imágenes congeladas en el store.

Para los tests, `recargar_ranuras` es una indirección deliberada (se
monkeypatchea para no tocar la red) y `renderizar_png` se conserva
porque callbacks/boveda.py la reutiliza al guardar gráficas.
"""

import base64
import re

import plotly.graph_objects as go
from dash import ALL, Input, Output, State, ctx, dcc, html, no_update
from dash.exceptions import PreventUpdate
from flask import session

from app_instance import app
from components.report import (
    PLANTILLAS,
    componer_alcance,
    construir_lista_reporte,
    estilos_paginas,
    indice_pagina_cierre,
    lectura_para_ranura,
    miniatura_y_aviso,
    normalizar_reporte,
    paginas_de,
    ranuras_visibles,
)
from components.reportes import bloques_paginas
from core.helpers import user_facing_error
from core.security import require_session
from services import boveda
from services import llm
from services.chart_image import figura_a_png
from services.descargas_nativas import entregar_descarga
from services.report_pdf import construir_pdf
from services.report_summary import componer_resumen, introduccion_automatica
from services.reporte_plantillas import (
    CANTIDADES_RANURAS,
    MAX_PAGINAS_REPORTE,
    RANURAS_EJECUTIVO,
    construir_pdf_dashboard,
)


# ============================================================
# HELPERS
# ============================================================

def renderizar_png(figura_dict) -> bytes:
    """
    Renderiza la figura del analizador a PNG. La usa el guardado en la
    Bóveda (callbacks/boveda.py); el flujo del reporte ya NO renderiza
    nada por sí mismo. Indirección para tests: se monkeypatchea y la
    suite no arranca un navegador headless.
    """

    return figura_a_png(go.Figure(figura_dict))


def recargar_ranuras(ids, user_id):
    """
    Lee de la Bóveda los items de las ranuras, EN ORDEN, y devuelve una
    lista alineada con `ids` (None donde el item ya no existe o no es
    una gráfica). El SERVICIO revalida el dueño en cada consulta: lo
    que guarda el store es solo texto y no se confía.

    Indirección para tests: la suite la monkeypatchea (no toca la red).
    """

    items = []

    for id_grafica in ids:

        if not id_grafica:
            items.append(None)
            continue

        item = boveda.obtener_item(id_grafica, user_id)

        items.append(item if item and item.get("tipo") == "grafica" else None)

    return items


def listar_graficas_recientes(user_id):
    """
    Gráficas del dueño, más recientes primero, con PNG y payload. Es la
    fuente de "Autocompletar" (2026-11-30). Indirección deliberada para
    monkeypatchearla en tests sin tocar Supabase.
    """

    return boveda.listar_graficas_con_datos(user_id)


def _ids_propuestos_de_disparo(accion, valor, ranuras_vigentes):
    """
    Ids de Bóveda a revalidar cuando el disparo es un dropdown de
    ranura: los vigentes con la ranura EN EDICIÓN ya reemplazada por el
    valor nuevo (la primera asignación a una ranura vacía debe poder
    encontrar el item — hasta el 2026-11-06 se revalidaba el store
    viejo y esa asignación fallaba SIEMPRE).

    Devuelve None si el disparo NO es de ranura (el llamado revalida
    los ids vigentes sin cambios).
    """

    if not (isinstance(accion, dict)
            and accion.get("type") == "report-slot"):
        return None

    ids = list(ranuras_vigentes)

    try:
        indice = int(accion.get("index"))
    except (TypeError, ValueError):
        return ids

    if 0 <= indice < len(ids):
        ids[indice] = valor

    return ids


def _mensaje(texto, clase):
    return html.Div(texto, className=clase)


def _aviso(texto):
    return _mensaje(texto, "warning-message")


def _exito(texto):
    return _mensaje(texto, "success-message")


def _nombre_pdf(nombre_descarga="", archivo=None) -> str:
    """
    Nombre del PDF para la descarga y la copia en la Bóveda:
    `nombre_descarga` es el campo editable de la vista Reportes; si
    está vacío, fallback reporte_<base del archivo>.pdf (comportamiento
    de siempre). El .pdf se añade solo y el nombre se sanea.
    """

    elegido = str(nombre_descarga or "").strip()

    if not elegido:
        elegido = (archivo or "").replace("\\", "/").rsplit("/", 1)[-1]

    base = re.sub(r"[^A-Za-z0-9._-]+", "_", elegido).strip("._")

    if base.lower().endswith((".xlsx", ".xls")):
        base = base.rsplit(".", 1)[0]

    if base.lower().endswith(".pdf"):
        return base

    return f"{base}.pdf" if base else "reporte.pdf"


def _archivos_de_items(items) -> list:
    """
    Archivos de origen únicos (el payload 'archivo' de cada gráfica),
    sin rutas ni la extensión .png del nombre guardado.
    """

    archivos = []

    for item in items:

        payload = item.get("payload") or {}

        origen = str(payload.get("archivo") or item.get("nombre") or "")
        archivo = origen.replace("\\", "/").rsplit("/", 1)[-1]
        archivo = archivo.removesuffix(".png").removesuffix(".PNG").strip()

        if archivo and archivo not in archivos:
            archivos.append(archivo)

    return archivos


def _textos_automaticos(items_ranuras, lecturas=None) -> dict:
    """
    Intro y conclusiones propuestas por REGLAS a partir de las gráficas
    asignadas. Una "Lectura clave" editada en el reporte reemplaza el
    comentario original SOLO aquí; la Bóveda no se modifica.
    """

    items = [item for item in items_ranuras if item]

    comentarios = [
        lectura_para_ranura(item.get("id"), item, lecturas)
        for item in items
    ]
    comentarios = [c for c in comentarios if c]

    return {
        "intro": introduccion_automatica(
            _archivos_de_items(items), len(items)
        ),
        "conclusiones": componer_resumen("", comentarios),
    }


def _figuras_desde_items(items_ranuras, lecturas=None):
    """
    Convierte los items de Bóveda en las figuras que la plantilla
    valida (mismo contrato que la plantilla lista). Lanza ValueError
    con mensaje preparado si algún PNG no se puede leer.
    """

    figuras = []

    for item in items_ranuras:

        if not item:
            continue

        try:
            imagen = base64.b64decode(
                item.get("datos_base64") or "", validate=True
            )
        except ValueError as error:
            raise ValueError(
                "No se pudo leer una de las gráficas guardadas en tu "
                "Bóveda."
            ) from error

        payload = item.get("payload") or {}

        figuras.append({
            "titulo": payload.get("descripcion")
            or str(item.get("nombre") or "Gráfica").removesuffix(".png"),
            "comentario": lectura_para_ranura(
                item.get("id"), item, lecturas
            ),
            "imagen_png": imagen,
        })

    return figuras


def _paginas_extra_para_pdf(estado, items_alineados):
    """
    Continuaciones con su título/comentario y las figuras de CADA PAR de
    ranuras. Una página totalmente vacía no genera una hoja en blanco.
    """

    paginas = []

    for indice, inicio in enumerate(
        range(RANURAS_EJECUTIVO, estado["total_ranuras"], RANURAS_EJECUTIVO)
    ):
        meta = estado["paginas_extra"][indice]
        figuras = _figuras_desde_items(
            items_alineados[inicio:inicio + RANURAS_EJECUTIVO],
            estado.get("lecturas"),
        )

        if not figuras and not meta["texto"].strip():
            continue

        paginas.append({
            "titulo": meta["titulo"],
            "texto": meta["texto"],
            "figuras": figuras,
        })

    return paginas


# ============================================================
# ACCIONES (puras: reciben el estado ya normalizado)
# ============================================================

# Señal del 7º elemento de las respuestas: los dropdowns de ranura NO
# cambiaron (el callback lo traduce a "no_update en cada uno").
NO_TOCA_RANURAS = None


def _vaciar(estado):
    """Deja el reporte como recién creado (mismo dueño)."""

    limpia = normalizar_reporte(None, estado["user_id"])

    return (
        limpia,
        _exito("Reporte vaciado."),
        "",                      # report-title
        "",                      # report-title-lista
        "",                      # report-intro-input
        "",                      # report-conclusiones-input
        list(limpia["ranuras"]),  # dropdowns: todas las ranuras vacías
        "",                      # report-para-input
        "",                      # report-nombre-input
    )


def _persistir_texto(estado, campo, nuevo, flag_auto=None):
    """
    Persiste un texto al desenfocar. Si cambió, marca el flag `_auto`
    (intro/conclusiones): una edición a mano deja de ser regenerada.

    Devuelve 9 posiciones (el octavo es el value de report-para-input,
    el noveno el de report-nombre-input, que en persistencias de OTROS
    campos no cambian).
    """

    nuevo = nuevo or ""

    if flag_auto and (nuevo or "") != (estado[campo] or ""):
        estado[flag_auto] = False

    estado[campo] = nuevo

    return (estado, no_update, no_update, no_update, no_update, no_update,
            NO_TOCA_RANURAS, no_update, no_update)


def _persistir_titulo(estado, titulo_actual, titulo_lista_actual):
    """El título es UNO para todo el reporte (las dos cajas editan lo mismo)."""

    titulo = (titulo_actual or titulo_lista_actual or "").strip()
    estado["titulo"] = titulo

    return (estado, no_update, no_update, no_update, no_update, no_update,
            NO_TOCA_RANURAS, no_update, no_update)


def _asignar_ranura(estado, indice, nuevo_id, items_ranuras):
    """
    Asigna (o limpia) la ranura `indice` con el id de Bóveda recibido.

    Valida EN SERVIDOR: la ranura debe estar DENTRO del total vigente
    (`total_ranuras`, 2 por página), la
    gráfica debe EXISTIR en la Bóveda del dueño (`items_ranuras` llega
    revalidado por recargar_ranuras, alineado con los ids PROPUESTOS:
    la ranura en edición ya aplicada) y NO estar ya asignada en otra
    ranura (el PDF mostraría la misma gráfica dos veces). Los textos
    automáticos SOLO se re-proponen si siguen en modo automático (una
    edición manual del usuario no se pisa) y SOLO cuentan las
    gráficas asignadas.
    """

    try:
        indice = int(indice)
    except (TypeError, ValueError):
        raise PreventUpdate

    if indice < 0 or indice >= estado["total_ranuras"]:
        raise PreventUpdate

    nuevo_id = (str(nuevo_id or "").strip()) or None

    no_toca_textos = (no_update, no_update, no_update, no_update)

    if nuevo_id:

        item = (
            items_ranuras[indice]
            if items_ranuras and indice < len(items_ranuras)
            else None
        )

        if item is None:
            return (
                estado,
                _aviso(
                    "Esa gráfica ya no está disponible en tu Bóveda. "
                    "Elige otra."
                ),
                *no_toca_textos,
                list(estado["ranuras"]),
                no_update,  # octavo output: report-para-input
                no_update,  # noveno: report-nombre-input
            )

        duplicado = any(
            id_asignado == nuevo_id
            for posicion, id_asignado in enumerate(
                estado["ranuras"][:estado["total_ranuras"]]
            )
            if posicion != indice
        )

        if duplicado:
            return (
                estado,
                _aviso("Esa gráfica ya está asignada en otra ranura."),
                *no_toca_textos,
                list(estado["ranuras"]),
                no_update,  # octavo output: report-para-input
                no_update,  # noveno: report-nombre-input
            )

        estado["ranuras"][indice] = nuevo_id

        mensaje = _exito(f"Ranura {indice + 1} asignada.")

    else:
        estado["ranuras"][indice] = None
        mensaje = _exito(f"Ranura {indice + 1} vaciada.")

    # Los textos por REGLAS cuentan SOLO las gráficas asignadas dentro
    # del total vigente.
    visibles = [
        item
        for posicion, item in enumerate(items_ranuras or [])
        if posicion < estado["total_ranuras"] and item
    ]

    textos = _textos_automaticos(visibles, estado.get("lecturas"))

    if estado["intro_auto"]:
        estado["texto_intro"] = textos["intro"]

    if estado["conclusiones_auto"]:
        estado["texto_conclusiones"] = textos["conclusiones"]

    # El textarea se actualiza SOLO cuando el texto se regeneró (modo
    # automático): una edición a mano del usuario no se toca.
    intro_out = (
        estado["texto_intro"]
        if estado["intro_auto"]
        else no_update
    )
    conclusiones_out = (
        estado["texto_conclusiones"]
        if estado["conclusiones_auto"]
        else no_update
    )

    return (
        estado,
        mensaje,
        no_update,
        no_update,
        intro_out,
        conclusiones_out,
        list(estado["ranuras"]),
        no_update,  # octavo output: report-para-input.value
        no_update,  # noveno: report-nombre-input.value
    )


def _autocompletar(estado, items_recientes):
    """
    Rellena las ranuras del reporte con las gráficas más recientes de la
    Bóveda (el servicio ya las ordena por fecha descendente).

    - Respeta `total_ranuras`; si faltan gráficas, deja vacías las
      ranuras restantes.
    - Regenera intro/conclusiones SOLO si siguen en modo automático.
    - Título, destinatario y nombre del PDF no se tocan.
    """

    sin_cambios = (
        no_update, no_update, no_update, no_update,
        NO_TOCA_RANURAS, no_update, no_update,
    )

    if estado["plantilla"] != "ejecutivo":
        return (
            estado,
            _aviso("El autocompletado solo está disponible en la plantilla Ejecutivo Dashboard."),
            *sin_cambios,
        )

    recientes = []
    vistos = set()

    for item in items_recientes or []:
        if not isinstance(item, dict) or item.get("tipo") != "grafica":
            continue

        item_id = str(item.get("id") or "").strip()

        if not item_id or item_id in vistos:
            continue

        vistos.add(item_id)
        recientes.append(item)

    if not recientes:
        return (
            estado,
            _aviso(
                "No tienes gráficas guardadas en tu Bóveda. Guarda "
                "al menos una desde el analizador."
            ),
            *sin_cambios,
        )

    total = estado["total_ranuras"]
    asignadas = recientes[:total]

    for indice in range(total):
        estado["ranuras"][indice] = (
            asignadas[indice]["id"] if indice < len(asignadas) else None
        )

    textos = _textos_automaticos(asignadas, estado.get("lecturas"))

    if estado["intro_auto"]:
        estado["texto_intro"] = textos["intro"]

    if estado["conclusiones_auto"]:
        estado["texto_conclusiones"] = textos["conclusiones"]

    intro_out = (
        estado["texto_intro"] if estado["intro_auto"] else no_update
    )
    conclusiones_out = (
        estado["texto_conclusiones"]
        if estado["conclusiones_auto"]
        else no_update
    )

    faltantes = total - len(asignadas)
    detalle = (
        f" Quedaron {faltantes} ranuras vacías porque no hay más "
        "gráficas en tu Bóveda."
        if faltantes
        else ""
    )

    return (
        estado,
        _exito(
            f"Reporte autocompletado con {len(asignadas)} gráficas "
            f"recientes.{detalle} Puedes cambiar cualquier ranura."
        ),
        no_update,
        no_update,
        intro_out,
        conclusiones_out,
        list(estado["ranuras"]),
        no_update,
        no_update,
    )


def _alinear_items_ranuras(ids, items):
    """Items por id de ranura (None donde ya no existe), para repintar."""

    por_id = {
        item.get("id"): item
        for item in (items or [])
        if isinstance(item, dict) and item.get("id")
    }

    return [por_id.get(item_id) for item_id in ids]


def _persistir_preparado_para(estado, nuevo):
    """Persiste 'Preparado para' al desenfocar (campo opcional del reporte)."""

    estado["preparado_para"] = (nuevo or "").strip()

    return (estado, no_update, no_update, no_update, no_update, no_update,
            NO_TOCA_RANURAS, no_update, no_update)


def _persistir_nombre_descarga(estado, nuevo):
    """
    Persiste el campo "Nombre del archivo" al desenfocar: con ese
    nombre nace el PDF en la descarga Y en la copia de la Bóveda (los
    PDF no se renombran desde la Bóveda, 2026-11-06).
    """

    estado["nombre_descarga"] = (nuevo or "").strip()

    return (estado, no_update, no_update, no_update, no_update, no_update,
            NO_TOCA_RANURAS, no_update, estado["nombre_descarga"])


def _regenerar_automatico(estado, campo_texto, flag_auto, items_ranuras):
    """
    El botón "↺ automático": re-activa el modo automático del texto y
    regenera con las gráficas asignadas VIGENTES.

    Devuelve 9 outputs (el octavo es el value de report-para-input;
    el noveno el de report-nombre-input).
    """

    textos = _textos_automaticos(items_ranuras or [], estado.get("lecturas"))

    valor = (
        textos["intro"]
        if campo_texto == "texto_intro"
        else textos["conclusiones"]
    )

    estado[flag_auto] = True
    estado[campo_texto] = valor

    if campo_texto == "texto_intro":
        return (
            estado,
            _exito(
                "Introducción propuesta automáticamente (edítala si la "
                "prefieres a mano)."
            ),
            no_update,
            no_update,
            valor,
            no_update,
            NO_TOCA_RANURAS,
            no_update,
            no_update,
        )

    return (
        estado,
        _exito(
            "Conclusiones propuestas automáticamente (edítalas si las "
            "prefieres a mano)."
        ),
        no_update,
        no_update,
        no_update,
        valor,
            NO_TOCA_RANURAS,
            no_update,
            no_update,
    )


def _redactar_con_ia(estado, items_ranuras):
    """
    Botón "✨ Redactar con IA" (PROTOTIPO 2026-11-10): pide a
    services/llm la INTRODUCCIÓN y las CONCLUSIONES del reporte a
    partir de las gráficas asignadas a las ranuras (SOLO cifras y
    hechos ya calculados viajan en el paquete: el archivo crudo
    NUNCA sale de la app; el LLM redacta, no calcula).

    La redacción REEMPLAZA lo que hubiera en las dos cajas (igual que
    "↺ automático", pulsar el botón ES el permiso), dejando los flags
    `_auto` en False: la edición manual posterior queda protegida y
    los botones por reglas ya no la pisan sin pedirla.

    El paquete incluye además el destinatario ("Preparado para") y el
    periodo que el usuario escribió en la maqueta: la IA redacta con
    voz de director sin exponer datos crudos.

    Sin llave / sin gráficas / fallo de red o cuota: aviso no
    destructivo en report-message y NADA más cambia.

    Devuelve 9 salidas (contrato del módulo; el octavo es el value de
    report-para-input y el noveno el de report-nombre-input).
    """

    def _salida_no_tocada(mensaje):
        return (
            estado,
            mensaje,
            no_update,
            no_update,
            no_update,
            no_update,
            NO_TOCA_RANURAS,
            no_update,
            no_update,
        )

    if not llm.disponible():
        return _salida_no_tocada(_aviso(
            "La redacción con IA no está configurada en este equipo."
        ))

    paquete = llm.paquete_de_ranuras(
        items_ranuras,
        estado["titulo"],
        estado.get("preparado_para", ""),
        estado.get("periodo", ""),
    )

    if paquete is None:
        return _salida_no_tocada(_aviso(
            "Asigna al menos una gráfica en las ranuras antes de "
            "redactar con IA."
        ))

    intro, conclusiones, error = llm.redactar_intro_y_conclusiones(
        paquete
    )

    if error:
        return _salida_no_tocada(_aviso(error))

    estado["texto_intro"] = intro
    estado["texto_conclusiones"] = conclusiones
    estado["intro_auto"] = False
    estado["conclusiones_auto"] = False

    return (
        estado,
        _exito(
            "✨ Introducción y conclusiones redactadas con IA. Edítalas "
            "si prefieres afinarlas a mano."
        ),
        no_update,
        no_update,
        intro,
        conclusiones,
        NO_TOCA_RANURAS,
        no_update,
        no_update,
    )


def _salidas_ranuras(previas, nuevas, estado, items_ranuras, total):
    """
    (ranuras_out, minis_out, avisos_out) para gestionar_reporte.

    Regla "NO cambió = NO repinta" (2026-11-06): si las ranuras
    resultantes son IDENTICAS a las vigentes (asignación rechazada por
    duplicada o por gráfica perdida, y cualquier acción que no las
    tocó), los dropdowns, las miniaturas y los avisos van con
    no_update: la ranura queda exactamente como estaba. El mensaje de
    rechazo YA aparece en report-message; sin esto, la respuesta
    repintaba miniaturas con los items PROPUESTOS (desalineados) y el
    usuario veía la vista previa de la gráfica duplicada / un falso ⚠️
    en una ranura que no cambió.

    Cuando SÍ cambiaron (asignación válida, vaciar) se repinta en la
    misma respuesta; `items_ranuras` (alineada con los ids propuestos,
    que coinciden con el estado validado en esos caminos) alimenta las
    miniaturas.
    """

    sin_cambio = [no_update] * total

    if nuevas is NO_TOCA_RANURAS or nuevas == list(previas):
        return list(sin_cambio), list(sin_cambio), list(sin_cambio)

    minis_out, avisos_out = _repintar_ranuras_out(estado, items_ranuras, total)

    # El patrón exige UNA entrada por componente montado (`total`). Al
    # vaciar, el estado resultante tiene menos ranuras que el render
    # anterior: se rellena con None (las sobrantes desaparecen con la
    # hoja reconstruida en la misma respuesta).
    salida = list(nuevas)

    if len(salida) < total:
        salida += [None] * (total - len(salida))
    else:
        salida = salida[:total]

    return salida, minis_out, avisos_out


def _repintar_ranuras_out(estado, items_ranuras, total):
    """
    Lists (children de miniaturas, children de avisos) para las salidas
    patterned cuando las ranuras CAMBIARON: re-pinta en la MISMA
    respuesta (antes había que cambiar de pestaña para ver la gráfica
    asignada).

    `items_ranuras` viene alineada con las posiciones del estado
    (recargar_ranuras con los ids propuestos); donde es None (vaciar,
    ranura sin item) se pinta placeholder.
    """

    minis_out = []
    avisos_out = []

    for indice, id_asignado in enumerate(estado["ranuras"]):

        item = (
            items_ranuras[indice]
            if items_ranuras and indice < len(items_ranuras)
            else None
        )

        contenido_mini, contenido_aviso = miniatura_y_aviso(
            id_asignado, item
        )

        minis_out.append(contenido_mini)
        avisos_out.append(
            contenido_aviso or html.Div(className="reporte-aviso-vacio")
        )

    # Relleno defensivo: los componentes de patrón renderizados mandan
    # exactamente `total` targets (deben coincidir).
    while len(minis_out) < total:
        minis_out.append(no_update)
        avisos_out.append(no_update)

    return minis_out, avisos_out


def _salidas_lecturas(previas, nuevas, estado, items_ranuras, total):
    """Values de "Lectura clave" al cambiar las gráficas asignadas."""

    sin_cambio = [no_update] * total

    if nuevas is NO_TOCA_RANURAS or nuevas == list(previas):
        return sin_cambio

    lecturas_out = []

    for indice, id_asignado in enumerate(estado["ranuras"][:total]):
        item = (
            items_ranuras[indice]
            if items_ranuras and indice < len(items_ranuras)
            else None
        )

        lecturas_out.append(
            lectura_para_ranura(
                id_asignado, item, estado.get("lecturas")
            )
        )

    while len(lecturas_out) < total:
        lecturas_out.append(no_update)

    return lecturas_out


def _estilo_alcance(texto):
    return {"display": "block"} if texto else {"display": "none"}


def _cambiar_plantilla(estado, plantilla_nueva):
    """Persiste la plantilla elegida (revalidada contra el catálogo)."""

    plantilla = str(plantilla_nueva or "").strip()

    if plantilla not in PLANTILLAS:
        raise PreventUpdate

    estado["plantilla"] = plantilla

    # Contrato: SIEMPRE 9 salidas (el octavo es el value de
    # report-para-input y el noveno el de report-nombre-input, que el
    # cambio de plantilla no toca).
    return (estado, no_update, no_update, no_update, no_update, no_update,
            NO_TOCA_RANURAS, no_update, no_update)


def procesar_accion_reporte(
    accion,
    valor,
    textos,
    store,
    user_id,
    items_ranuras=None,
):
    """
    Lógica pura de las acciones de la vista Reportes, invocable en
    tests sin el runtime de Dash.

    `textos` = {"titulo", "titulo_lista", "intro", "conclusiones",
    "resumen", "preparado", "nombre"} (los valores ACTUALES de los
    cuadros). `items_ranuras`...
    
    Devuelve 9 valores (el octavo es NO_TOCA_RANURAS o el value de
    report-para-input; el noveno el de report-nombre-input).
    """

    estado = normalizar_reporte(store, user_id)
    textos = textos or {}

    # --- Persistencia al desenfocar ---
    if accion in ("report-title", "report-title-lista"):
        if not valor:
            raise PreventUpdate
        return _persistir_titulo(estado, textos.get("titulo"),
                                 textos.get("titulo_lista"))

    if accion == "report-intro-input":
        if not valor:
            raise PreventUpdate
        return _persistir_texto(
            estado, "texto_intro", textos.get("intro"),
            flag_auto="intro_auto",
        )

    if accion == "report-conclusiones-input":
        if not valor:
            raise PreventUpdate
        return _persistir_texto(
            estado, "texto_conclusiones", textos.get("conclusiones"),
            flag_auto="conclusiones_auto",
        )

    if accion == "report-summary-input":
        if not valor:
            raise PreventUpdate
        return _persistir_texto(
            estado, "resumen", textos.get("resumen"),
            flag_auto="resumen_auto",
        )

    if accion == "report-para-input":
        return _persistir_preparado_para(estado, textos.get("preparado"))

    if accion == "report-nombre-input":
        return _persistir_nombre_descarga(estado, textos.get("nombre"))

    # --- Plantilla ---
    if accion == "report-plantilla":
        return _cambiar_plantilla(estado, valor)

    # --- Cantidad de ranuras (rama interna heredada) ---
    # La UI ya no usa un dropdown ni un stepper de cantidad: el paginador
    # (➕ Nueva página / flechas) gestiona el conteo en
    # `gestionar_paginas_reporte`. Se conserva esta rama pura (contrato
    # de 9 valores y tests) como vía interna equivalente.
    if accion == "report-ranuras-cantidad":
        if valor is None:
            raise PreventUpdate

        try:
            cantidad = int(valor)
        except (TypeError, ValueError):
            raise PreventUpdate

        if cantidad not in CANTIDADES_RANURAS:
            raise PreventUpdate

        estado["total_ranuras"] = cantidad

        # El modelo dinámico (2026-12-06) exige que `ranuras` y
        # `paginas_extra` tengan EXACTAMENTE el largo del total: crecer
        # rellena con None y encoger recorta (las páginas se eliminan de
        # verdad, ya no hay "asignaciones ocultas").
        estado = normalizar_reporte(estado, user_id)
        return (estado,
                _exito(
                    f"El reporte muestra {cantidad} gráficas "
                    "(las asignaciones se conservan)."
                ),
                no_update, no_update, no_update, no_update,
                NO_TOCA_RANURAS, no_update, no_update)

    # --- Vaciar ---
    if accion == "clear-report":
        if not valor:
            raise PreventUpdate
        return _vaciar(estado)

    # --- Autocompletar con gráficas recientes (2026-11-30) ---
    if accion == "report-autofill":
        if not valor:
            raise PreventUpdate
        return _autocompletar(estado, items_ranuras)

    # --- Textos automáticos (necesitan la Bóveda, ya revalidada) ---
    if accion == "report-auto-intro":
        if not valor:
            raise PreventUpdate
        return _regenerar_automatico(
            estado, "texto_intro", "intro_auto", items_ranuras
        )

    if accion == "report-auto-conclusiones":
        if not valor:
            raise PreventUpdate
        return _regenerar_automatico(
            estado, "texto_conclusiones", "conclusiones_auto",
            items_ranuras,
        )

    # --- Redacción con IA (prototipo 2026-11-10) ---
    if accion == "report-auto-ia":
        if not valor:
            raise PreventUpdate
        return _redactar_con_ia(estado, items_ranuras)

    # --- Ranuras (dropdown de patrón) ---
    if isinstance(accion, dict) and accion.get("type") == "report-slot":
        return _asignar_ranura(
            estado, accion.get("index"), valor, items_ranuras
        )

    raise PreventUpdate


# ============================================================
# CALLBACK: GESTIÓN DEL REPORTE
# ============================================================

@app.callback(
    Output("report-store", "data", allow_duplicate=True),
    Output("report-message", "children", allow_duplicate=True),
    Output("report-title", "value"),
    Output("report-title-lista", "value"),
    Output("report-intro-input", "value"),
    Output("report-conclusiones-input", "value", allow_duplicate=True),
    Output({"type": "report-slot", "index": ALL}, "value",
           allow_duplicate=True),
    Output("report-para-input", "value"),  # octavo output
    Output({"type": "report-slot-mini", "index": ALL}, "children",
           allow_duplicate=True),
    Output({"type": "report-slot-aviso", "index": ALL}, "children",
           allow_duplicate=True),
    Output("report-nombre-input", "value"),  # undécimo (AL FINAL)
    Output("report-paginas-container", "children", allow_duplicate=True),
    # duodécimo: bloque de páginas (solo se reconstruye al VACIAR)
    Output("report-alcance", "children", allow_duplicate=True),
    Output("report-alcance", "style", allow_duplicate=True),
    Output({"type": "report-slot-lectura", "index": ALL}, "value",
           allow_duplicate=True),
    # Controles de PÁGINAS (2026-12-01): "Vaciar" también los
    # restablece; el resto de acciones los deja intactos.
    Output("report-pages-label", "children", allow_duplicate=True),
    Output("report-add-page", "disabled", allow_duplicate=True),
    Output("report-remove-page", "disabled", allow_duplicate=True),
    Output("report-prev-page", "disabled", allow_duplicate=True),
    Output("report-next-page", "disabled", allow_duplicate=True),
    Output("report-periodo-input", "value", allow_duplicate=True),
    Output("report-accion-input", "value", allow_duplicate=True),
    Output({"type": "report-page-title", "index": ALL}, "value",
           allow_duplicate=True),
    Output({"type": "report-page-comment", "index": ALL}, "value",
           allow_duplicate=True),
    Input("report-title", "n_blur"),
    Input("report-title-lista", "n_blur"),
    Input("report-intro-input", "n_blur"),
    Input("report-conclusiones-input", "n_blur"),
    Input("report-summary-input", "n_blur"),
    Input("report-nombre-input", "n_blur"),
    Input("report-plantilla", "value"),
    Input({"type": "report-slot", "index": ALL}, "value"),
    Input("clear-report", "n_clicks"),
    Input("report-auto-intro", "n_clicks"),
    Input("report-auto-conclusiones", "n_clicks"),
    Input("report-auto-ia", "n_clicks"),
    State("report-title", "value"),
    State("report-title-lista", "value"),
    State("report-intro-input", "value"),
    State("report-conclusiones-input", "value"),
    State("report-summary-input", "value"),
    State("report-para-input", "value"),  # state del campo
    State("report-nombre-input", "value"),  # state del campo nuevo
    State({"type": "report-slot", "index": ALL}, "value"),
    State("report-store", "data"),
    # Input nuevo AL FINAL (2026-11-30): no desplaza los argumentos
    # posicionales de las llamadas de tests anteriores.
    Input("report-autofill", "n_clicks"),
    prevent_initial_call=True,
)
def gestionar_reporte(
    _titulo_blur,
    _titulo_lista_blur,
    _intro_blur,
    _conclusiones_blur,
    _resumen_blur,
    _nombre_blur,
    _plantilla_cambio,
    _ranura_cambio,
    _vaciar_clicks,
    _auto_intro_clicks,
    _auto_conclusiones_clicks,
    _auto_ia_clicks,
    titulo_actual,
    titulo_lista_actual,
    intro_actual,
    conclusiones_actual,
    resumen_actual,
    preparado_actual,
    nombre_actual,
    values_ranuras,
    store,
    _autofill_clicks=None,
):
    require_session()

    user_id = session.get("user_id")
    disparo = ctx.triggered[0] if ctx.triggered else None
    accion = ctx.triggered_id

    # Las ranuras VIGENTES (del store crudo): la comparación decide si
    # la acción cambió algo o solo re-trabó lo que ya había.
    estado_vigente = normalizar_reporte(store, user_id)

    # Las acciones que recalculan textos automáticos necesitan las
    # gráficas de la Bóveda revalidadas, ALINEADAS con las posiciones
    # del store (recargar_ranuras es monkeypatcheable en tests). Para
    # una ranura en edición se revalidan los ids PROPUESTOS: con el
    # store viejo, asignar a una ranura vacía fallaba siempre (bug
    # corregido el 2026-11-06).
    items_ranuras = None
    graficas_hoja = None

    if accion == "report-autofill":
        # Una sola consulta: ya viene ordenada (recientes primero) y
        # filtrada por dueño en el servicio.
        items_ranuras = listar_graficas_recientes(user_id)

    elif accion in (
        "report-auto-intro",
        "report-auto-conclusiones",
        "report-auto-ia",
    ) or (
        isinstance(accion, dict)
        and accion.get("type") == "report-slot"
    ):
        ids = _ids_propuestos_de_disparo(
            accion,
            disparo.get("value") if disparo else None,
            estado_vigente["ranuras"],
        )

        if ids is None:
            # Textos e IA cuentan SOLO las gráficas visibles (los ids
            # ocultos de un conteo anterior no entran en el reporte).
            ids = ranuras_visibles(estado_vigente)

        items_ranuras = recargar_ranuras(ids, user_id)

    estado, mensaje, titulo, titulo_lista, intro, conclusiones, ranuras, preparado, nombre_salida = (
        procesar_accion_reporte(
            accion,
            disparo.get("value") if disparo else None,
            {
                "titulo": titulo_actual,
                "titulo_lista": titulo_lista_actual,
                "intro": intro_actual,
                "conclusiones": conclusiones_actual,
                "resumen": resumen_actual,
                "preparado": preparado_actual,
                "nombre": nombre_actual,
            },
            store,
            user_id,
            items_ranuras=items_ranuras,
        )
    )

    if accion == "report-autofill":
        # La lista de recientes alimentó la acción; el repintado exige
        # items ALINEADOS con cada ranura final, incluidas las ocultas.
        graficas_hoja = items_ranuras
        items_ranuras = _alinear_items_ranuras(
            estado["ranuras"], items_ranuras
        )

    # Los outputs de los dropdowns de ranura / miniaturas / avisos:
    # "no cambió = no repinta" (ver _salidas_ranuras).
    total = len(values_ranuras or [])

    ranuras_out, minis_out, avisos_out = _salidas_ranuras(
        estado_vigente["ranuras"],
        ranuras,
        estado,
        items_ranuras,
        total,
    )

    lecturas_out = _salidas_lecturas(
        estado_vigente["ranuras"],
        ranuras,
        estado,
        items_ranuras,
        total,
    )

    alcance_texto = alcance_estilo = no_update
    cambiaron_ranuras = (
        ranuras is not NO_TOCA_RANURAS
        and ranuras != estado_vigente["ranuras"]
    )

    if cambiaron_ranuras or accion == "clear-report":
        if accion == "clear-report":
            items_alcance = recargar_ranuras(
                ranuras_visibles(estado), user_id
            )
        else:
            items_alcance = items_ranuras

        alcance_texto = componer_alcance(estado, items_alcance)
        alcance_estilo = _estilo_alcance(alcance_texto)

    # Los controles de página, los campos de continuación y la HOJA
    # solo se reescriben al VACIAR: en el resto de acciones el usuario
    # puede estar escribiendo en ellos y no se le pisan.
    paginas_out = [no_update] * 5
    periodo_out = accion_out = no_update
    children_out = no_update

    # Los Output de PATRÓN (index=ALL) exigen SIEMPRE lista/tuple, una
    # entrada por componente renderizado: un `no_update` suelto hace
    # que Dash responda 500 y TODA la acción se pierda (bug 2026-12-05:
    # asignar ranura, Autocompletar y "↺ automático" "no respondían").
    # El largo de las salidas de patrón lo manda el RENDER anterior (los
    # componentes que Dash tiene montados), no el estado resultante:
    # "Vaciar" reduce las páginas y la hoja se reconstruye en la misma
    # respuesta. Los slots renderizados son `values_ranuras`; de ahí
    # salen las páginas y las continuaciones que existen AHORA.
    total_renderizado = len(values_ranuras or [])
    paginas_renderizadas = (
        max(1, total_renderizado // RANURAS_EJECUTIVO)
        if total_renderizado
        else paginas_de(estado_vigente)
    )
    largo_paginas = max(0, paginas_renderizadas - 1)
    titulos_paginas_out = [no_update] * largo_paginas
    comentarios_paginas_out = [no_update] * largo_paginas

    if accion == "clear-report":
        paginas_out = list(_controles_paginas(estado))
        periodo_out = estado["periodo"]
        accion_out = estado["accion_recomendada"]

        # La hoja vuelve a su única página inicial (misma fuente que el
        # render estático). Los dropdowns de ranura traen las opciones
        # de la Bóveda, igual que al entrar a la vista.
        children_out = bloques_paginas(
            estado, listar_graficas_recientes(user_id)
        )

        titulos_paginas_out = [
            pagina["titulo"] for pagina in estado["paginas_extra"]
        ]
        comentarios_paginas_out = [
            pagina["texto"] for pagina in estado["paginas_extra"]
        ]

        # El render viejo puede tener MÁS continuaciones que el nuevo:
        # el patrón exige una entrada por componente montado.
        titulos_paginas_out += [no_update] * (
            largo_paginas - len(titulos_paginas_out)
        )
        comentarios_paginas_out += [no_update] * (
            largo_paginas - len(comentarios_paginas_out)
        )

    elif (
        accion == "report-autofill"
        or (isinstance(accion, dict) and accion.get("type") == "report-slot")
    ) and (
        indice_pagina_cierre(estado) != indice_pagina_cierre(estado_vigente)
    ):
        # Conclusiones/Acción viven en la última página CON contenido
        # (2026-12-07): al asignar la primera gráfica (o el primer
        # texto) de una página nueva, el cierre CAMBIA de página. Sin
        # reconstruir la hoja se quedaría en la anterior hasta el
        # próximo cambio de página.
        children_out = bloques_paginas(
            estado, graficas_hoja or listar_graficas_recientes(user_id)
        )

    return (
        estado,
        mensaje,
        titulo,
        titulo_lista,
        intro,
        conclusiones,
        ranuras_out,
        preparado,
        minis_out,
        avisos_out,
        nombre_salida,    # undécimo: report-nombre-input.value
        # duodécimo: la HOJA completa (solo se reconstruye al VACIAR;
        # añadir/quitar/navegar páginas lo hace gestionar_paginas).
        children_out,
        alcance_texto,
        alcance_estilo,
        lecturas_out,
        *paginas_out,
        periodo_out,
        accion_out,
        titulos_paginas_out,
        comentarios_paginas_out,
    )


# ============================================================
# CALLBACK: PÁGINAS, LECTURAS CLAVE Y ALCANCE
# ============================================================

def _agregar_pagina(estado):
    """Añade una página VACÍA al final y salta a ella."""

    paginas = paginas_de(estado)

    if paginas >= MAX_PAGINAS_REPORTE:
        raise PreventUpdate

    estado["total_ranuras"] += RANURAS_EJECUTIVO
    estado["ranuras"].extend([None] * RANURAS_EJECUTIVO)
    estado["paginas_extra"].append({"titulo": "", "texto": ""})
    estado["pagina_actual"] = paginas + 1

    return estado


def _quitar_pagina_actual(estado):
    """Elimina la página VISIBLE (>=2) y recorre las posteriores.

    La página 1 no se puede borrar (es el documento base). Al quitar
    una página intermedia, las siguientes suben un lugar conservando
    sus gráficas y textos.
    """

    paginas = paginas_de(estado)
    actual = int(estado.get("pagina_actual") or 1)

    if paginas <= 1 or actual <= 1:
        raise PreventUpdate

    inicio = (actual - 1) * RANURAS_EJECUTIVO
    del estado["ranuras"][inicio:inicio + RANURAS_EJECUTIVO]
    del estado["paginas_extra"][actual - 2]
    estado["total_ranuras"] -= RANURAS_EJECUTIVO
    estado["pagina_actual"] = min(actual, paginas - 1)

    return estado


def _rotulo_paginas(estado):
    """Contador del paginador: "Página 1 de 4"."""

    return (
        f"Página {int(estado.get('pagina_actual') or 1)} "
        f"de {paginas_de(estado)}"
    )


def _controles_paginas(estado):
    """(label, add_disabled, remove_disabled, prev_disabled, next_disabled)."""

    paginas = paginas_de(estado)
    actual = int(estado.get("pagina_actual") or 1)

    return (
        _rotulo_paginas(estado),
        paginas >= MAX_PAGINAS_REPORTE,
        actual <= 1,
        actual <= 1,
        actual >= paginas,
    )


def _persistir_campos_pagina(
    estado,
    titulo,
    preparado,
    intro,
    conclusiones,
    titulos_pagina,
    comentarios_pagina,
    lecturas,
    periodo,
    accion_texto,
):
    """
    Guarda lo que está en pantalla antes de reconstruir la hoja.

    Al añadir/eliminar una página se remontan los bloques: leer los
    campos como State evita perder texto que aún no se había
    desenfocado.
    """

    if titulo is not None:
        estado["titulo"] = str(titulo).strip()

    if preparado is not None:
        estado["preparado_para"] = str(preparado).strip()

    if intro is not None:
        estado["texto_intro"] = str(intro)

    if conclusiones is not None:
        estado["texto_conclusiones"] = str(conclusiones)

    if periodo is not None:
        estado["periodo"] = str(periodo).strip()[:200]

    if accion_texto is not None:
        estado["accion_recomendada"] = str(accion_texto).strip()[:4000]

    for indice, valor in enumerate(titulos_pagina or []):
        if indice < len(estado["paginas_extra"]):
            estado["paginas_extra"][indice]["titulo"] = (
                str(valor or "").strip()[:200]
            )

    for indice, valor in enumerate(comentarios_pagina or []):
        if indice < len(estado["paginas_extra"]):
            estado["paginas_extra"][indice]["texto"] = str(valor or "")[:4000]

    for indice, valor in enumerate(lecturas or []):
        if indice < len(estado["ranuras"]) and estado["ranuras"][indice]:
            estado["lecturas"][estado["ranuras"][indice]] = str(
                valor or ""
            )[:4000]

    return estado


@app.callback(
    Output("report-store", "data", allow_duplicate=True),
    Output("report-message", "children", allow_duplicate=True),
    Output("report-conclusiones-input", "value", allow_duplicate=True),
    Output("report-paginas-container", "children", allow_duplicate=True),
    Output("report-pages-label", "children", allow_duplicate=True),
    Output("report-add-page", "disabled", allow_duplicate=True),
    Output("report-remove-page", "disabled", allow_duplicate=True),
    Output("report-prev-page", "disabled", allow_duplicate=True),
    Output("report-next-page", "disabled", allow_duplicate=True),
    Output({"type": "report-page-block", "index": ALL}, "style",
           allow_duplicate=True),
    Output("report-alcance", "children", allow_duplicate=True),
    Output("report-alcance", "style", allow_duplicate=True),
    Input("report-add-page", "n_clicks"),
    Input("report-remove-page", "n_clicks"),
    Input("report-prev-page", "n_clicks"),
    Input("report-next-page", "n_clicks"),
    Input({"type": "report-page-title", "index": ALL}, "n_blur"),
    Input({"type": "report-page-comment", "index": ALL}, "n_blur"),
    Input({"type": "report-slot-lectura", "index": ALL}, "n_blur"),
    Input("report-periodo-input", "n_blur"),
    Input("report-accion-input", "n_blur"),
    State({"type": "report-page-title", "index": ALL}, "value"),
    State({"type": "report-page-comment", "index": ALL}, "value"),
    State({"type": "report-slot-lectura", "index": ALL}, "value"),
    State("report-periodo-input", "value"),
    State("report-accion-input", "value"),
    State("report-store", "data"),
    State("report-title", "value"),
    State("report-para-input", "value"),
    State("report-intro-input", "value"),
    State("report-conclusiones-input", "value"),
    prevent_initial_call=True,
)
def gestionar_paginas_reporte(
    _add,
    _remove,
    _prev,
    _next,
    _titulo_pagina_blur,
    _comentario_pagina_blur,
    _lectura_blur,
    _periodo_blur,
    _accion_blur,
    titulos_pagina,
    comentarios_pagina,
    lecturas,
    periodo,
    accion_texto,
    store=None,
    titulo_actual=None,
    preparado_actual=None,
    intro_actual=None,
    conclusiones_actual=None,
):
    require_session()

    user_id = session.get("user_id")
    estado = normalizar_reporte(store, user_id)
    accion = ctx.triggered_id
    disparo = ctx.triggered[0] if ctx.triggered else None

    mensaje = no_update
    conclusiones_out = no_update
    children_out = no_update
    alcance_texto = alcance_estilo = no_update

    # La lista de bloques renderizados ANTES de esta respuesta manda el
    # largo de la salida de patrón de estilos.
    estilos_out = [no_update] * paginas_de(estado)

    if accion in (
        "report-add-page",
        "report-remove-page",
        "report-prev-page",
        "report-next-page",
    ):
        if accion == "report-add-page":
            if not _add:
                raise PreventUpdate

            _persistir_campos_pagina(
                estado, titulo_actual, preparado_actual, intro_actual,
                conclusiones_actual, titulos_pagina, comentarios_pagina,
                lecturas, periodo, accion_texto,
            )
            _agregar_pagina(estado)
            mensaje = _exito(
                f"Página {estado['pagina_actual']} añadida. Puedes "
                "usar una o dos gráficas."
            )
            children_out = bloques_paginas(
                estado, listar_graficas_recientes(user_id)
            )

        elif accion == "report-remove-page":
            if not _remove:
                raise PreventUpdate

            _persistir_campos_pagina(
                estado, titulo_actual, preparado_actual, intro_actual,
                conclusiones_actual, titulos_pagina, comentarios_pagina,
                lecturas, periodo, accion_texto,
            )
            _quitar_pagina_actual(estado)
            mensaje = _exito(
                "Página eliminada. Sus gráficas y textos ya no forman "
                "parte del reporte."
            )
            children_out = bloques_paginas(
                estado, listar_graficas_recientes(user_id)
            )

        elif accion == "report-prev-page":
            if not _prev:
                raise PreventUpdate

            _persistir_campos_pagina(
                estado, titulo_actual, preparado_actual, intro_actual,
                conclusiones_actual, titulos_pagina, comentarios_pagina,
                lecturas, periodo, accion_texto,
            )
            estado["pagina_actual"] = max(
                1, int(estado.get("pagina_actual") or 1) - 1
            )
            estilos_out = estilos_paginas(estado)

        else:  # report-next-page
            if not _next:
                raise PreventUpdate

            _persistir_campos_pagina(
                estado, titulo_actual, preparado_actual, intro_actual,
                conclusiones_actual, titulos_pagina, comentarios_pagina,
                lecturas, periodo, accion_texto,
            )
            estado["pagina_actual"] = min(
                paginas_de(estado),
                int(estado.get("pagina_actual") or 1) + 1,
            )
            estilos_out = estilos_paginas(estado)

        # El alcance no cambia al navegar ni al crear/eliminar páginas:
        # no toca las ranuras visibles ni el periodo.

    elif accion == "report-periodo-input":
        if not disparo or not disparo.get("value"):
            raise PreventUpdate

        estado["periodo"] = str(periodo or "").strip()[:200]

        items_alcance = recargar_ranuras(
            ranuras_visibles(estado), user_id
        )
        alcance_texto = componer_alcance(estado, items_alcance)
        alcance_estilo = _estilo_alcance(alcance_texto)

    elif accion == "report-accion-input":
        if not disparo or not disparo.get("value"):
            raise PreventUpdate

        estado["accion_recomendada"] = str(accion_texto or "").strip()[:4000]

        mensaje = _exito("Acción recomendada guardada en el reporte.")

    elif isinstance(accion, dict) and accion.get("type") in (
        "report-page-title", "report-page-comment"
    ):
        if not disparo or not disparo.get("value"):
            raise PreventUpdate

        try:
            indice = int(accion.get("index"))
        except (TypeError, ValueError):
            raise PreventUpdate

        if not (0 <= indice < len(estado["paginas_extra"])):
            raise PreventUpdate

        if accion["type"] == "report-page-title":
            valores = titulos_pagina or []
            campo = "titulo"
        else:
            valores = comentarios_pagina or []
            campo = "texto"

        if indice >= len(valores):
            raise PreventUpdate

        # Los mismos topes de la normalización: el store no debe crecer
        # sin límite con texto pegado en el navegador.
        tope = 200 if campo == "titulo" else 4000
        estado["paginas_extra"][indice][campo] = str(
            valores[indice] or ""
        )[:tope]

    elif isinstance(accion, dict) and accion.get("type") == "report-slot-lectura":
        if not disparo or not disparo.get("value"):
            raise PreventUpdate

        try:
            indice = int(accion.get("index"))
        except (TypeError, ValueError):
            raise PreventUpdate

        valores = lecturas or []

        if not (0 <= indice < estado["total_ranuras"]) or indice >= len(valores):
            raise PreventUpdate

        item_id = estado["ranuras"][indice]

        if not item_id:
            raise PreventUpdate

        # Solo se edita la presentación EN ESTE REPORTE; el comentario
        # original de la Bóveda queda intacto.
        estado["lecturas"][item_id] = str(valores[indice] or "")[:4000]
        mensaje = _exito("Lectura clave guardada en el reporte.")

        if estado["conclusiones_auto"]:
            items = recargar_ranuras(ranuras_visibles(estado), user_id)
            estado["texto_conclusiones"] = _textos_automaticos(
                items, estado["lecturas"]
            )["conclusiones"]
            conclusiones_out = estado["texto_conclusiones"]

    else:
        raise PreventUpdate

    (
        etiqueta,
        add_disabled,
        remove_disabled,
        prev_disabled,
        next_disabled,
    ) = _controles_paginas(estado)

    return (
        estado,
        mensaje,
        conclusiones_out,
        children_out,
        etiqueta,
        add_disabled,
        remove_disabled,
        prev_disabled,
        next_disabled,
        estilos_out,
        alcance_texto,
        alcance_estilo,
    )


# ============================================================
# CALLBACK: "✨ REDACTAR CON IA" EN UNA PÁGINA DE CONTINUACIÓN
# ============================================================

@app.callback(
    Output("report-store", "data", allow_duplicate=True),
    Output("report-message", "children", allow_duplicate=True),
    Output({"type": "report-page-comment", "index": ALL}, "value",
           allow_duplicate=True),
    Input({"type": "report-page-ia", "index": ALL}, "n_clicks"),
    State({"type": "report-page-comment", "index": ALL}, "value"),
    State({"type": "report-page-title", "index": ALL}, "value"),
    State("report-store", "data"),
    State("report-title", "value"),
    State("report-para-input", "value"),
    State("report-periodo-input", "value"),
    prevent_initial_call=True,
)
def redactar_pagina_ia(
    _clics,
    comentarios_pagina,
    titulos_pagina,
    store,
    titulo_actual,
    preparado_actual,
    periodo_actual,
):
    """
    Botón "✨ Redactar con IA" de una PÁGINA DE CONTINUACIÓN
    (2026-12-07): redacta SOLO el texto de esa página a partir de los
    hechos YA CALCULADOS de las gráficas de su par de ranuras. No toca
    Introducción, Conclusiones ni Acción recomendada.

    El botón es el permiso: reemplaza el texto de la página. Sin
    llave / sin gráficas en la página / fallo de red o cuota: aviso no
    destructivo y nada más cambia.

    La respuesta SIEMPRE lleva una entrada por textarea montado en
    `report-page-comment` (Output de patrón): un `no_update` suelto
    haría fallar toda la respuesta.
    """

    require_session()

    user_id = session.get("user_id")
    accion = ctx.triggered_id
    disparo = ctx.triggered[0] if ctx.triggered else None

    valores_salida = [no_update] * len(comentarios_pagina or [])

    if not (isinstance(accion, dict)
            and accion.get("type") == "report-page-ia"):
        raise PreventUpdate

    # Guard anti-disparo-fantasma: al remontar la hoja los botones
    # nacen con n_clicks=0 y el callback se re-dispara.
    if not disparo or not disparo.get("value"):
        raise PreventUpdate

    try:
        indice = int(accion.get("index"))
    except (TypeError, ValueError):
        raise PreventUpdate

    estado = normalizar_reporte(store, user_id)

    if not (0 <= indice < len(estado["paginas_extra"])):
        raise PreventUpdate

    # Guarda lo que está en pantalla antes de tocar el store (al pulsar
    # el botón el textarea de la página ya perdió el foco, pero el
    # callback de blur puede no haber llegado aún).
    _persistir_campos_pagina(
        estado, titulo_actual, preparado_actual, None, None,
        titulos_pagina, comentarios_pagina, None, periodo_actual, None,
    )

    def _sin_cambios(mensaje):
        return estado, mensaje, valores_salida

    if not llm.disponible():
        return _sin_cambios(_aviso(
            "La redacción con IA no está configurada en este equipo."
        ))

    inicio = (indice + 1) * RANURAS_EJECUTIVO
    ids = estado["ranuras"][inicio:inicio + RANURAS_EJECUTIVO]
    items_pagina = recargar_ranuras(ids, user_id)

    titulo_anterior = (
        estado["paginas_extra"][indice - 1]["titulo"]
        if indice > 0
        else estado["titulo"]
    )

    paquete = llm.paquete_de_pagina(
        items_pagina,
        estado["titulo"],
        numero_pagina=indice + 2,
        total_paginas=paginas_de(estado),
        titulo_anterior=titulo_anterior,
        preparado_para=estado.get("preparado_para", ""),
        periodo=estado.get("periodo", ""),
        lecturas=estado.get("lecturas"),
    )

    if paquete is None:
        return _sin_cambios(_aviso(
            "Asigna al menos una gráfica en esta página antes de "
            "redactar con IA."
        ))

    texto, error = llm.redactar_continuacion(paquete)

    if error:
        return _sin_cambios(_aviso(error))

    estado["paginas_extra"][indice]["texto"] = texto

    if indice < len(valores_salida):
        valores_salida[indice] = texto

    return (
        estado,
        _exito(
            f"✨ Texto de la página {indice + 2} redactado con IA. "
            "Edítalo si prefieres afinarlo a mano."
        ),
        valores_salida,
    )



# ============================================================
# CALLBACK: VISIBILIDAD POR PLANTILLA
# ============================================================

def _visibilidad_por_plantilla(plantilla):
    """(estilo del panel ejecutivo, estilo del panel lista)."""

    return (
        {"display": "block"} if plantilla == "ejecutivo" else {"display": "none"},
        {"display": "block"} if plantilla == "lista" else {"display": "none"},
    )


@app.callback(
    Output("report-panel-ejecutivo", "style"),
    Output("report-panel-lista", "style"),
    Input("report-plantilla", "value"),
    prevent_initial_call=True,
)
def mostrar_panel_plantilla(plantilla):
    require_session()

    panel_ejecutivo, panel_lista = _visibilidad_por_plantilla(plantilla)

    return panel_ejecutivo, panel_lista


# ============================================================
# CALLBACK: LISTA CLÁSICA (plantilla "lista")
# ============================================================

@app.callback(
    Output("report-items", "children"),
    Input("report-store", "data"),
    prevent_initial_call=True,
)
def renderizar_lista_reporte(data):
    """
    Refresca la lista heredada cuando cambia el store. Al montar la
    vista la lista ya viene pintada (State de la navegación).
    """

    require_session()

    return construir_lista_reporte(data, session.get("user_id"))


# ============================================================
# CALLBACK: DESCARGA DEL PDF
# ============================================================

def descargar_reporte(
    n_clicks,
    store,
    titulo,
    titulo_lista,
    intro,
    conclusiones,
    resumen,
    preparado=None,
):
    """
    Descarga con REVALIDACIÓN en servidor, re-leyendo la Bóveda para el
    contenido de las ranuras (dueño y existencia): lo que guarda el
    navegador no se confía. Invocable en tests sin runtime de Dash.

    `preparado` es el campo "Preparado para" del store (se lee del store
    si no se pasa explícitamente).
    """

    user_id = session.get("user_id")
    estado = normalizar_reporte(store, user_id)

    titulo_resuelto = (
        (titulo or titulo_lista or "").strip()
        or estado["titulo"]
        or "Reporte de análisis"
    )

    preparado_resuelto = (
        (preparado or estado["preparado_para"]).strip()
        if preparado or estado.get("preparado_para")
        else ""
    )

    # ============ PLANTILLA EJECUTIVO ============
    if estado["plantilla"] == "ejecutivo":

        # Ranuras visibles ALINEADAS (con huecos): así cada continuación
        # recibe exactamente las gráficas de su par, no las primeras N
        # compactadas. Los huecos (ids vacíos) no se consultan ni se
        # estampan.
        ids = estado["ranuras"][:estado["total_ranuras"]]

        if not any(ids):
            return no_update, _aviso(
                "Asigna al menos una gráfica de tu Bóveda antes de "
                "descargar el reporte."
            )

        items_ranuras = recargar_ranuras(ids, user_id)

        for posicion, (item_id, item) in enumerate(zip(ids, items_ranuras)):

            if item_id and item is None:
                return no_update, _aviso(
                    f"La gráfica asignada a la ranura {posicion + 1} ya "
                    "no está disponible en tu Bóveda. Elige otra antes "
                    "de descargar."
                )

        # Extraer los archivos de origen de las gráficas para la línea
        archivos_origen = [
            (item.get("payload") or {}).get("archivo")
            for item in items_ranuras
            if item and (item.get("payload") or {}).get("archivo")
        ]
        archivos_origen = list(dict.fromkeys(archivos_origen))

        try:

            figuras_pagina_1 = _figuras_desde_items(
                items_ranuras[:RANURAS_EJECUTIVO], estado.get("lecturas")
            )
            paginas_extra = _paginas_extra_para_pdf(estado, items_ranuras)
            alcance = componer_alcance(estado, items_ranuras)

            pdf = construir_pdf_dashboard(
                titulo=titulo_resuelto,
                texto_intro=(
                    intro if intro is not None else estado["texto_intro"]
                ),
                ranuras=figuras_pagina_1,
                paginas_extra=paginas_extra,
                texto_conclusiones=(
                    conclusiones if conclusiones is not None
                    else estado["texto_conclusiones"]
                ),
                archivo_origen=archivos_origen,
                preparado_para=preparado_resuelto,
                accion_recomendada=estado["accion_recomendada"],
                alcance=alcance,
            )

        except Exception as error:

            return no_update, user_facing_error(
                "No se pudo generar el reporte PDF",
                error,
            )

    # ============ PLANTILLA LISTA (herencia) ============
    else:

        if not estado["items"]:
            return no_update, _aviso(
                "Este reporte de lista no tiene gráficas guardadas."
            )

        try:

            figuras = [
                {
                    "titulo": item["descripcion"],
                    "comentario": item["comentario"],
                    "imagen_png": base64.b64decode(
                        item["imagen_b64"], validate=True
                    ),
                }
                for item in estado["items"]
            ]

            pdf = construir_pdf(
                titulo=titulo_resuelto,
                resumen=resumen if resumen is not None else estado["resumen"],
                figuras=figuras,
                archivo=estado["archivo"],
            )

        except Exception as error:

            return no_update, user_facing_error(
                "No se pudo generar el reporte PDF",
                error,
            )

    # Copia best-effort en la Bóveda del usuario (nada bloquea la
    # descarga; bajo pytest no toca la red). El nombre sale del campo
    # "Nombre del archivo" de la vista Reportes (o el fallback).
    nombre_pdf = _nombre_pdf(
        estado.get("nombre_descarga"), estado.get("archivo")
    )

    from callbacks.boveda import guardar_pdf_en_boveda

    guardar_pdf_en_boveda(pdf, nombre_pdf, user_id)

    # Escritorio (ventana pywebview): diálogo nativo "Guardar como…".
    # Web/pytest/fallo: entregar_descarga cae a web_output (o a
    # dcc.send_bytes). Devuelve None si ya escribió al destino nativo.
    download = entregar_descarga(
        pdf,
        nombre_pdf,
        filtros=("Documento PDF (*.pdf)",),
        web_output=dcc.send_bytes(pdf, nombre_pdf),
    )

    if download is None:
        return no_update, _exito(
            "Reporte PDF guardado en el destino elegido."
        )

    return download, _exito("Reporte PDF generado.")


@app.callback(
    Output("download-pdf", "data", allow_duplicate=True),
    Output("report-message", "children", allow_duplicate=True),
    Input("download-pdf-button", "n_clicks"),
    State("report-store", "data"),
    State("report-title", "value"),
    State("report-title-lista", "value"),
    State("report-intro-input", "value"),
    State("report-conclusiones-input", "value"),
    State("report-summary-input", "value"),
    State("report-para-input", "value"),
    prevent_initial_call=True,
)
def descargar_reporte_callback(n_clicks, store, titulo, titulo_lista,
                               intro, conclusiones, resumen, preparado):
    require_session()

    if not n_clicks:
        raise PreventUpdate

    return descargar_reporte(
        n_clicks,
        store,
        titulo,
        titulo_lista,
        intro,
        conclusiones,
        resumen,
        preparado,
    )
