"""
Spike R0 (parte 2): la cadena ReportLab + kaleido empaquetada con
PyInstaller. No usa pandas ni ChartGenerator a propósito: lo que se
prueba aquí es que ReportLab y kaleido sobrevivan al congelado (JS
embebido, navegador, rutas de datos) y cuánto pesa el ejecutable. Con
pandas, PyInstaller tarda >10 minutos y no aporta nada a esta pregunta.

    .\\venv\\Scripts\\python.exe -m PyInstaller --onefile --name spike_frozen ^
        --collect-data kaleido --collect-data choreographer ^
        --hidden-import kaleido --hidden-import choreographer ^
        --exclude-module kaleido.mocker scripts\\spike_frozen.py

Escribe %TEMP%\\spike_frozen.pdf e imprime sus métricas. Herramienta de
diagnóstico: no forma parte de la app ni de la suite de tests.
"""

import io
import struct
import sys
import tempfile
import time
from pathlib import Path
from xml.sax.saxutils import escape


def main() -> int:

    import kaleido
    import plotly.graph_objects as go
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import Image, Paragraph, SimpleDocTemplate

    figura = go.Figure(
        go.Bar(
            x=["Norte", "Sur", "Este", "Oeste"],
            y=[120, 80, 60, 40],
        )
    )
    figura.update_layout(template="plotly_white", title="Distribución de Región")

    inicio = time.perf_counter()
    kaleido.start_sync_server(silence_warnings=True)
    kaleido.calc_fig_sync(figura, {"width": 10, "height": 10})
    en_frio = time.perf_counter() - inicio

    inicio = time.perf_counter()
    png = kaleido.calc_fig_sync(
        figura, {"width": 1000, "height": 520, "scale": 2}
    )
    en_caliente = time.perf_counter() - inicio

    ancho_px, alto_px = struct.unpack(">II", png[16:24])

    salida = Path(tempfile.gettempdir()) / "spike_frozen.pdf"

    ancho_contenido = A4[0] - 30 * mm
    alto_imagen = ancho_contenido * (520 / 1000)

    documento = SimpleDocTemplate(
        str(salida), pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm,
        topMargin=15 * mm, bottomMargin=15 * mm,
    )

    documento.build(
        [
            Paragraph(
                escape("Año, ñandú — “comillas” €50. <img src=\"x\">"),
                ParagraphStyle("t", fontSize=11, leading=15),
            ),
            Image(io.BytesIO(png), width=ancho_contenido, height=alto_imagen),
        ]
    )

    from pypdf import PdfReader

    lector = PdfReader(str(salida))
    texto = "\n".join(pagina.extract_text() or "" for pagina in lector.pages)

    print("FROZEN", {
        "congelado": bool(getattr(sys, "frozen", False)),
        "primer_render_seg": round(en_frio, 2),
        "render_caliente_seg": round(en_caliente, 2),
        "png_px": f"{ancho_px}x{alto_px}",
        "png_kb": round(len(png) / 1024, 1),
        "pdf_kb": round(salida.stat().st_size / 1024, 1),
        "pdf_paginas": len(lector.pages),
        "acentos_ok": all(t in texto for t in ("Año", "ñandú", "—", "€50")),
        "texto": texto.strip()[:90],
    })

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
