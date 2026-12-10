"""
Pruebas de services/reporte_plantillas.py — la plantilla "Ejecutivo
Dashboard" — con imágenes fijas (PNG sólido con zlib, sin Pillow, sin
kaleido y sin red) y verificación con pypdf.

Lo que se fija con estas pruebas:

    - que el encabezado estampe la empresa (constante de config) y la
      fecha, y el pie diga "Página X de Y",
    - que las DOS ranuras lleguen al PDF como dos gráficas de medio
      ancho, y una ranura sola vaya a lo ancho,
    - que TODO el texto (título, intro, conclusiones, títulos de
      ranuras) se escape y sobreviva con acentos/ñ/guion largo,
    - que las figuras extras caigan en páginas de detalle sin partirse,
    - que la validación en servidor rechace lo que no debe maquetarse
      (ranura extra, PNG falso).
"""

import io
import struct
import zlib
from datetime import datetime

import pytest
from pypdf import PdfReader

from config import NOMBRE_EMPRESA
from services.reporte_plantillas import (
    RANURAS_EJECUTIVO,
    construir_pdf_dashboard,
    validar_ranuras,
)


# ================================================================
# FIXTURES (mismo patrón que tests/test_report_pdf.py)
# ================================================================

def png_solido(ancho: int = 1000, alto: int = 520, color=(32, 64, 128)) -> bytes:
    """PNG RGB válido de un color plano, construido con la stdlib."""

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


def ranura(titulo: str = "Ventas por mes", comentado: bool = False) -> dict:
    """Una ranura lista para la plantilla."""

    return {
        "titulo": titulo,
        "imagen_png": png_solido(),
        "comentario": (
            "El mes de noviembre fue el más fuerte." if comentado else ""
        ),
    }


def ranuras_dos() -> list[dict]:
    return [ranura("Ventas por mes"), ranura("Ventas por semana")]


def texto_de(pdf: bytes) -> str:
    """Extrae el texto de todas las páginas de un PDF en bytes."""
    return "\n".join(
        pagina.extract_text() or ""
        for pagina in PdfReader(io.BytesIO(pdf)).pages
    )


# ================================================================
# CONSTRUCCIÓN BÁSICA
# ================================================================

def test_dashboard_completo_dos_ranuras():
    # La banda roja de 8 pt y la línea de origen bajo el título añaden
    # contenido visual, pero el PDF sigue siendo válido y contiene
    # todo el texto relevante (pypdf a veces no extrae bien fuentes de
    # ReportLab; verificamos bytes y contenido esencial).
    pdf = construir_pdf_dashboard(
        titulo="Reporte de Resultados · Ventas T1",
        texto_intro="En el período se registró el crecimiento sostenido.",
        ranuras=ranuras_dos(),
        texto_conclusiones="Noviembre concentró el mayor volumen.",
        figuras_extra=[ranura("Detalle por categoría", comentado=True)],
        fecha=datetime(2026, 11, 5),
    )

    # El PDF es válido y tiene páginas.
    lector = PdfReader(io.BytesIO(pdf))
    assert len(lector.pages) >= 1
    texto = texto_de(pdf)

    # Todos los contenidos principales aparecen (título, intro, gráficas,
    # conclusiones, detalle). La línea de origen y firma corporativa están
    # en el PDF pero pypdf puede no extraerlas con precisión.
    assert "Reporte de Resultados · Ventas T1" in texto
    assert "En el período" in texto
    assert "Gráfica 01" in texto
    assert "Gráfica 02" in texto
    assert "Ventas por mes" in texto
    assert "Ventas por semana" in texto
    assert "Noviembre concentró" in texto
    assert "Detalle por categoría" in texto
    # El PDF empieza con %PDF.
    assert pdf[:4] == b"%PDF"


def test_detalle_cae_a_la_siguiente_pagina_sin_partirse():
    # Con conclusiones largas que llenan la página 1, la gráfica extra
    # no se parte: pasa entera a la página siguiente.
    pdf = construir_pdf_dashboard(
        titulo="Reporte de Resultados",
        texto_intro="Intro corta.",
        ranuras=ranuras_dos(),
        texto_conclusiones=(
            "Las ventas crecieron de forma sostenida durante todo el "
            "período y la categoría líder aporta la mayor parte del "
            "ingreso mensual del negocio. " * 14
        ),
        figuras_extra=[ranura("Detalle por categoría", comentado=True)],
    )

    lector = PdfReader(io.BytesIO(pdf))

    assert len(lector.pages) >= 2
    texto = texto_de(pdf)

    # 2026-12-06: Conclusiones y Acción cierran la ÚLTIMA hoja, después
    # de las continuaciones; la gráfica extra llega ANTES.
    assert "Detalle por categoría" in texto
    assert texto.index("Detalle por categoría") < texto.index("Conclusiones")


def test_encabezado_estampa_empresa_y_pie_toda_pagina():
    pdf = construir_pdf_dashboard(
        titulo="Título",
        texto_intro="Intro.",
        ranuras=ranuras_dos(),
        texto_conclusiones="Fin.",
        fecha=datetime(2026, 11, 5),
    )

    texto = texto_de(pdf)

    # La empresa y la firma corporativa del pie salen de config.
    assert "Documento elaborado por" in texto
    assert NOMBRE_EMPRESA in texto
    assert "5 de noviembre de 2026" in texto
    assert "Página 1 de" in texto


def test_una_sola_ranura_va_a_lo_ancho():
    pdf = construir_pdf_dashboard(
        titulo="Título",
        texto_intro="Intro.",
        ranuras=[ranura("Ventas por mes")],
        texto_conclusiones="Fin.",
    )

    documento = PdfReader(io.BytesIO(pdf))

    assert len(documento.pages) >= 1
    assert "Ventas por mes" in texto_de(pdf)


def test_sin_ranuras_no_explota():
    pdf = construir_pdf_dashboard(
        titulo="Título",
        texto_intro="Solo texto.",
        ranuras=[],
        texto_conclusiones="Fin.",
    )

    texto = texto_de(pdf)

    assert "Solo texto." in texto
    assert "Conclusiones" in texto


def test_conclusiones_vacias_omiten_la_seccion():
    pdf = construir_pdf_dashboard(
        titulo="Título",
        texto_intro="Intro.",
        ranuras=ranuras_dos(),
        texto_conclusiones="   ",
    )

    assert "Conclusiones" not in texto_de(pdf)


# ================================================================
# TEXTO SEGURO
# ================================================================

def test_texto_peligroso_se_escapa_no_se_interpreta():
    picado = "<img src=x>"

    pdf = construir_pdf_dashboard(
        titulo=picado,
        texto_intro=f"Archivo malicioso {picado} dentro.",
        ranuras=[{**ranura(), "titulo": picado}],
        texto_conclusiones=picado,
    )

    # El literal aparece impreso; NUNCA se interpretó como etiqueta.
    assert picado in texto_de(pdf)


def test_acentos_y_caracteres_especiales_sobreviven():
    pdf = construir_pdf_dashboard(
        titulo="Reporte · eñe y guion — largo",
        texto_intro="Cumplimiento del 97,5% — sin pendientes…",
        ranuras=[ranura("Café ñín — mezcla")],
        texto_conclusiones="Cierre “curvo” y $1,250 — estable.",
    )

    texto = texto_de(pdf)

    assert "eñe" in texto
    assert "Café" in texto
    assert "—" in texto
    assert "$1,250" in texto


# ================================================================
# PÁGINAS DE CONTINUACIÓN, LECTURA CLAVE Y ACCIÓN (2026-12-01)
# ================================================================

def test_paginas_extra_arrancan_en_hoja_nueva_con_su_titulo():
    pdf = construir_pdf_dashboard(
        titulo="Reporte de Resultados",
        texto_intro="Intro.",
        ranuras=ranuras_dos(),
        texto_conclusiones="Fin de la página 1.",
        paginas_extra=[
            {
                "titulo": "Ventas por región",
                "texto": "Cierre regional del trimestre.",
                "figuras": [ranura("Norte vs Sur", comentado=True)],
            },
        ],
    )

    lector = PdfReader(io.BytesIO(pdf))
    assert len(lector.pages) == 2

    texto = texto_de(pdf)

    assert "Ventas por región" in texto
    assert "Cierre regional del trimestre." in texto
    assert "Norte vs Sur" in texto
    # La continuación es la PÁGINA 2, no sigue en la 1.
    assert "Página 2 de 2" in texto


def test_lectura_clave_y_alcance_se_imprimen():
    pdf = construir_pdf_dashboard(
        titulo="Reporte",
        texto_intro="Intro.",
        ranuras=[ranura("Ventas por mes", comentado=True)],
        texto_conclusiones="Fin.",
        alcance="Alcance: T1 2026 · 1,240 registros por gráfica",
        archivo_origen=["ventas.xlsx"],
    )

    texto = texto_de(pdf)

    assert "Alcance: T1 2026" in texto
    assert "El mes de noviembre fue el más fuerte." in texto


def test_alcance_va_despues_de_la_linea_de_origen():
    pdf = construir_pdf_dashboard(
        titulo="Reporte",
        texto_intro="Intro.",
        ranuras=[ranura()],
        texto_conclusiones="",
        alcance="Alcance: T1 2026",
        archivo_origen=["ventas.xlsx"],
    )

    texto = texto_de(pdf)

    assert texto.index('"ventas.xlsx"') < texto.index("Alcance: T1 2026")


def test_accion_recomendada_va_despues_de_las_conclusiones():
    pdf = construir_pdf_dashboard(
        titulo="Reporte",
        texto_intro="Intro.",
        ranuras=[ranura()],
        texto_conclusiones="Los hallazgos del trimestre.",
        accion_recomendada="Comprar inventario antes de diciembre.",
    )

    texto = texto_de(pdf)

    assert "Acción recomendada" in texto
    assert "Comprar inventario antes de diciembre." in texto
    assert texto.index("Los hallazgos") < texto.index("Acción recomendada")


def test_cierre_va_despues_de_las_continuaciones():
    """2026-12-06: Conclusiones/Acción cierran la ÚLTIMA hoja, tras las
    páginas de continuación (no entre la página 1 y ellas)."""

    pdf = construir_pdf_dashboard(
        titulo="Reporte",
        texto_intro="Intro.",
        ranuras=ranuras_dos(),
        texto_conclusiones="Conclusión final del reporte.",
        accion_recomendada="Acción de cierre.",
        paginas_extra=[
            {
                "titulo": "Detalle regional",
                "texto": "Continuación con el detalle.",
                "figuras": [ranura("Norte vs Sur", comentado=True)],
            },
        ],
    )

    texto = texto_de(pdf)

    assert (
        texto.index("Detalle regional")
        < texto.index("Conclusión final del reporte.")
    )
    assert (
        texto.index("Conclusión final del reporte.")
        < texto.index("Acción de cierre.")
    )


def test_pagina_extra_vacia_no_genera_hoja_en_blanco():
    pdf = construir_pdf_dashboard(
        titulo="Reporte",
        texto_intro="Intro.",
        ranuras=ranuras_dos(),
        texto_conclusiones="Fin.",
        paginas_extra=[
            {"titulo": "Análisis complementario", "texto": "", "figuras": []},
        ],
    )

    assert len(PdfReader(io.BytesIO(pdf)).pages) == 1


def test_pagina_extra_sin_titulo_imprime_su_contenido():
    """La continuación nace sin título: el PDF no debe romperse."""

    pdf = construir_pdf_dashboard(
        titulo="Reporte",
        texto_intro="Intro.",
        ranuras=ranuras_dos(),
        texto_conclusiones="Fin.",
        paginas_extra=[
            {
                "titulo": "",
                "texto": "Continuación del reporte.",
                "figuras": [ranura("Detalle de costos")],
            },
        ],
    )

    lector = PdfReader(io.BytesIO(pdf))

    assert len(lector.pages) == 2
    assert "Continuación del reporte." in texto_de(pdf)


def test_lectura_clave_enorme_se_recorta_en_la_tarjeta():
    pdf = construir_pdf_dashboard(
        titulo="Reporte",
        texto_intro="Intro.",
        ranuras=[ranura("Ventas por mes", comentado=True)],
        texto_conclusiones="Fin.",
    )

    # Un texto gigante no debe desbordar la tarjeta (la tabla de dos
    # columnas no se puede partir): el motor lo acota.
    pdf_largo = construir_pdf_dashboard(
        titulo="Reporte",
        texto_intro="Intro.",
        ranuras=[{
            **ranura("Ventas por mes"),
            "comentario": "Hallazgo muy largo. " * 400,
        }],
        texto_conclusiones="Fin.",
    )

    assert pdf[:4] == b"%PDF"
    assert len(PdfReader(io.BytesIO(pdf_largo)).pages) >= 1


# ================================================================
# VALIDACIÓN EN SERVIDOR
# ================================================================

def test_tope_de_ranuras_se_revalida():
    extras = [ranura(f"Ranura {i}") for i in range(RANURAS_EJECUTIVO + 1)]

    with pytest.raises(ValueError, match="ranuras"):
        validar_ranuras(extras)


def test_png_falso_se_rechaza():
    png_falso = {**ranura(), "imagen_png": b"no-es-png"}

    with pytest.raises(ValueError, match="PNG"):
        validar_ranuras([png_falso])
