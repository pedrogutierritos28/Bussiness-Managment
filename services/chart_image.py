"""
Renderizado de figuras Plotly a PNG para el reporte PDF.

Por qué existe este módulo y no se llama `figure.to_image()` directo:

    `figura.to_image()` de Plotly delega en kaleido, que arranca un
    navegador headless POR LLAMADA. Medido en la máquina de destino:
    12-20 s por gráfica, con los tiempos creciendo a cada llamada. Con 8
    gráficas en un reporte eso son minutos.

    kaleido v1 expone un servidor singleton (`start_sync_server`) que
    conserva el navegador abierto: el primer render cuesta ~7-10 s y los
    siguientes ~0.35 s (medido: 2000x1040 px, ~70 KB, 0.30-0.42 s).

    Además, cuando el servidor está arriba, Plotly IGNORA width/height/
    scale con un warning ("The kopts argument is ignored if using a
    server"). Por eso aquí se llama a kaleido directamente con `opts`,
    que sí se respeta.

El calentamiento puede adelantarse con `precalentar()`, que corre en un
hilo de fondo para que el primer "Agregar al reporte" no espere los
~8 s del arranque del navegador.
"""

import struct
import threading

from config import logger


# Tamaño de render del reporte. 1000x520 a escala 2 = 2000x1040 px.
# Incrustado a ~505 pt de ancho (A4 con márgenes de 45 pt) son ~285 dpi:
# de sobra para imprimir, y ~70-90 KB por gráfica.
ANCHO_PX = 1000
ALTO_PX = 520
ESCALA = 2

# Firma de un PNG (8 bytes) para validar lo que se incrusta en el PDF.
FIRMA_PNG = b"\x89PNG\r\n\x1a\n"

_servidor_listo = False
_servidor_lock = threading.Lock()
_hilo_calentamiento = None


def _asegurar_servidor() -> None:
    """
    Arranca el servidor singleton de kaleido una sola vez (thread-safe).

    Es idempotente: si el servidor ya está arriba, `start_sync_server`
    solo emite un warning que aquí se silencia.
    """

    global _servidor_listo

    if _servidor_listo:
        return

    with _servidor_lock:

        if _servidor_listo:
            return

        import kaleido

        kaleido.start_sync_server(silence_warnings=True)

        _servidor_listo = True


def _calentar() -> None:
    """Fuerza el arranque del navegador con un render mínimo (10x10)."""

    import kaleido
    import plotly.graph_objects as go

    _asegurar_servidor()

    kaleido.calc_fig_sync(
        go.Figure(go.Scatter(x=[0], y=[0])).to_plotly_json(),
        opts={"format": "png", "width": 10, "height": 10, "scale": 1},
    )


def precalentar() -> None:
    """
    Arranca kaleido en un hilo de fondo (una sola vez).

    Se llama cuando el usuario genera su primera gráfica, de modo que
    para cuando pulse "Agregar al reporte" el navegador headless ya esté
    caliente. Es best-effort: si falla, el error real aparecerá en el
    render y el callback lo convertirá en un mensaje al usuario.

    Se salta bajo pytest: la suite no debe arrancar un navegador de
    fondo (haría lenta e impredecible su ejecución).
    """

    global _hilo_calentamiento

    import os

    if os.environ.get("PYTEST_CURRENT_TEST"):
        return

    if _hilo_calentamiento is not None:
        return

    def _trabajo():
        try:
            _calentar()
        except Exception as error:  # pragma: no cover - best effort
            logger.warning("No se pudo precalentar kaleido: %s", error)

    _hilo_calentamiento = threading.Thread(
        target=_trabajo,
        name="kaleido-precalentamiento",
        daemon=True,
    )
    _hilo_calentamiento.start()


def figura_a_png(
    figura,
    ancho: int = ANCHO_PX,
    alto: int = ALTO_PX,
    escala: int = ESCALA,
) -> bytes:
    """
    Convierte una figura Plotly en PNG (bytes) reutilizando el navegador
    headless ya abierto.

    Lanza RuntimeError con un mensaje entendible si kaleido no está
    instalado o si no encuentra un navegador; el callback traduce eso a
    un mensaje genérico para el usuario.
    """

    try:
        import kaleido
    except ImportError as error:
        raise RuntimeError(
            "kaleido no está instalado: no se pueden generar imágenes."
        ) from error

    _asegurar_servidor()

    try:
        return kaleido.calc_fig_sync(
            figura.to_plotly_json(),
            opts={
                "format": "png",
                "width": ancho,
                "height": alto,
                "scale": escala,
            },
        )
    except Exception as error:
        raise RuntimeError(
            f"No se pudo renderizar la figura a PNG: {error}"
        ) from error


def es_png_valido(datos) -> bool:
    """True si `datos` es bytes y empieza con la firma de un PNG."""

    return isinstance(datos, (bytes, bytearray)) and bytes(datos).startswith(FIRMA_PNG)


def dimensiones_png(datos) -> tuple[int, int]:
    """
    Ancho y alto reales de un PNG, leídos del bloque IHDR.

    No requiere Pillow. Lanza ValueError si el dato no es un PNG o si
    está truncado antes del IHDR.
    """

    if not es_png_valido(datos):
        raise ValueError("El contenido no es un PNG válido.")

    datos = bytes(datos)

    if len(datos) < 24:
        raise ValueError("El PNG está truncado.")

    return struct.unpack(">II", datos[16:24])
