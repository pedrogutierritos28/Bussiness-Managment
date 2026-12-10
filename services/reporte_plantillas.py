"""
Constructor del PDF para plantillas de reporte (a partir de aquí ya no
es "una lista de gráficas": es un DOCUMENTO con ranuras definidas).

Primera plantilla: "Ejecutivo Dashboard" (boceto aprobado el 2026-11-05):

    - Encabezado: logo + NOMBRE_EMPRESA (constante de config) + fecha,
      con acento rojo de marca.
    - Título del reporte con línea roja.
    - Línea de origen ("Elaborado a partir del archivo…") y, si el
      reporte lo trae, la línea de ALCANCE (periodo, registros, filas,
      filtros).
    - Texto de introducción (ancho completo) en caja suave con listón
      rojo.
    - DOS ranuras de gráfica lado a lado (o una a lo ancho si solo hay
      una asignada), cada una con su "lectura clave".
    - PÁGINAS DE CONTINUACIÓN (2026-12-01): cada par de gráficas
      arranca en hoja nueva con el título y el comentario de su página;
      el parámetro heredado `figuras_extra` se trata como una página
      sin título para no romper llamadas viejas.
    - Bloque de Conclusiones y, si existe, "Acción recomendada": cierran
      la ÚLTIMA hoja (2026-12-06), después de las continuaciones.
    - Pie: empresa · fecha · "Página X de Y".

Función pura como construir_pdf: recibe dato/s listo (las imágenes ya
renderizadas en bytes) y devuelve bytes de PDF. No toca Dash ni la base
de datos. La maqueta que calibró el usuario vive en
scripts/spike_plantilla_ejecutiva.py.
 """

import io
from datetime import datetime

from reportlab.lib import colors
from reportlab.lib.enums import TA_JUSTIFY
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas as pdfcanvas
from reportlab.platypus import (
    HRFlowable,
    Image,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from config import NOMBRE_EMPRESA, RUTA_LOGO
from services.report_pdf import (
    MARGEN,
    _recortar_para_ancho,
    fecha_larga,
    texto_plano,
    texto_seguro,
    validar_figuras,
)

ANCHO_PAGINA, ALTO_PAGINA = A4[0], A4[1]
ANCHO_CONTENIDO = ANCHO_PAGINA - 2 * MARGEN

ROJO = colors.HexColor("#FF0F0F")
GRIS = colors.HexColor("#525252")
TEXTO = colors.HexColor("#1f2937")
GRIS_SUAVE = colors.HexColor("#e5e7eb")
FONDO_CAJA = colors.HexColor("#fafafa")

FUENTE = "Helvetica"

# La plantilla Ejecutivo usa EXACTAMENTE 2 ranuras por página. Las
# páginas de continuación añaden pares de ranuras (2026-12-06: sin tope
# de producto; el usuario añade tantas páginas como necesite).
RANURAS_EJECUTIVO = 2

# Tope TÉCNICO defensivo del store: un navegador manipulado no puede
# hacer crecer el reporte sin límite. No es una regla de producto; si
# algún día hace falta más, se sube esta constante.
MAX_PAGINAS_REPORTE = 20
RANURAS_TOPE = RANURAS_EJECUTIVO * MAX_PAGINAS_REPORTE

# Cantidades válidas de ranuras (pares de 2 en 2) para la rama interna
# heredada `report-ranuras-cantidad` y la normalización del store.
CANTIDADES_RANURAS = tuple(
    range(RANURAS_EJECUTIVO, RANURAS_TOPE + 1, RANURAS_EJECUTIVO)
)

SEPARACION_RANURAS = 14


# ============================================================
# VALIDACIÓN
# ============================================================

def validar_ranuras(ranuras, tope: int = RANURAS_EJECUTIVO) -> list[dict]:
    """Revalida las ranuras en servidor: mismas reglas que las figuras
    del reporte clásico (PNG válido, dimensiones razonables, peso) más
    el tope fijo de la plantilla."""

    if not isinstance(ranuras, (list, tuple)):
        raise ValueError("Las ranuras no son una lista válida.")

    if len(ranuras) > tope:
        raise ValueError(
            f"La plantilla tiene {tope} ranuras y llegaron {len(ranuras)}."
        )

    return validar_figuras(ranuras)


# ============================================================
# CANVAS (encabezado con logo + pie con numeración)
# ============================================================

class _CanvasPlantilla(pdfcanvas.Canvas):
    """
    Segunda pasada sobre las páginas maquetadas (mismo patrón del
    reporte clásico): el total de páginas solo se conoce al final.
    """

    def __init__(self, *args, fecha: str, **kwargs):
        self._fecha = fecha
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

        # Banda de marca: franja roja a todo lo ancho en el borde
        # superior de CADA página (membrete corporativo).
        self.setFillColor(ROJO)
        self.rect(0, ALTO_PAGINA - 8, ANCHO_PAGINA, 8, fill=1, stroke=0)

        # Logo (el mismo de login/sidebar; si no se encuentra, se
        # omite con gracia: el documento no muere por el logo).
        logo: bytes | None = None

        try:
            logo = RUTA_LOGO.read_bytes()
        except OSError:
            pass

        if logo:
            self.drawImage(
                ImageReader(io.BytesIO(logo)),
                MARGEN, ALTO_PAGINA - 66,
                width=90, height=30,
                preserveAspectRatio=True, anchor="c", mask="auto",
            )

        # Nombre de la empresa, a la derecha del logo (reservado el
        # mismo hueco aunque falte el logo, para que la hoja tmv).
        x_texto = MARGEN + 104

        self.setFillColor(TEXTO)
        self.setFont(f"{FUENTE}-Bold", 12)
        self.drawString(
            x_texto,
            ALTO_PAGINA - 44,
            _recortar_para_ancho(
                texto_plano(NOMBRE_EMPRESA), f"{FUENTE}-Bold", 12,
                ANCHO_PAGINA - 2 * MARGEN - 140,
            ),
        )

        # Fecha a la derecha.
        self.setFillColor(GRIS)
        self.setFont(FUENTE, 9)
        self.drawRightString(
            ANCHO_PAGINA - MARGEN, ALTO_PAGINA - 44, self._fecha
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

        # Firma corporativa: el documento firma la EMPRESA, no la
        # herramienta (los reportes van a clientes/terceros).
        self.setFillColor(GRIS)
        self.setFont(FUENTE, 8.5)
        self.drawString(
            MARGEN, 32,
            f"Documento elaborado por {texto_plano(NOMBRE_EMPRESA)}",
        )
        self.drawRightString(
            ANCHO_PAGINA - MARGEN, 32,
            f"Página {self._pageNumber} de {total}",
        )

        self.restoreState()


# ============================================================
# ESTILOS
# ============================================================

def _estilos() -> dict:
    cuerpo = ParagraphStyle(
        "cuerpo", fontName=FUENTE, fontSize=10.5, leading=15.5,
        textColor=colors.HexColor("#374151"),
    )

    return {
        "titulo": ParagraphStyle(
            "titulo", fontName=f"{FUENTE}-Bold", fontSize=19,
            leading=23, textColor=TEXTO,
        ),
        "subtitulo": ParagraphStyle(
            "subtitulo", fontName=FUENTE, fontSize=12,
            leading=15, textColor=GRIS,
        ),
        # Rótulo de sección: el MISMO tratamiento para Introducción,
        # Conclusiones y los rotulitos "Gráfica 01/…" de las tarjetas.
        "rotulo": ParagraphStyle(
            "rotulo", fontName=f"{FUENTE}-Bold", fontSize=8.5,
            leading=11, textColor=GRIS, spaceBefore=2, spaceAfter=5,
        ),
        # Línea de origen ("Elaborado a partir del archivo …") bajo el
        # título: letra pequeña, discreta.
        "meta": ParagraphStyle(
            "meta", fontName=FUENTE, fontSize=8.5, leading=11,
            textColor=GRIS,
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
    """Caja de fondo suave con listón rojo a la izquierda: ahí viven la
    introducción y las conclusiones."""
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


def _estilo_tarjeta() -> list:
    """Estilo común de las TARJETAS de gráfica: contenido pegado al
    borde (el BOX lo dibuja el llamado según el armado)."""
    return [
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 10),
        ("RIGHTPADDING", (0, 0), (-1, -1), 10),
        ("TOPPADDING", (0, 0), (-1, -1), 9),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
    ]


def _imagen_escalada(figura: dict, ancho: float) -> tuple:
    """Image de ReportLab con la proporción real del PNG; devuelve
    (Image, alto_efectivo_pt) porque el flowable no expone .height."""
    alto = ancho * figura["alto"] / figura["ancho"]
    imagen = Image(
        io.BytesIO(figura["imagen_png"]),
        width=ancho,
        height=alto,
    )
    return imagen, alto


# ============================================================
# API PÚBLICA
# ============================================================

# Una "lectura clave" es UNA frase para el jefe: si alguien pega un
# texto enorme no debe desbordar la tarjeta (la imagen comparte la
# celda y la tabla de dos columnas no puede partirse).
MAX_LECTURA_PDF = 480


def _lectura_breve(texto) -> str:
    """Texto de lectura clave acotado para caber en una tarjeta."""

    limpio = texto_seguro(texto).strip()

    if len(limpio) <= MAX_LECTURA_PDF:
        return limpio

    return limpio[:MAX_LECTURA_PDF].rstrip() + "…"


def _paginas_normalizadas(paginas_extra, figuras_extra) -> list:
    """
    Páginas de continuación listas para imprimir.

    Formato nuevo: [{"titulo", "texto", "figuras": [...]}]. El
    parámetro heredado `figuras_extra` (lista plana, sin página) se
    convierte en UNA página sin título para no romper llamadas viejas
    ni los tests del motor clásico.
    """

    paginas = []

    for pagina in paginas_extra or []:
        if not isinstance(pagina, dict):
            continue

        paginas.append({
            "titulo": texto_seguro(pagina.get("titulo")).strip(),
            "texto": texto_seguro(pagina.get("texto")).strip(),
            "figuras": list(pagina.get("figuras") or []),
        })

    if figuras_extra:
        paginas.append({"titulo": "", "texto": "", "figuras": list(figuras_extra)})

    for pagina in paginas:
        pagina["figuras"] = validar_figuras(pagina["figuras"])

    return [pagina for pagina in paginas if pagina["figuras"] or pagina["texto"]]


def construir_pdf_dashboard(
    *,
    titulo: str,
    texto_intro: str,
    ranuras: list[dict],
    texto_conclusiones: str,
    figuras_extra: list[dict] | None = None,
    fecha: datetime | None = None,
    archivo_origen: list[str] | None = None,
    preparado_para: str = "",
    paginas_extra: list[dict] | None = None,
    accion_recomendada: str = "",
    alcance: str = "",
) -> bytes:
    """
    Devuelve los bytes de un PDF A4 con la plantilla Ejecutivo
    Dashboard descrita en la cabecera del módulo.

    `ranuras` y `figuras_extra` son listas de
    {"titulo", "imagen_png" (bytes), "comentario"}. Se validan en
    servidor (PNG real + dimensiones + peso + tope). `texto_intro` y
    `texto_conclusiones` llegan YA RESUELTOS (automático o manual, lo
    decide el callback): aquí son texto plano de confianza escapado.
    `archivo_origen` es la lista de archivos citados en la línea de
    origen bajo el título (llega de la Bóveda, ya revalidada).
    `preparado_para` imprime "Preparado para: X" debajo del título
    cuando el usuario definió el destinatario.

    Páginas de continuación (2026-12-01): `paginas_extra` es una lista
    de {"titulo", "texto", "figuras"} — cada una arranca en hoja nueva
    con su título y comentario; el comentario de cada figura se imprime
    como "lectura clave" (ya resuelto por el callback: la edición del
    reporte tiene prioridad sobre el comentario de la Bóveda).
    `accion_recomendada` agrega su caja tras las conclusiones y
    `alcance` la línea breve de alcance (periodo, filas, filtros) bajo
    la de origen. Lanza ValueError si los datos no pasan la validación.
    """

    ranuras_validas = validar_ranuras(ranuras)
    paginas = _paginas_normalizadas(paginas_extra, figuras_extra)

    momento = fecha or datetime.now()
    fecha_pdf = fecha_larga(momento)
    estilos = _estilos()

    titulo_pdf = texto_seguro(titulo).strip() or "Reporte"
    intro = texto_seguro(texto_intro).strip()
    conclusiones = texto_seguro(texto_conclusiones).strip()
    preparado = texto_seguro(preparado_para).strip()

    archivos = [
        str(archivo).strip()
        for archivo in (archivo_origen or [])
        if str(archivo).strip()
    ]
    archivos = list(dict.fromkeys(archivos))

    def _rotulo_grafica(indice: int) -> str:
        # Rotulito de tarjeta: "Gráfica 01", "Gráfica 02"…
        return texto_seguro(f"Gráfica {indice:02d}")

    def _linea_origen() -> str:
        """'Elaborado a partir del archivo "X"…' o "" sin archivos."""
        if not archivos:
            return ""

        if len(archivos) == 1:
            return (
                f'Elaborado a partir del archivo '
                f'"{texto_seguro(archivos[0])}"'
            )

        if len(archivos) == 2:
            lista = (
                f'"{texto_seguro(archivos[0])}" y '
                f'"{texto_seguro(archivos[1])}"'
            )
        else:
            inicio = " , ".join(
                f'"{texto_seguro(a)}"' for a in archivos[:-1]
            )
            lista = f'{inicio} y "{texto_seguro(archivos[-1])}"'

        return f"Elaborado a partir de los archivos {lista}"

    historia = []

    # ---- Título + "Preparado para" + línea roja de marca ----
    historia.append(Paragraph(titulo_pdf, estilos["titulo"]))

    if preparado:
        historia.append(Spacer(1, 4))
        historia.append(Paragraph(
            f"Preparado para: {preparado}",
            estilos["subtitulo"],
        ))

    historia.append(Spacer(1, 8))
    historia.append(HRFlowable(
        width="100%", thickness=1.4, color=ROJO, spaceBefore=0,
        spaceAfter=0,
    ))

    linea = _linea_origen()

    if linea:
        historia.append(Spacer(1, 7))
        historia.append(Paragraph(linea, estilos["meta"]))

    alcance_pdf = texto_seguro(alcance).strip()

    if alcance_pdf:
        historia.append(Spacer(1, 4))
        historia.append(Paragraph(alcance_pdf.replace("\n", "<br/>"),
                                  estilos["meta"]))

    historia.append(Spacer(1, 16))

    # ---- Introducción ----
    if intro:
        historia.append(_caja_contenido([
            Paragraph("Introducción", estilos["rotulo"]),
            Paragraph(intro, estilos["cuerpo_justificado"]),
        ]))
        historia.append(Spacer(1, 18))

    def _tarjeta(figura: dict, indice: int, ancho: float) -> list:
        # El PNG cabe DENTRO de la tarjeta: ancho menos los dos
        # paddings laterales (10 pt cada uno).
        imagen, _alto = _imagen_escalada(figura, ancho - 20)

        contenido = [
            Paragraph(_rotulo_grafica(indice), estilos["rotulo"]),
            Paragraph(texto_seguro(figura["titulo"]),
                      estilos["titulo_figura"]),
            imagen,
        ]

        # "Lectura clave" de la gráfica (2026-12-01): la edición del
        # reporte ya llegó resuelta en `comentario`.
        lectura = _lectura_breve(figura.get("comentario"))

        if lectura:
            contenido.append(Paragraph(
                lectura.replace("\n", "<br/>"),
                estilos["comentario"],
            ))

        return contenido

    def _tabla_figuras(figuras: list, rotulos: list) -> Table:
        """1 gráfica a lo ancho; 2 lado a lado (mismo armado en la
        página 1 y en las continuaciones)."""

        if len(figuras) == 1:
            return Table(
                [[_tarjeta(figuras[0], rotulos[0], ANCHO_CONTENIDO)]],
                colWidths=[ANCHO_CONTENIDO],
                style=[
                    *_estilo_tarjeta(),
                    ("BOX", (0, 0), (-1, -1), 0.8, GRIS_SUAVE),
                ],
            )

        ancho = (ANCHO_CONTENIDO - SEPARACION_RANURAS) / 2
        celdas = [
            _tarjeta(figura, rotulo, ancho)
            for figura, rotulo in zip(figuras, rotulos)
        ]

        while len(celdas) < RANURAS_EJECUTIVO:
            celdas.append("")

        return Table(
            [[celdas[0], "", celdas[1]]],
            colWidths=[ancho, SEPARACION_RANURAS, ancho],
            style=[
                *_estilo_tarjeta(),
                # Borde SOLO en las celdas de tarjeta (la del medio
                # es la separación).
                ("BOX", (0, 0), (0, 0), 0.8, GRIS_SUAVE),
                ("BOX", (2, 0), (2, 0), 0.8, GRIS_SUAVE),
            ],
        )

    # ---- Ranuras como TARJETAS con rótulo "Gráfica NN" (1 a lo ancho
    #      si solo hay una; 2 lado a lado si hay ambas) ----
    if ranuras_validas:
        historia.append(_tabla_figuras(
            ranuras_validas,
            list(range(1, len(ranuras_validas) + 1)),
        ))
        historia.append(Spacer(1, 18))

    # ---- Páginas de continuación: cada par de gráficas arranca en
    #      hoja nueva con el título y el comentario de su página ----
    rotulo_actual = len(ranuras_validas)

    for pagina in paginas:

        figuras_pagina = pagina["figuras"]
        rotulos = list(range(
            rotulo_actual + 1,
            rotulo_actual + len(figuras_pagina) + 1,
        ))
        rotulo_actual += len(figuras_pagina)

        historia.append(PageBreak())

        if pagina["titulo"]:
            historia.append(Paragraph(pagina["titulo"], estilos["seccion"]))
            historia.append(Spacer(1, 4))

        if pagina["texto"]:
            historia.append(Paragraph(
                pagina["texto"].replace("\n", "<br/>"),
                estilos["cuerpo_justificado"],
            ))
            historia.append(Spacer(1, 14))

        if figuras_pagina:
            historia.append(_tabla_figuras(figuras_pagina, rotulos))

    # ---- Conclusiones (2026-12-06): cierran la ÚLTIMA hoja, después
    #      de todas las continuaciones. La maqueta muestra lo mismo. ----
    if conclusiones:
        historia.append(_caja_contenido([
            Paragraph("Conclusiones", estilos["rotulo"]),
            Paragraph(conclusiones, estilos["cuerpo_justificado"]),
        ]))

    # ---- Acción recomendada: cierre accionable del reporte, separado
    #      de los hallazgos (también en la última hoja) ----
    accion = texto_seguro(accion_recomendada).strip()

    if accion:
        historia.append(Spacer(1, 12))
        historia.append(_caja_contenido([
            Paragraph("Acción recomendada", estilos["rotulo"]),
            Paragraph(accion, estilos["cuerpo_justificado"]),
        ]))

    buffer = io.BytesIO()
    documento = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=MARGEN,
        rightMargin=MARGEN,
        topMargin=96,
        bottomMargin=56,
        title=texto_plano(titulo)[:200] or "Reporte",
        author="CA&LI Analyzer",
        subject="Reporte de análisis",
    )

    documento.build(
        historia,
        canvasmaker=lambda *args, **kwargs: _CanvasPlantilla(
            *args, fecha=fecha_pdf, **kwargs
        ),
    )

    return buffer.getvalue()
