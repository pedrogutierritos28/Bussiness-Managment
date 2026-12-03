"""
Pruebas de la feature "Bóveda" (sin red ni kaleido):

    1. Servicio (services/boveda.py): nunca lanza, inserta con tipo y
       dueño explícitos, tope MAX_ITEMS_BOVEDA revalidado en servidor y
       TODAS las consultas filtran por user_id (la Bóveda es
       estrictamente personal — nadie borra lo ajeno).
    2. Vista (components/boveda.py): tarjetas por tipo, estado vacío.
    3. Callbacks (callbacks/boveda.py): abrir un item de archivo monta
       el analizador precargado SEMBRANDO los stores raíz; eliminar en
       dos pasos; guardar gráfica en dos pasos (PNG monkeypatcheado,
       como en tests/test_report_ui.py).

Igual que tests/test_shared_files.py: clientes fake encadenables, la
suite NUNCA consulta Supabase.
"""

import base64
import struct
import zlib
from types import SimpleNamespace

import pandas as pd
import pytest
from dash import no_update
from flask import session

import app as appmod
from callbacks import boveda as boveda_cb
from components import boveda as boveda_view
from components.analyzer_state import (
    HIDDEN_SECTION,
    barra_duplicado,
    build_upload_state,
    estado_pendiente_duplicado,
)
from components.boveda import boveda_layout, tarjetas_boveda
from config import MAX_ITEMS_BOVEDA
from services import boveda


# ================================================================
# FAKES
# ================================================================

class FakeQuery:
    """
    Cliente falso encadenable que REGISTRA las llamadas: se verifica
    que la consulta aplicó el filtro de dueño EN EL SERVIDOR (no basta
    con que el resultado "parezca" filtrado).
    """

    def __init__(self, rows=None, count=0):
        self.rows = rows if rows is not None else []
        self.count_value = count
        self.count_exact = None
        self.inserted_payload = None
        self.updated_payload = None
        self.selected = None
        self.filters = []
        self.ordered = None
        self.limited = None
        self.deleted = False

    def table(self, name):
        return self

    def insert(self, payload):
        self.inserted_payload = payload
        return self

    def update(self, payload):
        self.updated_payload = payload
        return self

    def select(self, columns, **kwargs):
        self.selected = columns
        self.count_exact = kwargs.get("count")
        return self

    def eq(self, column, value):
        self.filters.append((column, value))
        return self

    def order(self, column, desc=False):
        self.ordered = (column, desc)
        return self

    def limit(self, cantidad):
        self.limited = cantidad
        return self

    def delete(self):
        self.deleted = True
        return self

    def execute(self):
        if self.count_exact:
            return SimpleNamespace(data=self.rows, count=self.count_value)

        return SimpleNamespace(data=self.rows)


class FakeFailingQuery(FakeQuery):
    """Cualquier execute falla (detalle técnico que NO llega a la UI)."""

    def execute(self):
        raise RuntimeError("detalle tecnico que no debe llegar a la UI")


def _usar(monkeypatch, fake):
    monkeypatch.setattr(boveda, "get_admin_client", lambda: fake)
    return fake


ITEM = {
    "id": "item-1",
    "user_id": "dueno-id",
    "tipo": "grafica",
    "nombre": "Barras — «Ventas».png",
    "payload": {"tipo": "bar", "columna": "Ventas"},
    "datos_base64": "aGVsbG8=",  # b"hello"
    "tamano_bytes": 123,
    "fecha_creacion": "2026-10-25T10:00:00Z",
}


# ================================================================
# 1 · SERVICIO
# ================================================================

def test_guardar_archivo_inserta_tipo_y_dueno(monkeypatch):
    fake = _usar(monkeypatch, FakeQuery())

    resultado = boveda.guardar_archivo(
        '{"a": 1}', {"rows": 10, "columns": 3}, "ventas.xlsx", "u1"
    )

    assert resultado["success"] is True
    assert fake.inserted_payload["tipo"] == "archivo"
    assert fake.inserted_payload["user_id"] == "u1"
    assert fake.inserted_payload["nombre"] == "ventas.xlsx"
    assert fake.inserted_payload["payload"]["filas"] == 10
    assert fake.inserted_payload["payload"]["columnas"] == 3


def test_guardar_archivo_sin_datos_rechaza(monkeypatch):
    fake = _usar(monkeypatch, FakeQuery())

    resultado = boveda.guardar_archivo(None, {}, "x.xlsx", "u1")

    assert resultado["success"] is False
    assert fake.inserted_payload is None  # nunca llegó a la red


def test_guardar_archivo_respete_el_tope_de_items(monkeypatch):
    # La agenda de la Bóveda se revalida en SERVIDOR: si el conteo
    # devuelve el tope, NO se inserta (aunque la UI lo permita).
    fake = _usar(monkeypatch, FakeQuery(count=MAX_ITEMS_BOVEDA))

    resultado = boveda.guardar_archivo('{"a": 1}', {}, "x.xlsx", "u1")

    assert resultado["success"] is False
    assert "llena" in resultado["error"]
    assert fake.inserted_payload is None


def test_guardar_grafica_inserta_png_y_parametros(monkeypatch):
    fake = _usar(monkeypatch, FakeQuery())

    params = {
        "tipo": "bar",
        "columna": "Ventas",
        "descripcion": "Barras — «Ventas»",
        "comentario": "La columna tiene 3 valores.",
    }

    resultado = boveda.guardar_grafica("aGVsbG8=", params, "a.xlsx", "u1")

    assert resultado["success"] is True
    assert fake.inserted_payload["tipo"] == "grafica"
    assert fake.inserted_payload["user_id"] == "u1"
    assert fake.inserted_payload["payload"]["tipo"] == "bar"
    assert fake.inserted_payload["datos_base64"] == "aGVsbG8="


def test_guardar_pdf_inserta_bytes_y_nombre(monkeypatch):
    fake = _usar(monkeypatch, FakeQuery())

    resultado = boveda.guardar_pdf(b"%PDF-fake", "reporte_x.pdf", "u1")

    assert resultado["success"] is True
    assert fake.inserted_payload["tipo"] == "pdf"
    assert fake.inserted_payload["nombre"] == "reporte_x.pdf"


def test_listar_filtrara_por_dueno_en_la_consulta(monkeypatch):
    fake = _usar(
        monkeypatch,
        FakeQuery(rows=[dict(ITEM)], count=None),
    )

    items = boveda.listar_boveda("u1", tipo="grafica")

    assert fake.filters == [("user_id", "u1"), ("tipo", "grafica")]
    assert fake.ordered == ("fecha_creacion", True)
    assert len(items) == 1
    assert items[0]["id"] == "item-1"


def test_obtener_item_filtrara_por_dueno(monkeypatch):
    fake = _usar(monkeypatch, FakeQuery(rows=[dict(ITEM)]))

    item = boveda.obtener_item("item-1", "u1")

    # Igual que shared_files: el filtro de dueño se aplica EN LA
    # CONSULTA (servidor), no en la UI.
    assert fake.filters == [("id", "item-1"), ("user_id", "u1")]
    assert item is not None
    assert item["payload"]["tipo"] == "bar"


def test_obtener_item_otra_cuenta_devuelve_none(monkeypatch):
    fake = _usar(monkeypatch, FakeQuery(rows=[]))

    assert boveda.obtener_item("item-1", "u1") is None


def test_obtener_item_sin_sesion_devuelve_none(monkeypatch):
    fake = _usar(monkeypatch, FakeQuery(rows=[dict(ITEM)]))

    assert boveda.obtener_item("item-1", None) is None


def test_eliminar_solo_el_dueno(monkeypatch):
    fake = _usar(monkeypatch, FakeQuery(rows=[{"id": "item-1"}]))

    resultado = boveda.eliminar_item("item-1", "u1", "usuario")

    assert resultado["success"] is True
    assert fake.deleted is True
    # El DELETE también filtra por dueño (defensa en profundidad).
    assert ("user_id", "u1") in fake.filters


def test_eliminar_inexistente_avisa(monkeypatch):
    # La consulta no devuelve filas (no existe o es de otra cuenta):
    # mensaje normalizado y NINGÚN delete lanzado a la red.
    fake = _usar(monkeypatch, FakeQuery(rows=[]))

    resultado = boveda.eliminar_item("inexistente", "u1")

    assert resultado["success"] is False
    assert resultado["error"]
    assert fake.deleted is False


def test_fallo_de_red_en_insert_no_llega_a_la_visibilidad_de_la_boveda(monkeypatch):
    fake = _usar(monkeypatch, FakeFailingQuery())

    resultado = boveda.guardar_archivo('{"a": 1}', {}, "x.xlsx", "u1")

    assert resultado["success"] is False
    assert resultado["error"]  # mensaje para la UI, sin stack


# ================================================================
# 2 · VISTA
# ================================================================

def test_vista_vacia_muestra_estado_vacio():
    vista = boveda_layout(items=[])

    assert "Tu Bóveda está vacía" in str(vista)
    assert "boveda-items-store" in str(vista)
    assert "download-boveda" in str(vista)


def test_tarjetas_una_por_item_con_acciones():
    tarjetas = tarjetas_boveda([dict(ITEM)])
    texto = str(tarjetas)

    assert "Barras — «Ventas».png" in texto
    # Una gráfica se DESCARGA (no se abre en el analizador).
    assert "download-boveda-item" in texto
    assert "open-boveda-item" not in texto
    assert "delete-boveda-item" in texto


def test_tarjeta_archivo_se_puede_abrir_en_el_analizador():
    item = dict(ITEM)
    item["tipo"] = "archivo"
    item["payload"] = {"dataframe_json": "{}", "analysis_json": {}}

    texto = str(tarjetas_boveda([item]))

    # Con confirmación de dos pasos Pendiente: botón normal.
    assert "open-boveda-item" in texto
    assert "Confirmar eliminación" not in texto


def test_confirmacion_de_dos_pasos_muestra_confirmar():
    texto = str(tarjetas_boveda([dict(ITEM)], pendiente="item-1"))

    assert "Confirmar eliminación" in texto


# ================================================================
# 3 · CALLBACKS
# ================================================================

@pytest.fixture()
def sesion():
    """Petición Flask autenticada con un user_id fijo."""

    ctx = appmod.app.server.test_request_context()
    ctx.push()
    session["authenticated"] = True
    session["user_id"] = "test-user-id"
    yield session
    ctx.pop()


def png_solido(ancho: int = 1000, alto: int = 520) -> bytes:
    """PNG RGB válido de un color plano, sin Pillow ni kaleido."""

    def chunk(tipo: bytes, contenido: bytes) -> bytes:
        return (
            struct.pack(">I", len(contenido))
            + tipo
            + contenido
            + struct.pack(">I", zlib.crc32(tipo + contenido) & 0xFFFFFFFF)
        )

    fila = b"\x00" + bytes((32, 64, 128)) * ancho
    ihdr = struct.pack(">IIBBBBB", ancho, alto, 8, 2, 0, 0, 0)

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(fila * alto, 9))
        + chunk(b"IEND", b"")
    )


ITEM_ARCHIVO = {
    "id": "item-archivo",
    "user_id": "test-user-id",
    "tipo": "archivo",
    "nombre": "ventas.xlsx",
    "payload": {
        "dataframe_json": pd.DataFrame(
            {"Ventas": [1, 2, 3], "Region": ["N", "S", "N"]}
        ).to_json(orient="split", date_format="iso"),
        "analysis_json": appmod.analyzer.analyze(
            pd.DataFrame({"Ventas": [1, 2, 3], "Region": ["N", "S", "N"]})
        ),
        "filas": 3,
        "columnas": 2,
    },
    "datos_base64": None,
    "tamano_bytes": 500,
    "fecha_creacion": "2026-10-25T10:00:00Z",
}


def test_abrir_item_monta_analizador_y_siembra_los_stores(
    sesion, monkeypatch
):
    session["role"] = "usuario"

    monkeypatch.setattr(
        boveda, "obtener_item", lambda item_id, user: dict(ITEM_ARCHIVO)
    )

    resultado = boveda_cb._abrir_item("item-archivo")

    assert len(resultado) == 9  # shell + 7 stores + mensaje

    shell, stores, mensaje = (
        resultado[0], resultado[1:8], resultado[8]
    )

    excel_data, analysis, figura, params, archivo, rango, excel_full = stores

    assert "Analizador" in str(shell) or "Vista previa" in str(shell)
    assert excel_data is not None
    assert analysis is not None
    assert figura is None
    assert archivo == "ventas.xlsx"
    assert rango["usuario"] == "test-user-id"
    assert excel_full == excel_data
    assert mensaje is no_update


def test_abrir_item_de_otro_tipo_monta_analizador_con_aviso(
    sesion, monkeypatch
):
    monkeypatch.setattr(
        boveda, "obtener_item", lambda item_id, user: dict(ITEM)
    )

    resultado = boveda_cb._abrir_item("item-1")

    # Respuesta UNIFORME: SIEMPRE shell del analizador (el aviso vive
    # en su file-status; nada depende de la vista que muere).
    assert len(resultado) == 9
    shell, stores, mensaje = (
        resultado[0], resultado[1:8], resultado[8]
    )

    assert "Analizador" in str(shell)
    assert "no es un archivo" in str(shell)
    assert mensaje is no_update
    # Stores degradados: nada sembrado, solo el sello de dueño.
    assert stores == (
        None, None, None, None, None,
        {"usuario": "test-user-id"}, None,
    )


def test_abrir_item_inexistente_monta_analizador_con_aviso(
    sesion, monkeypatch
):
    monkeypatch.setattr(boveda, "obtener_item", lambda item_id, user: None)

    resultado = boveda_cb._abrir_item("fantasma")

    assert len(resultado) == 9
    shell, stores, mensaje = (
        resultado[0], resultado[1:8], resultado[8]
    )

    assert "Analizador" in str(shell)
    assert "ya no está disponible" in str(shell)
    assert mensaje is no_update


def test_eliminar_dos_pasos_marca_y_despues_elimina(sesion, monkeypatch):
    fake = _usar(
        monkeypatch,
        FakeQuery(rows=[{"id": "item-1"}]),
    )

    items = [dict(ITEM)]

    # Paso 1: SOLO marca la confirmación (no toca la red).
    tarjetas, lista, confirm, mensaje = boveda_cb._eliminar_item_puro(
        "item-1", None, items
    )

    assert "Confirmar eliminación" in str(tarjetas)
    assert confirm == {"pendiente": "item-1"}
    assert mensaje is no_update
    assert fake.deleted is False

    # Paso 2: elimina de verdad y refresca la lista.
    tarjetas, lista, confirm, mensaje = boveda_cb._eliminar_item_puro(
        "item-1", "item-1", items
    )

    assert fake.deleted is True
    assert confirm == {"pendiente": None}
    assert "success-message" in str(mensaje)
    assert lista == []  # el item eliminado ya no está


def test_eliminar_item_que_no_esta_en_la_lista_se_ignora(sesion):
    # Item que la vista ya no muestra (o ajeno): ni siquiera se llega
    # al servicio (los clicks fantasma del remontaje no deben actuar).
    with pytest.raises(boveda_cb.PreventUpdate):
        boveda_cb._eliminar_item_puro("fantasma", None, [])


def test_descargar_grafica_entrega_el_png(sesion, monkeypatch):
    monkeypatch.setattr(
        boveda, "obtener_item", lambda item_id, user: dict(ITEM)
    )

    data, mensaje = boveda_cb._descargar_item_puro("item-1")

    assert data["filename"] == "Barras — «Ventas».png"
    assert data["base64"] is True
    assert data["content"] == "aGVsbG8="
    assert "success-message" in str(mensaje)


def test_descargar_pdf_agrega_extension_y_entrega(sesion, monkeypatch):
    item_pdf = dict(ITEM)
    item_pdf["tipo"] = "pdf"
    item_pdf["nombre"] = "reporte"  # sin ".pdf"
    item_pdf["datos_base64"] = base64.b64encode(b"%PDF-fake").decode()

    monkeypatch.setattr(
        boveda, "obtener_item", lambda item_id, user: item_pdf
    )

    data, mensaje = boveda_cb._descargar_item_puro("item-1")

    assert data["filename"] == "reporte.pdf"
    assert "success-message" in str(mensaje)


def test_descargar_item_inexistente_avisa(sesion, monkeypatch):
    monkeypatch.setattr(boveda, "obtener_item", lambda item_id, user: None)

    data, mensaje = boveda_cb._descargar_item_puro("fantasma")

    assert data is no_update
    assert "warning-message" in str(mensaje)


def test_guardar_grafica_primer_paso_solo_muestra_confirmar(sesion):
    estilo, mensaje = boveda_cb._guardar_grafica_puro(
        {"data": []},
        {"tipo": "bar", "columna": "Ventas"},
        "ventas.xlsx",
        "test-user-id",
        confirmado=False,
    )

    # Paso 1: aparece el botón "Confirmar"; nada se guarda.
    assert estilo == {}
    assert mensaje is no_update


def test_guardar_grafica_confirma_y_guarda(sesion, monkeypatch):
    guardadas = []

    monkeypatch.setattr(
        boveda_cb, "renderizar_png", lambda figura: png_solido()
    )

    def fake_guardar(imagen_b64, params, filename, user_id):
        guardadas.append((imagen_b64, params, filename, user_id))
        return {"success": True, "error": None, "fila": {}}

    monkeypatch.setattr(boveda, "guardar_grafica", fake_guardar)

    params = {
        "tipo": "bar",
        "columna": "Ventas",
        "descripcion": "Barras — «Ventas»",
        "comentario": "La columna tiene 3 valores.",
    }

    estilo, mensaje = boveda_cb._guardar_grafica_puro(
        {"data": [], "layout": {}},
        params,
        "ventas.xlsx",
        "test-user-id",
        confirmado=True,
    )

    # El diálogo se cierra y confirma el guardado.
    assert estilo == {"display": "none"}
    assert "success-message" in str(mensaje)
    assert "Barras — «Ventas»" in str(mensaje)

    imagen_b64, params_guardados, archivo, user_id = guardadas[0]

    # El PNG viaja en base64 con los parámetros y el dueño de la sesión.
    assert base64.b64decode(imagen_b64).startswith(b"\x89PNG")
    assert params_guardados["archivo"] == "ventas.xlsx"
    assert user_id == "test-user-id"


def test_guardar_grafica_sin_grafica_activa_avisa(sesion):
    estilo, mensaje = boveda_cb._guardar_grafica_puro(
        None,
        None,
        None,
        "test-user-id",
        confirmado=True,
    )

    assert estilo == {"display": "none"}
    assert "warning-message" in str(mensaje)


def test_guardar_grafica_con_boveda_llena_avisa(sesion, monkeypatch):
    monkeypatch.setattr(
        boveda_cb, "renderizar_png", lambda figura: png_solido()
    )
    monkeypatch.setattr(
        boveda,
        "guardar_grafica",
        lambda *args: {
            "success": False,
            "error": "Tu Bóveda está llena.",
        },
    )

    estilo, mensaje = boveda_cb._guardar_grafica_puro(
        {"data": [], "layout": {}},
        {"tipo": "bar", "columna": "Ventas", "descripcion": "X"},
        "ventas.xlsx",
        "test-user-id",
        confirmado=True,
    )

    assert estilo == {"display": "none"}
    assert "error-message" in str(mensaje)
    assert "llena" in str(mensaje)


def test_guardar_y_crear_otra_guarda_y_reinicia_solo_la_grafica(
    sesion, monkeypatch
):
    monkeypatch.setattr(
        boveda_cb, "renderizar_png", lambda figura: png_solido()
    )
    monkeypatch.setattr(
        boveda,
        "guardar_grafica",
        lambda *args: {"success": True, "error": None, "fila": {}},
    )
    monkeypatch.setattr(
        boveda_cb, "ctx", SimpleNamespace(triggered_id="boveda-save-next")
    )

    salida = boveda_cb.guardar_grafica_boveda(
        0,
        0,
        {"data": [], "layout": {}},
        {"tipo": "bar", "columna": "Ventas", "descripcion": "Ventas"},
        "ventas.xlsx",
        1,
    )

    assert len(salida) == 9
    assert salida[0] == {"display": "none"}  # Confirmar se oculta
    assert salida[2] == {"display": "none"}  # Crear otra también
    assert "success-message" in str(salida[1])
    assert salida[3] is None                 # current-figure-store
    assert salida[4] == {}                   # chart-output.figure
    assert salida[5] == {"display": "none"}
    assert salida[6] == {}                   # vuelve el placeholder
    assert salida[7] is None                 # chart-params-store
    assert "Configuración conservada" in str(salida[8])

    # Los 6 valores nuevos no incluyen selectores ni filtros: esos
    # controles conservan exactamente lo elegido por el usuario.


def test_guardar_y_crear_otra_no_reinicia_si_el_guardado_falla(
    sesion, monkeypatch
):
    monkeypatch.setattr(
        boveda_cb, "renderizar_png", lambda figura: png_solido()
    )
    monkeypatch.setattr(
        boveda,
        "guardar_grafica",
        lambda *args: {"success": False, "error": "Tu Bóveda está llena."},
    )
    monkeypatch.setattr(
        boveda_cb, "ctx", SimpleNamespace(triggered_id="boveda-save-next")
    )

    salida = boveda_cb.guardar_grafica_boveda(
        0, 0, {"data": []}, {"tipo": "bar"}, "ventas.xlsx", 1
    )

    assert "error-message" in str(salida[1])
    assert all(valor is no_update for valor in salida[3:])


def test_primer_paso_muestra_confirmar_y_guardar_crear_otra(sesion, monkeypatch):
    monkeypatch.setattr(
        boveda_cb, "ctx", SimpleNamespace(triggered_id="boveda-save")
    )

    salida = boveda_cb.guardar_grafica_boveda(
        1, 0, {"data": []}, {"tipo": "bar"}, "ventas.xlsx", 0
    )

    assert salida[0] == {}
    assert salida[2] == {}
    assert all(valor is no_update for valor in salida[3:])


def test_guardar_grafica_no_actua_con_clicks_fantasma(sesion, monkeypatch):
    for disparo in (
        "boveda-save", "boveda-save-confirmar", "boveda-save-next"
    ):
        monkeypatch.setattr(
            boveda_cb, "ctx", SimpleNamespace(triggered_id=disparo)
        )

        with pytest.raises(boveda_cb.PreventUpdate):
            boveda_cb.guardar_grafica_boveda(
                0, 0, {"data": []}, {"tipo": "bar"}, "ventas.xlsx", 0
            )


def test_listar_graficas_con_datos_incluye_payload_para_reportes(monkeypatch):
    fake = _usar(monkeypatch, FakeQuery(rows=[dict(ITEM)]))

    items = boveda.listar_graficas_con_datos("dueno-id")

    assert "payload" in fake.selected
    assert ("user_id", "dueno-id") in fake.filters
    assert ("tipo", "grafica") in fake.filters
    assert fake.ordered == ("fecha_creacion", True)
    assert items[0]["payload"] == ITEM["payload"]


def test_guardar_pdf_en_boveda_es_noop_bajo_pytest(sesion):
    # El auto-save del PDF NUNCA corre en la suite (ni red): el gating
    # por PYTEST_CURRENT_TEST debe dejarlo exactamente en nada.
    boveda_cb.guardar_pdf_en_boveda(b"%PDF-fake", "x.pdf", "u1")


# ================================================================
# 4 · RENOMBRAR, MODAL DE EDICIÓN Y FILTROS (2026-11-06)
# ================================================================

def test_renombrar_hace_update_con_dueno_y_nombre(monkeypatch):
    fake = FakeQuery(rows=[{"id": "item-1", "nombre": "Nuevo"}])
    _usar(monkeypatch, fake)

    resultado = boveda.renombrar_item("item-1", "  Nuevo ", "dueno-id")

    assert resultado.get("success")
    assert fake.updated_payload == {"nombre": "Nuevo"}

    columnas = {columna: valor for columna, valor in fake.filters}

    assert columnas.get("id") == "item-1"
    assert columnas.get("user_id") == "dueno-id"


def test_renombrar_rechaza_nombre_vacio(monkeypatch):
    fake = _usar(monkeypatch, FakeQuery())

    resultado = boveda.renombrar_item("item-1", "   ", "dueno-id")

    assert not resultado.get("success")
    assert "vacío" in resultado.get("error")
    assert fake.updated_payload is None  # ni siquiera consultó


def test_renombrar_avisa_si_el_item_no_es_del_dueno(monkeypatch):
    # La consulta con .eq(user_id) no tocó filas: el servicio avisa
    # SIN confirmar la existencia del item ajeno.
    fake = _usar(monkeypatch, FakeQuery(rows=[]))

    resultado = boveda.renombrar_item("ajeno", "Nuevo", "dueno-id")

    assert not resultado.get("success")
    assert "ya no está disponible" in resultado.get("error")


def test_renombrar_fallo_tecnico_no_lanza_ni_filtra_detalle(monkeypatch):
    _usar(monkeypatch, FakeFailingQuery())

    resultado = boveda.renombrar_item("item-1", "Nuevo", "dueno-id")

    assert not resultado.get("success")
    assert "detalle tecnico" not in resultado.get("error")


def test_los_filtros_marcan_solo_el_activo():
    from components.boveda import _render_filtros

    botones = _render_filtros("grafica")

    activos = [
        str(boton.id.get("index"))
        for boton in botones
        if "activo" in str(boton.className)
    ]

    assert activos == ["grafica"]


def test_filtrar_items_por_nombre_sin_distinguir_mayusculas():
    items = [
        {"id": "i1", "nombre": "Barras — Ventas.png"},
        {"id": "i2", "nombre": "Reporte anual.pdf"},
        {"id": "i3", "nombre": "Línea de cobranza.png"},
    ]

    assert [
        item["id"] for item in boveda_cb._filtrar_items(items, "VENTAS")
    ] == ["i1"]

    assert [
        item["id"] for item in boveda_cb._filtrar_items(items, "anual")
    ] == ["i2"]

    # Sin texto: la lista completa (el tipo ya lo filtró el servicio).
    assert boveda_cb._filtrar_items(items, "") == items
    assert boveda_cb._filtrar_items(items, "   ") == items
    assert boveda_cb._filtrar_items(items, "no existe") == []


def test_los_botones_del_modal_dependen_del_tipo():
    # Archivo y gráfica: Compartir + Guardar (renombrar) + Cancelar.
    for tipo in ("archivo", "grafica"):
        ids = [
            getattr(boton, "id", None)
            for boton in boveda_cb._acciones_modal(tipo)
        ]

        assert ids == [
            "boveda-edit-compartir",
            "boveda-edit-guardar",
            "boveda-edit-cancelar",
        ], f"tipo={tipo}"

    # PDF: modo "solo compartir" (su nombre se definió en Reportes).
    ids_pdf = [
        getattr(boton, "id", None)
        for boton in boveda_cb._acciones_modal("pdf")
    ]

    assert ids_pdf == ["boveda-edit-compartir", "boveda-edit-cancelar"]


def test_abrir_modal_precarga_nombre_y_tipo():
    items = [{"id": "i1", "tipo": "grafica", "nombre": "Barras"}]

    modal, nombre, store, acciones, mensaje = boveda_cb._abrir_modal_puro(
        "i1", items
    )

    assert modal == boveda_cb.MODAL_ABIERTO
    assert nombre == "Barras"
    assert store == {"id": "i1", "tipo": "grafica"}
    # El 4º valor son las ACCIONES (botones del modal), no un mensaje.
    assert [
        getattr(boton, "id", None) for boton in acciones
    ] == [
        "boveda-edit-compartir",
        "boveda-edit-guardar",
        "boveda-edit-cancelar",
    ]

    # Item perdido: cierra el modal y avisa.
    perdido = boveda_cb._abrir_modal_puro("otro", items)

    assert perdido[0] == boveda_cb.MODAL_CERRADO
    assert "ya no está" in str(perdido[4])


def test_abrir_modal_pdf_solo_compartir():
    """El PDF abre el modal SIN renombrar (solo Compartir/Cancelar)."""

    items = [{"id": "p1", "tipo": "pdf", "nombre": "reporte.pdf"}]

    modal, nombre, store, acciones, _mensaje = boveda_cb._abrir_modal_puro(
        "p1", items
    )

    assert modal == boveda_cb.MODAL_ABIERTO
    assert nombre == "reporte.pdf"
    assert store == {"id": "p1", "tipo": "pdf"}
    assert [
        getattr(boton, "id", None) for boton in acciones
    ] == ["boveda-edit-compartir", "boveda-edit-cancelar"]


def test_guardar_edicion_fallo_deja_el_modal_abierto(sesion, monkeypatch):
    monkeypatch.setattr(
        boveda,
        "renombrar_item",
        lambda *a, **k: {"success": False, "error": "falló el rename"},
    )

    modal, store, mensaje = boveda_cb._guardar_edicion_puro(
        {"id": "i1", "tipo": "archivo"}, "Nuevo", []
    )

    assert modal == boveda_cb.MODAL_ABIERTO
    assert "falló el rename" in str(mensaje)


def test_guardar_edicion_ok_cierra_el_modal(sesion, monkeypatch):
    monkeypatch.setattr(
        boveda,
        "renombrar_item",
        lambda *a, **k: {"success": True, "error": None},
    )

    items = [{"id": "i1", "tipo": "archivo", "nombre": "Viejo"}]

    modal, store, mensaje = boveda_cb._guardar_edicion_puro(
        {"id": "i1", "tipo": "archivo"}, "Nuevo", items
    )

    assert modal == boveda_cb.MODAL_CERRADO
    assert store is None


def test_lista_con_nombre_actualiza_solo_el_editado():
    items = [
        {"id": "a", "nombre": "A"},
        {"id": "b", "nombre": "B"},
    ]

    refrescada = boveda_cb._lista_con_nombre({"id": "b"}, "B2", items)

    assert refrescada[0]["nombre"] == "A"
    assert refrescada[1]["nombre"] == "B2"
    # La lista original queda intacta (no hay mutación compartida).
    assert items[1]["nombre"] == "B"


def test_compartir_desde_boveda_publica_oculto_por_defecto(sesion, monkeypatch):
    """
    El modal de la Bóveda ya NO trae casilla de visibilidad: al compartir
    se envía `visible_para_lectores=False` explícito y el dueño decide
    después desde la tarjeta de Archivos compartidos.
    """

    capturas = {}

    monkeypatch.setattr(
        boveda,
        "obtener_item",
        lambda item_id, user: dict(ITEM_ARCHIVO),
    )

    def fake_save(json_data, analysis, filename, user_id,
                  num_rows, num_columns, visible_para_lectores):

        capturas["visible"] = visible_para_lectores
        capturas["nombre"] = filename
        capturas["filas"] = num_rows

        return {"success": True, "error": None}

    monkeypatch.setattr(
        boveda_cb.shared_files, "save_shared_file", fake_save
    )

    modal, store, mensaje = boveda_cb._compartir_item_puro(
        {"id": "item-archivo", "tipo": "archivo"}
    )

    assert modal == boveda_cb.MODAL_CERRADO
    assert capturas["visible"] is False     # SIEMPRE explícito (dec. 13)
    assert capturas["nombre"] == "ventas.xlsx"
    assert capturas["filas"] == 3


def test_compartir_grafica_manda_png_payload_y_visibilidad(sesion, monkeypatch):
    """La gráfica comparte su PNG + payload por shared_files (006)."""

    capturas = {}

    monkeypatch.setattr(
        boveda,
        "obtener_item",
        lambda item_id, user: dict(ITEM),
    )

    def fake_save_item(tipo, nombre, user_id, visible,
                       dataframe_json=None, analysis_json=None,
                       filas=0, columnas=0, datos_base64=None,
                       payload=None):

        capturas.update(
            tipo=tipo, nombre=nombre, visible=visible,
            datos_base64=datos_base64, payload=payload,
        )

        return {"success": True, "error": None}

    monkeypatch.setattr(
        boveda_cb.shared_files, "save_shared_item", fake_save_item
    )

    modal, store, mensaje = boveda_cb._compartir_item_puro(
        {"id": "item-1", "tipo": "grafica"}
    )

    assert modal == boveda_cb.MODAL_CERRADO
    assert capturas["tipo"] == "grafica"
    assert capturas["nombre"] == "Barras — «Ventas».png"
    assert capturas["datos_base64"] == "aGVsbG8="
    assert capturas["payload"] == {"tipo": "bar", "columna": "Ventas"}
    assert capturas["visible"] is False    # SIEMPRE explícito (dec. 13)


def test_compartir_pdf_manda_los_bytes(sesion, monkeypatch):
    capturas = {}

    item_pdf = {
        **dict(ITEM),
        "id": "pdf-1",
        "tipo": "pdf",
        "nombre": "reporte.pdf",
        "payload": {},
        "datos_base64": "JVBERi0=",  # b"%PDF"
    }

    monkeypatch.setattr(
        boveda, "obtener_item", lambda item_id, user: item_pdf
    )

    def fake_save_item(tipo, nombre, user_id, visible, **kwargs):
        capturas.update(
            tipo=tipo, nombre=nombre, visible=visible, **kwargs
        )

        return {"success": True, "error": None}

    monkeypatch.setattr(
        boveda_cb.shared_files, "save_shared_item", fake_save_item
    )

    modal, store, mensaje = boveda_cb._compartir_item_puro(
        {"id": "pdf-1", "tipo": "pdf"}
    )

    assert modal == boveda_cb.MODAL_CERRADO
    assert capturas["tipo"] == "pdf"
    assert capturas["nombre"] == "reporte.pdf"
    assert capturas["datos_base64"] == "JVBERi0="
    assert "compartido en Archivos compartidos" in str(mensaje)


def test_compartir_fallo_del_servicio_mantiene_abierto(sesion, monkeypatch):
    monkeypatch.setattr(
        boveda,
        "obtener_item",
        lambda item_id, user: dict(ITEM_ARCHIVO),
    )

    monkeypatch.setattr(
        boveda_cb.shared_files,
        "save_shared_file",
        lambda *a, **k: {
            "success": False, "error": "No se pudo compartir."
        },
    )

    edit = {"id": "item-archivo", "tipo": "archivo"}

    modal, store, mensaje = boveda_cb._compartir_item_puro(edit)

    assert modal == boveda_cb.MODAL_ABIERTO
    assert store == edit
    assert "No se pudo compartir." in str(mensaje)


# ================================================================
# 5 · VISTA PREVIA (Ver) — todos los tipos (archivos desde 2026-11-26)
# ================================================================

def test_el_boton_ver_sale_en_todos_los_tipos():
    for tipo in ("archivo", "grafica", "pdf"):

        tarjeta = boveda_view.crear_tarjeta_item(
            {"id": "x", "tipo": tipo, "nombre": "n"}
        )

        assert "ver-boveda-item" in str(tarjeta), (
            f"tipo={tipo}: falta el botón Ver."
        )


def test_previsualizar_grafica_abre_modal_con_imagen(sesion, monkeypatch):
    monkeypatch.setattr(
        boveda, "obtener_item", lambda item_id, user: dict(ITEM)
    )

    modal, contenido = boveda_cb._previsualizar_item_puro("item-1")

    assert modal == boveda_cb.MODAL_ABIERTO
    # Imágenes usan <img>, no <iframe>
    assert getattr(contenido, "src", "").startswith("data:image/png")


def test_previsualizar_pdf_abre_modal_con_iframe(sesion, monkeypatch):
    pdf_b64 = base64.b64encode(b"%PDF-1.4 prueba").decode()

    monkeypatch.setattr(
        boveda,
        "obtener_item",
        lambda item_id, user: {
            **dict(ITEM), "id": "pdf-1", "tipo": "pdf",
            "nombre": "reporte.pdf", "datos_base64": pdf_b64,
        },
    )

    modal, contenido = boveda_cb._previsualizar_item_puro("pdf-1")

    assert modal == boveda_cb.MODAL_ABIERTO
    # El contenido es un Div con un Iframe dentro
    assert "data:application/pdf" in str(contenido)


def test_previsualizar_archivo_muestra_tabla_y_boton_abrir(
    sesion, monkeypatch
):
    """Los roles con Bóveda ven una muestra de solo lectura (2026-11-26)."""

    monkeypatch.setattr(
        boveda,
        "obtener_item",
        lambda item_id, user: dict(ITEM_ARCHIVO),
    )

    modal, contenido = boveda_cb._previsualizar_item_puro("item-archivo")

    assert modal == boveda_cb.MODAL_ABIERTO

    texto = str(contenido)

    assert "3 filas · 2 columnas" in texto
    assert "Numérico" in texto
    assert "Categórico" in texto
    # La muestra es de solo lectura y enlaza con el análisis completo.
    assert "abrir-preview-boveda" in texto
    assert "Abrir en analizador" in texto
    assert "Ventas" in texto


def test_previsualizar_archivo_danado_avisa_sin_romper(
    sesion, monkeypatch
):
    item = {**dict(ITEM_ARCHIVO), "payload": {"dataframe_json": "{}"}}

    monkeypatch.setattr(
        boveda, "obtener_item", lambda item_id, user: item
    )

    modal, mensaje = boveda_cb._previsualizar_item_puro("item-archivo")

    assert modal == boveda_cb.MODAL_CERRADO
    assert "no tiene datos" in str(mensaje)


def test_previsualizar_item_perdido_cierra_con_aviso(sesion, monkeypatch):
    monkeypatch.setattr(
        boveda, "obtener_item", lambda item_id, user: None
    )

    modal, mensaje = boveda_cb._previsualizar_item_puro("fantasma")

    assert modal == boveda_cb.MODAL_CERRADO
    assert "ya no está disponible" in str(mensaje)


# ================================================================
# DUPLICADOS EN LA BÓVEDA (aviso del upload: Sobreescribir / Cancelar)
# ================================================================

# Fila LIVIANA (así vive el servicio): la columna lista sin payload.
FILA_ARCHIVO_DUPLICADO = {
    "id": "item-dup",
    "user_id": "u1",
    "tipo": "archivo",
    "nombre": "ventas.xlsx",
    "tamano_bytes": 120,
    "fecha_creacion": "2026-11-07T10:00:00Z",
}

# Payload REAL (orient split) para el excel-full-store del resolver:
# al sobreescribir el analizador SE RECONSTRUYE desde este JSON.
FULL_JSON_DUPLICADO = pd.DataFrame(
    {"Nombre": ["Ana", "Luis"], "Ventas": [100, 200]}
).to_json(orient="split", date_format="iso")


def test_barra_duplicado_tiene_los_dos_botones():
    barra = barra_duplicado("ventas.xlsx")

    assert barra.className == "warning-message duplicado-barra"
    assert "ya está guardado en tu Bóveda" in str(barra)
    assert "boveda-duplicado-sobreescribir" in str(barra)
    assert "boveda-duplicado-cancelar" in str(barra)


def test_estado_pendiente_duplicado_vista_vacia_con_stores_sembrados():
    """
    COMPORTAMIENTO 2026-11-08 (revoca el del 7-nov): al subir un
    duplicado el analizador NO se carga — vista vacía con el aviso, y
    los stores sembrados para el resolver.
    """

    base = build_upload_state(
        pd.DataFrame({"Edad": [25, 31], "Salario": [100, 200]}),
        {"rows": 2, "columns": 2},
        "ventas.xlsx",
    )
    base.boveda_duplicado = barra_duplicado("ventas.xlsx")

    pendiente = estado_pendiente_duplicado(base)

    # Vista VACÍA: secciones ocultas, sin contenido, botón "Nuevo
    # archivo" oculto y cuadro de estado con el aviso.
    assert len(pendiente.as_outputs()) == 26
    assert pendiente.file_info == ""
    assert pendiente.data_preview == ""
    assert pendiente.columns_section == ""
    assert pendiente.column_options == []
    assert pendiente.file_info_style == HIDDEN_SECTION
    assert pendiente.data_preview_style == HIDDEN_SECTION
    assert pendiente.columns_section_style == HIDDEN_SECTION
    assert pendiente.chart_builder_style == HIDDEN_SECTION
    assert pendiente.chart_result_style == HIDDEN_SECTION
    assert pendiente.share_section_style == HIDDEN_SECTION
    assert pendiente.clear_file_button_style == HIDDEN_SECTION
    # El aviso vive SOLO en la barra (dos avisos iguales confundían).
    assert pendiente.file_status == ""

    # Stores SEMBRADOS: el resolver los necesita para guardar y
    # reconstruir.
    assert pendiente.excel_data == base.excel_data
    assert pendiente.analysis == base.analysis
    assert pendiente.file_name == "ventas.xlsx"
    assert pendiente.excel_full == base.excel_full
    assert pendiente.boveda_duplicado is base.boveda_duplicado


def test_buscar_archivo_por_nombre_aplica_dueno_tipo_y_nombre_en_consulta(
    monkeypatch,
):
    fake = _usar(
        monkeypatch, FakeQuery(rows=[dict(FILA_ARCHIVO_DUPLICADO)])
    )

    item = boveda.buscar_archivo_por_nombre("u1", "ventas.xlsx")

    assert item["id"] == "item-dup"
    # La visibilidad del dueño, el tipo y la coincidencia exacta se
    # deciden EN LA CONSULTA (no filtra en el navegador).
    assert ("user_id", "u1") in fake.filters
    assert ("tipo", "archivo") in fake.filters
    assert ("nombre", "ventas.xlsx") in fake.filters
    assert fake.limited == 1


def test_buscar_archivo_por_nombre_sin_coincidencia_devuelve_none(
    monkeypatch,
):
    _usar(monkeypatch, FakeQuery(rows=[]))

    assert boveda.buscar_archivo_por_nombre("u1", "otro.xlsx") is None


def test_buscar_archivo_por_nombre_nunca_lanza(monkeypatch):
    _usar(monkeypatch, FakeFailingQuery())

    assert boveda.buscar_archivo_por_nombre("u1", "ventas.xlsx") is None
    assert boveda.buscar_archivo_por_nombre(None, "ventas.xlsx") is None


def test_resolver_duplicado_cancelar_limpia_sin_tocar_la_bd(monkeypatch):
    fake = _usar(
        monkeypatch, FakeQuery(rows=[dict(FILA_ARCHIVO_DUPLICADO)])
    )

    resultado = boveda_cb.resolver_duplicado_puro(
        "cancelar", '{"a": 1}', {}, "ventas.xlsx", "u1"
    )

    # Contrato de clear_file (28 Outputs): el analizador queda COMPLETO
    # vacío (el usuario pidió que Cancelar no deje el archivo cargado
    # ni guarde nada).
    assert len(resultado) == 28
    assert resultado[0] == ""               # file-status vacío
    assert resultado[6] is None             # excel-data-store
    assert resultado[7] is None             # analysis-store
    assert resultado[14] is None            # current-file-store
    assert resultado[21] is None            # rango-filas-store
    assert resultado[22] is None            # excel-full-store
    assert resultado[23] == {"display": "none"}
    assert resultado[24] == ""              # la barra desaparece
    assert resultado[25] == []              # chart-type-selector options

    # La Bóveda queda intacta.
    assert fake.deleted is False
    assert fake.inserted_payload is None


def _solo_toca_la_barra(resultado):
    """Todos los Outputs no_update salvo la barra (índice 24)."""

    assert len(resultado) == 28

    for indice, valor in enumerate(resultado):
        if indice == 24:
            continue
        assert valor is no_update, f"índice {indice} se tocó"


def test_resolver_duplicado_sobreescribir_elimina_y_guarda(monkeypatch):
    fake = _usar(
        monkeypatch, FakeQuery(rows=[dict(FILA_ARCHIVO_DUPLICADO)])
    )

    analisis = {"rows": 10, "columns": 3}
    resultado = boveda_cb.resolver_duplicado_puro(
        "sobreescribir",
        FULL_JSON_DUPLICADO,
        analisis,
        "ventas.xlsx",
        "u1",
    )

    # COMPORTAMIENTO 2026-11-08: el analizador se RECONSTRUYE cargado
    # (la subida del duplicado lo dejó vacío). Outputs 0-23 reales,
    # barra en éxito y controles de gráfica intactos.
    assert len(resultado) == 28
    assert resultado[0] is not no_update            # file-status repintado
    assert "sobrescrito" in str(resultado[0])
    assert resultado[2] is not no_update            # vista previa con datos
    assert resultado[6] is not no_update            # excel-data-store
    assert resultado[8] is not no_update            # secciones visibles
    assert resultado[14] == "ventas.xlsx"           # current-file-store
    assert resultado[23] == {}                      # clear-file-button visible
    # UN SOLO aviso (2026-11-08): el éxito vive en el cuadro de estado.
    assert resultado[24] == ""
    assert resultado[25] is no_update               # chart-type options

    # Primero elimina el item viejo (el servicio re-validó el dueño en
    # la consulta), después guarda el archivo ACTIVO.
    assert fake.deleted is True
    assert fake.inserted_payload is not None
    assert fake.inserted_payload["tipo"] == "archivo"
    assert fake.inserted_payload["nombre"] == "ventas.xlsx"
    assert (
        fake.inserted_payload["payload"]["dataframe_json"]
        == FULL_JSON_DUPLICADO
    )
    assert fake.inserted_payload["payload"]["analysis_json"] == analisis


def test_repintado_duplicado_conserva_el_libro_multihoja():
    """Sobreescribir no debe apagar "Cambiar de tabla" al recargar."""

    herramienta = {
        "herramienta": True,
        "archivo": "libro.xlsm",
        "tablas": [],
    }

    salidas = boveda_cb._salidas_analizador_cargado(
        FULL_JSON_DUPLICADO,
        {"rows": 10, "columns": 3},
        "libro — Ventas",
        "",
        rango={"usuario": "u1", "herramienta": herramienta},
    )

    assert salidas is not None
    assert salidas[21]["herramienta"] == herramienta


def test_resolver_duplicado_sin_item_viejo_solo_guarda(monkeypatch):
    fake = _usar(monkeypatch, FakeQuery(rows=[]))

    resultado = boveda_cb.resolver_duplicado_puro(
        "sobreescribir", FULL_JSON_DUPLICADO, {}, "ventas.xlsx", "u1"
    )

    # Sin item viejo también reconstruye el analizador cargado.
    assert resultado[0] is not no_update
    assert "sobrescrito" in str(resultado[0])
    assert resultado[24] == ""

    assert fake.deleted is False
    assert fake.inserted_payload is not None


def test_resolver_duplicado_fallo_de_servicio_devuelve_error_limpio(
    monkeypatch,
):
    _usar(monkeypatch, FakeFailingQuery())

    resultado = boveda_cb.resolver_duplicado_puro(
        "sobreescribir", '{"a": 1}', {}, "ventas.xlsx", "u1"
    )

    # El aviso vive en la barra y el analizador sigue cargado.
    _solo_toca_la_barra(resultado)
    assert "error-message" in str(resultado[24])
    # Nada de detalles técnicos al usuario.
    assert "tecnico" not in str(resultado[24]).lower()
