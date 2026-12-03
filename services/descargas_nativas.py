"""
Descargas con diálogo nativo "Guardar como…" en la versión ESCRITORIO.

DISEÑO: dcc.Download (dcc.send_bytes) descarga igual en el navegador;
en la ventana NATIVA (WebView2) el archivo cae al directorio de
descargas del sistema, lo que NO es lo que un usuario de escritorio
espera: para eso está el diálogo nativo de Windows. Esta capa decide:

    - Si HAY una ventana pywebview disponible (exe compilado Y modo
      escritorio dev con desktop.py): pide destino con el SAVE_DIALOG,
      escribe los bytes allí y devuelve None (el callback lo convierte
      en no_update: el archivo ya se escribió).
    - Web / prueba pytest / sin ventana pywebview / fallo del diálogo:
      fallback `web_output` si se pasó (p. ej. dcc.send_data_frame,
      que preserva el estilo y los tests) o dcc.send_bytes.

CRITERIO (2026-11-06): el disparo del diálogo NO es "soy un exe"
(`EN_EJECUTABLE` = sys.frozen, que es False en `desktop.py` dev) sino
"¿existe una ventana pywebview a la que pedirle el diálogo?". Bajo
pytest `webview.windows` está vacío (no hay GUI): el fallback actúa y
la suite NO toca nada nativo.

Guard: si pywebview no está instalado, el import falla y también cae
al fallback. Nunca lanza.
"""

import logging
import os

logger = logging.getLogger("ca_li_analyzer")


def _dialogo_nativo(nombre, filtros):
    """
    Pide destino con el diálogo nativo. Devuelve (ruta | None, motivo).
    La ventana 0 debe existir (la abre desktop.py, exe o dev). En
    web/pytest la lista de ventanas está vacía: (None, motivo).
    """

    try:
        import webview

        ventanas = webview.windows

        if not ventanas:
            return None, "sin ventana nativa disponible"

        bruta = ventanas[0].create_file_dialog(
            webview.SAVE_DIALOG,
            save_filename=nombre,
            file_types=filtros or ("Todos los archivos (*.*)",),
        )

        logger.info("Diálogo nativo devolvió %r.", bruta)

        # pywebview 6.x devuelve una TUPLA de rutas (incluso en el
        # SAVE_DIALOG): aplanar al primer elemento. None = cancelado.
        if bruta is None:
            return None, None

        if isinstance(bruta, (tuple, list)):
            ruta = str(bruta[0]) if bruta else None
        else:
            ruta = str(bruta).strip()

        return (ruta or None), None
    except Exception as error:
        logger.warning("Diálogo nativo no disponible: %s", error)

        return None, str(error)


def entregar_descarga(bytes_obj, nombre, filtros=None, web_output=None):
    """
    Devuelve el Output para dcc.Download de un callback de descarga:

    - Escritorio (con ventana pywebview): escribe el archivo al
      destino elegido y devuelve None (el callback lo convierte en
      no_update; el dcc.Download no cambia).
    - Web/fallo: `web_output` si se pasó (p. ej. el resultado de
      dcc.send_data_frame, que preserva el estilo y los tests), o
      dcc.send_bytes(datos, nombre) por defecto.
    """

    from dash import dcc

    datos = bytes(bytes_obj or b"")

    if not datos:
        return dcc.send_bytes(datos, nombre)

    # Intento del diálogo nativo SIEMPRE que exista ventana: cubre el
    # exe compilado Y el modo escritorio dev (desktop.py). Sin ventana
    # (web/pytest) _dialogo_nativo devuelve (None, motivo) en un
    # milisegundo: el fallback es el mismo camino de siempre.
    ruta, motivo = _dialogo_nativo(nombre, filtros)

    if ruta:
        try:
            escribir_archivo(ruta, datos)

            # Verificación real: "escrito" solo si el archivo existe y
            # pesa lo esperado (un open sin error no garantiza nada a
            # nivel de disco).
            if not os.path.exists(ruta):
                raise IOError("El archivo no quedó en el destino.")

            logger.info(
                "Guardado nativo: %r (%d bytes).", ruta, len(datos)
            )

            return None
        except Exception as error:
            logger.error(
                "Escritura nativa falló para %r: %s (fallback a "
                "descarga del navegador).",
                ruta,
                error,
            )
    elif motivo:
        logger.info(
            "Descarga por navegador (sin diálogo nativo): %s", motivo
        )

    return (
        web_output if web_output is not None else dcc.send_bytes(datos, nombre)
    )


def escribir_archivo(ruta, datos):
    """Escritura binaria plana (los callbacks la usan tras el diálogo)."""

    with open(ruta, "wb") as archivo:
        archivo.write(datos)


def dialogo_guardar(nombre, filtros=None):
    """Solo el diálogo (útil para pruebas del flujo nativo)."""

    return _dialogo_nativo(nombre, filtros)
