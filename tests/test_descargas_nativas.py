"""
Descargas nativas ("Guardar como…") con un módulo pywebview FALSO:
ningún test abre GUI ni diálogo real. Cubre la regresión del 2026-11-06:
pywebview 6.x devuelve una TUPLA de rutas incluso en el SAVE_DIALOG y
la escritura recibía la tupla entera (TypeError silencioso -> el archivo
nunca llegaba al destino elegido).
"""

import sys
import types

import pytest

from services import descargas_nativas as dn


class _Ventana:
    """Ventana pywebview falsa: devuelve el valor que le toca tests."""

    def __init__(self, retorno):
        self.retorno = retorno
        self.recibido = None

    def create_file_dialog(self, *args, **kwargs):
        self.recibido = kwargs
        return self.retorno


def _instalar_webview(monkeypatch, retorno):
    """
    Inyecta un módulo 'webview' falso con una ventana cuyo diálogo
    devuelve `retorno` (tupla, string o None).
    """

    fake = types.ModuleType("webview")
    fake.SAVE_DIALOG = 2
    fake.windows = [_Ventana(retorno)]

    monkeypatch.setitem(sys.modules, "webview", fake)


# ============================================================
# REGRESIÓN: el SAVE_DIALOG devuelve TUPLA (pywebview 6.x)
# ============================================================

def test_dialogo_en_tupla_escribe_el_archivo(tmp_path, monkeypatch):
    destino = tmp_path / "reporte.pdf"
    _instalar_webview(monkeypatch, (str(destino),))

    resultado = dn.entregar_descarga(b"%PDF-1.4 prueba", "reporte.pdf")

    # Guardado nativo hecho: el callback no manda nada por el navegador.
    assert resultado is None
    assert destino.read_bytes() == b"%PDF-1.4 prueba"


def test_dialogo_en_string_escribe_el_archivo(tmp_path, monkeypatch):
    destino = tmp_path / "grafica.png"
    _instalar_webview(monkeypatch, str(destino))

    resultado = dn.entregar_descarga(b"PNG", "grafica.png")

    assert resultado is None
    assert destino.read_bytes() == b"PNG"


def test_cancelado_cae_al_fallback(monkeypatch):
    _instalar_webview(monkeypatch, None)

    marcador = {"filename": "x.bin", "content": "Yg=="}
    resultado = dn.entregar_descarga(
        b"B", "x.bin", web_output=marcador
    )

    assert resultado is marcador


def test_sin_ventana_cae_al_fallback(monkeypatch):
    fake = types.ModuleType("webview")
    fake.SAVE_DIALOG = 2
    fake.windows = []

    monkeypatch.setitem(sys.modules, "webview", fake)

    marcador = {"filename": "x.bin"}
    resultado = dn.entregar_descarga(b"B", "x.bin", web_output=marcador)

    assert resultado is marcador


def test_escritura_fallida_cae_al_fallback(tmp_path, monkeypatch):
    destino = tmp_path / "padre-que-no-existe" / "x.pdf"
    _instalar_webview(monkeypatch, (str(destino),))

    marcador = {"filename": "x.pdf"}
    resultado = dn.entregar_descarga(b"B", "x.pdf", web_output=marcador)

    # Sin directorio padre, la escritura revienta y el fallback actúa.
    assert resultado is marcador
    assert not destino.exists()


def test_dialogo_guardar_devuelve_ruta_plana(tmp_path, monkeypatch):
    destino = tmp_path / "salida.png"
    _instalar_webview(monkeypatch, (str(destino),))

    ruta, motivo = dn.dialogo_guardar("salida.png")

    assert ruta == str(destino)
    assert motivo is None


def test_bytes_vacios_no_abren_dialogo(monkeypatch):
    ventana = _Ventana(("C:\\nada.pdf",))
    fake = types.ModuleType("webview")
    fake.SAVE_DIALOG = 2
    fake.windows = [ventana]

    monkeypatch.setitem(sys.modules, "webview", fake)

    # Sin datos ni se abre el diálogo (fallback directo).
    resultado = dn.entregar_descarga(b"", "x.bin")

    assert ventana.recibido is None
    assert resultado is not None
