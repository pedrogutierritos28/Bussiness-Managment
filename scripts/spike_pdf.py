"""
Spike R0 del reporte PDF: comprueba en ESTA máquina que la cadena
Excel -> figura Plotly -> PNG (kaleido) -> PDF (ReportLab) cierra, y
mide lo que hay que medir antes de fijar el layout:

    - ¿ReportLab acepta el PNG RGBA que entrega kaleido sin Pillow?
    - ¿Cuánto pesa un PNG de gráfica y con qué dimensiones reales?
    - ¿Cuánto tarda kaleido en frío y en caliente (servidor reutilizado)?
    - ¿Los acentos, la ñ, las comillas curvas y el guion largo sobreviven
      a la extracción de texto del PDF?
    - ¿Qué pasa si un nombre de columna viene como "<img src=x>"?

Se ejecuta a mano, NO forma parte de la suite de tests:

    .\\venv\\Scripts\\python.exe scripts\\spike_pdf.py
"""

import io
import struct
import sys
import tempfile
import time
from pathlib import Path
from xml.sax.saxutils import escape

# Permite ejecutar el script desde la raíz del repo.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pandas as pd
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Image, Paragraph, SimpleDocTemplate

from services.chart_generator import ChartGenerator


TEXTO_ACENTOS = (
    "Año, ñandú, ¿qué pasó?, ¡atención! — “comillas curvas” y €50. "
    "Columna: <img src=\"x\"> & 100 %."
)


def dimensiones_png(datos: bytes) -> tuple[int, int]:
    """Lee ancho/alto del IHDR de un PNG sin depender de Pillow."""

    if not datos.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("no es un PNG")

    return struct.unpack(">II", datos[16:24])


def main() -> int:

    dataframe = pd.DataFrame(
        {
            "Region": ["Norte", "Sur", "Norte", "Este", "Sur", "Norte"] * 20,
            "Ventas": list(range(1, 121)),
            "Fecha": pd.date_range("2026-01-01", periods=120, freq="D"),
        }
    )

    generador = ChartGenerator()
    figura = generador.generate(dataframe, "Region", "bar")

    # --- kaleido: frío (arranque del navegador) vs caliente -------------
    import kaleido

    inicio = time.perf_counter()

    kaleido.start_sync_server(silence_warnings=True)
    kaleido.calc_fig_sync(figura, {"width": 10, "height": 10})

    en_frio = time.perf_counter() - inicio

    imagenes = []

    for ancho, alto, escala in ((1200, 600, 1), (1000, 520, 2), (1200, 600, 2)):

        inicio = time.perf_counter()

        png = kaleido.calc_fig_sync(
            figura, {"width": ancho, "height": alto, "scale": escala}
        )

        imagenes.append(
            {
                "solicitado": f"{ancho}x{alto} scale={escala}",
                "real_px": "%dx%d" % dimensiones_png(png),
                "kb": round(len(png) / 1024, 1),
                "segundos": round(time.perf_counter() - inicio, 2),
            }
        )

    print("KALEIDO", {"primer_render_seg": round(en_frio, 2)})

    for imagen in imagenes:
        print("PNG", imagen)

    # --- PDF ------------------------------------------------------------
    png = kaleido.calc_fig_sync(
        figura, {"width": 1000, "height": 520, "scale": 2}
    )

    salida = Path(tempfile.gettempdir()) / "spike_reporte.pdf"

    estilos = getSampleStyleSheet()
    estilo_texto = ParagraphStyle(
        "texto", parent=estilos["BodyText"], fontSize=11, leading=15
    )

    documento = SimpleDocTemplate(
        str(salida),
        pagesize=A4,
        leftMargin=15 * mm,
        rightMargin=15 * mm,
        topMargin=15 * mm,
        bottomMargin=15 * mm,
        title="Spike",
    )

    ancho_contenido = A4[0] - 30 * mm
    alto_imagen = ancho_contenido * (520 / 1000)

    # OJO: escape() es obligatorio. Sin él, ReportLab interpreta el
    # "<img ...>" de un nombre de columna como una etiqueta de su
    # mini-HTML y lanza ValueError.
    historia = [
        Paragraph(escape(TEXTO_ACENTOS), estilo_texto),
        Image(io.BytesIO(png), width=ancho_contenido, height=alto_imagen),
    ]

    inicio = time.perf_counter()
    documento.build(historia)
    duracion_pdf = time.perf_counter() - inicio

    from pypdf import PdfReader

    lector = PdfReader(str(salida))
    texto = "\n".join(pagina.extract_text() or "" for pagina in lector.pages)

    imagenes_en_pdf = sum(
        len((pagina.get("/Resources", {}) or {}).get("/XObject", {}))
        for pagina in lector.pages
    )

    print(
        "PDF",
        {
            "ruta": str(salida),
            "kb": round(salida.stat().st_size / 1024, 1),
            "paginas": len(lector.pages),
            "imagenes_xobject": imagenes_en_pdf,
            "segundos_build": round(duracion_pdf, 2),
        },
    )

    print("TEXTO_EXTRAIDO", repr(texto))

    esperados = ["Año", "ñandú", "¿qué", "—", "“comillas curvas”", "€50"]

    faltantes = [esperado for esperado in esperados if esperado not in texto]

    print("ACENTOS_OK" if not faltantes else f"ACENTOS_FALTAN {faltantes}")

    try:
        import PIL

        print("PILLOW", PIL.__version__)
    except ImportError:
        print("PILLOW", "no instalado (ReportLab aceptó el RGBA sin él)")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
