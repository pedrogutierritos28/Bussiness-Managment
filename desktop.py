"""
Lanzador de la versión de escritorio (ejecutable PyInstaller).

Envuelve la MISMA app Dash (app.py): levanta el servidor WSGI en
127.0.0.1 en un puerto libre, abre una VENTANA NATIVA con pywebview
(WebView2, incluido en Windows 10/11) y, si la plataforma no la
dispone, cae al navegador por defecto. Al cerrar la ventana, el
proceso termina: NO queda servidor viviendo en segundo plano.

Usos del ejecutable (ver CAyLIAnalyzer.spec):

    CAyLIAnalyzer.exe               ventana del programa (normal)
    CAyLIAnalyzer.exe --puerto N    puerto explícito en vez del automático
    CAyLIAnalyzer.exe --once        prueba de humo: levanta el servidor,
                                    responde y sale con código 0 (no
                                    abre ventana)
    CAyLIAnalyzer.exe --navegador   fuerza el modo navegador
                                    (diagnóstico cuando WebView2 falla)

En desarrollo corre igual (excepto --once, pensado para el exe):

    .\\venv\\Scripts\\python.exe desktop.py
"""

import argparse
import os
import socket
import sys
import threading
import time
import webbrowser

from werkzeug.serving import make_server


# ============================================================
# HELPERS
# ============================================================

def _servidor_listo(puerto: int, segundos: int = 90) -> bool:
    """
    True cuando el puerto está ESCUCHANDO en 127.0.0.1 (el arranque
    congelado puede tardar: el arranque en frío de pandas/plotly/kaleido
    es pesado). Se pregunta por TCP directo y no con HTTP para no depender
    de un proxy corporativo que pudiera interceptar 127.0.0.1.

    Arrancar PyInstaller no debiera exceder ~30 s; 90 s es un margen de
    sobra en una máquina lenta (disco mecánico + antivirus).
    """

    intentos = segundos * 4

    for _ in range(intentos):
        try:
            with socket.create_connection(("127.0.0.1", puerto), timeout=1):
                return True
        except OSError:
            time.sleep(0.25)

    return False


# Referencia viva del icono asignado: System.Drawing.Icon libera su
# handle de GDI al ser recolectado; si nadie lo retiene, la ventana
# perdería el icono en cualquier momento.
_iconos_vivos = []


def _ruta_icono() -> str:
    """
    Ruta absoluta del logo.ico del proyecto (o del empaquetado PyInstaller
    si algún día corre congelado: los datas van a sys._MEIPASS).
    """

    raiz = os.path.dirname(os.path.abspath(__file__))
    candidato = os.path.join(raiz, "assets", "logo.ico")
    if os.path.exists(candidato):
        return candidato
    return os.path.join(getattr(sys, "_MEIPASS", ""), "assets", "logo.ico")


def _poner_icono_ventana(ruta_ico: str) -> None:
    """
    pywebview no expone el icono de la ventana en Windows: sin esto el
    botón de la barra de tareas hereda el de pythonw.exe (el "Python"
    genérico). Con la plataforma winforms, el Form nativo acepta su
    .Icon (título + barra de tareas): se lo asigna desde assets/logo.ico.

    Se ejecuta en un hilo de pywebview (webview.start(func, args))
    porque start() bloquea; espera a que la ventana exista y ANTE
    CUALQUIER fallo se rinde en silencio: el icono es cosmético y el
    fallback al navegador debe seguir disponible.
    """

    import webview

    # La ventana se crea casi de inmediato, pero se acota la espera.
    ventana = None
    for _ in range(40):  # ~10 s
        if webview.windows:
            ventana = webview.windows[0]
            break
        time.sleep(0.25)

    if ventana is None:
        return

    try:
        import clr

        clr.AddReference("System.Drawing")
        from System.Drawing import Icon

        icono = Icon(ruta_ico)
        _iconos_vivos.append(icono)
        ventana.native.Icon = icono
    except Exception:
        try:
            from config import logger

            logger.debug(
                "No se pudo asignar el icono de la ventana (cosmético).",
                exc_info=True,
            )
        except Exception:
            pass


def _ventana_nativa(url: str) -> bool:
    """
    Abre la ventana nativa y BLOQUEA hasta que el usuario la cierra.

    Devuelve:
        True  -> la ventana se cerró con normalidad: la app termina.
        False -> pywebview no está, o su plataforma nativa falló
                 (WebView2 ausente, .NET antiguo...): la capa superior
                 debe abrir el navegador como fallback.
    """

    try:
        import webview
    except Exception as error:  # ImportError u otro fallo del empaquetado
        from config import logger

        logger.warning(
            "pywebview no disponible (%s): se usa el navegador por defecto.",
            error,
        )
        return False

    try:
        webview.create_window(
            "CA&&LI Analyzer",
            url,
            width=1280,
            height=860,
            min_size=(1024, 700),
        )
        # Bloqueante: vuelve cuando la ventana se cierra. La función
        # corre en un hilo de pywebview: solo pone el icono (logo de
        # la empresa) a la ventana y termina.
        # El 2º argumento de webview.start es la tupla de args que se
        # DES-EMPAQUEA en func(*args): la ruta va EN UNA TUPLA (si se
        # pasa el string tal cual, Python lo itera carácter por
        # carácter y func recibe un argumento por letra del path).
        webview.start(_poner_icono_ventana, (_ruta_icono(),))
        return True
    except Exception as error:
        from config import logger

        logger.warning(
            "No se pudo abrir la ventana nativa (%s): se usa el navegador.",
            error,
        )
        return False


# ============================================================
# MAIN
# ============================================================

def main() -> int:

    parser = argparse.ArgumentParser(
        description="CA&LI Analyzer — versión de escritorio."
    )
    parser.add_argument(
        "--puerto",
        type=int,
        default=None,
        help="puerto explícito (por defecto se elige uno libre)",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="prueba de humo: levanta el servidor y sale con 0",
    )
    parser.add_argument(
        "--navegador",
        action="store_true",
        help="fuerza el navegador en vez de la ventana nativa",
    )

    args = parser.parse_args()

    # Configura logging (config.py) ANTES de nada: sin consola es la
    # ÚNICA salida de errores de todo el arranque (app.log).
    from config import logger

    try:
        return _lanzar(args, logger)
    except Exception:
        # En EXE sin consola no hay traceback que ver: sin esta captura,
        # un problema de arranque quedaria como "se cerro solo" y el
        # app.log en blanco. Con ella, el detalle técnico queda en
        # %LOCALAPPDATA%\CAyLIAnalyzer\app.log (support técnico).
        logger.exception("Fallo al arrancar la app de escritorio")
        return 1


def _lanzar(args, logger) -> int:

    # Imports pesados: construyen el layout y registran TODOS los
    # callbacks (en el exe sin consola es el paso más lento, pero se
    # hace una única vez al arrancar).
    import app as app_module
    from services.chart_image import precalentar

    servidor = make_server(
        "127.0.0.1",
        args.puerto or 0,
        app_module.app.server,
        threaded=True,
    )
    puerto = servidor.server_address[1]
    url = f"http://127.0.0.1:{puerto}"

    hilo_servidor = threading.Thread(
        target=servidor.serve_forever,
        name="wsgi-local",
        daemon=True,
    )
    hilo_servidor.start()

    if not _servidor_listo(puerto):
        logger.error(
            "El servidor local no respondió en 127.0.0.1:%s tras 90 s. "
            "Revisa %s para detalles.",
            puerto,
            "%LOCALAPPDATA%\\CAyLIAnalyzer\\app.log",
        )
        return 1

    logger.info("CA&LI Analyzer listo en %s", url)

    # Precalentar kaleido mientras el usuario está en el login: cuando
    # genere su primera gráfica del reporte, el navegador headless ya
    # estará arriba (~0.35 s por PNG en lugar de ~7-10 s en frío).
    # (En la prueba de humo no tiene sentido: sale segundos después.)
    if not args.once:
        precalentar()

    if args.once:
        # Prueba de humo del EXE: servidor arriba y sirviendo = OK.
        servidor.shutdown()
        return 0

    if args.navegador or not _ventana_nativa(url):
        # Fallback (o --navegador): no hay ventana nativa de la cual
        # derivar la vida del proceso, así que se espera a que el
        # usuario cierre la pestaña y mate el proceso. Sin consola de
        # por medio, el objetivo es solo no dejarlo parpadeando en el
        # administrador de tareas.
        webbrowser.open(url)
        threading.Event().wait()

    try:
        servidor.shutdown()
    except Exception:
        pass

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
