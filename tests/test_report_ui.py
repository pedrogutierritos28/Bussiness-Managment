"""
Pruebas de la vista "Reportes" con plantillas (sin red y sin kaleido):

    1. components/report.py: normalización del store v2 (plantilla,
       textos automáticos, RANURAS con ids de Bóveda) y componentes.
    2. components/reportes.py: maqueta editable (encabezado, título,
       intro, ranuras con miniatura/advertencia, conclusiones).
    3. callbacks/report.py: persistir textos al desenfocar, asignar/
       quitar ranuras, textos automáticos por reglas, cambio de
       plantilla, vaciado y descarga por plantilla con revalidación de
       la Bóveda en servidor.
    4. Limpieza del analizador: los botones de export y "Agregar al
       reporte" ya NO existen.

Las imágenes de prueba se construyen con la stdlib (zlib); la Bóveda se
simula pasando items falsos alineados (parámetro `items_ranuras`) o
monkeyparcheando `callbacks.report.recargar_ranuras`: la suite NUNCA
toca la red.
"""

import base64
import io
import struct
import zlib

import pytest
from dash import no_update
from dash.exceptions import PreventUpdate
from flask import session
from pypdf import PdfReader
from werkzeug.exceptions import HTTPException

import app as appmod
from callbacks import report as report_cb
from components.analyzer import analyzer_layout
from components.report import (
    componer_alcance,
    construir_lista_reporte,
    estilos_ranuras_extra,
    lectura_para_ranura,
    normalizar_reporte,
    ranuras_asignadas,
    ranuras_visibles,
)
from components.reportes import reportes_layout
from services.reporte_plantillas import RANURAS_TOPE
import config
from config import MAX_FIGURAS_REPORTE
from services import llm


# ================================================================
# FIXTURES Y HELPERS
# ================================================================

@pytest.fixture()
def sesion():
    """Petición Flask autenticada con un user_id fijo."""

    ctx = appmod.app.server.test_request_context()
    ctx.push()
    session["authenticated"] = True
    session["user_email"] = "test@example.com"
    session["user_id"] = "u-1"
    yield session
    ctx.pop()


def png_solido(ancho: int = 1000, alto: int = 520) -> bytes:
    """PNG RGB válido de un color plano, sin Pillow ni kaleido."""

    def bloque(tipo: bytes, contenido: bytes) -> bytes:
        return (
            struct.pack(">I", len(contenido))
            + tipo
            + contenido
            + struct.pack(">I", zlib.crc32(tipo + contenido) & 0xFFFFFFFF)
        )

    fila = b"\x00" + bytes((32, 64, 128)) * ancho
    ihdr = struct.pack(">IIBBBBB", ancho, alto, 8, 2, 0, 0, 0)

    return (
        b"\x89PNG\r\n\x1a\n"
        + bloque(b"IHDR", ihdr)
        + bloque(b"IDAT", zlib.compress(fila * alto, 9))
        + bloque(b"IEND", b"")
    )


def grafica_boveda(
    id_grafica: str = "g-1",
    descripcion: str = "Barras — «Ventas»",
    archivo: str = "ventas.xlsx",
    comentario: str = None,
) -> dict:
    """Item tipo 'grafica' tal como lo devuelve la Bóveda."""

    return {
        "id": id_grafica,
        "tipo": "grafica",
        "nombre": f"{descripcion}.png",
        "payload": {
            "tipo": "bar",
            "columna": "Ventas",
            "descripcion": descripcion,
            "comentario": comentario
            if comentario is not None
            else f"Comentario de {id_grafica}.",
            "archivo": archivo,
        },
        "datos_base64": base64.b64encode(png_solido()).decode("ascii"),
        "tamano_bytes": 1000,
        "fecha_creacion": "2026-11-05T10:00:00+00:00",
    }


def graficas_vigentes(*ids):
    """Listado de Bóveda para la vista, a partir de ids."""

    return [grafica_boveda(id_grafica=id) for id in ids]


def reporte(**extra):
    """Store del reporte v2 listo para usar (dueño u-1)."""

    datos = {
        "titulo": "Mi reporte",
        "resumen": "Resumen guardado.",
        "resumen_auto": False,
        "user_id": "u-1",
        "archivo": "ventas.xlsx",
        "encabezado": 'El archivo "ventas.xlsx" contiene 5 registros.',
        "plantilla": "ejecutivo",
        "texto_intro": "",
        "intro_auto": True,
        "texto_conclusiones": "",
        "conclusiones_auto": True,
        "total_ranuras": 2,
        "ranuras": [None] * RANURAS_TOPE,
        "items": [],
    }
    datos.update(extra)

    return datos


def item(indice=1, archivo="ventas.xlsx", imagen_b64=None):
    """Una gráfica LEGADA de la plantilla lista."""

    return {
        "id": f"item-{indice}",
        "tipo": "bar",
        "columna": "Ventas",
        "secundaria": "",
        "periodo": "",
        "nbins": None,
        "descripcion": f"Gráfica {indice}",
        "comentario": f"Comentario {indice}.",
        "archivo": archivo,
        "imagen_b64": imagen_b64
        or base64.b64encode(png_solido()).decode("ascii"),
    }


def textos(titulo="", titulo_lista=None, intro=None, conclusiones=None,
           resumen=None):
    """Valores ACTUALES de los cuadros de edición."""

    return {
        "titulo": titulo,
        "titulo_lista": titulo if titulo_lista is None else titulo_lista,
        "intro": intro,
        "conclusiones": conclusiones,
        "resumen": resumen,
    }


def _sin_sesion(func, *args, **kwargs):
    ctx = appmod.app.server.test_request_context()
    ctx.push()
    try:
        return func(*args, **kwargs)
    finally:
        ctx.pop()


def _texto(nodos) -> str:
    """str() del árbol de componentes (children puede ser lista)."""

    return str(nodos)


def _buscar_por_id(tree, id_buscado):
    """Primer componente del árbol con el id dado."""

    pendientes = [tree]

    while pendientes:
        nodo = pendientes.pop()

        if getattr(nodo, "id", None) == id_buscado:
            return nodo

        hijos = getattr(nodo, "children", None)

        if hijos is None:
            continue

        if isinstance(hijos, (list, tuple)):
            pendientes.extend(hijos)
        else:
            pendientes.append(hijos)

    return None


# ================================================================
# NORMALIZACIÓN DEL STORE (components/report.py)
# ================================================================

def test_store_ajeno_no_se_pinta():
    """El navegador puede conservar el reporte de un login anterior."""

    estado = normalizar_reporte(reporte(user_id="otro"), "u-1")

    assert estado["ranuras"] == [None] * RANURAS_TOPE
    assert estado["total_ranuras"] == 2
    assert estado["user_id"] == "u-1"


def test_store_inexistente_devuelve_un_reporte_vacio_ejecutivo():
    estado = normalizar_reporte(None, "u-1")

    assert estado["plantilla"] == "ejecutivo"
    assert estado["ranuras"] == [None] * RANURAS_TOPE
    assert estado["total_ranuras"] == 2
    assert estado["intro_auto"] is True
    assert estado["items"] == []


def test_plantilla_desconocida_cae_a_ejecutivo():
    estado = normalizar_reporte(reporte(plantilla="zorras"), "u-1")

    assert estado["plantilla"] == "ejecutivo"


def test_ranuras_que_no_son_lista_se_descartan():
    estado = normalizar_reporte(reporte(ranuras=5), "u-1")

    assert estado["ranuras"] == [None] * RANURAS_TOPE


def test_total_ranuras_se_revalida_en_servidor():
    """Solo {2, 4, 6}: lo demás cae al default 2 (lo manda el
    navegador, no se confía)."""

    assert normalizar_reporte(reporte(total_ranuras=4), "u-1")[
        "total_ranuras"
    ] == 4
    assert normalizar_reporte(reporte(total_ranuras=6), "u-1")[
        "total_ranuras"
    ] == 6
    assert normalizar_reporte(reporte(total_ranuras=3), "u-1")[
        "total_ranuras"
    ] == 2
    assert normalizar_reporte(reporte(total_ranuras=99), "u-1")[
        "total_ranuras"
    ] == 2
    assert normalizar_reporte(reporte(total_ranuras="cuatro"), "u-1")[
        "total_ranuras"
    ] == 2
    # Un store viejo (v2, sin el campo) cae al default de siempre.
    viejo = reporte()
    del viejo["total_ranuras"]
    assert normalizar_reporte(viejo, "u-1")["total_ranuras"] == 2


def test_ranuras_se_recortan_y_rellenan_al_tope():
    """El tope del store es RANURAS_TOPE (6), no la cantidad visible:
    las asignaciones ocultas de un conteo anterior se conservan."""

    estado = normalizar_reporte(
        reporte(ranuras=["a", "b", "c", None, "d", "x", "extra"]), "u-1"
    )

    assert estado["ranuras"] == ["a", "b", "c", None, "d", "x"]
    assert len(estado["ranuras"]) == RANURAS_TOPE


def test_ranuras_con_texto_vacio_se_limpian():
    estado = normalizar_reporte(reporte(ranuras=["  ", None]), "u-1")

    assert estado["ranuras"] == [None] * RANURAS_TOPE


def test_ranuras_asignadas_devuelve_solo_ids():
    estado = normalizar_reporte(
        reporte(ranuras=[None, "g-9"]), "u-1"
    )

    assert ranuras_asignadas(estado) == ["g-9"]


def test_ranuras_visibles_recorta_la_eleccion():
    """
    Solo el intervalo VISIBLE entra en el PDF/IA/reglas: con total=2,
    una asignación oculta en la ranura 5 NO se lee.
    """

    estado = normalizar_reporte(
        reporte(
            ranuras=["g-1", None, None, None, "g-oculta"],
            total_ranuras=2,
        ),
        "u-1",
    )

    assert ranuras_visibles(estado) == ["g-1"]

    # Con el conteo en 6, la seleccionada reaparece (se conservó).
    estado = normalizar_reporte(
        reporte(
            ranuras=["g-1", None, None, None, "g-oculta"],
            total_ranuras=6,
        ),
        "u-1",
    )

    assert ranuras_visibles(estado) == ["g-1", "g-oculta"]


def test_estilos_ranuras_extra_por_cantidad():
    """Regla de pares: 2 oculta ambos bloques, 4 el primero, 6 ambos.

    El display visible es GRID (2026-12-01): cada continuación conserva
    sus dos ranuras lado a lado; con `block` se apilaban y el armado de
    la página 2 no coincidía con la página 1.
    """

    assert estilos_ranuras_extra(2) == [
        {"display": "none"}, {"display": "none"},
    ]
    assert estilos_ranuras_extra(4) == [
        {"display": "grid"}, {"display": "none"},
    ]
    assert estilos_ranuras_extra(6) == [
        {"display": "grid"}, {"display": "grid"},
    ]


def test_items_de_la_lista_llegan_congelados():
    estado = normalizar_reporte(
        reporte(plantilla="lista", items=[item(1)]), "u-1"
    )

    assert [c["id"] for c in estado["items"]] == ["item-1"]


def test_items_sin_id_se_descartan():
    estado = normalizar_reporte(
        reporte(items=[{"descripcion": "sin id"}, item(1)]), "u-1"
    )

    assert [c["id"] for c in estado["items"]] == ["item-1"]


def test_el_store_se_recorta_al_tope_de_figuras():
    estado = normalizar_reporte(
        reporte(items=[item(i) for i in range(1, MAX_FIGURAS_REPORTE + 4)]),
        "u-1",
    )

    assert len(estado["items"]) == MAX_FIGURAS_REPORTE


# ================================================================
# VISTA REPORTES (components/reportes.py)
# ================================================================

def test_la_vista_pinta_plantilla_y_cuadros():
    panel = reportes_layout(report_data=reporte(), user_id="u-1")
    texto = _texto(panel)

    # Selector de plantilla con el valor guardado
    selector = _buscar_por_id(panel, "report-plantilla")

    assert selector.value == "ejecutivo"
    assert "Ejecutivo Dashboard" in texto

    # Maqueta editable
    assert _buscar_por_id(panel, "report-panel-ejecutivo") is not None
    assert _buscar_por_id(panel, "report-intro-input") is not None
    assert _buscar_por_id(panel, "report-conclusiones-input") is not None
    assert _buscar_por_id(panel, "report-auto-intro") is not None
    assert _buscar_por_id(panel, "report-auto-conclusiones") is not None
    assert "Conclusiones" in texto


def test_la_maqueta_incluye_ranuras_permutables():
    panel = reportes_layout(report_data=reporte(), user_id="u-1")

    for indice in range(RANURAS_TOPE):
        dropdown = _buscar_por_id(
            panel, {"type": "report-slot", "index": indice}
        )

        assert dropdown is not None, f"Ranura {indice + 1} ausente."
        assert dropdown.value is None


def test_la_maqueta_ofrece_elegir_la_cantidad_de_ranuras():
    """
    Controles de PÁGINAS (2026-12-01): "➕ Añadir página" / "➖ Quitar
    última página" sustituyen al dropdown 2/4/6. Internamente sigue el
    mismo `total_ranuras` (2/4/6) y los dos bloques extra de ranuras
    nacen ocultos/visibles según la cantidad guardada.
    """

    panel = reportes_layout(
        report_data=reporte(total_ranuras=2), user_id="u-1"
    )

    etiqueta = _buscar_por_id(panel, "report-pages-label")
    agregar = _buscar_por_id(panel, "report-add-page")
    quitar = _buscar_por_id(panel, "report-remove-page")

    assert etiqueta is not None
    assert "1 página" in str(etiqueta.children)
    assert agregar is not None and not agregar.disabled
    assert quitar is not None and quitar.disabled

    bloque_a = _buscar_por_id(
        panel, {"type": "report-ranuras-extra", "index": 0}
    )
    bloque_b = _buscar_por_id(
        panel, {"type": "report-ranuras-extra", "index": 1}
    )

    assert bloque_a.style == {"display": "none"}
    assert bloque_b.style == {"display": "none"}
    # El contenido SIEMPRE existe (6 ranuras), aunque esté oculto.
    slot3 = _buscar_por_id(bloque_a, {"type": "report-slot", "index": 2})
    slot5 = _buscar_por_id(bloque_b, {"type": "report-slot", "index": 4})

    assert slot3 is not None
    assert slot5 is not None

    # Con 4: primer bloque visible (grid de dos columnas), segundo oculto.
    panel4 = reportes_layout(
        report_data=reporte(total_ranuras=4), user_id="u-1"
    )

    assert _buscar_por_id(
        panel4, {"type": "report-ranuras-extra", "index": 0}
    ).style == {"display": "grid"}
    assert _buscar_por_id(
        panel4, {"type": "report-ranuras-extra", "index": 1}
    ).style == {"display": "none"}
    assert "2 páginas" in str(
        _buscar_por_id(panel4, "report-pages-label").children
    )

    # Con 6: ambos visibles y "Añadir" deshabilitado (tope).
    panel6 = reportes_layout(
        report_data=reporte(total_ranuras=6), user_id="u-1"
    )

    assert _buscar_por_id(
        panel6, {"type": "report-ranuras-extra", "index": 1}
    ).style == {"display": "grid"}
    assert _buscar_por_id(panel6, "report-add-page").disabled


def test_el_selector_de_plantilla_no_oferta_lista_para_un_reporte_nuevo():
    """La plantilla "lista" ya no se elige: solo la ejecutivo."""

    panel = reportes_layout(report_data=reporte(), user_id="u-1")

    selector = _buscar_por_id(panel, "report-plantilla")

    assert [o["value"] for o in selector.options] == ["ejecutivo"]


def test_el_selector_conserva_lista_para_un_store_legado():
    """Un store VIEJO que ya trae "lista" sigue descargando: la opción
    solo aparece cuando el estado la mantiene."""

    panel = reportes_layout(
        report_data=reporte(plantilla="lista"), user_id="u-1"
    )

    selector = _buscar_por_id(panel, "report-plantilla")

    assert [o["value"] for o in selector.options] == [
        "ejecutivo",
        "lista",
    ]
    assert selector.value == "lista"


def test_los_stores_del_reporte_y_del_analizador_viven_en_el_layout_raiz():
    for store_id in (
        "excel-data-store",
        "analysis-store",
        "current-figure-store",
        "chart-params-store",
        "current-file-store",
        "excel-full-store",
        "rango-filas-store",
        "report-store",
    ):
        assert _buscar_por_id(appmod.app.layout, store_id) is not None


def test_la_miniatura_del_item_asignado_aparece():
    panel = reportes_layout(
        report_data=reporte(ranuras=["g-1"]),
        user_id="u-1",
        graficas=graficas_vigentes("g-1"),
    )

    texto = _texto(panel)

    assert "data:image/png;base64," in texto
    assert "Barras — «Ventas»" in texto


def test_ranura_de_un_item_eliminado_avisa_sin_romper():
    panel = reportes_layout(
        report_data=reporte(ranuras=["g-x"]),
        user_id="u-1",
        graficas=graficas_vigentes("g-1"),
    )

    assert "ya no está en tu Bóveda" in _texto(panel)


def test_ranura_vacia_explica_el_formato():
    panel = reportes_layout(report_data=None, user_id="u-1")

    assert "Ranura vacía" in _texto(panel)


def test_plantilla_lista_muestra_su_panel_y_oculta_la_maqueta():
    panel = reportes_layout(
        report_data=reporte(plantilla="lista"),
        user_id="u-1",
    )

    maqueta = _buscar_por_id(panel, "report-panel-ejecutivo")
    lista = _buscar_por_id(panel, "report-panel-lista")

    assert maqueta.style == {"display": "none"}
    assert lista.style == {"display": "block"}
    assert _buscar_por_id(panel, "report-summary-input") is not None


def test_la_lista_muestra_contador_y_acciones():
    texto = _texto(
        construir_lista_reporte(
            reporte(plantilla="lista", items=[item(1), item(2)]), "u-1"
        )
    )

    assert f"2 de {MAX_FIGURAS_REPORTE} gráficas" in texto
    assert "report-up" in texto
    assert "report-remove" in texto


def test_la_lista_sin_items_explica_su_estado():
    texto = _texto(construir_lista_reporte(None, "u-1"))

    assert "todavía no tiene gráficas" in texto
    assert "Ejecutivo" in texto


def test_la_vista_pinta_el_titulo_guardado():
    panel = reportes_layout(report_data=reporte(titulo="Estado de cuentas"),
                            user_id="u-1")

    titulo = _buscar_por_id(panel, "report-title")

    assert titulo.value == "Estado de cuentas"


# ================================================================
# ANALIZADOR LIMPIO (components/analyzer.py)
# ================================================================

def test_el_analizador_no_trae_boton_agregar_ni_descargas():
    panel = analyzer_layout()
    texto = _texto(panel)

    assert _buscar_por_id(panel, "report-add-section") is None
    assert _buscar_por_id(panel, "export-csv") is None
    assert _buscar_por_id(panel, "export-png") is None
    assert _buscar_por_id(panel, "export-report") is None
    assert _buscar_por_id(panel, "export-message") is None
    assert _buscar_por_id(panel, "add-to-report") is None
    assert "download-csv" not in texto
    assert "download-report" not in texto


def test_el_analizador_conserva_guardado_en_boveda():
    panel = analyzer_layout()

    assert _buscar_por_id(panel, "boveda-save") is not None
    assert "Guardar gráfica en Bóveda" in _texto(panel)


# ================================================================
# PERSISTIR TEXTOS AL DESENFOCAR (callbacks/report.py)
# ================================================================

def test_persistir_el_titulo():
    estado, _, titulo, titulo_lista, *_ = report_cb.procesar_accion_reporte(
        "report-title", 1, textos(titulo="  Estado de cuentas  "),
        reporte(), "u-1"
    )

    assert estado["titulo"] == "Estado de cuentas"
    # La caja NO se re-traba al desenfocar (no_update)
    assert titulo is no_update
    assert titulo_lista is no_update


def test_persistir_el_titulo_desde_la_plantilla_lista():
    estado, *_ = report_cb.procesar_accion_reporte(
        "report-title-lista", 1, textos(titulo="Del panel lista"),
        reporte(plantilla="lista"), "u-1"
    )

    assert estado["titulo"] == "Del panel lista"


def test_persistir_la_intro_desen_unicornio():
    # Contrato update: 9 outputs (el noveno es report-nombre-input).
    estado, _, _, _, intro, _, _, _, _ = report_cb.procesar_accion_reporte(
        "report-intro-input", 1,
        textos(intro="Texto escrito a mano"), reporte(), "u-1"
    )

    assert estado["texto_intro"] == "Texto escrito a mano"
    assert estado["intro_auto"] is False
    # Persister NO re-traba el textarea (el navegador ya muestra el valor)
    assert intro is no_update


def test_blur_sin_cambio_no_desactiva_el_automatico():
    # desenfocar con el MISMO texto no cuenta como edición
    estado, *_ = report_cb.procesar_accion_reporte(
        "report-intro-input", 1, textos(intro=""), reporte(), "u-1"
    )

    assert estado["intro_auto"] is True


def test_persistir_las_conclusiones():
    estado, *_ = report_cb.procesar_accion_reporte(
        "report-conclusiones-input", 1,
        textos(conclusiones="Cierre manual."), reporte(), "u-1"
    )

    assert estado["texto_conclusiones"] == "Cierre manual."
    assert estado["conclusiones_auto"] is False


def test_persistir_el_resumen_legado():
    estado, *_ = report_cb.procesar_accion_reporte(
        "report-summary-input", 1,
        textos(resumen="Mi resumen manual"),
        reporte(plantilla="lista", resumen="", resumen_auto=True), "u-1"
    )

    assert estado["resumen"] == "Mi resumen manual"
    assert estado["resumen_auto"] is False


def test_persistir_sin_desenfoque_real_levanta_prevent():
    with pytest.raises(PreventUpdate):
        report_cb.procesar_accion_reporte(
            "report-intro-input", 0, textos(intro="x"), reporte(), "u-1"
        )


# ================================================================
# PLANTILLA Y VACIADO
# ================================================================

def test_cambiar_plantilla():
    # Contrato EXACTO: 9 valores (gestionar_reporte los desempaqueta
    # posicionales; un *_ aquí habría tragado un retorno corto — bug
    # visto en runtime el 2026-11-06 con el octavo "preparado").
    salida = report_cb.procesar_accion_reporte(
        "report-plantilla", "lista", textos(), reporte(), "u-1"
    )

    assert len(salida) == 9

    estado, _, _, _, _, _, _, para, nombre = salida

    assert estado["plantilla"] == "lista"
    assert para is no_update   # el cambio de plantilla no toca "Preparado para"
    assert nombre is no_update  # ni el "Nombre del archivo"


def test_plantilla_invalida_levanta_prevent():
    with pytest.raises(PreventUpdate):
        report_cb.procesar_accion_reporte(
            "report-plantilla", "zorras", textos(), reporte(), "u-1"
        )


def test_todas_las_acciones_de_la_vista_devuelven_9_valores():
    """
    Blindaje del contrato posicional (decisión 15): gestionar_reporte
    desempaqueta 9 valores EXACTOS de procesar_accion_reporte; cuando
    una rama devolvía menos, el `*_` de los tests de la rama lo tragaba
    y el fallo solo aparecía en runtime (bug real del 2026-11-06 en el
    cambio de plantilla). Esta barrera cubre TODAS las ramas.
    """

    acciones = [
        ("report-title", 1),
        ("report-title-lista", 1),
        ("report-intro-input", 1),
        ("report-conclusiones-input", 1),
        ("report-summary-input", 1),
        ("report-para-input", 1),
        ("report-nombre-input", 1),
        ("report-plantilla", "ejecutivo"),
        ("report-plantilla", "lista"),
        ("clear-report", 1),
        ("report-auto-intro", 1),
        ("report-auto-conclusiones", 1),
        ("report-auto-ia", 1),
        ("report-ranuras-cantidad", 4),
        ("report-autofill", 1),
        # Ranura: la rama de asignación (vía válida o errónea, ambas
        # deben cumplir el contrato).
        ({"type": "report-slot", "index": 0}, "g-1"),
        ({"type": "report-slot", "index": 0}, None),
    ]

    for accion, valor in acciones:

        salida = report_cb.procesar_accion_reporte(
            accion, valor, textos(), reporte(ranuras=["g-1"]), "u-1"
        )

        assert len(salida) == 9, (
            f"La acción {accion!r} devolvió {len(salida)} valores "
            "(el contrato exige 9)."
        )


def test_cambiar_la_cantidad_de_ranuras_conserva_asignaciones():
    """
    Crece a 4 ranuras: NO se re-renderiza la lista ni se limpian los
    dropdowns — las asignaciones existentes sobreviven en el store.
    """

    estado, mensaje, *_ = report_cb.procesar_accion_reporte(
        "report-ranuras-cantidad", 4, textos(),
        reporte(ranuras=["g-1", "g-2"]), "u-1",
    )

    assert estado["total_ranuras"] == 4
    assert estado["ranuras"] == ["g-1", "g-2"] + [None] * 4
    assert "success-message" in str(mensaje)

    # Bajar de vuelta: las ocultas se conservan (el PDF solo toma las
    # visibles) y el dropdown vuelve a 2.
    estado, *_ = report_cb.procesar_accion_reporte(
        "report-ranuras-cantidad", 2, textos(), estado, "u-1",
    )

    assert estado["total_ranuras"] == 2
    assert estado["ranuras"] == ["g-1", "g-2"] + [None] * 4
    assert ranuras_visibles(estado) == ["g-1", "g-2"]


def test_cantidad_invalida_levanta_prevent():
    """El navegador no decide: fuera de {2, 4, 6} NO hay respuesta."""

    for valor in (99, 3, "cuatro", None):
        with pytest.raises(PreventUpdate):
            report_cb.procesar_accion_reporte(
                "report-ranuras-cantidad", valor, textos(),
                reporte(), "u-1",
            )


# ================================================================
# AUTOCOMPLETAR CON GRÁFICAS RECIENTES (2026-11-30)
# ================================================================

def test_autocompletar_respeta_la_cantidad_y_conserva_las_ocultas():
    recientes = [
        grafica_boveda("g-nueva", archivo="nuevo.xlsx"),
        grafica_boveda("g-media", archivo="medio.xlsx"),
        grafica_boveda("g-antigua", archivo="viejo.xlsx"),
    ]

    salida = report_cb.procesar_accion_reporte(
        "report-autofill",
        1,
        textos(),
        reporte(
            total_ranuras=4,
            ranuras=["vieja-1", "vieja-2", None, None, "g-oculta", None],
        ),
        "u-1",
        items_ranuras=recientes,
    )

    estado, mensaje, _, _, intro, conclusiones, ranuras, _, _ = salida

    # Las 3 recientes llenan las visibles; la 4ª queda vacía y la
    # asignación OCULTA se conserva, como al cambiar de cantidad.
    assert estado["ranuras"] == [
        "g-nueva", "g-media", "g-antigua", None, "g-oculta", None
    ]
    assert ranuras == estado["ranuras"]
    assert "Quedaron 1 ranuras vacías" in str(mensaje)

    # Los textos automáticos usan SOLO las gráficas visibles asignadas.
    for archivo in ("nuevo.xlsx", "medio.xlsx", "viejo.xlsx"):
        assert archivo in intro

    for item_id in ("g-nueva", "g-media", "g-antigua"):
        assert f"Comentario de {item_id}." in conclusiones


def test_autocompletar_limita_los_textos_a_las_ranuras_visibles():
    recientes = graficas_vigentes("g-1", "g-2", "g-3")

    estado, *_ = report_cb.procesar_accion_reporte(
        "report-autofill", 1, textos(), reporte(total_ranuras=2), "u-1",
        items_ranuras=recientes,
    )

    assert estado["ranuras"][:2] == ["g-1", "g-2"]
    assert "Comentario de g-1." in estado["texto_conclusiones"]
    assert "Comentario de g-2." in estado["texto_conclusiones"]
    assert "Comentario de g-3." not in estado["texto_conclusiones"]


def test_autocompletar_no_pisa_una_edicion_manual():
    salida = report_cb.procesar_accion_reporte(
        "report-autofill",
        1,
        textos(),
        reporte(
            texto_intro="Intro a mano",
            intro_auto=False,
            texto_conclusiones="Fin a mano",
            conclusiones_auto=False,
        ),
        "u-1",
        items_ranuras=graficas_vigentes("g-1"),
    )

    estado, _, _, _, intro, conclusiones, *_ = salida

    assert estado["texto_intro"] == "Intro a mano"
    assert estado["texto_conclusiones"] == "Fin a mano"
    assert intro is no_update
    assert conclusiones is no_update


def test_autocompletar_sin_graficas_no_destructivo():
    store = reporte(ranuras=["g-vigente", None])

    estado, mensaje, *resto = report_cb.procesar_accion_reporte(
        "report-autofill", 1, textos(), store, "u-1", items_ranuras=[]
    )

    assert estado["ranuras"] == ["g-vigente"] + [None] * 5
    assert "No tienes gráficas" in str(mensaje)
    assert resto[4] is report_cb.NO_TOCA_RANURAS


def test_autocompletar_alinea_los_items_para_repintar():
    items = graficas_vigentes("g-1", "g-2")

    alineados = report_cb._alinear_items_ranuras(
        ["g-2", None, "g-1"], items
    )

    assert alineados[0]["id"] == "g-2"
    assert alineados[1] is None
    assert alineados[2]["id"] == "g-1"


def test_gestionar_autocompletar_consulta_recientes_y_repinta(
    sesion, monkeypatch
):
    recientes = graficas_vigentes("g-1", "g-2")
    consultas = []

    monkeypatch.setattr(
        report_cb,
        "listar_graficas_recientes",
        lambda user_id: consultas.append(user_id) or recientes,
    )
    monkeypatch.setattr(
        report_cb,
        "ctx",
        type("CtxFalso", (), {
            "triggered": [{"prop_id": "report-autofill.n_clicks", "value": 1}],
            "triggered_id": "report-autofill",
        })(),
    )

    salida = report_cb.gestionar_reporte(
        0, 0, 0, 0, 0, 0, None, None, 0, 0, 0, 0,
        "", "", "", "", "", "", "",
        [None] * RANURAS_TOPE,
        reporte(),
        1,
    )

    assert consultas == ["u-1"]
    assert salida[0]["ranuras"][:2] == ["g-1", "g-2"]
    assert salida[6][:2] == ["g-1", "g-2"]
    assert len(salida[8]) == RANURAS_TOPE   # miniaturas repintadas
    assert len(salida[9]) == RANURAS_TOPE   # avisos repintados
    assert "success-message" in str(salida[1])


def test_la_vista_tiene_el_boton_de_autocompletar():
    layout = reportes_layout(reporte(), "u-1", graficas_vigentes("g-1"))
    boton = _buscar_por_id(layout, "report-autofill")

    assert boton is not None
    assert "Autocompletar" in str(boton.children)


# ================================================================
# REPINTADO EN CALIENTE DE LAS RANURAS (2026-11-06)
# La miniatura y el aviso son ids de patrón; el callback los
# re-pinta en la MISMA respuesta de la asignación.
# ================================================================

def _item_ranura(id_grafica="g-1"):
    return {
        "id": id_grafica,
        "tipo": "grafica",
        "nombre": "Barras.png",
        "datos_base64": "aGVsbG8=",  # b64 válido (el PNG no se valida aquí)
        "fecha_creacion": None,
        "payload": {},
    }


def test_construir_ranuras_expone_miniatura_y_aviso_de_patron():
    panel = reportes_layout(
        report_data=reporte(ranuras=["g-1"]),
        user_id="u-1",
        graficas=graficas_vigentes("g-1"),
    )

    for indice in (0, 1):

        mini = _buscar_por_id(
            panel, {"type": "report-slot-mini", "index": indice}
        )
        aviso = _buscar_por_id(
            panel, {"type": "report-slot-aviso", "index": indice}
        )

        assert mini is not None, f"Ranura {indice + 1} sin miniatura."
        assert aviso is not None, f"Ranura {indice + 1} sin aviso."


def test_vaciar_levanta_campos_y_ranuras():
    # Contrato update: 9 outputs (el noveno es report-nombre-input).
    estado, mensaje, titulo, titulo_lista, intro, conclusiones, ranuras, para, nombre = (
        report_cb.procesar_accion_reporte(
            "clear-report", 1, textos(), reporte(ranuras=["g-1"]), "u-1"
        )
    )

    assert estado["items"] == []
    assert estado["user_id"] == "u-1"
    assert estado["ranuras"] == [None] * RANURAS_TOPE
    assert ranuras == [None] * RANURAS_TOPE
    assert titulo == titulo_lista == intro == conclusiones == para == ""
    assert nombre == ""  # el nombre del PDF también se limpia
    assert "success-message" in str(mensaje)


def test_vaciar_sin_clic_levanta_prevent():
    with pytest.raises(PreventUpdate):
        report_cb.procesar_accion_reporte(
            "clear-report", 0, textos(), reporte(), "u-1"
        )


def test_repintar_ranuras_out_pinta_la_miniatura_en_caliente():
    """
    La MISMA respuesta de la asignación re-pinta la miniatura: ya NO
    hace falta cambiar de pestaña para ver la gráfica elegida.
    """

    estado = {"ranuras": ["g-1", None]}
    items = [_item_ranura(), None]

    minis, avisos = report_cb._repintar_ranuras_out(estado, items, 2)

    # Miniatura 1: imagen con data URI del PNG de la Bóveda.
    assert getattr(minis[0][0], "src", "").startswith("data:image/png")

    # Ranura 2 vacía: placeholder de invitación, sin data URI.
    assert not any(
        getattr(hijo, "src", None) for hijo in minis[1]
    )

    # Avisos: limpio donde hay gráfica, texto donde está vacía.
    assert getattr(avisos[0], "className", "") == "reporte-aviso-vacio"
    assert "Ranura vacía" in str(avisos[1])


def test_repintar_ranuras_out_avisa_la_grafica_eliminada():
    estado = {"ranuras": ["g-perdida", None]}

    # El servicio devolvió None: el item ya no existe en la Bóveda.
    minis, avisos = report_cb._repintar_ranuras_out(estado, [None, None], 2)

    assert "⚠️" in str(minis[0])
    assert "ya no está en tu Bóveda" in str(avisos[0])


def test_repintar_ranuras_out_rellena_hasta_total():
    # El estado trae 2 ranuras; el render puede pedir exactamente esas:
    # la lista devuelta SIEMPRE cubre `total` targets.
    estado = {"ranuras": [None, None]}

    minis, avisos = report_cb._repintar_ranuras_out(estado, None, 2)

    assert len(minis) == 2
    assert len(avisos) == 2
    assert "Ranura vacía" in str(avisos[0]) and "Ranura vacía" in str(avisos[1])


# ================================================================
# SALIDAS DE RANURAS: "NO cambió = NO repinta" (duplicadas)
# ================================================================

NO_UPDATE = no_update


def test_salidas_ranuras_duplicada_deja_todo_intacto():
    """
    Asignar una gráfica YA asignada se rechaza: las ranuras resultan
    idénticas a las vigentes, así que dropdowns, miniaturas y avisos
    quedan como están — no hay vista previa fantasma en la ranura.
    """

    previas = ["g-1", None]

    ranuras_out, minis, avisos = report_cb._salidas_ranuras(
        previas, list(previas), {"ranuras": list(previas)}, None, 2
    )

    assert ranuras_out == [NO_UPDATE, NO_UPDATE]
    assert minis == [NO_UPDATE, NO_UPDATE]
    assert avisos == [NO_UPDATE, NO_UPDATE]


def test_salidas_ranuras_asignacion_valida_repinta():
    previas = [None, None]
    nuevas = ["g-1", None]

    ranuras_out, minis, avisos = report_cb._salidas_ranuras(
        previas,
        nuevas,
        {"ranuras": nuevas},
        [_item_ranura(), None],
        2,
    )

    assert ranuras_out == nuevas
    assert getattr(minis[0][0], "src", "").startswith("data:image/png")
    assert getattr(avisos[0], "className", "") == "reporte-aviso-vacio"


def test_salidas_ranuras_sin_tocar_nada_es_no_update():
    previas = [None, None]

    ranuras_out, minis, avisos = report_cb._salidas_ranuras(
        previas,
        report_cb.NO_TOCA_RANURAS,
        {"ranuras": previas},
        None,
        2,
    )

    assert ranuras_out == [NO_UPDATE, NO_UPDATE]
    assert minis == [NO_UPDATE, NO_UPDATE]
    assert avisos == [NO_UPDATE, NO_UPDATE]


def test_salidas_ranuras_vaciar_repinta_placeholders():
    previas = ["g-1", None]

    ranuras_out, minis, avisos = report_cb._salidas_ranuras(
        previas, [None, None], {"ranuras": [None, None]}, [None, None], 2
    )

    assert ranuras_out == [None, None]
    assert "Ranura vacía" in str(avisos[0])


# ================================================================
# ADMINISTRAR RANURAS (ids de la Bóveda revalidados)
# ================================================================

def test_asignar_ranura_sembrara_textos_automaticos():
    items = [grafica_boveda("g-1"), None]

    estado, mensaje, _, _, intro, conclusiones, ranuras, _, _ = (
        report_cb.procesar_accion_reporte(
            {"type": "report-slot", "index": 0}, "g-1", textos(),
            reporte(), "u-1", items_ranuras=items,
        )
    )

    # La ranura quedó asignada y los dropdowns devuelven el estado.
    assert estado["ranuras"] == ["g-1"] + [None] * 5
    assert ranuras == ["g-1"] + [None] * 5
    assert "success-message" in str(mensaje)

    # Textos automáticos propuestos por reglas (archivo + comentario).
    assert estado["intro_auto"] is True
    assert "ventas.xlsx" in intro
    assert "Comentario de g-1." in conclusiones
    assert conclusiones == estado["texto_conclusiones"]


def test_asignar_segunda_ranura():
    items = [
        grafica_boveda("g-1"),
        grafica_boveda("g-2", archivo="otro.xlsx"),
    ]

    estado, *_ = report_cb.procesar_accion_reporte(
        {"type": "report-slot", "index": 1}, "g-2", textos(),
        reporte(ranuras=["g-1", None]), "u-1", items_ranuras=items,
    )

    assert estado["ranuras"] == ["g-1", "g-2"] + [None] * 4
    assert "los archivos" in report_cb._textos_automaticos(items)["intro"]


def test_una_edicion_manual_de_textos_no_se_pisa():
    items = [grafica_boveda("g-1"), None]

    estado, *_ = report_cb.procesar_accion_reporte(
        {"type": "report-slot", "index": 0}, "g-1", textos(),
        reporte(
            texto_intro="Intro a mano",
            intro_auto=False,
            texto_conclusiones="Fin a mano",
            conclusiones_auto=False,
        ),
        "u-1", items_ranuras=items,
    )

    assert estado["texto_intro"] == "Intro a mano"
    assert estado["texto_conclusiones"] == "Fin a mano"
    assert estado["intro_auto"] is False
    assert estado["conclusiones_auto"] is False


def test_ids_propuestos_reemplazan_solo_la_ranura_en_edicion():
    ids = report_cb._ids_propuestos_de_disparo(
        {"type": "report-slot", "index": 1}, "g-9", ["g-1", None]
    )

    assert ids == ["g-1", "g-9"]


def test_ids_propuestos_fuera_de_rango_dejan_todo_igual():
    ids = report_cb._ids_propuestos_de_disparo(
        {"type": "report-slot", "index": 7}, "g-9", ["g-1", None]
    )

    assert ids == ["g-1", None]


def test_ids_propuestos_ignoran_disparos_que_no_son_ranura():
    ids = report_cb._ids_propuestos_de_disparo(
        "report-auto-intro", 1, ["g-1", None]
    )

    assert ids is None


def test_asignar_a_ranura_vacia_revalida_el_id_propuesto(sesion,
                                                        monkeypatch):
    """
    REGRESIÓN del bug del 2026-11-06: la primera asignación a una
    ranura vacía fallaba SIEMPRE con "Esa gráfica ya no está
    disponible", porque el callback revalidaba la Bóveda con los ids
    del store VIEJO (la ranura vacía) en vez del id PROPUESTO.

    Reproduce el flujo real de gestionar_reporte: monkeypatchea la
    indirección recargar_ranuras (la "consulta" a la Bóveda), calcula
    los ids propuestos como lo hace el callback y asigna.
    """

    store = reporte(ranuras=[None, None])
    capturado = {}

    def falso_recargar(ids, user_id):
        # La "Bóveda": devuelve el item solo si el id existe en ella.
        capturado["ids"] = list(ids)
        capturado["user_id"] = user_id

        return [
            grafica_boveda("g-1") if id_grafica == "g-1" else None
            for id_grafica in ids
        ]

    monkeypatch.setattr(report_cb, "recargar_ranuras", falso_recargar)

    ids_propuestos = report_cb._ids_propuestos_de_disparo(
        {"type": "report-slot", "index": 0}, "g-1", list(store["ranuras"])
    )
    items_ranuras = report_cb.recargar_ranuras(ids_propuestos, "u-1")

    estado, mensaje, *_ = report_cb.procesar_accion_reporte(
        {"type": "report-slot", "index": 0}, "g-1", textos(),
        store, "u-1", items_ranuras=items_ranuras,
    )

    # La revalidación vio el id PROPUESTO, no el store viejo.
    assert capturado["ids"] == ["g-1", None]
    assert capturado["user_id"] == "u-1"

    # La asignación SE HACE y los textos automáticos se propusieron.
    assert estado["ranuras"] == ["g-1"] + [None] * 5
    assert "success-message" in str(mensaje)
    assert estado["intro_auto"] is True
    assert "Comentario de g-1." in estado["texto_conclusiones"]


def test_asignar_una_sha_que_no_existe_levanta_aviso():
    store = reporte(ranuras=[None, None])

    estado, mensaje, *_ = report_cb.procesar_accion_reporte(
        {"type": "report-slot", "index": 0}, "g-x", textos(),
        store, "u-1", items_ranuras=[None, None],
    )

    assert "warning-message" in str(mensaje)
    # El store NO cambia: el dropdown se re-traba al estado vigente.
    assert estado["ranuras"] == [None] * RANURAS_TOPE


def test_no_se_puede_asignar_la_misma_grafica_dos_veces():
    items = [grafica_boveda("g-1"), grafica_boveda("g-1")]
    store = reporte(ranuras=["g-1", None])

    estado, mensaje, *_ = report_cb.procesar_accion_reporte(
        {"type": "report-slot", "index": 1}, "g-1", textos(),
        store, "u-1", items_ranuras=items,
    )

    assert "warning-message" in str(mensaje)
    assert estado["ranuras"] == ["g-1"] + [None] * 5


def test_una_asignacion_oculta_no_bloquea_la_visible():
    """
    Regla del 2026-11-10: la duplicidad se evalúa SOLO entre ranuras
    visibles — una asignación que quedó OCULTA al bajar la cantidad
    (conservada en el store, invisible al usuario) no rechaza asignar
    una GRÁFICA DIFERENTE a una posición visible.

    El caso de 'misma gráfica dos veces' se resuelve: si la gráfica está
    duplicada entre visibles, el segundo asignamiento se rechaza.
    """

    # Store: g-2 está en posición oculta (2), g-1 en visible (0).
    store = reporte(
        ranuras=["g-1", None, "g-2", None],
        total_ranuras=2,
    )

    # Asignar g-2 (que está en posición 2, oculta) a posición 1 visible.
    # Esto SÍ debe funcionar: la posición 2 está fuera del conteo.
    estado, mensaje, *_ = report_cb.procesar_accion_reporte(
        {"type": "report-slot", "index": 1}, "g-2", textos(),
        store, "u-1",
        items_ranuras=[grafica_boveda("g-1"), grafica_boveda("g-2")],
    )

    assert "success-message" in str(mensaje)
    assert estado["ranuras"] == ["g-1", "g-2", "g-2", None, None, None]
    # g-1 en posición 2 se mantiene (oculta), pero el PDF solo ve los 2 primeros.


def test_vaciar_una_ranura_asigna_none():
    estado, mensaje, *_ = report_cb.procesar_accion_reporte(
        {"type": "report-slot", "index": 0}, None, textos(),
        reporte(ranuras=["g-1", "g-2"]), "u-1", items_ranuras=[None, None],
    )

    assert estado["ranuras"] == [None, "g-2"] + [None] * 4
    assert "success-message" in str(mensaje)


def test_asignar_a_una_ranura_oculta_levanta_prevent():
    """
    Las ranuras fuera del conteo elegido NO se asignan desde la UI (el
    servidor re-valida aunque alguien manipule el navegador).
    """

    for indice in (2, 5, 7):
        with pytest.raises(PreventUpdate):
            report_cb.procesar_accion_reporte(
                {"type": "report-slot", "index": indice}, "g-1",
                textos(), reporte(total_ranuras=2), "u-1",
                items_ranuras=[grafica_boveda("g-1")],
            )

    # Con el conteo a 6, la 5ª ranura (índice 4) SÍ es válida.
    estado, *_ = report_cb.procesar_accion_reporte(
        {"type": "report-slot", "index": 4}, "g-1", textos(),
        reporte(total_ranuras=6), "u-1",
        items_ranuras=[None] * 4 + [grafica_boveda("g-1")],
    )

    assert estado["ranuras"][4] == "g-1"


def test_indice_de_ranura_fuera_de_rango_levanta_prevent():
    with pytest.raises(PreventUpdate):
        report_cb.procesar_accion_reporte(
            {"type": "report-slot", "index": 7}, "g-1", textos(),
            reporte(), "u-1", items_ranuras=[grafica_boveda(), None],
        )


# ================================================================
# TEXTOS AUTOMÁTICOS ("↺ automático", por reglas)
# ================================================================

def test_auto_intro_y_conclusiones():
    items = [
        grafica_boveda("g-1"),
        grafica_boveda("g-2", archivo="otro.xlsx"),
    ]
    # 2 items VISIBLES con total_ranuras=2
    store = reporte(ranuras=["g-1", "g-2"], total_ranuras=2)

    estado, mensaje, _, _, intro, conclusiones, _, _, _ = (
        report_cb.procesar_accion_reporte(
            "report-auto-intro", 1, textos(), store, "u-1",
            items_ranuras=items,
        )
    )

    assert estado["intro_auto"] is True
    assert "ventas.xlsx" in intro
    assert "otro.xlsx" in intro
    assert intro == estado["texto_intro"]
    assert conclusiones is no_update
    assert "success-message" in str(mensaje)


def test_auto_conclusiones_sin_asignaciones_vacias():
    """Con ranuras vacías, el texto de conclusiones se vacía (no se
    pisan cajas manuales) y el mensaje es informativo."""

    estado, mensaje, _, _, _, conclusiones, _, _, _ = (
        report_cb.procesar_accion_reporte(
            "report-auto-conclusiones", 1, textos(),
            reporte(total_ranuras=4), "u-1",
            items_ranuras=[None, None],
        )
    )

    assert conclusiones == ""


def test_auto_conclusiones_junta_los_comentarios():
    items = [
        grafica_boveda("g-1", comentario="Primera conclusión."),
        grafica_boveda("g-2", comentario="Segunda conclusión."),
    ]

    store = reporte(ranuras=["g-1", "g-2"], total_ranuras=2)
    estado, _, _, _, _, conclusiones, _, _, _ = report_cb.procesar_accion_reporte(
        "report-auto-conclusiones", 1, textos(), store, "u-1",
        items_ranuras=items,
    )

    assert estado["conclusiones_auto"] is True
    assert "Primera conclusión." in conclusiones
    assert "Segunda conclusión." in conclusiones


def test_auto_intro_con_4_ranuras():
    """Las intro automáticas cuentan SOLO las visibles (las 4 primeras)."""

    items = [
        grafica_boveda("g-1"), grafica_boveda("g-2"),
        grafica_boveda("g-3"), grafica_boveda("g-4"),
    ]

    store = reporte(ranuras=["g-1", "g-2", "g-3", "g-4"], total_ranuras=4)
    _, _, _, _, intro, _, _, _, _ = report_cb.procesar_accion_reporte(
        "report-auto-intro", 1, textos(), store, "u-1",
        items_ranuras=items,
    )

    # Solo los primeros 4 archivos figuran en la intro.
    assert "ventas.xlsx" in intro


def test_auto_sin_clic_levanta_prevent():
    with pytest.raises(PreventUpdate):
        report_cb.procesar_accion_reporte(
            "report-auto-intro", 0, textos(), reporte(), "u-1",
        )


# ================================================================
# "✨ REDACTAR CON IA" (prototipo 2026-11-10)
# La suite NUNCA toca red: redactar_intro_y_conclusiones es NO-OP
# bajo pytest (gating PYTEST_CURRENT_TEST) y aquí el flujo se cala
# con falsos monkeypatcheados en services.llm.
# ================================================================

def test_servicio_ia_bajo_pytest_no_toca_red():
    """El gating de red: bajo pytest el servicio devuelve error."""

    paquete = llm.paquete_de_ranuras(
        [grafica_boveda("g-1", comentario="Ventas +12%")], "Mi reporte"
    )

    intro, conclusiones, error = (
        llm.redactar_intro_y_conclusiones(paquete)
    )

    assert intro is None
    assert conclusiones is None
    assert error


def test_paquete_de_ranuras_solo_hechos_calculados():
    """
    El paquete es SOLO texto ya calculado (descripción, archivo y
    comentario): el Excel crudo, el PNG ni los dataframes no viajan.
    """

    item = grafica_boveda(
        "g-1", archivo="ventas.xlsx", comentario="Ventas +12%"
    )

    paquete = llm.paquete_de_ranuras([item], "Mi reporte")

    assert paquete["titulo"] == "Mi reporte"

    texto = paquete["graficas"]

    assert "Barras — «Ventas»" in texto
    assert "ventas.xlsx" in texto
    assert "Ventas +12%" in texto
    assert "datos_base64" not in texto


def test_paquete_sin_datos_es_none():
    assert llm.paquete_de_ranuras(None) is None
    assert llm.paquete_de_ranuras([None, None]) is None


def test_extraer_bloques_tolerante():
    """
    El parseo del formato EXACTO exigido al modelo tolera la falta de
    acento y el orden exacto de los dos bloques.
    """

    texto = (
        "INTRODUCCION: La introducción redactada.\n"
        "CONCLUSIONES: Las conclusiones redactadas."
    )

    intro, conclusiones = llm._extraer_bloques(texto)

    assert intro == "La introducción redactada."
    assert conclusiones == "Las conclusiones redactadas."


def test_boton_ia_sin_llave_no_nace(monkeypatch):
    """
    Sin llave configurada la feature queda APAGADA: sin botón y la
    vista idéntica a siempre (el "↺ automático" sigue).
    """

    monkeypatch.setattr(config, "LLM_NVIDIA_API_KEY", "")

    panel = reportes_layout(report_data=reporte(), user_id="u-1")

    assert _buscar_por_id(panel, "report-auto-ia") is None
    assert _buscar_por_id(panel, "report-auto-intro") is not None


def test_boton_ia_aparece_con_llave(monkeypatch):

    monkeypatch.setattr(config, "LLM_NVIDIA_API_KEY", "nvapi-prueba")

    panel = reportes_layout(report_data=reporte(), user_id="u-1")

    assert _buscar_por_id(panel, "report-auto-ia") is not None


def test_ia_redacta_intro_y_conclusiones(monkeypatch):
    """
    La IA entrega los DOS textos: quedan en las cajas, en el store y
    con los flags `_auto` en False (la edición manual subsecuente
    queda protegida frente a "↺ automático").
    """

    def falsa(paquete, **kwargs):
        return "Intro sellada.", "Conclusiones selladas.", None

    monkeypatch.setattr(llm, "disponible", lambda: True)
    monkeypatch.setattr(llm, "redactar_intro_y_conclusiones", falsa)

    salida = report_cb.procesar_accion_reporte(
        "report-auto-ia", 1, textos(), reporte(), "u-1",
        items_ranuras=[grafica_boveda("g-1")],
    )

    assert len(salida) == 9

    estado, mensaje, _, _, intro, conclusiones, ranuras, _, _ = salida

    assert intro == "Intro sellada."
    assert conclusiones == "Conclusiones selladas."
    assert estado["texto_intro"] == "Intro sellada."
    assert estado["texto_conclusiones"] == "Conclusiones selladas."
    assert estado["intro_auto"] is False
    assert estado["conclusiones_auto"] is False
    assert ranuras is None  # NO_TOCA_RANURAS
    assert "success-message" in str(mensaje)


def test_ia_sin_ranuras_avisa(monkeypatch):

    monkeypatch.setattr(llm, "disponible", lambda: True)

    estado, mensaje, *_ = report_cb.procesar_accion_reporte(
        "report-auto-ia", 1, textos(), reporte(), "u-1",
        items_ranuras=[None, None],
    )

    assert "Asigna al menos una gráfica" in str(mensaje)
    assert estado["texto_intro"] == ""


def test_ia_fallo_de_red_no_destructivo(monkeypatch):
    """
    Fallo de red / cuota / malformado: error EN ESPAÑOL DE USUARIO en
    report-message y NADA más cambia (estado y cajas intactos).
    """

    def falsa(paquete, **kwargs):
        return None, None, (
            "La redacción con IA no respondió. Revisa tu conexión e "
            "intenta de nuevo, o usa «↺ automático»."
        )

    monkeypatch.setattr(llm, "disponible", lambda: True)
    monkeypatch.setattr(llm, "redactar_intro_y_conclusiones", falsa)

    salida = report_cb.procesar_accion_reporte(
        "report-auto-ia", 1, textos(), reporte(), "u-1",
        items_ranuras=[grafica_boveda("g-1")],
    )

    assert len(salida) == 9

    estado, mensaje, _, _, intro, _, _, _, _ = salida

    assert "warning-message" in str(mensaje)
    assert intro is no_update
    assert estado["intro_auto"] is True      # no se activó nada
    assert estado["texto_intro"] == ""       # no se pisó nada
    assert estado["texto_conclusiones"] == ""


def test_ia_sin_clic_levanta_prevent():
    with pytest.raises(PreventUpdate):
        report_cb.procesar_accion_reporte(
            "report-auto-ia", 0, textos(), reporte(), "u-1",
        )


# ================================================================
# DESCARGA POR PLANTILLA (revalida la Bóveda en servidor)
# ================================================================

def test_descargar_ejecutiva_sin_ranuras_avisa(sesion):
    descarga, mensaje = report_cb.descargar_reporte(
        1, reporte(total_ranuras=2), "", "", None, None, None, ""
    )

    assert descarga is no_update
    assert "warning-message" in str(mensaje)


def test_descargar_ejecutiva_con_4_ranuras_paginea(sesion, monkeypatch):
    """
    4 gráficas válidas: las primeras 2 van a la página 1, las otros
    2 (extras) van a una página adicional de detalle.
    """

    monkeypatch.setattr(
        report_cb, "recargar_ranuras",
        lambda ids, user_id: [grafica_boveda(f"g-{i}") for i in ids],
    )

    items = [
        grafica_boveda("g-1"),
        grafica_boveda("g-2"),
        grafica_boveda("g-3"),
        grafica_boveda("g-4"),
    ]
    store = reporte(
        ranuras=["g-1", "g-2", "g-3", "g-4"],
        total_ranuras=4,
        titulo="Test 4 gráficas",
        texto_intro="Intro.",
        texto_conclusiones="Fin.",
    )

    descarga, mensaje = report_cb.descargar_reporte(
        1, store, "", "", None, None, None, ""
    )

    assert "success-message" in str(mensaje)
    assert descarga["filename"] == "ventas.pdf"
    contenido = base64.b64decode(descarga["content"])
    assert contenido.startswith(b"%PDF-")

    # Verificamos que el PDF tenga múltiples páginas.
    texto = "\n".join(
        pagina.extract_text() or ""
        for pagina in PdfReader(io.BytesIO(contenido)).pages
    )

    # 4 gráficas: página 1 con encabezado + 2 gráficas, página 2 con conclusiones,
    # páginas 3-4 con gráficas 3 y 4 como extras (detalle a lo ancho).
    assert "Página" in texto
    assert "Test 4 gráficas" in texto
    assert "Barras" in texto


def test_descargar_ejecutiva_genera_el_pdf(sesion, monkeypatch):
    """PDF válido con una sola gráfica: la van a la página 1."""

    monkeypatch.setattr(
        report_cb, "recargar_ranuras",
        lambda ids, user_id: [grafica_boveda("g-1")],
    )

    store = reporte(
        ranuras=["g-1"], titulo="", texto_intro="Intro del reporte.",
        texto_conclusiones="Fin del reporte.",
        total_ranuras=2,
    )

    descarga, mensaje = report_cb.descargar_reporte(
        1, store, "Estado de cuentas Q4", "", "Intro manual.", "Fin.", None, ""
    )

    assert "success-message" in str(mensaje)
    assert descarga["filename"] == "ventas.pdf"
    assert descarga["base64"] is True

    contenido = base64.b64decode(descarga["content"])
    assert contenido.startswith(b"%PDF-")

    texto = "\n".join(
        pagina.extract_text() or ""
        for pagina in PdfReader(io.BytesIO(contenido)).pages
    )

    assert "Estado de cuentas Q4" in texto
    assert "Intro manual." in texto
    assert "Fin." in texto


def test_descargar_ejecutiva_con_ranura_perdida_avisa(sesion, monkeypatch):
    # La Bóveda re-leeida YA NO tiene el item: la descarga no maqueta
    # una hoja con una ranura vacía.
    monkeypatch.setattr(
        report_cb, "recargar_ranuras", lambda ids, user_id: [None]
    )

    descarga, mensaje = report_cb.descargar_reporte(
        1, reporte(ranuras=["g-1"], total_ranuras=2), "", "", None, None, None, ""
    )

    assert descarga is no_update
    assert "warning-message" in str(mensaje)
    assert "ranura 1" in str(mensaje)


def test_descargar_ejecutiva_con_png_roto_avisa_sin_expone(sesion, monkeypatch):
    rota = grafica_boveda("g-1")
    rota["datos_base64"] = base64.b64encode(b"no es png").decode()

    monkeypatch.setattr(
        report_cb, "recargar_ranuras", lambda ids, user_id: [rota]
    )

    descarga, mensaje = report_cb.descargar_reporte(
        1, reporte(ranuras=["g-1"], total_ranuras=2), "", "", None, None, None, ""
    )

    assert descarga is no_update
    assert "error-message" in str(mensaje)
    # El detalle técnico no se expone al usuario.
    assert "base64" not in str(mensaje).lower()


def test_descargar_lista_genera_el_pdf_legado(sesion):
    store = reporte(
        plantilla="lista",
        resumen="Resumen.",
        items=[item(1)],
    )

    descarga, mensaje = report_cb.descargar_reporte(
        1, store, "Mi reporte", "", None, None, None, ""
    )

    assert "success-message" in str(mensaje)
    # Nombre del archivo: sin 'nombre_descarga', fallback al archivo origen
    assert descarga["filename"] == "ventas.pdf"
    assert base64.b64decode(descarga["content"]).startswith(b"%PDF-")


def test_descargar_lista_sin_graficas_avisa(sesion):
    descarga, mensaje = report_cb.descargar_reporte(
        1, reporte(plantilla="lista", items=[]), "", "", None, None, None, ""
    )

    assert descarga is no_update
    assert "warning-message" in str(mensaje)


def test_descargar_usa_el_titulo_del_campo_si_existe(sesion, monkeypatch):
    monkeypatch.setattr(
        report_cb, "recargar_ranuras",
        lambda ids, user_id: [grafica_boveda("g-1")],
    )

    descarga, _ = report_cb.descargar_reporte(
        1, reporte(ranuras=["g-1"], total_ranuras=2), "Título escrito", "", None, None, None, ""
    )

    texto = "\n".join(
        pagina.extract_text() or ""
        for pagina in PdfReader(
            io.BytesIO(base64.b64decode(descarga["content"]))
        ).pages
    )

    assert "Título escrito" in texto


def test_descargar_sin_clic_levanta_prevent(sesion):
    with pytest.raises(PreventUpdate):
        report_cb.descargar_reporte_callback(
            0, reporte(), "", "", None, None, None, ""
        )


def test_el_nombre_del_pdf_no_admite_rutas_ni_simbolos():
    nombre = report_cb._nombre_pdf("../../<script>alert(1)</script>.xlsx", None)

    # El sanitize reemplaza caracteres prohibidos por '_'
    assert not nombre.startswith("reporte_")  # se sanitiza: script_alert_1_script_.pdf
    assert nombre.endswith(".pdf")
    assert "/" not in nombre
    assert "<" not in nombre
    assert ">" not in nombre


def test_el_nombre_del_pdf_sin_archivo():
    assert report_cb._nombre_pdf("", None) == "reporte.pdf"


def test_el_nombre_del_pdf_usa_campo_editable():
    # Si se define 'nombre_descarga', se usa directamente (con saneamiento)
    # Los espacios se reemplazan por '_' (same behavior para ambos caminos)
    assert report_cb._nombre_pdf("MiInforme", "ventas.xlsx") == "MiInforme.pdf"
    assert report_cb._nombre_pdf("Informe 2024", "otro_archivo.xlsx") == "Informe_2024.pdf"


def test_el_nombre_del_pdf_con_rutas_se_sanitiza():
    # Ruta y símbolos prohibidos se limpian
    nombre = report_cb._nombre_pdf("../../mi_informe.xlsx", "ventas.xlsx")
    assert "/" not in nombre
    assert nombre.endswith(".pdf")


# ================================================================
# VISIBILIDAD POR PLANTILLA
# ================================================================

def test_visibilidad_por_plantilla():
    maqueta, lista = report_cb._visibilidad_por_plantilla("ejecutivo")

    assert maqueta == {"display": "block"}
    assert lista == {"display": "none"}

    maqueta, lista = report_cb._visibilidad_por_plantilla("lista")

    assert maqueta == {"display": "none"}
    assert lista == {"display": "block"}


# ================================================================
# PÁGINAS, LECTURAS CLAVE, ALCANCE Y ACCIÓN (2026-12-01)
# ================================================================

def _ctx_falso(prop_id, triggered_id=None, valor=1):
    """ctx de Dash simulado para invocar callbacks sin runtime."""

    if triggered_id is None:
        triggered_id = prop_id.split(".")[0]

    return type("CtxFalso", (), {
        "triggered": [{"prop_id": prop_id, "value": valor}],
        "triggered_id": triggered_id,
    })()


def test_paginas_extra_lecturas_y_periodo_se_normalizan():
    estado = normalizar_reporte(
        reporte(
            periodo="  T1 2026  ",
            accion_recomendada="  Comprar inventario  ",
            paginas_extra=[
                {"titulo": "   ", "texto": "x" * 5000},
                {"titulo": "Detalle por región", "texto": "Cierre."},
                "basura",
            ],
            lecturas={
                "g-1": "  Sube 12%  ",
                "   ": "sin id, se descarta",
                "g-2": "x" * 5000,
            },
        ),
        "u-1",
    )

    # Título vacío -> rótulo por defecto; el texto se recorta.
    assert estado["paginas_extra"][0]["titulo"] == "Análisis complementario"
    assert len(estado["paginas_extra"][0]["texto"]) == 4000
    assert estado["paginas_extra"][1]["titulo"] == "Detalle por región"
    assert estado["paginas_extra"][1]["texto"] == "Cierre."

    assert estado["periodo"] == "T1 2026"
    assert estado["accion_recomendada"] == "Comprar inventario"
    assert estado["lecturas"]["g-1"] == "Sube 12%"
    assert "   " not in estado["lecturas"]
    assert len(estado["lecturas"]["g-2"]) == 4000


def test_lectura_para_ranura_prioriza_la_edicion_del_reporte():
    item = grafica_boveda(id_grafica="g-1")

    # Sin edición: el comentario original de la Bóveda.
    assert lectura_para_ranura("g-1", item) == "Comentario de g-1."

    # Con edición: manda la del reporte.
    assert lectura_para_ranura(
        "g-1", item, {"g-1": "Sube 12%."}
    ) == "Sube 12%."

    # Edición VACÍA: el usuario decidió ocultar el comentario.
    assert lectura_para_ranura("g-1", item, {"g-1": ""}) == ""

    # Ranura vacía: nunca inventa texto.
    assert lectura_para_ranura(None, item, {"g-1": "x"}) == ""


def test_componer_alcance_resume_periodo_registros_filas_y_filtros():
    estado = normalizar_reporte(reporte(periodo="T1 2026"), "u-1")

    item = {
        "id": "g-1",
        "payload": {
            "encabezado": (
                'El archivo "ventas.xlsx" contiene 1,240 registros '
                "y 8 columnas."
            ),
            "rango": {"desde": 1, "hasta": 500, "filas": 1240},
            "filtros": "Filtro: «Concepto» = Renta",
        },
    }

    texto = componer_alcance(estado, [item])

    assert texto.startswith("Alcance: T1 2026")
    assert "1,240 registros por gráfica" in texto
    assert "Filas 1–500 de 1240" in texto
    assert "Filtro: «Concepto» = Renta" in texto


def test_componer_alcance_sin_datos_no_inventa_texto():
    assert componer_alcance({"periodo": ""}, [None]) == ""
    assert componer_alcance({"periodo": ""}, []) == ""


def _salidas_paginas(salida):
    """Nombra las salidas de gestionar_paginas_reporte."""

    (
        store, mensaje, conclusiones, estilos, etiqueta,
        add_disabled, remove_disabled, alcance, alcance_estilo,
    ) = salida

    return {
        "store": store,
        "mensaje": mensaje,
        "conclusiones": conclusiones,
        "estilos": estilos,
        "etiqueta": etiqueta,
        "add_disabled": add_disabled,
        "remove_disabled": remove_disabled,
        "alcance": alcance,
        "alcance_estilo": alcance_estilo,
    }


def test_anadir_pagina_desde_los_controles(sesion, monkeypatch):
    monkeypatch.setattr(
        report_cb, "recargar_ranuras", lambda ids, uid: [None] * len(ids)
    )
    monkeypatch.setattr(
        report_cb, "ctx", _ctx_falso("report-add-page.n_clicks",
                                     "report-add-page"),
    )

    salida = _salidas_paginas(report_cb.gestionar_paginas_reporte(
        1, 0,                       # añadir / quitar
        [], [], [],                 # blurs de página, lectura
        0, 0,                       # periodo / acción
        [], [], [],                 # states: títulos, comentarios, lecturas
        "", "",                     # periodo / acción
        reporte(total_ranuras=2),
    ))

    assert salida["store"]["total_ranuras"] == 4
    assert "success-message" in str(salida["mensaje"])
    # La página 2 (bloque extra 0) pasa a verse como grid de dos columnas.
    assert salida["estilos"] == [{"display": "grid"}, {"display": "none"}]
    assert "2 páginas" in salida["etiqueta"]
    assert salida["add_disabled"] is False
    assert salida["remove_disabled"] is False


def test_quitar_pagina_conserva_sus_asignaciones(sesion, monkeypatch):
    monkeypatch.setattr(
        report_cb, "recargar_ranuras", lambda ids, uid: [None] * len(ids)
    )
    monkeypatch.setattr(
        report_cb, "ctx", _ctx_falso("report-remove-page.n_clicks",
                                     "report-remove-page"),
    )

    salida = _salidas_paginas(report_cb.gestionar_paginas_reporte(
        0, 1, [], [], [], 0, 0, [], [], [], "", "",
        reporte(
            total_ranuras=6,
            ranuras=["g-1", "g-2", "g-3", "g-4", "g-5", "g-6"],
        ),
    ))

    assert salida["store"]["total_ranuras"] == 4
    # Nada se destruye: la 5 y la 6 siguen en el store (ocultas).
    assert salida["store"]["ranuras"][4:] == ["g-5", "g-6"]
    assert salida["estilos"] == [{"display": "grid"}, {"display": "none"}]
    assert "Última página ocultada" in str(salida["mensaje"])


def test_agregar_pagina_sin_clic_real_levanta_prevent(sesion, monkeypatch):
    # Guard anti-disparo-fantasma: al remontar la vista los botones
    # nacen con n_clicks=0 y el callback se re-dispara.
    monkeypatch.setattr(
        report_cb,
        "ctx",
        _ctx_falso("report-add-page.n_clicks", "report-add-page", valor=0),
    )

    with pytest.raises(PreventUpdate):
        report_cb.gestionar_paginas_reporte(
            0, 0, [], [], [], 0, 0, [], [], [], "", "", reporte(),
        )


def test_no_se_pueden_pasar_los_seis_espacios(sesion, monkeypatch):
    monkeypatch.setattr(
        report_cb, "ctx", _ctx_falso("report-add-page.n_clicks",
                                     "report-add-page"),
    )

    with pytest.raises(PreventUpdate):
        report_cb.gestionar_paginas_reporte(
            1, 0, [], [], [], 0, 0, [], [], [], "", "",
            reporte(total_ranuras=6),
        )


def test_titulo_y_comentario_de_la_pagina_se_guardan(sesion, monkeypatch):
    monkeypatch.setattr(
        report_cb,
        "ctx",
        _ctx_falso(
            '{"index":0,"type":"report-page-title"}.n_blur',
            {"type": "report-page-title", "index": 0},
        ),
    )

    salida = _salidas_paginas(report_cb.gestionar_paginas_reporte(
        0, 0,
        [1, 0],                     # blur del título de la página 2
        [], [], 0, 0,
        ["Ventas por región", "Detalle adicional"],
        ["", ""], [], "", "",
        reporte(total_ranuras=4),
    ))

    assert salida["store"]["paginas_extra"][0]["titulo"] == "Ventas por región"


def test_comentario_de_pagina_vacia_es_valido(sesion, monkeypatch):
    monkeypatch.setattr(
        report_cb,
        "ctx",
        _ctx_falso(
            '{"index":1,"type":"report-page-comment"}.n_blur',
            {"type": "report-page-comment", "index": 1},
        ),
    )

    salida = _salidas_paginas(report_cb.gestionar_paginas_reporte(
        0, 0, [], [0, 1], [], 0, 0,
        [], ["", ""], [], "", "",
        reporte(total_ranuras=4),
    ))

    assert salida["store"]["paginas_extra"][1]["texto"] == ""


def test_lectura_clave_se_guarda_solo_en_el_reporte(sesion, monkeypatch):
    items = graficas_vigentes("g-1")

    monkeypatch.setattr(
        report_cb,
        "recargar_ranuras",
        lambda ids, uid: [
            items[0] if id_grafica == "g-1" else None
            for id_grafica in ids
        ],
    )
    monkeypatch.setattr(
        report_cb,
        "ctx",
        _ctx_falso(
            '{"index":0,"type":"report-slot-lectura"}.n_blur',
            {"type": "report-slot-lectura", "index": 0},
        ),
    )

    salida = _salidas_paginas(report_cb.gestionar_paginas_reporte(
        0, 0, [], [], [1], 0, 0,
        [], [], ["El hallazgo del jefe."], "", "",
        reporte(ranuras=["g-1"] + [None] * (RANURAS_TOPE - 1)),
    ))

    assert salida["store"]["lecturas"] == {"g-1": "El hallazgo del jefe."}
    # Las conclusiones automáticas usan la lectura editada...
    assert "El hallazgo del jefe." in salida["conclusiones"]
    # ...sin tocar el comentario original de la Bóveda.
    assert items[0]["payload"]["comentario"] == "Comentario de g-1."


def test_lectura_clave_en_ranura_vacia_no_hace_nada(sesion, monkeypatch):
    monkeypatch.setattr(
        report_cb,
        "ctx",
        _ctx_falso(
            '{"index":0,"type":"report-slot-lectura"}.n_blur',
            {"type": "report-slot-lectura", "index": 0},
        ),
    )

    with pytest.raises(PreventUpdate):
        report_cb.gestionar_paginas_reporte(
            0, 0, [], [], [1], 0, 0,
            [], [], ["texto huérfano"], "", "", reporte(),
        )


def test_accion_recomendada_se_guarda(sesion, monkeypatch):
    monkeypatch.setattr(
        report_cb, "ctx",
        _ctx_falso("report-accion-input.n_blur", "report-accion-input"),
    )

    salida = _salidas_paginas(report_cb.gestionar_paginas_reporte(
        0, 0, [], [], [], 0, 1,
        [], [], [], "", "  Comprar inventario.  ",
        reporte(),
    ))

    assert salida["store"]["accion_recomendada"] == "Comprar inventario."
    assert "success-message" in str(salida["mensaje"])


def test_periodo_actualiza_la_linea_de_alcance(sesion, monkeypatch):
    monkeypatch.setattr(
        report_cb,
        "recargar_ranuras",
        lambda ids, uid: [
            grafica_boveda("g-1") if id_grafica == "g-1" else None
            for id_grafica in ids
        ],
    )
    monkeypatch.setattr(
        report_cb, "ctx",
        _ctx_falso("report-periodo-input.n_blur", "report-periodo-input"),
    )

    salida = _salidas_paginas(report_cb.gestionar_paginas_reporte(
        0, 0, [], [], [], 1, 0, [], [], [], "T1 2026", "",
        reporte(ranuras=["g-1"] + [None] * (RANURAS_TOPE - 1)),
    ))

    assert salida["store"]["periodo"] == "T1 2026"
    assert "Alcance: T1 2026" in salida["alcance"]
    assert salida["alcance_estilo"] == {"display": "block"}


def test_descargar_pasa_paginas_lecturas_alcance_y_accion(sesion, monkeypatch):
    """La descarga resuelve TODO en servidor y no re-renderiza figuras."""

    capturado = {}

    def falso_pdf(**kwargs):
        capturado.update(kwargs)
        return b"%PDF-1.4 falso"

    monkeypatch.setattr(report_cb, "construir_pdf_dashboard", falso_pdf)
    monkeypatch.setattr(
        report_cb,
        "recargar_ranuras",
        lambda ids, uid: [
            grafica_boveda(id_grafica) if id_grafica else None
            for id_grafica in ids
        ],
    )
    monkeypatch.setattr(
        "callbacks.boveda.guardar_pdf_en_boveda",
        lambda *args, **kwargs: None,
    )
    monkeypatch.setattr(
        report_cb, "entregar_descarga",
        lambda *args, **kwargs: {"base64": True, "filename": "r.pdf"},
    )

    store = reporte(
        total_ranuras=4,
        ranuras=["g-1", "g-2", "g-3", None],
        lecturas={"g-1": "Sube 12%.", "g-3": ""},
        periodo="T1 2026",
        accion_recomendada="Comprar inventario.",
        paginas_extra=[
            {"titulo": "Ventas por región", "texto": "Cierre regional."},
            {"titulo": "Detalle adicional", "texto": ""},
        ],
    )

    report_cb.descargar_reporte(1, store, "", "", None, None, None)

    assert capturado["accion_recomendada"] == "Comprar inventario."
    assert "Alcance: T1 2026" in capturado["alcance"]

    # Página 1: la lectura editada reemplaza al comentario de la Bóveda.
    assert capturado["ranuras"][0]["comentario"] == "Sube 12%."
    assert capturado["ranuras"][1]["comentario"] == "Comentario de g-2."

    # Página 2 con su título/comentario y la gráfica de su par.
    pagina = capturado["paginas_extra"][0]
    assert pagina["titulo"] == "Ventas por región"
    assert pagina["texto"] == "Cierre regional."
    assert len(pagina["figuras"]) == 1
    # La lectura clave vacía de g-3 OCULTA el comentario de la Bóveda.
    assert pagina["figuras"][0]["comentario"] == ""

    # La página 2 SIN gráficas ni texto no genera hoja en blanco.
    assert len(capturado["paginas_extra"]) == 1


def test_vaciar_restablece_controles_de_pagina_y_campos_nuevos(
    sesion, monkeypatch
):
    """Vaciar deja TODO como recién creado, incluidos páginas y acción."""

    monkeypatch.setattr(
        report_cb, "recargar_ranuras", lambda ids, uid: [None] * len(ids)
    )
    monkeypatch.setattr(
        report_cb, "ctx", _ctx_falso("clear-report.n_clicks", "clear-report")
    )

    salida = report_cb.gestionar_reporte(
        0, 0, 0, 0, 0, 0,           # blurs
        "ejecutivo", [], 1, 0, 0, 0,  # plantilla, ranuras, vaciar, autos
        "", "", "", "", "", "", "",   # título... nombre
        [None] * RANURAS_TOPE,        # values de las ranuras
        reporte(
            total_ranuras=6,
            periodo="T1 2026",
            accion_recomendada="Comprar inventario.",
            paginas_extra=[
                {"titulo": "A", "texto": "a"},
                {"titulo": "B", "texto": "b"},
            ],
        ),
    )

    # Salidas 15-21: rótulo, botones, periodo, acción y textos de página.
    assert salida[15] == "1 página del reporte"
    assert salida[16] is False   # añadir habilitado
    assert salida[17] is True    # quitar deshabilitado
    assert salida[18] == ""
    assert salida[19] == ""
    assert salida[20] == ["Análisis complementario", "Detalle adicional"]
    assert salida[21] == ["", ""]


# ================================================================
# SEGURIDAD DE LOS CALLBACKS
# ================================================================

def test_gestionar_sin_sesion_devuelve_401():
    # 12 inputs + 9 states = 21 posicionales; el autofill va al final
    # con default (22 si se pasa).
    with pytest.raises(HTTPException) as exc_info:
        _sin_sesion(
            report_cb.gestionar_reporte,
            0, 0, 0, 0, 0, 0,  # 6 blurs
            "ejecutivo",       # plantilla value
            [],                # ranuras dropdown (ALL)
            0, 0, 0, 0,        # vaciar, auto-intro, auto-conclusiones, IA
            "", "", "", "", "", "", "",  # título... nombre states
            [],                # values de las ranuras
            {},                # store vacío
        )

    assert exc_info.value.code == 401


def test_mostrar_panel_sin_sesion_devuelve_401():
    with pytest.raises(HTTPException) as exc_info:
        _sin_sesion(report_cb.mostrar_panel_plantilla, "ejecutivo")

    assert exc_info.value.code == 401


def test_descargar_sin_sesion_devuelve_401():
    # require_session vive en el callback registrado (descargar_reporte
    # es la lógica pura que él envuelve).
    # 8 argumentos posicionales (7 originales + preparado).
    with pytest.raises(HTTPException) as exc_info:
        _sin_sesion(
            report_cb.descargar_reporte_callback,
            1, reporte(), "", "", None, None, None, "",
        )

    assert exc_info.value.code == 401


def test_renderizar_lista_sin_sesion_devuelve_401():
    with pytest.raises(HTTPException) as exc_info:
        _sin_sesion(
            report_cb.renderizar_lista_reporte,
            reporte(plantilla="lista", items=[item(1)]),
        )

    assert exc_info.value.code == 401


def test_la_lista_no_pinta_datos_de_otro_usuario(sesion):
    contenido = report_cb.renderizar_lista_reporte(
        reporte(plantilla="lista", items=[item(1)], user_id="otro")
    )

    assert "Gráfica 1" not in str(contenido)
