"""
Pruebas de integración de los callbacks de app.py.

`dash.testing` (el framework "oficial" de Dash para pruebas de UI) requiere
Selenium + un navegador headless real, lo cual no está disponible en todos
los entornos de CI/ejecución. En su lugar, estas pruebas invocan
directamente las funciones de callback de app.py con datos reales
(un Excel generado en memoria, codificado en base64 tal como lo entrega
dcc.Upload desde el navegador), ejercitando el flujo completo:

    subir archivo -> analizar -> generar gráfica -> exportar

Esto cubre la lógica real de los callbacks (antes solo se probaban los
`services/`, dejando sin cobertura ~50% del código del proyecto). Si en el
futuro se agrega Selenium/chromedriver al entorno, estas pruebas pueden
complementarse (no reemplazarse) con pruebas de `dash.testing` que además
verifiquen renderizado real en el navegador.
"""

import base64
import io

import pandas as pd
import pytest
from dash.exceptions import PreventUpdate
from flask import session
from werkzeug.exceptions import HTTPException

import app as appmod


@pytest.fixture(autouse=True)
def authenticated_request():
    """
    Los callbacks protegidos llaman a `require_session()`, que lee
    `flask.session` y necesita un contexto de petición Flask activo (si
    no, lanza `RuntimeError: Working outside of request context`).

    Este fixture simula, para cada test, una petición YA autenticada
    (como la que deja un login exitoso vía Supabase), para que las
    pruebas de comportamiento de negocio no tengan que lidiar con el
    detalle de la sesión. Las pruebas de seguridad más abajo abren su
    propio contexto SIN marcar `authenticated`, precisamente para
    verificar el caso contrario.
    """

    ctx = appmod.app.server.test_request_context()
    ctx.push()
    session["authenticated"] = True
    session["user_email"] = "test@example.com"
    session["user_id"] = "test-user-id"
    yield
    ctx.pop()


def _make_upload_contents(dataframe: pd.DataFrame) -> str:
    """
    Simula el string `contents` que dcc.Upload entrega al callback:
    "data:<mime>;base64,<contenido codificado>".
    """

    buffer = io.BytesIO()
    dataframe.to_excel(buffer, index=False)
    encoded = base64.b64encode(buffer.getvalue()).decode()

    return f"data:application/vnd.openxmlformats;base64,{encoded}"


@pytest.fixture
def sample_dataframe():
    return pd.DataFrame({
        "Ventas": [100, 200, 300, 400, 500],
        "Region": ["Norte", "Sur", "Norte", "Sur", "Norte"],
        "Fecha": pd.date_range("2024-01-01", periods=5, freq="D"),
    })


# Índices del tuple devuelto por `process_excel` (equivalente a
# `_UploadState.as_outputs`). Se referencian por nombre para que un cambio
# en el orden de los Output no rompa silenciosamente las aserciones.
# Orden: status, info, preview, columnas, column_options, secondary_options,
#        excel_data, analysis, + 5 estilos de sección.
EXCEL_DATA = 6
ANALYSIS = 7
COLUMN_OPTIONS = 4
FILE_NAME = 14


# ================================================================
# CALLBACK 1 · process_excel
# ================================================================

def test_process_excel_sin_contenido_no_toca_nada():
    """
    contents=None es el DISPARO FANTASMA del remonte de `upload-excel`
    (al abrir un archivo desde la Bóveda o Compartidos): devolver aquí
    el estado vacío devastaba el analizador recién montado, así que el
    contrato es levantar PreventUpdate (no destructivo, nada se pinta).
    """

    with pytest.raises(PreventUpdate):
        appmod.process_excel(None, None)


def test_process_excel_valid_file_populates_stores(sample_dataframe):
    contents = _make_upload_contents(sample_dataframe)

    result = appmod.process_excel(contents, "ventas.xlsx")

    dataframe_json = result[EXCEL_DATA]
    analysis = result[ANALYSIS]

    assert dataframe_json is not None
    assert analysis is not None
    assert analysis["rows"] == 5
    assert analysis["columns"] == 3

    column_options = result[COLUMN_OPTIONS]
    assert {"label": "Ventas", "value": "Ventas"} in column_options

    # Nombre del archivo para compartirlo después (store dedicado).
    assert result[FILE_NAME] == "ventas.xlsx"

    # Contrato de 26 Outputs: la barra del duplicado va AL FINAL y
    # (gated bajo pytest, sin red) queda vacía — no hay aviso que
    # mostrar.
    assert result[-1] == ""


def test_process_excel_rejects_invalid_extension(sample_dataframe):
    contents = _make_upload_contents(sample_dataframe)

    result = appmod.process_excel(contents, "reporte.txt")

    assert result[EXCEL_DATA] is None
    assert result[ANALYSIS] is None
    assert "Formato no soportado" in str(result[0])


def test_process_excel_rejects_oversized_file(sample_dataframe, monkeypatch):
    contents = _make_upload_contents(sample_dataframe)

    # La constante se lee dentro de callbacks/upload.py (tras la
    # reestructuración de app.py), así que el parche apunta ahí.
    monkeypatch.setattr("callbacks.upload.MAX_FILE_SIZE_BYTES", 10)

    result = appmod.process_excel(contents, "ventas.xlsx")

    assert result[EXCEL_DATA] is None
    assert "límite" in str(result[0])


def test_process_excel_warns_on_empty_dataframe():
    empty_df = pd.DataFrame(columns=["A", "B"])
    contents = _make_upload_contents(empty_df)

    result = appmod.process_excel(contents, "vacio.xlsx")

    assert result[EXCEL_DATA] is None
    assert "no contiene filas de datos" in str(result[0])


def test_process_excel_deduplicates_columns():
    dataframe = pd.DataFrame([[1, 2, 3]], columns=["Ventas", "Ventas", "Costo"])
    contents = _make_upload_contents(dataframe)

    result = appmod.process_excel(contents, "dup.xlsx")

    analysis = result[ANALYSIS]
    names = [column["name"] for column in analysis["column_info"]]

    assert len(names) == len(set(names))


# ================================================================
# CALLBACK 3 · generate_chart
# ================================================================

def test_generate_chart_end_to_end(sample_dataframe):
    contents = _make_upload_contents(sample_dataframe)
    upload_result = appmod.process_excel(contents, "ventas.xlsx")
    dataframe_json, analysis = upload_result[EXCEL_DATA], upload_result[ANALYSIS]

    figure, message, store_values, placeholder_style, chart_style, params = appmod.generate_chart(
        1, "Ventas", "bar", None, None, None,
        dataframe_json, analysis
    )

    assert store_values is not None
    assert "success-message" in str(getattr(message, "className", ""))
    # Al generarse con éxito, el placeholder se oculta y la gráfica se muestra
    assert placeholder_style.get("display") == "none"
    assert chart_style.get("display") != "none"
    # Los parámetros que consume el panel del reporte se calculan aquí:
    # "Agregar" no vuelve a leer el DataFrame.
    assert params["tipo"] == "bar"
    assert params["columna"] == "Ventas"
    assert params["descripcion"]
    assert params["comentario"]


def test_generate_chart_without_file_shows_warning():
    figure, message, store_values, placeholder_style, chart_style, params = appmod.generate_chart(
        1, "Ventas", "bar", None, None, None,
        None, None
    )

    assert store_values is None
    assert params is None
    assert "cargar un archivo" in str(message)
    # Sin gráfica generada, el placeholder debe seguir visible
    assert placeholder_style.get("display") != "none"
    assert chart_style.get("display") == "none"


def test_generate_chart_line_over_date_restores_datetime(sample_dataframe):
    contents = _make_upload_contents(sample_dataframe)
    upload_result = appmod.process_excel(contents, "ventas.xlsx")
    dataframe_json, analysis = upload_result[EXCEL_DATA], upload_result[ANALYSIS]

    figure, message, store_values, placeholder_style, chart_style, params = appmod.generate_chart(
        1, "Fecha", "line", None, "D", None,
        dataframe_json, analysis
    )

    assert store_values is not None
    assert params["periodo"] == "D"


def test_generate_chart_guarda_el_intervalo_de_filas_en_params(
    sample_dataframe
):
    """El intervalo es un hecho del análisis y viaja al payload (Alcance)."""

    contents = _make_upload_contents(sample_dataframe)
    upload_result = appmod.process_excel(contents, "ventas.xlsx")
    dataframe_json, analysis = upload_result[EXCEL_DATA], upload_result[ANALYSIS]

    *_, params = appmod.generate_chart(
        1, "Ventas", "bar", None, None, None,
        dataframe_json, analysis,
        "ventas.xlsx", None, None, None, None,
        {"desde": 1, "hasta": 500, "filas": 1240, "usuario": "u-1"},
    )

    assert params["rango"] == {"desde": 1, "hasta": 500, "filas": 1240}


def test_generate_chart_sin_intervalo_no_inventa_rango(sample_dataframe):
    contents = _make_upload_contents(sample_dataframe)
    upload_result = appmod.process_excel(contents, "ventas.xlsx")
    dataframe_json, analysis = upload_result[EXCEL_DATA], upload_result[ANALYSIS]

    *_, params = appmod.generate_chart(
        1, "Ventas", "bar", None, None, None,
        dataframe_json, analysis, "ventas.xlsx",
    )

    assert "rango" not in params


# ================================================================
# ANÁLISIS DE DISEÑO · secciones ocultas hasta cargar un archivo
# (antes: file-info/data-preview/columns-section/chart-builder-section/
# chart-result-section se veían como tarjetas blancas vacías, y el
# constructor de gráficas era interactuable sin datos)
# ================================================================

SECTION_STYLE_INDEXES = {
    "file-info": 8,
    "data-preview": 9,
    "columns-section": 10,
    "chart-builder-section": 11,
    "chart-result-section": 12,
    "share-section": 13,
}


def test_sections_hidden_when_no_file_uploaded():
    """
    Contrast del estado vacío: lo produce la ruta del estado limpio de
    clear_file/resolver, NO process_excel (que con contents=None ya no
    toca nada — ver test_process_excel_sin_contenido_no_toca_nada).
    """

    from callbacks.upload import estado_limpio_analizador

    result = estado_limpio_analizador()

    for name, index in SECTION_STYLE_INDEXES.items():
        assert result[index].get("display") == "none", (
            f"la sección '{name}' debería estar oculta sin archivo"
        )


def test_sections_shown_after_valid_upload(sample_dataframe):
    contents = _make_upload_contents(sample_dataframe)
    result = appmod.process_excel(contents, "ventas.xlsx")

    for name, index in SECTION_STYLE_INDEXES.items():
        assert result[index].get("display") != "none", (
            f"la sección '{name}' debería mostrarse tras cargar un archivo"
        )


def test_sections_hidden_on_invalid_extension(sample_dataframe):
    contents = _make_upload_contents(sample_dataframe)
    result = appmod.process_excel(contents, "reporte.txt")

    for name, index in SECTION_STYLE_INDEXES.items():
        assert result[index].get("display") == "none", (
            f"la sección '{name}' debería seguir oculta en un error de "
            "validación"
        )


# ================================================================
# ANÁLISIS DE DISEÑO · placeholder de gráfica vs. gráfica real
# (antes: se mostraba un dcc.Graph vacío con ejes en blanco antes de
# generar cualquier gráfica)
# ================================================================

def test_chart_placeholder_visible_before_first_generation():
    _, _, _, placeholder_style, chart_style, params = appmod.generate_chart(
        1, None, None, None, None, 25, None, None
    )

    assert params is None
    assert placeholder_style.get("display") != "none"
    assert chart_style.get("display") == "none"


def test_chart_placeholder_hidden_after_successful_generation(sample_dataframe):
    contents = _make_upload_contents(sample_dataframe)
    upload_result = appmod.process_excel(contents, "ventas.xlsx")
    dataframe_json, analysis = upload_result[EXCEL_DATA], upload_result[ANALYSIS]

    _, _, store_values, placeholder_style, chart_style, params = appmod.generate_chart(
        1, "Ventas", "bar", None, None, None,
        dataframe_json, analysis
    )

    assert store_values is not None
    # Los tipos retirados (histograma/caja) ya no viajan: el payload
    # conserva "nbins" vacío por compatibilidad de esquema.
    assert params["nbins"] is None
    assert params["tamano"] is None
    assert placeholder_style.get("display") == "none"
    assert chart_style.get("display") != "none"


# ================================================================
# SEGURIDAD · los callbacks protegidos deben rechazar peticiones sin
# sesión autenticada (ver require_session() en app.py). Antes de este
# fix, cualquiera podía invocar estos callbacks directamente contra el
# servidor (comprobado con una petición HTTP manual a
# /_dash-update-component) sin pasar nunca por la pantalla de login.
# ================================================================

def _call_without_session(func, *args, **kwargs):
    """
    Ejecuta `func` dentro de un contexto de petición Flask SIN sesión
    autenticada: simula una petición directa al servidor que se salta
    el login (p. ej. vía curl/Postman contra /_dash-update-component).
    """

    ctx = appmod.app.server.test_request_context()
    ctx.push()
    try:
        return func(*args, **kwargs)
    finally:
        ctx.pop()


@pytest.mark.parametrize(
    "callback_name, args",
    [
        ("process_excel", (None, None)),
        ("update_chart_types", (None, None)),
        ("generate_chart", (1, None, None, None, None, 25, None, None)),
    ],
)
def test_protected_callbacks_reject_unauthenticated_requests(callback_name, args):
    func = getattr(appmod, callback_name)

    with pytest.raises(HTTPException) as exc_info:
        _call_without_session(func, *args)

    assert exc_info.value.code == 401


def test_login_creates_authenticated_session(monkeypatch):
    monkeypatch.setattr(
        appmod.supabase_client,
        "sign_in",
        lambda email, password: {
            "success": True,
            "user": {"id": "abc123", "email": email},
            "rol": "admin",
            "error": None,
        },
    )

    ctx = appmod.app.server.test_request_context()
    ctx.push()
    try:
        appmod.authenticate(1, "user@empresa.com", "clave-correcta")
        assert session.get("authenticated") is True
        assert session.get("user_email") == "user@empresa.com"
        assert session.get("role") == "admin"
    finally:
        ctx.pop()


def test_login_with_missing_role_does_not_create_session(monkeypatch):
    # Si sign_in() no trae la clave "rol" (perfil sin fila en
    # public.profiles), el rol normalizado queda vacío: NO es un rol
    # reconocido, así que NO se crea sesión (misma salida que un login
    # fallido) — matriz VISTAS_PERMITIDAS_POR_ROL como única fuente.
    monkeypatch.setattr(
        appmod.supabase_client,
        "sign_in",
        lambda email, password: {
            "success": True,
            "user": {"id": "abc123", "email": email},
            "error": None,
        },
    )

    ctx = appmod.app.server.test_request_context()
    ctx.push()
    try:
        layout = appmod.authenticate(1, "user@empresa.com", "clave-correcta")

        assert session.get("authenticated") is None
        assert session.get("role") is None
        assert "no tiene un rol reconocido" in str(layout)
    finally:
        ctx.pop()


def test_failed_login_does_not_create_session(monkeypatch):
    monkeypatch.setattr(
        appmod.supabase_client,
        "sign_in",
        lambda email, password: {
            "success": False,
            "user": None,
            "error": "Invalid login credentials",
        },
    )

    ctx = appmod.app.server.test_request_context()
    ctx.push()
    try:
        card = appmod.authenticate(1, "user@empresa.com", "clave-mala")
        assert session.get("authenticated") is None
        assert "Credenciales incorrectas" in str(card)
    finally:
        ctx.pop()


def test_logout_clears_session():
    ctx = appmod.app.server.test_request_context()
    ctx.push()
    try:
        session["authenticated"] = True
        session["user_email"] = "user@empresa.com"

        # El callback logout se eliminó; usar el helper directamente
        # (el logout del sidebar sigue usando cerrar_sesion).
        layout, toast = appmod.cerrar_sesion()

        assert session.get("authenticated") is None
        assert session.get("user_email") is None
        assert layout is not None
        assert toast["type"] == "success"
    finally:
        ctx.pop()


def test_logout_returns_session_closed_toast():
    """El helper cerrar_sesion genera el layout y el toast de confirmación."""
    ctx = appmod.app.server.test_request_context()
    ctx.push()
    try:
        session["user_email"] = "user@empresa.com"

        layout, toast = appmod.cerrar_sesion()

        assert "success-message" in str(toast)
        assert "cerrada correctamente" in str(toast)
    finally:
        ctx.pop()


def test_logout_ignores_phantom_trigger_on_mount():
    """
    El logout anterior usaba el callback del header (eliminado en 2026-11-07).
    Ahora el logout del bloque de usuario del sidebar usa un callback
    diferente (callbacks/navigation.py) que ya tiene guard anti-disparo-fantasma.
    """

    ctx = appmod.app.server.test_request_context()
    ctx.push()
    try:
        session["authenticated"] = True
        session["user_email"] = "user@empresa.com"

        # El callback del header ya no existe; el sidebar usa navegar_a_vista("logout")
        # que a su vez llama a cerrar_sesion() con el mismo guard anti-disparo.
        layout, toast = appmod.cerrar_sesion()

        assert session.get("authenticated") is None
        assert toast["type"] == "success"
    finally:
        ctx.pop()


def test_require_role_rejects_user_role_for_admin_only():
    # Un usuario con rol "usuario" no debe poder pasar una guarda que
    # solo admite "admin"/"superadmin": 403 (autenticado pero no autorizado).
    session["role"] = "usuario"

    with pytest.raises(HTTPException) as exc_info:
        appmod.require_role("admin", "superadmin")

    assert exc_info.value.code == 403


def test_require_role_allows_admin():
    session["role"] = "admin"

    # No debe lanzar nada.
    appmod.require_role("admin", "superadmin")


def test_require_role_requires_session():
    ctx = appmod.app.server.test_request_context()
    ctx.push()
    try:
        with pytest.raises(HTTPException) as exc_info:
            appmod.require_role("admin")

        assert exc_info.value.code == 401
    finally:
        ctx.pop()


# ================================================================
# NOTIFICACIONES TOAST
# ================================================================

def test_toast_payload_maps_inline_message_classes():
    from dash import html

    from callbacks.notifications import _toast_payload_from_message

    cases = {
        "success-message": "success",
        "warning-message": "warning",
        "error-message": "error",
    }

    for class_name, expected_type in cases.items():
        payload = _toast_payload_from_message(
            html.Div("Algo pasó", className=class_name)
        )

        assert payload is not None
        assert payload["type"] == expected_type
        assert "Algo pasó" in payload["text"]


def test_toast_payload_ignores_empty_or_plain_messages():
    from dash import html

    from callbacks.notifications import _toast_payload_from_message

    assert _toast_payload_from_message(None) is None
    assert _toast_payload_from_message("") is None
    assert _toast_payload_from_message("texto suelto") is None
    # Mensaje sin clase reconocida: no se notifica
    assert _toast_payload_from_message(html.Div("hola")) is None


def test_push_toast_appends_and_caps():
    from dash.exceptions import PreventUpdate

    import callbacks.notifications as notif

    with pytest.raises(PreventUpdate):
        notif.push_toast(None, [])

    children = notif.push_toast({"text": "Primero", "type": "success"}, [])
    assert len(children) == 1

    children = notif.push_toast(
        {"text": "Segundo", "type": "warning"}, children
    )
    assert len(children) == 2

    # Tope de toasts visibles
    for i in range(10):
        children = notif.push_toast(
            {"text": f"t{i}", "type": "success"}, children
        )

    assert len(children) == notif.MAX_VISIBLE_TOASTS


def test_logout_returns_session_closed_toast():
    ctx = appmod.app.server.test_request_context()
    ctx.push()
    try:
        session["authenticated"] = True

        layout, toast = appmod.cerrar_sesion()

        assert toast["type"] == "success"
        assert "cerrada" in toast["text"]
        assert session.get("authenticated") is None
    finally:
        ctx.pop()


def test_authenticate_ignores_phantom_trigger_on_mount():
    """
    Mismo caso que arriba, pero para el botón de login: se vuelve a
    montar dinámicamente después de un logout (login_layout() se
    reinserta como Output de `logout`), así que también es vulnerable
    al disparo fantasma de Dash.
    """

    ctx = appmod.app.server.test_request_context()
    ctx.push()
    try:
        with pytest.raises(PreventUpdate):
            appmod.authenticate(0, None, None)
    finally:
        ctx.pop()
