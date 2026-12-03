"""
Pruebas estáticas de los atajos de teclado y del responsive de modales.

El comportamiento se ejecuta en el navegador (assets/keyboard.js); aquí
se blindan los contratos que NO deben romperse al editar el script:
Dash lo sirve como asset, cada modal tiene salida con Escape y Enter
nunca confirma una eliminación.
"""

from pathlib import Path

import app as appmod


RAIZ = Path(__file__).resolve().parents[1]
SCRIPT = RAIZ / "assets" / "keyboard.js"
CSS = RAIZ / "assets" / "style.css"


def test_dash_sirve_el_script_de_atajos():
    respuesta = appmod.app.server.test_client().get("/assets/keyboard.js")

    assert respuesta.status_code == 200

    texto = respuesta.get_data(as_text=True)

    assert 'evento.key === "Escape"' in texto
    assert 'evento.key !== "Enter"' in texto
    assert "new MutationObserver" in texto


def test_todos_los_modales_tienen_cancelar_y_foco():
    texto = SCRIPT.read_text(encoding="utf-8")

    for modal, cancelar in (
        ("boveda-modal", "boveda-edit-cancelar"),
        ("boveda-preview-modal", "boveda-preview-cerrar"),
        ("shared-preview-modal", "shared-preview-cerrar"),
        ("user-form-container", "cancel-user-button"),
        ("delete-confirm-modal", "cancel-delete-button"),
    ):
        assert f'id: "{modal}"' in texto
        assert f'cancel: "{cancelar}"' in texto

    # Autofoco de los campos principales.
    assert 'focus: "boveda-edit-nombre"' in texto
    assert 'focus: "user-name-input"' in texto
    assert 'focus: "delete-password-input"' in texto


def test_enter_nunca_confirma_una_eliminacion():
    texto = SCRIPT.read_text(encoding="utf-8")

    assert 'confirm: ["confirm-delete-button"]' not in texto

    # Solo acciones no destructivas tienen confirmación por Enter.
    assert 'confirm: ["boveda-edit-guardar", "boveda-edit-compartir"]' in texto
    assert 'confirm: ["save-user-button"]' in texto


def test_css_responsive_de_modales_y_acciones():
    texto = CSS.read_text(encoding="utf-8")

    assert "@media (max-width: 600px)" in texto
    assert ".modal-acciones," in texto
    assert ".admin-modal-buttons button" in texto
    assert "max-height: calc(100vh - 24px)" in texto
    assert ".upload-actions" in texto
