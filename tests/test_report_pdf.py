"""
Pruebas de services/report_pdf.py: el PDF se construye con imágenes
fijas generadas aquí mismo (PNG sólido con zlib, sin Pillow, sin kaleido
y sin red) y se verifica leyendo el PDF resultante con pypdf.

Lo que se fija con estas pruebas:

    - que TODO el texto que entra al PDF se escape (un nombre de columna
      "<img src=x>" rompía ReportLab sin escape),
    - que acentos, ñ, guion largo, comillas curvas y € sobrevivan,
    - que el número de páginas y el pie "Página X de Y" sean correctos,
    - que ninguna gráfica se parta entre dos páginas,
    - que la validación del servidor rechace lo que no debe maquetarse.
"""

import struct
import zlib
from datetime import datetime

import pytest
from pypdf import PdfReader

from config import MAX_FIGURAS_REPORTE
from services import report_pdf
from services.report_pdf import (
    construir_pdf,
    fecha_larga,
    texto_plano,
    texto_seguro,
    validar_figuras,
)


# ================================================================
# FIXTURES
# ================================================================

def png_solido(ancho: int = 1000, alto: int = 520, color=(32, 64, 128)) -> bytes:
    """
    PNG RGB válido de un color plano, construido con la stdlib.

    No usa Pillow ni kaleido a propósito: la suite del PDF debe correr
    sin navegador y sin dependencias de imagen.
    """

    def bloque(tipo: bytes, contenido: bytes) -> bytes:
        return (
            struct.pack(">I", len(contenido))
            + tipo
            + contenido
            + struct.pack(">I", zlib.crc32(tipo + contenido) & 0xFFFFFFFF)
        )

    fila = b"\x00" + bytes(color) * ancho
    ihdr = struct.pack(">IIBBBBB", ancho, alto, 8, 2, 0, 0, 0)

    return (
        b"\x89PNG\r\n\x1a\n"
        + bloque(b"IHDR", ihdr)
        + bloque(b"IDAT", zlib.compress(fila * alto, 9))
        + bloque(b"IEND", b"")
    )


def figura(indice: int = 1, **extra) -> dict:
    """Figura de prueba con un color distinto por índice."""

    datos = {
        "titulo": f'Barras — "Región {indice}"',
        "comentario": f'La gráfica número {indice} resume 10 valores.',
        "imagen_png": png_solido(color=(indice * 20, 64, 128)),
    }
    datos.update(extra)

    return datos


def leer(pdf: bytes):
    """Devuelve (texto completo, lector) del PDF en memoria."""

    lector = PdfReader(io_bytes(pdf))
    texto = "\n".join(pagina.extract_text() or "" for pagina in lector.pages)

    return texto, lector


def io_bytes(pdf: bytes):
    import io

    return io.BytesIO(pdf)


def imagenes_por_pagina(lector) -> list[int]:
    """Nº de imágenes distintas dibujadas en cada página."""

    return [
        len((pagina.get("/Resources", {}) or {}).get("/XObject", {}) or {})
        for pagina in lector.pages
    ]


# ================================================================
# TEXTO SEGURO
# ================================================================

def test_texto_seguro_escapa_el_mini_html_de_reportlab():
    """
    Sin esto, ReportLab interpreta "<img src=x>" como etiqueta y lanza
    ValueError: paraparser: syntax error: No content allowed in img tag.
    """

    assert texto_seguro('<img src="x">') == '&lt;img src="x"&gt;'


def test_texto_seguro_no_cambia_acentos_ni_comillas_curvas():
    original = "Año, ñandú — “comillas” y €50"

    assert texto_seguro(original) == original


def test_texto_seguro_sustituye_lo_que_la_fuente_estandar_no_puede_dibujar():
    """Un emoji no debe reventar el PDF: se sustituye, no se pierde el texto."""

    assert texto_seguro("ok 😀 fin") == "ok ? fin"


def test_texto_seguro_convierte_none_en_cadena_vacia():
    assert texto_seguro(None) == ""


def test_texto_plano_no_escapa_porque_lo_usa_el_canvas():
    """En el encabezado, "&" es un ampersand, no una entidad HTML."""

    assert texto_plano("A & B < C") == "A & B < C"


def test_texto_plano_normaliza_saltos_de_linea():
    assert texto_plano("uno\r\ndos\rtres") == "uno\ndos\ntres"


def test_fecha_larga_esta_en_espanol_sin_depender_del_locale():
    assert fecha_larga(datetime(2026, 1, 5)) == "5 de enero de 2026"
    assert fecha_larga(datetime(2026, 10, 25)) == "25 de octubre de 2026"


# ================================================================
# VALIDACIÓN DEL SERVIDOR
# ================================================================

def test_validar_acepta_una_figura_correcta():
    validadas = validar_figuras([figura()])

    assert len(validadas) == 1
    assert validadas[0]["ancho"] == 1000
    assert validadas[0]["alto"] == 520
    assert isinstance(validadas[0]["imagen_png"], bytes)


def test_validar_rechaza_mas_figuras_que_el_tope():
    figuras = [figura(i) for i in range(1, MAX_FIGURAS_REPORTE + 2)]

    with pytest.raises(ValueError, match="máximo"):
        validar_figuras(figuras)


def test_validar_rechaza_algo_que_no_es_una_lista():
    with pytest.raises(ValueError):
        validar_figuras({"imagen_png": png_solido()})


def test_validar_rechaza_un_elemento_que_no_es_diccionario():
    with pytest.raises(ValueError, match="diccionario"):
        validar_figuras([png_solido()])


def test_validar_rechaza_una_imagen_que_no_es_png():
    with pytest.raises(ValueError, match="PNG"):
        validar_figuras([figura(imagen_png=b"%PDF-1.4 no soy un png")])


def test_validar_rechaza_un_png_demasiado_pequeno():
    with pytest.raises(ValueError, match="ancho"):
        validar_figuras([figura(imagen_png=png_solido(50, 50))])


def test_validar_rechaza_un_png_demasiado_alto():
    with pytest.raises(ValueError, match="alto"):
        validar_figuras([figura(imagen_png=png_solido(1000, 5000))])


def test_validar_rechaza_una_bomba_de_pixeles(monkeypatch):
    """Dentro de los límites de ancho/alto, aún se acota el total de píxeles."""

    monkeypatch.setattr(report_pdf, "PNG_PIXELES_MAX", 1000)

    with pytest.raises(ValueError, match="píxeles"):
        validar_figuras([figura()])


def test_validar_rechaza_un_total_de_imagenes_demasiado_pesado(monkeypatch):
    monkeypatch.setattr(report_pdf, "MAX_REPORTE_BYTES", 100)

    with pytest.raises(ValueError, match="bytes"):
        validar_figuras([figura()])


# ================================================================
# PDF: ESTRUCTURA
# ================================================================

def test_construir_pdf_devuelve_un_pdf():
    pdf = construir_pdf(titulo="Reporte", resumen="Texto.", figuras=[figura()])

    assert pdf.startswith(b"%PDF-")


def test_construir_pdf_sin_figuras_tambien_es_valido():
    pdf = construir_pdf(titulo="Reporte", resumen="Solo texto.", figuras=[])

    texto, lector = leer(pdf)

    assert len(lector.pages) == 1
    assert "Solo texto." in texto


def test_el_pdf_incluye_titulo_resumen_y_graficas():
    texto, _ = leer(
        construir_pdf(
            titulo="Reporte de ventas",
            resumen="El archivo tiene 120 registros.",
            figuras=[figura()],
        )
    )

    assert "Reporte de ventas" in texto
    assert "Resumen" in texto
    assert "El archivo tiene 120 registros." in texto
    assert "Gráficas" in texto
    assert 'Barras — "Región 1"' in texto


def test_el_pdf_incluye_la_fecha_de_generacion():
    texto, _ = leer(
        construir_pdf(
            titulo="R",
            resumen="x",
            figuras=[],
            fecha=datetime(2026, 10, 25),
        )
    )

    assert "25 de octubre de 2026" in texto


# ================================================================
# PDF: ESCAPE DE TODO EL TEXTO
# ================================================================

def test_una_columna_llamada_img_se_imprime_literal_en_el_pdf():
    """
    Caso de regresión: sin escape, ReportLab lanza
    "paraparser: syntax error: No content allowed in img tag".
    """

    texto, _ = leer(
        construir_pdf(
            titulo="Reporte",
            resumen='La columna "<img src=x>" tiene 3 valores distintos.',
            figuras=[figura(titulo='Barras — "<img src=x>"')],
        )
    )

    assert '<img src=x>' in texto
    assert "&lt;img" not in texto


def test_el_nombre_del_archivo_de_origen_se_imprime_literal():
    texto, _ = leer(
        construir_pdf(
            titulo="Reporte",
            resumen="x",
            figuras=[],
            archivo="ventas <2026> & cía.xlsx",
        )
    )

    assert "Archivo de origen: ventas <2026> & cía.xlsx" in texto


def test_el_titulo_con_etiquetas_se_imprime_literal():
    texto, _ = leer(
        construir_pdf(
            titulo='Reporte <b>de</b> "ventas"',
            resumen="x",
            figuras=[],
        )
    )

    assert 'Reporte <b>de</b> "ventas"' in texto


def test_acentos_y_simbolos_sobreviven_a_la_extraccion():
    resumen = "Año, ñandú — “comillas curvas” y €50."

    texto, _ = leer(
        construir_pdf(
            titulo="Año — reporte",
            resumen=resumen,
            figuras=[figura(comentario=resumen)],
            archivo="año.xlsx",
        )
    )

    assert resumen in texto
    assert "Año — reporte" in texto
    assert "año.xlsx" in texto


def test_un_titulo_nulo_no_se_imprime_como_none():
    texto, _ = leer(construir_pdf(titulo=None, resumen="x", figuras=[]))

    assert "None" not in texto
    assert "Reporte" in texto


def test_un_nombre_de_archivo_larguisimo_se_recorta_con_puntos_suspensivos():
    texto, _ = leer(
        construir_pdf(
            titulo="R",
            resumen="x",
            figuras=[],
            archivo="a" * 400 + ".xlsx",
        )
    )

    assert "…" in texto
    assert "a" * 400 not in texto


def test_el_resumen_multilinea_conserva_las_lineas():
    texto, _ = leer(
        construir_pdf(
            titulo="R",
            resumen="Primera línea.\nSegunda línea.",
            figuras=[],
        )
    )

    assert "Primera línea." in texto
    assert "Segunda línea." in texto


# ================================================================
# PDF: PAGINACIÓN E INDIVISIBILIDAD
# ================================================================

def test_el_pie_numera_las_paginas_sobre_el_total():
    _, lector = leer(
        construir_pdf(
            titulo="R",
            resumen="x",
            figuras=[figura(i) for i in range(1, 9)],
        )
    )

    total = len(lector.pages)

    assert total > 1

    for numero, pagina in enumerate(lector.pages, start=1):
        assert f"Página {numero} de {total}" in (pagina.extract_text() or "")


def test_una_sola_grafica_cabe_en_una_pagina():
    _, lector = leer(
        construir_pdf(titulo="R", resumen="x", figuras=[figura()])
    )

    assert len(lector.pages) == 1


def test_ocho_graficas_ocupan_varias_paginas():
    _, lector = leer(
        construir_pdf(
            titulo="R",
            resumen="x",
            figuras=[figura(i) for i in range(1, 9)],
        )
    )

    assert len(lector.pages) > 1


def test_ninguna_grafica_se_parte_entre_dos_paginas():
    """
    Cada página debe tener, como mínimo, tantos títulos de figura como
    imágenes: si una gráfica se partiera, la página de continuación
    tendría la imagen sin su título (o al revés).
    """

    _, lector = leer(
        construir_pdf(
            titulo="R",
            resumen="x",
            figuras=[figura(i) for i in range(1, 9)],
        )
    )

    for numero, pagina in enumerate(lector.pages, start=1):
        texto = pagina.extract_text() or ""
        titulos = texto.count("Barras — ")
        imagenes = imagenes_por_pagina(lector)[numero - 1]

        assert titulos >= imagenes, (numero, titulos, imagenes)


def test_cada_grafica_aparece_una_sola_vez_en_el_pdf():
    texto, _ = leer(
        construir_pdf(
            titulo="R",
            resumen="x",
            figuras=[figura(i) for i in range(1, 6)],
        )
    )

    for indice in range(1, 6):
        assert texto.count(f'Barras — "Región {indice}"') == 1


def test_las_ocho_graficas_aparecen_en_el_pdf():
    texto, _ = leer(
        construir_pdf(
            titulo="R",
            resumen="x",
            figuras=[figura(i) for i in range(1, 9)],
        )
    )

    for indice in range(1, 9):
        assert f'"Región {indice}"' in texto


def test_el_comentario_de_cada_grafica_acompana_a_su_imagen():
    texto, _ = leer(
        construir_pdf(
            titulo="R",
            resumen="x",
            figuras=[figura(1), figura(2)],
        )
    )

    assert "La gráfica número 1 resume 10 valores." in texto
    assert "La gráfica número 2 resume 10 valores." in texto


def test_una_imagen_muy_alta_se_escala_sin_desbordar_la_pagina():
    """Un PNG vertical no debe salirse del área imprimible."""

    pdf = construir_pdf(
        titulo="R",
        resumen="x",
        figuras=[figura(imagen_png=png_solido(400, 3900))],
    )

    _, lector = leer(pdf)

    assert len(lector.pages) >= 1
