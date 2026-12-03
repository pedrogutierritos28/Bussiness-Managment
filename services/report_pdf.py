"""
Construcción del PDF del reporte: título + resumen en texto + gráficas.

Función pura: recibe datos ya listos (incluidas las imágenes en bytes) y
devuelve los bytes del PDF. No toca Dash, no lee la sesión, no consulta
la base de datos y no renderiza gráficas: así se puede probar sin
navegador y sin kaleido.

Decisiones de formato:

    - A4 con márgenes de 45 pt; el ancho de contenido (~505 pt) es el
      que manda para escalar las imágenes.
    - Cada figura va en un bloque indivisible (KeepTogether) precedido
      de CondPageBreak: si no cabe completa en lo que resta de página,
      pasa entera a la siguiente. Nunca se corta una gráfica.
    - "Página X de Y" se dibuja en una segunda pasada sobre las páginas
      ya maquetadas (patrón NumberedCanvas).
    - TODO el texto que entra al PDF se escapa y se sanea antes de
      pasarlo a ReportLab: los Paragraph usan un mini-HTML donde un
      nombre de columna como "<img src=x>" es una etiqueta, no texto.
"""

import io
import re
from datetime import datetime
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas as pdfcanvas
from reportlab.platypus import (
    CondPageBreak,
    Image,
    KeepTogether,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
)

from config import (
    MAX_FIGURAS_REPORTE,
    MAX_REPORTE_BYTES,
    PNG_ALTO_MAX,
    PNG_ALTO_MIN,
    PNG_ANCHO_MAX,
    PNG_ANCHO_MIN,
    PNG_PIXELES_MAX,
)
from services.chart_image import dimensiones_png, es_png_valido


MARGEN = 45
ANCHO_CONTENIDO = A4[0] - 2 * MARGEN
ALTO_ENCABEZADO = 78
ALTO_PIE = 45
ALTO_MAXIMO_IMAGEN = 0.62 * (A4[1] - ALTO_ENCABEZADO - ALTO_PIE)

GRIS = colors.HexColor("#5b6472")
AZUL = colors.HexColor("#1f3a5f")

MESES = (
    "enero",
    "febrero",
    "marzo",
    "abril",
    "mayo",
    "junio",
    "julio",
    "agosto",
    "septiembre",
    "octubre",
    "noviembre",
    "diciembre",
)


# ============================================================
# TEXTO SEGURO
# ============================================================

def texto_seguro(texto) -> str:
    """
    Deja el texto en algo que ReportLab pueda dibujar sin romperse:

    1. Nada de None: cadena vacía.
    2. Caracteres que la fuente estándar (WinAnsi/cp1252) no puede
       representar se sustituyen por "?". Sin este paso, un emoji o un
       símbolo raro lanzaría UnicodeEncodeError al dibujar.
    3. Se escapa el mini-HTML de los Paragraph: "<img src=x>" debe
       imprimirse tal cual, no interpretarse como etiqueta.
    """

    return escape(texto_plano(texto))


def texto_plano(texto) -> str:
    """
    Igual que `texto_seguro` pero SIN escapar: para lo que se dibuja con
    el canvas (encabezado y pie), donde "&" es un ampersand y no una
    entidad HTML.
    """

    if texto is None:
        return ""

    cadena = str(texto).replace("\r\n", "\n").replace("\r", "\n")

    return cadena.encode("cp1252", "replace").decode("cp1252")


def _parrafo_multilinea(texto_escapado: str) -> str:
    """Convierte saltos de línea en <br/> (después de escapar)."""

    return texto_escapado.replace("\n", "<br/>")


def _texto_comentario(texto) -> str:
    """Escapa un comentario y convierte sus saltos de línea para un Paragraph."""

    return _parrafo_multilinea(texto_seguro(texto))


def _recortar_para_ancho(texto: str, fuente: str, tamano: float, ancho: float) -> str:
    """
    Recorta un texto dibujado con el canvas para que no invada el margen.

    Se usa en el encabezado: un nombre de archivo larguísimo no debe
    encimarse con la fecha ni salirse de la página.
    """

    if stringWidth(texto, fuente, tamano) <= ancho:
        return texto

    recorte = texto

    while recorte and stringWidth(recorte + "…", fuente, tamano) > ancho:
        recorte = recorte[:-1]

    return recorte.rstrip() + "…"



def fecha_larga(momento: datetime) -> str:
    """Fecha en español sin depender del locale del sistema."""

    return f"{momento.day} de {MESES[momento.month - 1]} de {momento.year}"


def _nombre_archivo_seguro(nombre: str | None) -> str | None:
    """Quita caracteres de control del nombre de archivo de origen."""

    if not nombre:
        return None

    limpio = re.sub(r"[\x00-\x1f\x7f]", "", str(nombre)).strip()

    return limpio or None


# ============================================================
# VALIDACIÓN (segunda barrera, del lado del servidor)
# ============================================================

def validar_figuras(figuras) -> list[dict]:
    """
    Revalida lo que llega del navegador antes de maquetar nada.

    El callback ya limita el número de figuras y el tamaño del store, pero
    ese control vive en el cliente: aquí se vuelve a comprobar el número,
    el peso total, que cada imagen sea un PNG real y que sus dimensiones
    sean las de una gráfica y no las de un intento de agotar la memoria.
    """

    if not isinstance(figuras, (list, tuple)):
        raise ValueError("El reporte no trae una lista de figuras válida.")

    if len(figuras) > MAX_FIGURAS_REPORTE:
        raise ValueError(
            f"El reporte trae {len(figuras)} figuras y el máximo es "
            f"{MAX_FIGURAS_REPORTE}."
        )

    total = 0
    validadas = []

    for indice, figura in enumerate(figuras, start=1):

        if not isinstance(figura, dict):
            raise ValueError(f"La figura {indice} no es un diccionario.")

        imagen = figura.get("imagen_png")

        if not es_png_valido(imagen):
            raise ValueError(f"La figura {indice} no es un PNG válido.")

        ancho, alto = dimensiones_png(imagen)

        if not (PNG_ANCHO_MIN <= ancho <= PNG_ANCHO_MAX):
            raise ValueError(
                f"La figura {indice} mide {ancho} px de ancho; se esperaba "
                f"entre {PNG_ANCHO_MIN} y {PNG_ANCHO_MAX}."
            )

        if not (PNG_ALTO_MIN <= alto <= PNG_ALTO_MAX):
            raise ValueError(
                f"La figura {indice} mide {alto} px de alto; se esperaba "
                f"entre {PNG_ALTO_MIN} y {PNG_ALTO_MAX}."
            )

        if ancho * alto > PNG_PIXELES_MAX:
            raise ValueError(
                f"La figura {indice} tiene {ancho * alto} píxeles y el "
                f"máximo es {PNG_PIXELES_MAX}."
            )

        total += len(imagen)

        validadas.append(
            {
                "titulo": str(figura.get("titulo") or f"Gráfica {indice}"),
                "comentario": figura.get("comentario") or "",
                "imagen_png": bytes(imagen),
                "ancho": ancho,
                "alto": alto,
            }
        )

    if total > MAX_REPORTE_BYTES:
        raise ValueError(
            f"Las imágenes suman {total} bytes y el máximo es "
            f"{MAX_REPORTE_BYTES}."
        )

    return validadas


# ============================================================
# ESTILOS
# ============================================================

def _estilos() -> dict:
    base = ParagraphStyle(
        "cuerpo",
        fontName="Helvetica",
        fontSize=10,
        leading=14.5,
        alignment=TA_LEFT,
        textColor=colors.HexColor("#1f2937"),
        spaceAfter=4,
    )

    return {
        "titulo": ParagraphStyle(
            "titulo",
            fontName="Helvetica-Bold",
            fontSize=17,
            leading=21,
            textColor=AZUL,
        ),
        "meta": ParagraphStyle(
            "meta",
            fontName="Helvetica",
            fontSize=8.5,
            leading=11,
            textColor=GRIS,
        ),
        "seccion": ParagraphStyle(
            "seccion",
            fontName="Helvetica-Bold",
            fontSize=12,
            leading=15,
            textColor=AZUL,
            spaceBefore=10,
            spaceAfter=6,
        ),
        "cuerpo": base,
        "figura": ParagraphStyle(
            "figura",
            fontName="Helvetica-Bold",
            fontSize=10.5,
            leading=13,
            textColor=AZUL,
            spaceBefore=2,
            spaceAfter=4,
        ),
        "comentario": ParagraphStyle(
            "comentario",
            fontName="Helvetica-Oblique",
            fontSize=8.5,
            leading=11.5,
            textColor=GRIS,
            spaceBefore=4,
        ),
    }


# ============================================================
# CANVAS CON PIE "Página X de Y"
# ============================================================

class _CanvasReporte(pdfcanvas.Canvas):
    """
    Canvas que dibuja el encabezado en cada página y el pie con el total
    de páginas, que solo se conoce al terminar de maquetar (segunda
    pasada sobre las páginas guardadas).
    """

    def __init__(self, *args, encabezado: dict, **kwargs):
        self._encabezado = encabezado
        self._paginas = []
        super().__init__(*args, **kwargs)

    def showPage(self):  # noqa: N802 (API de ReportLab)
        self._paginas.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        total = len(self._paginas)

        for estado in self._paginas:
            self.__dict__.update(estado)
            self._dibujar_encabezado()
            self._dibujar_pie(total)
            pdfcanvas.Canvas.showPage(self)

        pdfcanvas.Canvas.save(self)

    def _dibujar_encabezado(self):
        encabezado = self._encabezado
        alto_pagina = A4[1]

        self.saveState()

        self.setFillColor(AZUL)
        self.setFont("Helvetica-Bold", 8)
        self.drawString(MARGEN, alto_pagina - 34, encabezado["marca"])

        self.setFillColor(GRIS)
        self.setFont("Helvetica", 8)
        self.drawRightString(
            A4[0] - MARGEN,
            alto_pagina - 34,
            encabezado["fecha"],
        )

        if encabezado.get("archivo"):
            self.drawString(
                MARGEN,
                alto_pagina - 47,
                _recortar_para_ancho(
                    encabezado["archivo"],
                    "Helvetica",
                    8,
                    A4[0] - 2 * MARGEN,
                ),
            )

        self.setStrokeColor(colors.HexColor("#d7dce3"))
        self.setLineWidth(0.6)
        self.line(
            MARGEN,
            alto_pagina - 56,
            A4[0] - MARGEN,
            alto_pagina - 56,
        )

        self.restoreState()

    def _dibujar_pie(self, total: int):
        self.saveState()
        self.setFillColor(GRIS)
        self.setFont("Helvetica", 8)
        self.drawRightString(
            A4[0] - MARGEN,
            28,
            f"Página {self._pageNumber} de {total}",
        )
        self.restoreState()


# ============================================================
# API PÚBLICA
# ============================================================

def construir_pdf(
    *,
    titulo: str,
    resumen: str,
    figuras: list[dict],
    archivo: str | None = None,
    fecha: datetime | None = None,
) -> bytes:
    """
    Devuelve los bytes de un PDF A4 con:

        - encabezado (título, fecha, archivo de origen) en cada página,
        - sección "Resumen" con el texto recibido,
        - una sección por figura (título + imagen + comentario),
        - pie "Página X de Y".

    `figuras` es una lista de {"titulo", "imagen_png" (bytes), "comentario"}.
    Lanza ValueError si los datos no pasan la validación del servidor.
    """

    figuras_validadas = validar_figuras(figuras)

    momento = fecha or datetime.now()
    archivo_limpio = _nombre_archivo_seguro(archivo)

    titulo_pdf = texto_seguro(titulo).strip() or "Reporte"

    estilos = _estilos()
    historia = [
        Paragraph(titulo_pdf, estilos["titulo"]),
        Spacer(1, 6),
        Paragraph(
            texto_seguro(f"Generado el {fecha_larga(momento)}"),
            estilos["meta"],
        ),
        Spacer(1, 10),
    ]

    resumen_limpio = texto_seguro(resumen).strip()

    if resumen_limpio:
        historia.append(Paragraph("Resumen", estilos["seccion"]))
        historia.append(
            Paragraph(_parrafo_multilinea(resumen_limpio), estilos["cuerpo"])
        )

    if figuras_validadas:
        historia.append(Paragraph("Gráficas", estilos["seccion"]))

    for figura in figuras_validadas:

        ancho = ANCHO_CONTENIDO
        alto = ancho * figura["alto"] / figura["ancho"]

        if alto > ALTO_MAXIMO_IMAGEN:
            alto = ALTO_MAXIMO_IMAGEN
            ancho = alto * figura["ancho"] / figura["alto"]

        titulo_figura = texto_seguro(figura["titulo"])

        bloque = [
            Paragraph(titulo_figura, estilos["figura"]),
            Image(
                io.BytesIO(figura["imagen_png"]),
                width=ancho,
                height=alto,
            ),
        ]

        if figura["comentario"]:
            bloque.append(
                Paragraph(
                    _texto_comentario(figura["comentario"]),
                    estilos["comentario"],
                )
            )

        bloque.append(Spacer(1, 14))

        # Si el bloque no cabe en lo que resta de página, que empiece en
        # la siguiente: una gráfica nunca se parte en dos.
        historia.append(CondPageBreak(alto + 60))
        historia.append(KeepTogether(bloque))

    buffer = io.BytesIO()

    documento = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=MARGEN,
        rightMargin=MARGEN,
        topMargin=ALTO_ENCABEZADO,
        bottomMargin=ALTO_PIE,
        title=texto_plano(titulo)[:200] or "Reporte",
        author="CA&LI Analyzer",
        subject="Reporte de análisis",
    )

    encabezado = {
        "marca": "CA&LI Analyzer",
        "fecha": fecha_larga(momento),
        "archivo": (
            f"Archivo de origen: {texto_plano(archivo_limpio)}"
            if archivo_limpio
            else ""
        ),
    }

    documento.build(
        historia,
        canvasmaker=lambda *args, **kwargs: _CanvasReporte(
            *args, encabezado=encabezado, **kwargs
        ),
    )

    return buffer.getvalue()
