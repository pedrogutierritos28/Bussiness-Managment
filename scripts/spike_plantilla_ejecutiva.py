"""
SPIKE — Plantilla "Ejecutivo Dashboard" (boceto aprobado el 2026-11-05).

Genera muestra_ejecutivo_dashboard.pdf en la raíz del repo con DATOS
FALSOS, maquetando el diseño que el usuario revisó como boceto:

    - Encabezado: logo + nombre de empresa + subtítulo + fecha.
    - Título del reporte con línea roja de marca.
    - Texto de introducción (ancho completo) en caja suave con listón rojo.
    - DOS gráficas lado a lado (medio ancho cada una).
    - Bloque de Conclusiones (texto automático/editable).
    - Página de detalle: una gráfica a lo ancho + comentario.
    - Pie: empresa · fecha · "Página X de Y".

NO lo usa la app: es una maqueta para calibrar el diseño con el usuario
antes de integrar la vista de plantillas. Las gráficas se renderizan con
kaleido vía services/chart_image (servidor singleton caliente) y el PDF
se construye con ReportLab como el reporte actual.

Uso:
    .\\venv\\Scripts\\python.exe scripts\\spike_plantilla_ejecutiva.py
"""

import io
import sys
from datetime import datetime
from pathlib import Path

import plotly.graph_objects as go

# Permite ejecutar el script desde la raíz del repo.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from reportlab.lib import colors
from reportlab.lib.enums import TA_JUSTIFY
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfgen import canvas as pdfcanvas
from reportlab.platypus import (
    CondPageBreak,
    HRFlowable,
    Image,
    KeepTogether,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from services.chart_image import figura_a_png
from services.report_pdf import MARGEN, fecha_larga, texto_seguro

RAIZ = Path(__file__).resolve().parent.parent
LOGO = RAIZ / "assets" / "logo.png"
SALIDA = RAIZ / "muestra_ejecutivo_dashboard.pdf"

ALTO_PAGINA, ANCHO_PAGINA = A4[1], A4[0]
ANCHO_CONTENIDO = ANCHO_PAGINA - 2 * MARGEN

ROJO = colors.HexColor("#FF0F0F")
ROJO_HOVER = colors.HexColor("#d90d0d")
TEXTO = colors.HexColor("#1f2937")
GRIS = colors.HexColor("#525252")
GRIS_SUAVE = colors.HexColor("#e5e7eb")
FONDO_CAJA = colors.HexColor("#fafafa")

EMPRESA = "SERVICIOS CA Y LI"
SUBTITULO = "Análisis comercial"
FUENTE = "Helvetica"


# ============================================================
# DATOS FALSOS (miles de pesos)
# ============================================================

MESES_AB = ["Ene", "Feb", "Mar", "Abr", "May", "Jun",
            "Jul", "Ago", "Sep", "Oct", "Nov", "Dic"]
VENTAS_MENSUALES = [96, 104, 112, 118, 125, 129, 131, 138, 152, 160, 164, 158]
SEMANAS = [f"S{i}" for i in range(1, 13)]
VENTAS_SEMESTRAL = [28, 31, 33, 35, 37, 41, 49, 43, 38, 36, 34, 37]
CATEGORIAS = ["Accesorios", "Equipo", "Herramientas", "Consumibles", "Servicios"]
VENTAS_CATEGORIA = [412, 368, 297, 255, 255]


def _pesos(miles: int) -> str:
    """Bi = miles de pesos → '$164,000' para el texto automático."""
    return f"${miles * 1000:,.0f}".replace(",", ",")


# ============================================================
# GRÁFICAS EN ESTILO DE MARCA (la plantilla visual que aprobamos)
# ============================================================

def _estilo_marca(figura, titulo: str):
    """Aplica a la figura la plantilla corporativa acordada: barras rojas,
    rejilla gris claro, sin bordes de caja, tipografía Segoe UI."""
    figura.update_layout(
        title=dict(
            text=titulo,
            x=0,
            xanchor="left",
            font=dict(family="Segoe UI, Arial", size=16, color="#1f2937"),
        ),
        font=dict(family="Segoe UI, Arial", size=12, color="#525252"),
        paper_bgcolor="white",
        plot_bgcolor="white",
        margin=dict(l=56, r=20, t=48, b=44),
        bargap=0.3,
        showlegend=False,
    )
    figura.update_xaxes(showgrid=False, linecolor="#d1d5db")
    figura.update_yaxes(
        showgrid=True, gridcolor="#e5e7eb", zeroline=False,
        showline=False,
    )


def figura_ventas_mensuales() -> go.Figure:
    fig = go.Figure(
        go.Bar(
            x=MESES_AB,
            y=VENTAS_MENSUALES,
            marker=dict(color="#FF0F0F"),
            hovertemplate="%{x}: %{y} mil<extra></extra>",
        )
    )
    _estilo_marca(fig, "Ventas por mes (miles de pesos)")
    return fig


def figura_ventas_semanales() -> go.Figure:
    fig = go.Figure(
        go.Bar(
            x=SEMANAS,
            y=VENTAS_SEMESTRAL,
            marker=dict(color="#FF0F0F"),
            hovertemplate="%{x}: %{y} mil<extra></extra>",
        )
    )
    _estilo_marca(fig, "Ventas por semana (miles de pesos)")
    return fig


def figura_categorias() -> go.Figure:
    fig = go.Figure(
        go.Bar(
            x=VENTAS_CATEGORIA,
            y=CATEGORIAS,
            orientation="h",
            marker=dict(color="#FF0F0F"),
        )
    )
    fig.update_layout(
        title=dict(
            text="Ventas por categoría (miles de pesos)",
            x=0,
            xanchor="left",
            font=dict(family="Segoe UI, Arial", size=16, color="#1f2937"),
        ),
        font=dict(family="Segoe UI, Arial", size=12, color="#525252"),
        paper_bgcolor="white",
        plot_bgcolor="white",
        margin=dict(l=110, r=20, t=48, b=44),
        bargap=0.3,
    )
    fig.update_xaxes(
        showgrid=True, gridcolor="#e5e7eb", zeroline=False,
        tickprefix="$", tickformat=",.0f",
    )
    fig.update_yaxes(showgrid=False)
    # Categoría líder arriba.
    fig.update_yaxes(autorange="reversed")
    return fig


# ============================================================
# TEXTOS AUTOMÁTICOS (los redacta el script con los datos, como
# services/report_summary.py haría por reglas)
# ============================================================

def texto_introduccion() -> str:
    total = sum(VENTAS_MENSUALES)
    indice_max = VENTAS_MENSUALES.index(max(VENTAS_MENSUALES))
    mes_max = MESES_AB[indice_max]

    return (
        f"En el período analizado la empresa registró ventas por un "
        f"total de {_pesos(total)}. {mes_max} fue el mes más fuerte "
        f"({_pesos(VENTAS_MENSUALES[indice_max])}) y el segundo "
        "semestre concentró el mayor volumen. Las curvas mensual y "
        "semanal que acompañan este reporte resumen la evolución del "
        "negocio; el detalle por categoría se presenta en la página "
        "siguiente."
    )


def texto_conclusiones() -> str:
    indice_max_mes = VENTAS_MENSUALES.index(max(VENTAS_MENSUALES))
    indice_max_sem = VENTAS_SEMESTRAL.index(max(VENTAS_SEMESTRAL))
    total_categorias = sum(VENTAS_CATEGORIA)
    indice_max_cat = VENTAS_CATEGORIA.index(max(VENTAS_CATEGORIA))
    participacion = round(VENTAS_CATEGORIA[indice_max_cat] / total_categorias * 100)

    return (
        f"El máximo mensual se alcanzó en {MESES_AB[indice_max_mes]} "
        f"({_pesos(VENTAS_MENSUALES[indice_max_mes])}) y la mejor semana "
        f"fue la {SEMANAS[indice_max_sem].lstrip('S')} "
        f"({_pesos(VENTAS_SEMESTRAL[indice_max_sem])}). "
        f"Por categoría, {CATEGORIAS[indice_max_cat]} aporta el "
        f"{participacion}% de las ventas, seguida de "
        f"{CATEGORIAS[indice_max_cat + 1]} "
        f"({_pesos(VENTAS_CATEGORIA[indice_max_cat + 1])}). "
        "No se detectaron meses con caídas abruptas; el patrón es de "
        "crecimiento sostenido con meseta al cierre."
    )


def comentario_categorias() -> str:
    total = sum(VENTAS_CATEGORIA)
    indice_max = VENTAS_CATEGORIA.index(max(VENTAS_CATEGORIA))
    participacion = round(VENTAS_CATEGORIA[indice_max] / total * 100)

    return (
        f"{CATEGORIAS[indice_max]} lidera con el {participacion}% del "
        f"total ({_pesos(VENTAS_CATEGORIA[indice_max])}). Las dos "
        "categorías siguientes se ubican cerca de la media del grupo."
    )


# ============================================================
# ESTILOS DEL PDF
# ============================================================

def _estilos() -> dict:
    cuerpo = ParagraphStyle(
        "cuerpo", fontName=FUENTE, fontSize=10.5, leading=15.5,
        textColor=colors.HexColor("#374151"),
    )

    return {
        "titulo": ParagraphStyle(
            "titulo", fontName=f"{FUENTE}-Bold", fontSize=19, leading=23,
            textColor=TEXTO,
        ),
        "seccion": ParagraphStyle(
            "seccion", fontName=f"{FUENTE}-Bold", fontSize=11.5,
            leading=15, textColor=TEXTO, spaceBefore=2, spaceAfter=6,
        ),
        "cuerpo": cuerpo,
        "cuerpo_justificado": ParagraphStyle(
            "cuerpo_justificado", parent=cuerpo, alignment=TA_JUSTIFY,
        ),
        "titulo_figura": ParagraphStyle(
            "titulo_figura", fontName=f"{FUENTE}-Bold", fontSize=10.5,
            leading=13, textColor=TEXTO, spaceAfter=4,
        ),
        "comentario": ParagraphStyle(
            "comentario", fontName=f"{FUENTE}-Oblique", fontSize=9,
            leading=12.5, textColor=GRIS, spaceBefore=5,
        ),
    }


def _caja_contenido(flujo: list, padding: float = 12) -> Table:
    """Caja de fondo suave con listón rojo a la izquierda (el texto de
    introducción y las conclusiones viven aquí)."""
    return Table(
        [[flujo]],
        colWidths=[ANCHO_CONTENIDO],
        style=[
            ("BOX", (0, 0), (-1, -1), 0.8, GRIS_SUAVE),
            ("LINEBEFORE", (0, 0), (0, -1), 3, ROJO),
            ("BACKGROUND", (0, 0), (-1, -1), FONDO_CAJA),
            ("LEFTPADDING", (0, 0), (-1, -1), padding),
            ("RIGHTPADDING", (0, 0), (-1, -1), padding),
            ("TOPPADDING", (0, 0), (-1, -1), 9),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 9),
        ],
    )


# ============================================================
# CANVAS: encabezado con logo + pie con numeración
# ============================================================

class CanvasPlantilla(pdfcanvas.Canvas):
    """
    Segunda pasada sobre las páginas maquetadas (mismo patrón del
    reporte actual): el total de páginas solo se conoce al final.
    """

    def __init__(self, *args, pie_fecha: str, **kwargs):
        self._pie_fecha = pie_fecha
        self._paginas = []
        super().__init__(*args, **kwargs)

    def showPage(self):  # noqa: N802 (API de ReportLab)
        self._paginas.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        total = len(self._paginas)

        for estado in self._paginas:
            self.__dict__.update(estado)
            self._encabezado()
            self._pie(total)
            pdfcanvas.Canvas.showPage(self)

        pdfcanvas.Canvas.save(self)

    def _encabezado(self):
        self.saveState()

        # Logo (el mismo de login/sidebar, recortado a ~30 pt de alto,
        # proporcion conservada).
        if LOGO.exists():
            self.drawImage(
                str(LOGO),
                MARGEN, ALTO_PAGINA - 66,
                width=90, height=30,
                preserveAspectRatio=True, anchor="c", mask="auto",
            )

        # Nombre de la empresa + subtítulo, a la derecha del logo.
        x_texto = MARGEN + 104

        self.setFillColor(TEXTO)
        self.setFont(f"{FUENTE}-Bold", 12)
        self.drawString(x_texto, ALTO_PAGINA - 44, EMPRESA)

        self.setFillColor(GRIS)
        self.setFont(FUENTE, 9)
        self.drawString(x_texto, ALTO_PAGINA - 58, SUBTITULO)

        # Fecha a la derecha.
        self.setFillColor(GRIS)
        self.setFont(FUENTE, 9)
        self.drawRightString(
            ANCHO_PAGINA - MARGEN, ALTO_PAGINA - 44,
            fecha_larga(datetime.now()),
        )

        # Línea del encabezado, con acento rojo al inicio.
        self.setStrokeColor(GRIS_SUAVE)
        self.setLineWidth(0.8)
        self.line(MARGEN, ALTO_PAGINA - 78, ANCHO_PAGINA - MARGEN,
                  ALTO_PAGINA - 78)

        self.setStrokeColor(ROJO)
        self.setLineWidth(2.2)
        self.line(MARGEN, ALTO_PAGINA - 78, MARGEN + 64, ALTO_PAGINA - 78)

        self.restoreState()

    def _pie(self, total: int):
        self.saveState()

        self.setStrokeColor(GRIS_SUAVE)
        self.setLineWidth(0.8)
        self.line(MARGEN, 46, ANCHO_PAGINA - MARGEN, 46)

        self.setFillColor(GRIS)
        self.setFont(FUENTE, 8.5)
        self.drawString(MARGEN, 32, f"{EMPRESA} · {self._pie_fecha}")
        self.drawRightString(
            ANCHO_PAGINA - MARGEN, 32,
            f"Página {self._pageNumber} de {total}",
        )

        self.restoreState()


# ============================================================
# MAQUETACIÓN
# ============================================================

def construir() -> None:
    estilos = _estilos()
    historia = []

    # ---- Título + línea roja de marca ----
    historia.append(Paragraph("Reporte de Resultados · Ventas T1",
                              estilos["titulo"]))
    historia.append(Spacer(1, 8))
    historia.append(HRFlowable(
        width="100%", thickness=1.4, color=ROJO, spaceBefore=0,
        spaceAfter=0,
    ))
    historia.append(Spacer(1, 16))

    # ---- Introducción (ancho completo, texto automático) ----
    historia.append(_caja_contenido([
        Paragraph(
            texto_seguro(texto_introduccion()),
            estilos["cuerpo_justificado"],
        ),
    ]))
    historia.append(Spacer(1, 18))

    # ---- DOS gráficas lado a lado (medio ancho cada una) ----
    ancho_columna = (ANCHO_CONTENIDO - 14) / 2
    alto_columna = ancho_columna * 520 / 1000  # ratio del render

    png_mes = figura_a_png(figura_ventas_mensuales())
    png_semana = figura_a_png(figura_ventas_semanales())

    celda_mes = [
        Paragraph("Ventas por mes", estilos["titulo_figura"]),
        Image(io.BytesIO(png_mes), width=ancho_columna,
              height=alto_columna),
    ]
    celda_semana = [
        Paragraph("Ventas por semana", estilos["titulo_figura"]),
        Image(io.BytesIO(png_semana), width=ancho_columna,
              height=alto_columna),
    ]

    historia.append(Table(
        [[celda_mes, "", celda_semana]],
        colWidths=[ancho_columna, 14, ancho_columna],
        style=[
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ("TOPPADDING", (0, 0), (-1, -1), 0),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
        ],
    ))
    historia.append(Spacer(1, 18))

    # ---- Conclusiones ----
    historia.append(_caja_contenido([
        Paragraph("Conclusiones", estilos["seccion"]),
        Paragraph(
            texto_seguro(texto_conclusiones()),
            estilos["cuerpo_justificado"],
        ),
    ]))

    # ---- Página de detalle: gráfica a lo ancho + comentario ----
    png_cats = figura_a_png(figura_categorias())
    ancho_detalle = ANCHO_CONTENIDO
    alto_detalle = ancho_detalle * 520 / 1000

    historia.append(CondPageBreak(alto_detalle + 90))
    historia.append(KeepTogether([
        Spacer(1, 10),
        Paragraph("Detalle por categoría", estilos["titulo_figura"]),
        Image(io.BytesIO(png_cats), width=ancho_detalle,
              height=alto_detalle),
        Paragraph(
            texto_seguro(comentario_categorias()),
            estilos["comentario"],
        ),
    ]))

    buffer = io.BytesIO()
    documento = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=MARGEN,
        rightMargin=MARGEN,
        topMargin=96,
        bottomMargin=56,
        title="Reporte de Resultados · Ventas T1",
        author="CA Y LI Analyzer",
        subject="Plantilla Ejecutivo Dashboard (maqueta)",
    )

    documento.build(
        historia,
        canvasmaker=lambda *args, **kwargs: CanvasPlantilla(
            *args, pie_fecha=fecha_larga(datetime.now()), **kwargs
        ),
    )

    SALIDA.write_bytes(buffer.getvalue())
    print(f"PDF generado: {SALIDA}")
    print(f"Páginas: el PDF se maquetó en 2 (detalle se mueve a la 2).")


if __name__ == "__main__":
    construir()
