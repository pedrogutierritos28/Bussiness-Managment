"""
Pruebas de la feature "Archivos compartidos":
    1. Vista (components/compartidos.py): tarjetas, autor, chips y
       acciones según rol (el lector NO puede abrir ni eliminar, pero
       SÍ descargar: es su vía de consulta).
    2. Callbacks (callbacks/shared.py): guards 401/403, abrir con el
       analizador precargado, descargar (XLSX reconstruido desde
       dataframe_json, visibilidad re-filtrada en el SERVICIO),
       eliminación en dos pasos y compartir con visibilidad explícita.
    3. Analizador precargado (components/analyzer.py): reconstrucción
       desde shared_files y degradación con datos inválidos.

Se invoca la lógica pura directamente (mismo patrón que
tests/test_admin.py y tests/test_navigation.py): ctx solo existe dentro
de una ejecución real de callback, así que los wrappers solo se prueban
para las guardas que corren ANTES de tocar ctx.

Ningún test hace llamadas de red: los servicios se monkeypatchean.
"""

import json

import pandas as pd
import pytest
from dash import dash_table, no_update
from dash.exceptions import PreventUpdate
from flask import session
from werkzeug.exceptions import HTTPException

import app as appmod
from callbacks import shared as shared_cb
from components.analyzer import analyzer_layout
from components.shell import IDS_STORES_ANALIZADOR as _IDS_STORES
from components.shell import analizador_desde_fila
from components.compartidos import (
    compartidos_layout,
    tarjetas_archivos,
)
from services import shared_files


# ================================================================
# FIXTURES Y HELPERS
# ================================================================

@pytest.fixture()
def sesion_con_rol():
    ctx = appmod.app.server.test_request_context()
    ctx.push()
    session["authenticated"] = True
    session["user_email"] = "operador@empresa.com"
    session["user_id"] = "operador-id"
    yield session
    ctx.pop()


def _sin_sesion(func, *args):
    ctx = appmod.app.server.test_request_context()
    ctx.push()
    try:
        return func(*args)
    finally:
        ctx.pop()


def _recorrer(tree):
    pendientes = [tree]

    while pendientes:
        nodo = pendientes.pop()
        yield nodo

        hijos = getattr(nodo, "children", None)

        if hijos is None:
            continue

        if isinstance(hijos, (list, tuple)):
            pendientes.extend(hijos)
        else:
            pendientes.append(hijos)


def _buscar_por_id(tree, id_componente):
    for nodo in _recorrer(tree):
        if getattr(nodo, "id", None) == id_componente:
            return nodo

    return None


def _archivo(
    archivo_id="archivo-1",
    uploaded_by="dueno-id",
    visible_para_lectores=False,
    nombre="ventas.xlsx",
):
    return {
        "id": archivo_id,
        "nombre_archivo": nombre,
        "filas": 120,
        "columnas": 4,
        "fecha_creacion": "2026-10-23T01:04:33+00:00",
        "visible_para_lectores": visible_para_lectores,
        "uploaded_by": uploaded_by,
        "profiles": {"nombre": "Ana Pérez", "correo": "ana@empresa.com"},
    }


def _cliente_bomba(monkeypatch):
    """Garantiza que un test NO consulta Supabase."""

    def _explotar(*args, **kwargs):
        raise AssertionError("Este test no debía consultar Supabase.")

    monkeypatch.setattr(shared_files, "list_shared_files", _explotar)
    monkeypatch.setattr(shared_files, "get_shared_file_by_id", _explotar)
    monkeypatch.setattr(shared_files, "save_shared_file", _explotar)
    monkeypatch.setattr(shared_files, "save_shared_item", _explotar)
    monkeypatch.setattr(shared_files, "delete_shared_file", _explotar)
    monkeypatch.setattr(shared_files, "update_shared_visibility", _explotar)


# ================================================================
# 1 · VISTA (components/compartidos.py)
# ================================================================

def test_layout_admin_muestra_archivo_y_acciones(sesion_con_rol, monkeypatch):
    session["role"] = "admin"

    monkeypatch.setattr(
        shared_files, "list_shared_files", lambda rol: [_archivo()]
    )

    texto = str(compartidos_layout())

    assert "ventas.xlsx" in texto
    assert "Ana Pérez (ana@empresa.com)" in texto
    assert "120 filas" in texto
    assert "4 columnas" in texto
    assert "23/10/2026" in texto
    assert "Abrir en analizador" in texto
    assert "Eliminar" in texto


def test_layout_pasa_el_rol_al_servicio(sesion_con_rol, monkeypatch):
    session["role"] = "lector"

    roles_recibidos = []

    monkeypatch.setattr(
        shared_files,
        "list_shared_files",
        lambda rol: roles_recibidos.append(rol) or [_archivo()],
    )

    compartidos_layout()

    assert roles_recibidos == ["lector"]


def test_lector_no_puede_abrir_ni_eliminar(sesion_con_rol, monkeypatch):
    session["role"] = "lector"

    monkeypatch.setattr(
        shared_files,
        "list_shared_files",
        lambda rol: [_archivo(visible_para_lectores=True)],
    )

    texto = str(compartidos_layout())

    assert "Abrir en analizador" not in texto
    assert "delete-shared-file" not in texto
    assert "Solo lectura" in texto
    # El lector SÍ puede ver el contenido del archivo (Fase 2).
    assert "ver-shared-item" in texto


def test_usuario_solo_puede_eliminar_sus_archivos(sesion_con_rol, monkeypatch):
    session["role"] = "usuario"
    session["user_id"] = "operador-id"

    archivos = [
        _archivo(archivo_id="mio", uploaded_by="operador-id"),
        _archivo(archivo_id="ajeno", uploaded_by="otro-id"),
    ]

    monkeypatch.setattr(
        shared_files, "list_shared_files", lambda rol: archivos
    )

    texto = str(compartidos_layout())

    assert "Abrir en analizador" in texto
    # Solo la tarjeta del archivo propio trae botón de eliminar.
    assert texto.count("delete-shared-file") == 1


def test_admin_puede_eliminar_archivos_ajenos(sesion_con_rol, monkeypatch):
    session["role"] = "admin"

    monkeypatch.setattr(
        shared_files,
        "list_shared_files",
        lambda rol: [_archivo(uploaded_by="otro-id")],
    )

    assert "delete-shared-file" in str(compartidos_layout())


def test_archivo_visible_muestra_chip(sesion_con_rol, monkeypatch):
    session["role"] = "admin"

    monkeypatch.setattr(
        shared_files,
        "list_shared_files",
        lambda rol: [_archivo(visible_para_lectores=True)],
    )

    assert "Visible para lectores" in str(compartidos_layout())


def test_layout_vacio_por_rol(sesion_con_rol, monkeypatch):
    monkeypatch.setattr(shared_files, "list_shared_files", lambda rol: [])

    session["role"] = "admin"
    assert "Aún no hay archivos compartidos." in str(compartidos_layout())

    session["role"] = "lector"
    assert "visibles para ti" in str(compartidos_layout())


def test_tarjeta_en_confirmacion_cambia_el_boton(sesion_con_rol):
    session["role"] = "admin"

    texto = str(tarjetas_archivos([_archivo()], pendiente="archivo-1"))

    assert "Confirmar eliminación" in texto


# ================================================================
# 2 · ABRIR EN EL ANALIZADOR
# ================================================================

def test_abrir_monta_analizador_precargado(sesion_con_rol, monkeypatch):
    session["role"] = "admin"
    session["user_id"] = "test-user-id"

    archivo = _archivo()
    archivo["dataframe_json"] = pd.DataFrame(
        {"Ventas": [1, 2, 3], "Region": ["N", "S", "N"]}
    ).to_json(orient="split", date_format="iso")
    archivo["analysis_json"] = appmod.analyzer.analyze(
        pd.DataFrame({"Ventas": [1, 2, 3], "Region": ["N", "S", "N"]})
    )

    monkeypatch.setattr(
        shared_files, "get_shared_file_by_id", lambda file_id, rol: archivo
    )

    resultado = shared_cb._abrir_archivo_compartido("archivo-1")

    layout, stores, mensaje = (
        resultado[0], resultado[1:1 + len(_IDS_STORES)], resultado[-1]
    )

    texto = str(layout)

    # Mount view: shell + analizador con todas las secciones.
    assert "share-section" in texto
    assert "compartido por Ana Pérez" in texto
    assert "Vista previa" in texto
    assert mensaje is no_update

    # Stores raíz SEMBRADOS en la misma respuesta (persistencia del
    # analizador): sin esto, la siguiente navegación repintaría vacío.
    excel_data, analysis, figura, params, file_name, rango, excel_full = (
        stores
    )

    assert excel_data is not None
    assert analysis is not None
    assert figura is None
    assert params is None
    assert file_name == "ventas.xlsx"
    assert rango["usuario"] == "test-user-id"
    assert excel_full == excel_data


def test_abrir_archivo_inexistente_avisa(sesion_con_rol, monkeypatch):
    session["role"] = "admin"

    monkeypatch.setattr(
        shared_files, "get_shared_file_by_id", lambda file_id, rol: None
    )

    resultado = shared_cb._abrir_archivo_compartido("no-existe")

    layout, stores, mensaje = (
        resultado[0], resultado[1:1 + len(_IDS_STORES)], resultado[-1]
    )

    assert layout is no_update
    assert all(store is no_update for store in stores)
    assert "error-message" in str(mensaje) or "warning-message" in str(mensaje)


def test_abrir_exige_sesion(sesion_con_rol, monkeypatch):
    monkeypatch.setattr(
        shared_files, "get_shared_file_by_id", lambda file_id, rol: _archivo()
    )

    with pytest.raises(HTTPException) as exc_info:
        _sin_sesion(shared_cb.abrir_archivo_compartido, [{"value": 1}])

    assert exc_info.value.code == 401


def test_lector_no_puede_abrir_ni_consulta_la_base(sesion_con_rol, monkeypatch):
    session["role"] = "lector"

    _cliente_bomba(monkeypatch)

    with pytest.raises(HTTPException) as exc_info:
        shared_cb.abrir_archivo_compartido([{"value": 1}])

    assert exc_info.value.code == 403


# ================================================================
# 3 · ELIMINAR (dos pasos)
# ================================================================

def test_eliminar_primer_clic_solo_pide_confirmacion(sesion_con_rol, monkeypatch):
    session["role"] = "usuario"
    session["user_id"] = "operador-id"

    _cliente_bomba(monkeypatch)

    archivos = [_archivo(uploaded_by="operador-id")]

    tarjetas, lista, confirmacion, mensaje = shared_cb._eliminar_archivo(
        "archivo-1", None, archivos
    )

    assert "Confirmar eliminación" in str(tarjetas)
    assert lista == archivos
    assert confirmacion == {"pendiente": "archivo-1"}
    assert mensaje is no_update


def test_eliminar_segundo_clic_borra_y_refresca(sesion_con_rol, monkeypatch):
    session["role"] = "usuario"
    session["user_id"] = "operador-id"

    llamadas = []

    monkeypatch.setattr(
        shared_files,
        "delete_shared_file",
        lambda file_id, user_id, rol: llamadas.append(
            (file_id, user_id, rol)
        ) or {"success": True, "error": None},
    )

    tarjetas, lista, confirmacion, mensaje = shared_cb._eliminar_archivo(
        "archivo-1", "archivo-1", [_archivo(uploaded_by="operador-id")]
    )

    assert llamadas == [("archivo-1", "operador-id", "usuario")]
    assert lista == []
    assert confirmacion == {"pendiente": None}
    assert "success-message" in str(mensaje)


def test_eliminar_rechazo_del_servicio_muestra_error(sesion_con_rol, monkeypatch):
    session["role"] = "usuario"
    session["user_id"] = "operador-id"

    monkeypatch.setattr(
        shared_files,
        "delete_shared_file",
        lambda file_id, user_id, rol: {
            "success": False,
            "error": "No puedes eliminar este archivo.",
        },
    )

    archivos = [_archivo(uploaded_by="otro-id")]

    _, lista, confirmacion, mensaje = shared_cb._eliminar_archivo(
        "archivo-1", "archivo-1", archivos
    )

    assert lista == archivos
    assert confirmacion == {"pendiente": None}
    assert "No puedes eliminar este archivo." in str(mensaje)


def test_eliminar_archivo_fuera_de_la_lista_no_actua(sesion_con_rol):
    session["role"] = "admin"

    with pytest.raises(PreventUpdate):
        shared_cb._eliminar_archivo("no-existe", None, [_archivo()])


def test_eliminar_exige_sesion(sesion_con_rol):
    with pytest.raises(HTTPException) as exc_info:
        _sin_sesion(shared_cb.eliminar_archivo_compartido, [], None, [])

    assert exc_info.value.code == 401


# ================================================================
# 4 · COMPARTIR DESDE EL ANALIZADOR
# ================================================================

def test_compartir_sin_archivo_avisa(sesion_con_rol):
    session["role"] = "usuario"

    mensaje = shared_cb._compartir_archivo(
        None, None, None, False, "u1"
    )

    assert "Primero carga un archivo" in str(mensaje)


def test_compartir_pasa_visibilidad_explicita(sesion_con_rol, monkeypatch):
    session["role"] = "usuario"

    llamadas = []

    monkeypatch.setattr(
        shared_files,
        "save_shared_file",
        lambda *args, **kwargs: llamadas.append((args, kwargs))
        or {"success": True, "error": None},
    )

    analysis = {"rows": 5, "columns": 2}

    mensaje = shared_cb._compartir_archivo(
        '{"a": 1}', analysis, "ventas.xlsx", ["si"], "u1"
    )

    assert "success-message" in str(mensaje)

    args, kwargs = llamadas[0]
    assert args == ('{"a": 1}', analysis, "ventas.xlsx", "u1", 5, 2)
    assert kwargs == {"visible_para_lectores": True}


def test_compartir_sin_visibilidad_explicita_false(sesion_con_rol, monkeypatch):
    session["role"] = "usuario"

    llamadas = []

    monkeypatch.setattr(
        shared_files,
        "save_shared_file",
        lambda *args, **kwargs: llamadas.append(kwargs)
        or {"success": True, "error": None},
    )

    shared_cb._compartir_archivo(
        "{}", {"rows": 1, "columns": 1}, "x.xlsx", [], "u1"
    )

    assert llamadas[0] == {"visible_para_lectores": False}


def test_compartir_error_del_servicio_se_muestra(sesion_con_rol, monkeypatch):
    session["role"] = "usuario"

    monkeypatch.setattr(
        shared_files,
        "save_shared_file",
        lambda *args, **kwargs: {
            "success": False,
            "error": "El archivo es demasiado grande para compartirlo.",
        },
    )

    mensaje = shared_cb._compartir_archivo(
        "{}", {"rows": 1, "columns": 1}, "x.xlsx", [], "u1"
    )

    assert "demasiado grande" in str(mensaje)


def test_lector_no_puede_compartir(sesion_con_rol, monkeypatch):
    session["role"] = "lector"

    _cliente_bomba(monkeypatch)

    with pytest.raises(HTTPException) as exc_info:
        shared_cb.compartir_archivo(1, "{}", {"rows": 1}, "x.xlsx", [])

    assert exc_info.value.code == 403


def test_compartir_exige_sesion():
    with pytest.raises(HTTPException) as exc_info:
        _sin_sesion(shared_cb.compartir_archivo, 1, "{}", {}, "x", [])

    assert exc_info.value.code == 401


def test_compartir_ignora_disparo_fantasma(sesion_con_rol):
    session["role"] = "usuario"

    with pytest.raises(PreventUpdate):
        shared_cb.compartir_archivo(0, "{}", {"rows": 1}, "x.xlsx", [])


# ================================================================
# 5 · ANALIZADOR PRECARGADO (components/analyzer.py)
# ================================================================

def _archivo_con_datos(serializar_como_dict=False):
    dataframe = pd.DataFrame({
        "Ventas": [10, 20, 30],
        "Fecha": pd.date_range("2024-01-01", periods=3),
    })

    crudo = json.loads(
        dataframe.to_json(orient="split", date_format="iso")
    ) if serializar_como_dict else dataframe.to_json(
        orient="split", date_format="iso"
    )

    return {
        "id": "archivo-1",
        "nombre_archivo": "ventas.xlsx",
        "dataframe_json": crudo,
        "analysis_json": appmod.analyzer.analyze(dataframe),
        "visible_para_lectores": True,
        "profiles": {"nombre": "Ana", "correo": "ana@empresa.com"},
    }


def test_analizador_vacio_no_muestra_compartir():
    layout = analyzer_layout()

    seccion = _buscar_por_id(layout, "share-section")

    assert seccion.style.get("display") == "none"


def test_analizador_precargado_desde_json_texto(sesion_con_rol):
    layout, stores = analizador_desde_fila(
        _archivo_con_datos(),
        "ventas.xlsx — compartido por Ana (ana@empresa.com)",
        "test-user-id",
    )

    shell_analizador = layout

    texto = str(shell_analizador)

    seccion = _buscar_por_id(shell_analizador, "share-section")

    assert "compartido por Ana (ana@empresa.com)" in texto
    assert "Vista previa" in texto
    assert seccion.style.get("display") != "none"

    excel_data, analysis, figura, params, archivo, rango, excel_full = stores

    assert excel_data is not None
    assert archivo == "ventas.xlsx"


def test_analizador_precargado_desde_json_ya_parseado(sesion_con_rol):
    layout, stores = analizador_desde_fila(
        _archivo_con_datos(serializar_como_dict=True),
        "ventas.xlsx — compartido por Ana (ana@empresa.com)",
        "test-user-id",
    )

    texto = str(layout)

    assert "Vista previa" in texto
    assert "Ventas" in texto


def test_analizador_con_datos_invalidos_degrada_con_mensaje(sesion_con_rol):
    layout, stores = analizador_desde_fila(
        {
            "id": "roto",
            "nombre_archivo": "roto.xlsx",
            "dataframe_json": "esto no es json",
            "analysis_json": {},
        },
        "roto.xlsx — compartido por Ana (ana@empresa.com)",
        "test-user-id",
    )

    texto = str(layout)

    assert "No se pudo abrir el archivo" in texto
    assert _buscar_por_id(layout, "share-section").style.get("display") == "none"

    excel_data, analysis, figura, params, archivo, rango, excel_full = stores

    assert excel_data is None
    assert analysis is None


# ================================================================
# 6 · DESCARGAR ARCHIVO COMPARTIDO (XLSX reconstruido)
# ================================================================

def test_tarjeta_trae_descarga_para_todos_los_roles(sesion_con_rol, monkeypatch):
    session["role"] = "admin"

    monkeypatch.setattr(
        shared_files, "list_shared_files", lambda rol: [_archivo()]
    )

    layout = compartidos_layout()

    assert _buscar_por_id(layout, {"type": "download-shared-file", "index": "archivo-1"})
    assert _buscar_por_id(layout, "download-shared") is not None

    session["role"] = "lector"

    # El lector NO puede abrir ni eliminar, pero SÍ descargar (su vía
    # de consulta).
    texto_lector = str(compartidos_layout())

    assert "⬇️ Descargar" in texto_lector
    assert "Abrir en analizador" not in texto_lector


def test_descargar_lector_baja_el_xlsx_reconstruido(sesion_con_rol, monkeypatch):
    session["role"] = "lector"

    monkeypatch.setattr(
        shared_files, "get_shared_file_by_id",
        lambda archivo_id, rol: _archivo_con_datos(),
    )

    data, mensaje = shared_cb._descargar_compartido("archivo-1")

    assert "success-message" in str(mensaje)
    assert data["filename"] == "ventas.xlsx"
    assert data["base64"] is True

    import base64
    import io as _io

    contenido = base64.b64decode(data["content"])

    # Un .xlsx real es un ZIP (la firma "PK") con una hoja legible.
    assert contenido[:2] == b"PK"

    reconstruido = pd.read_excel(_io.BytesIO(contenido))

    assert list(reconstruido.columns) == ["Ventas", "Fecha"]
    assert list(reconstruido["Ventas"]) == [10, 20, 30]


def test_descargar_sanea_el_nombre_del_archivo(sesion_con_rol, monkeypatch):
    session["role"] = "usuario"

    archivo = _archivo_con_datos()
    archivo["nombre_archivo"] = "../../<raro>.xlsx"

    monkeypatch.setattr(
        shared_files, "get_shared_file_by_id", lambda archivo_id, rol: archivo
    )

    data, _mensaje_descarga = shared_cb._descargar_compartido("archivo-1")

    nombre = data["filename"]

    assert nombre.endswith(".xlsx")
    assert "/" not in nombre
    assert "<" not in nombre


def test_descargar_archivo_oculto_al_lector_no_confirma(sesion_con_rol, monkeypatch):
    session["role"] = "lector"

    # El SERVICIO devuelve None para lo que el lector no ve (sin
    # confirmar si existe): el callback no maqueta la descarga.
    monkeypatch.setattr(
        shared_files, "get_shared_file_by_id", lambda archivo_id, rol: None
    )

    data, mensaje = shared_cb._descargar_compartido("secreto")

    assert data is no_update
    assert "warning-message" in str(mensaje)


def test_descargar_datos_invalidos_avisa_error(sesion_con_rol, monkeypatch):
    session["role"] = "admin"

    archivo = _archivo_con_datos()
    archivo["dataframe_json"] = "esto no es json"

    monkeypatch.setattr(
        shared_files, "get_shared_file_by_id", lambda archivo_id, rol: archivo
    )

    data, mensaje = shared_cb._descargar_compartido("archivo-1")

    assert data is no_update
    assert "error-message" in str(mensaje)


def test_generar_xlsx_vacio_devuelve_bytes_vacios():
    assert shared_files.generar_xlsx(pd.DataFrame()) == b""
    assert shared_files.generar_xlsx(None) == b""


def test_descargar_exige_sesion():
    with pytest.raises(HTTPException) as exc_info:
        _sin_sesion(shared_cb.descargar_archivo_compartido, [1])

    assert exc_info.value.code == 401


# ================================================================
# 7 · GRÁFICAS Y PDF COMPARTIDOS (migración 006)
# ================================================================

import base64 as _base64


def _elemento(
    tipo="grafica",
    nombre='Línea — "Unidades".png',
    datos_b64="aGVsbG8=",  # b"hello"
    archivo_id="e1",
):
    return {
        "id": archivo_id,
        "tipo": tipo,
        "nombre_archivo": nombre,
        "filas": None,
        "columnas": None,
        "fecha_creacion": "2026-11-11T10:00:00+00:00",
        "visible_para_lectores": True,
        "uploaded_by": "dueno-id",
        "datos_base64": datos_b64,
        "profiles": {"nombre": "Ana Pérez", "correo": "ana@empresa.com"},
    }


def test_tarjeta_grafica_y_pdf_traen_ver_sin_abrir(sesion_con_rol, monkeypatch):
    session["role"] = "lector"

    monkeypatch.setattr(
        shared_files,
        "list_shared_files",
        lambda rol: [_elemento("grafica"), _elemento("pdf")],
    )

    texto = str(compartidos_layout())

    assert texto.count("ver-shared-item") == 2
    assert "open-shared-file" not in texto
    assert "⬇️ Descargar" in texto
    # Chips de tipo (migración 006).
    assert "Gráfica" in texto
    assert "Reporte PDF" in texto


def test_ver_grafica_abre_modal_con_imagen(sesion_con_rol, monkeypatch):
    session["role"] = "lector"

    monkeypatch.setattr(
        shared_files, "get_shared_file_by_id",
        lambda item_id, rol: _elemento("grafica"),
    )

    modal, contenido = shared_cb._ver_compartido("e1")

    assert modal == shared_cb.MODAL_ABIERTO
    assert getattr(contenido, "src", "").startswith("data:image/png")


def test_ver_pdf_abre_modal_con_iframe(sesion_con_rol, monkeypatch):
    session["role"] = "lector"

    pdf_b64 = _base64.b64encode(b"%PDF-1.4 prueba").decode()

    monkeypatch.setattr(
        shared_files, "get_shared_file_by_id",
        lambda item_id, rol: _elemento("pdf", nombre="r.pdf", datos_b64=pdf_b64),
    )

    modal, contenido = shared_cb._ver_compartido("e1")

    assert modal == shared_cb.MODAL_ABIERTO
    assert getattr(contenido.children[0], "src", "").startswith(
        "data:application/pdf"
    )


def _fila_archivo_preview(filas=3):
    """Fila de shared_files tipo 'archivo' con DataFrame + análisis."""

    dataframe = pd.DataFrame(
        {
            "Ventas": list(range(1, filas + 1)),
            "Region": ["N"] * filas,
        }
    )

    return {
        **_elemento("archivo", datos_b64=None),
        "dataframe_json": dataframe.to_json(
            orient="split", date_format="iso"
        ),
        "analysis_json": appmod.analyzer.analyze(dataframe),
        "filas": filas,
        "columnas": 2,
    }


def _tablas_de(contenido):
    return [
        nodo
        for nodo in _recorrer(contenido)
        if isinstance(nodo, dash_table.DataTable)
    ]


def test_ver_archivo_muestra_tabla_tipos_y_metadatos(sesion_con_rol,
                                                    monkeypatch):
    """El lector ve el contenido: tabla de solo lectura + tipos (Fase 2)."""

    session["role"] = "lector"

    monkeypatch.setattr(
        shared_files, "get_shared_file_by_id",
        lambda item_id, rol: _fila_archivo_preview(),
    )

    modal, contenido = shared_cb._ver_compartido("e1")

    assert modal == shared_cb.MODAL_ABIERTO

    tablas = _tablas_de(contenido)

    assert len(tablas) == 1
    assert len(tablas[0].data) == 3
    assert "Numérico" in str(contenido)
    assert "Categórico" in str(contenido)
    assert "3 filas · 2 columnas" in str(contenido)


def test_ver_archivo_recorta_a_las_primeras_filas(sesion_con_rol,
                                                 monkeypatch):
    """El navegador nunca recibe el archivo completo: solo 20 filas."""

    session["role"] = "admin"

    monkeypatch.setattr(
        shared_files, "get_shared_file_by_id",
        lambda item_id, rol: _fila_archivo_preview(filas=50),
    )

    modal, contenido = shared_cb._ver_compartido("e1")

    assert modal == shared_cb.MODAL_ABIERTO

    tablas = _tablas_de(contenido)

    assert len(tablas[0].data) == shared_cb.FILAS_VISTA_PREVIA
    assert "Mostrando las primeras 20 de 50 filas" in str(contenido)


def test_ver_archivo_danado_avisa_sin_romper(sesion_con_rol, monkeypatch):
    session["role"] = "lector"

    monkeypatch.setattr(
        shared_files, "get_shared_file_by_id",
        lambda item_id, rol: {
            **_elemento("archivo", datos_b64=None),
            "dataframe_json": None,
            "analysis_json": None,
        },
    )

    modal, contenido = shared_cb._ver_compartido("e1")

    assert modal == shared_cb.MODAL_CERRADO
    assert "error-message" in str(contenido)


def test_filtrar_archivos_por_tipo_y_texto():
    archivos = [
        {
            "id": "a1", "tipo": "archivo",
            "nombre_archivo": "Ventas 2026.xlsx",
            "profiles": {"nombre": "Ana Pérez", "correo": "ana@empresa.com"},
        },
        {
            "id": "g1", "tipo": "grafica",
            "nombre_archivo": "Barras.png",
            "profiles": {"nombre": "Luis", "correo": "luis@empresa.com"},
        },
        {
            "id": "p1", "tipo": "pdf",
            "nombre_archivo": "Reporte.pdf",
            "profiles": {"nombre": "Ana Pérez", "correo": "ana@empresa.com"},
        },
    ]

    assert [
        a["id"] for a in shared_cb._filtrar_archivos(archivos, "todos", "")
    ] == ["a1", "g1", "p1"]

    assert [
        a["id"] for a in shared_cb._filtrar_archivos(archivos, "grafica", "")
    ] == ["g1"]

    # Texto en el nombre o en el AUTOR (sin distinguir mayúsculas).
    assert [
        a["id"] for a in shared_cb._filtrar_archivos(archivos, "todos", "ana")
    ] == ["a1", "p1"]

    assert [
        a["id"] for a in shared_cb._filtrar_archivos(archivos, "pdf", "ANA")
    ] == ["p1"]

    assert shared_cb._filtrar_archivos(archivos, "todos", "zzz") == []


def test_layout_trae_buscador_y_filtros_por_tipo(sesion_con_rol,
                                                 monkeypatch):
    session["role"] = "lector"

    monkeypatch.setattr(
        shared_files, "list_shared_files",
        lambda rol: [_archivo(visible_para_lectores=True)],
    )

    texto = str(compartidos_layout())

    assert "shared-buscar" in texto
    assert "shared-filtro" in texto
    assert "Buscar por nombre o autor" in texto


def test_ver_oculto_al_lector_no_confirma(sesion_con_rol, monkeypatch):
    session["role"] = "lector"

    monkeypatch.setattr(
        shared_files, "get_shared_file_by_id", lambda item_id, rol: None
    )

    modal, mensaje = shared_cb._ver_compartido("secreto")

    assert modal == shared_cb.MODAL_CERRADO
    assert "warning-message" in str(mensaje)


def test_ver_exige_sesion():
    with pytest.raises(HTTPException) as exc_info:
        _sin_sesion(shared_cb.ver_item_compartido, [1])

    assert exc_info.value.code == 401


def test_cerrar_preview_cierra_el_modal(sesion_con_rol):
    session["role"] = "lector"

    modal, contenido = shared_cb.cerrar_preview_compartido(1)

    assert modal == shared_cb.MODAL_CERRADO
    assert contenido is None

    with pytest.raises(PreventUpdate):
        shared_cb.cerrar_preview_compartido(0)


def test_descargar_grafica_entrega_el_png(sesion_con_rol, monkeypatch):
    session["role"] = "lector"

    monkeypatch.setattr(
        shared_files, "get_shared_file_by_id",
        lambda item_id, rol: _elemento("grafica"),
    )

    data, mensaje = shared_cb._descargar_compartido("e1")

    assert "success-message" in str(mensaje)
    # El doble del nombre original es carácter prohibido en Windows:
    # el saneamiento lo reemplaza por '_'.
    assert data["filename"] == "Línea — _Unidades_.png"
    assert _base64.b64decode(data["content"]) == b"hello"


def test_descargar_pdf_entrega_los_bytes(sesion_con_rol, monkeypatch):
    session["role"] = "admin"

    pdf_b64 = _base64.b64encode(b"%PDF-1.4 prueba").decode()

    monkeypatch.setattr(
        shared_files, "get_shared_file_by_id",
        lambda item_id, rol: _elemento("pdf", nombre="r", datos_b64=pdf_b64),
    )

    data, mensaje = shared_cb._descargar_compartido("e1")

    assert "success-message" in str(mensaje)
    assert data["filename"] == "r.pdf"
    assert _base64.b64decode(data["content"]).startswith(b"%PDF")


def test_descargar_grafica_danada_avisa_error(sesion_con_rol, monkeypatch):
    session["role"] = "lector"

    monkeypatch.setattr(
        shared_files, "get_shared_file_by_id",
        lambda item_id, rol: _elemento("grafica", datos_b64="¡¡¡ no base64 !!!"),
    )

    data, mensaje = shared_cb._descargar_compartido("e1")

    assert data is no_update
    assert "error-message" in str(mensaje)


def test_descargar_grafica_sin_contenido_avisa_error(sesion_con_rol, monkeypatch):
    session["role"] = "lector"

    monkeypatch.setattr(
        shared_files, "get_shared_file_by_id",
        lambda item_id, rol: _elemento("grafica", datos_b64=None),
    )

    data, mensaje = shared_cb._descargar_compartido("e1")

    assert data is no_update
    assert "error-message" in str(mensaje)


# ================================================================
# 8 · CAMBIAR LA VISIBILIDAD SIN BORRAR (2026-11-29)
# ================================================================

def test_dueno_ve_el_boton_de_visibilidad(sesion_con_rol, monkeypatch):
    session["role"] = "usuario"
    session["user_id"] = "operador-id"

    monkeypatch.setattr(
        shared_files,
        "list_shared_files",
        lambda rol: [_archivo(uploaded_by="operador-id")],
    )

    layout = compartidos_layout()

    assert _buscar_por_id(
        layout, {"type": "toggle-shared-visible", "index": "archivo-1"}
    )
    assert "Mostrar a lectores" in str(layout)
    assert "Oculto para lectores" in str(layout)


def test_dueno_visible_puede_ocultar(sesion_con_rol, monkeypatch):
    session["role"] = "usuario"
    session["user_id"] = "operador-id"

    monkeypatch.setattr(
        shared_files,
        "list_shared_files",
        lambda rol: [
            _archivo(uploaded_by="operador-id", visible_para_lectores=True)
        ],
    )

    texto = str(compartidos_layout())

    assert "Ocultar a lectores" in texto
    assert "Visible para lectores" in texto


def test_ajeno_no_ve_el_boton_de_visibilidad(sesion_con_rol, monkeypatch):
    session["role"] = "usuario"
    session["user_id"] = "operador-id"

    monkeypatch.setattr(
        shared_files,
        "list_shared_files",
        lambda rol: [_archivo(uploaded_by="otro-id")],
    )

    assert "toggle-shared-visible" not in str(compartidos_layout())


def test_admin_ve_el_boton_en_archivos_ajenos(sesion_con_rol, monkeypatch):
    session["role"] = "admin"

    monkeypatch.setattr(
        shared_files,
        "list_shared_files",
        lambda rol: [_archivo(uploaded_by="otro-id")],
    )

    assert "toggle-shared-visible" in str(compartidos_layout())


def test_cambiar_visibilidad_invierte_y_refresca(sesion_con_rol, monkeypatch):
    session["role"] = "usuario"
    session["user_id"] = "operador-id"

    llamadas = []

    monkeypatch.setattr(
        shared_files,
        "update_shared_visibility",
        lambda *args: llamadas.append(args)
        or {"success": True, "error": None},
    )

    archivos = [_archivo(uploaded_by="operador-id")]

    tarjetas, lista, mensaje = shared_cb._cambiar_visibilidad(
        "archivo-1", archivos
    )

    assert llamadas == [("archivo-1", "operador-id", "usuario", True)]
    assert lista[0]["visible_para_lectores"] is True
    # La tarjeta se re-pinta con la acción contraria.
    assert "Ocultar a lectores" in str(tarjetas)
    assert "success-message" in str(mensaje)


def test_cambiar_visibilidad_rechazo_del_servicio_no_toca_la_lista(
    sesion_con_rol, monkeypatch
):
    session["role"] = "usuario"
    session["user_id"] = "operador-id"

    monkeypatch.setattr(
        shared_files,
        "update_shared_visibility",
        lambda *args: {
            "success": False,
            "error": "No puedes cambiar la visibilidad de este elemento.",
        },
    )

    tarjetas, lista, mensaje = shared_cb._cambiar_visibilidad(
        "archivo-1", [_archivo(uploaded_by="otro-id")]
    )

    assert tarjetas is no_update
    assert lista is no_update
    assert "No puedes cambiar la visibilidad" in str(mensaje)


def test_cambiar_visibilidad_fuera_de_la_lista_no_actua(sesion_con_rol):
    session["role"] = "admin"

    with pytest.raises(PreventUpdate):
        shared_cb._cambiar_visibilidad("no-existe", [_archivo()])


def test_cambiar_visibilidad_exige_sesion():
    with pytest.raises(HTTPException) as exc_info:
        _sin_sesion(shared_cb.cambiar_visibilidad_compartido, [], [])

    assert exc_info.value.code == 401
