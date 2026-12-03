"""
Pruebas de la FASE 1-2 de la Herramienta Financiera México:

    - services/hoja_herramienta.py: detector de tablas multi-hoja
      (formularios + resúmenes + bases de datos apiladas en la misma
      hoja, con las reglas de llave/placeholders/crumb probadas contra
      el libro REAL del jefe).
    - callbacks/upload.py: subir un multi-hoja => SELECTOR de tablas
      (tarjetas) y seleccionar_hoja (clic en una tarjeta).
    - services/filtros_datos.py: filtros v1 (UN filtro a la vez:
      columna+valor O rango de fechas).

Los workbooks se generan SINTÉTICOS en memoria (openpyxl -> BytesIO),
replicando la estructura real capturada con el archivo del jefe; la
suite NO toca la red ni archivos del disco del usuario.
"""

import base64
import io

import openpyxl
import pandas as pd
import pytest
from dash.exceptions import PreventUpdate
from flask import session

import app as appmod
from components.analyzer_state import build_upload_state
from services.excel_analyzer import ExcelAnalyzer
from services.filtros_datos import aplicar_filtro
from services.hoja_herramienta import detectar_tablas, extraer_tabla


@pytest.fixture(autouse=True)
def authenticated_request():
    """
    Los callbacks protegidos llaman a `require_session()`, que lee
    `flask.session` y necesita un contexto de petición Flask activo
    (mismo patrón que tests/test_app_callbacks.py).
    """

    ctx = appmod.app.server.test_request_context()
    ctx.push()
    session["authenticated"] = True
    session["user_email"] = "test@example.com"
    session["user_id"] = "test-user-id"
    yield
    ctx.pop()


# ================================================================
# WORKBOOKS SINTÉTICOS
# ================================================================

def _libro_herramienta() -> bytes:
    """
    Libro multi-hoja estilo "Herramienta Financiera México":

        Hoja VENT: branding arriba, formulario de captura (encabezado
        con '*', fila de AYUDA con placeholders y fila de BOTONES
        sueltos), capturas reales debajo, tabla del RESUMEN ANUAL y
        título+encabezado de la BASE DE DATOS (sin datos).

        Hoja MENU: puro menú (sin tabla legible).
    """

    libro = openpyxl.Workbook()

    venta = libro.active
    venta.title = "VENT"

    # Branding (no es encabezado: 1-2 celdas).
    venta["A1"] = "DISRUPTIVXS!"
    venta["A2"] = "Herramienta Financiera México"

    # ============================ FORMULARIO ====================
    # Encabezado fila 4 con campos obligatorios ('*').
    encabezado = [
        "Concepto*", "Fecha Venta*", "Status*", "Monto*",
    ]

    for col, texto in enumerate(encabezado, start=1):
        venta.cell(row=4, column=col, value=texto)

    # Fila 5 = AYUDA del formulario: solo placeholders de formato
    # ("dd/mm/aa") y códigos; NUNCA llena el Concepto.
    venta.cell(row=5, column=2, value="dd/mm/aa")
    venta.cell(row=5, column=3, value="EDIT")

    # Fila 6 = BOTONES sueltos (2 de 4 celdas: densidad < 0.6).
    venta.cell(row=6, column=2, value="Video Tutorial")
    venta.cell(row=6, column=4, value="Volver al MENÚ")

    # Filas 7-9 = CAPTURAS reales (llenan la llave "Concepto*").
    capturas = [
        ("Renta local Octubre", "01/10/2026", "EDIT", 15000.0),
        ("Venta tienda Añapurú", "02/10/2026", "VTXC", 4200.5),
        ("Servicio montas", "03/10/2026", "EDIT", 8000.0),
    ]

    for fila, concepto in enumerate(capturas, start=7):
        venta.cell(row=fila, column=1, value=concepto[0])
        venta.cell(row=fila, column=2, value=concepto[1])
        venta.cell(row=fila, column=3, value=concepto[2])
        venta.cell(row=fila, column=4, value=concepto[3])

    # ================= RESUMEN ANUAL (pisa columnas) ============
    # Título en mayúsculas cerca de su tabla.
    venta["F11"] = "VENTAS ANUALES"

    encabezado_resumen = ["Mes", "# de Ventas", "Ingreso", "Ganancia"]

    for col, texto in enumerate(encabezado_resumen, start=2):
        venta.cell(row=12, column=col, value=texto)

    # 5 meses: con la regla de la tabla angosta chica (2026-11-09),
    # una tabla SIN '*' de 4 cols necesita >= 5 filas para ofertarse.
    for mes, fila in (
        ("Enero", 13), ("Febrero", 14), ("Marzo", 15),
        ("Abril", 16), ("Mayo", 17),
    ):
        venta.cell(row=fila, column=2, value=mes)
        venta.cell(row=fila, column=3, value=10)
        venta.cell(row=fila, column=4, value=3500.0)
        venta.cell(row=fila, column=5, value=1200.0)

    # ==================== BASE DE DATOS (vacía) =================
    # Título aislado + segundo encabezado IGUAL (con hueco de columnas
    # respecto a "Verificación" externa) pero SIN capturas: NO debe
    # ofertarse (nada de tarjetas fantasma).
    venta["A18"] = "BASE DE DATOS DE LAS VENTAS"

    for col, texto in enumerate(encabezado, start=1):
        texto_limpo = texto[:-1] if texto.endswith("*") else texto
        venta.cell(row=19, column=col, value=texto_limpo)

    # Fila de verificación externa (columna 7: fuera del span contiguo).
    venta.cell(row=20, column=7, value="Error No. de Venta")

    # ========================= HOJA MENU ========================
    menu = libro.create_sheet("MENU")

    menu["A1"] = "MENÚ PRINCIPAL"
    menu["A3"] = "Ingresar Ventas"
    menu["A4"] = "Ingresar Gasto"

    buffer = io.BytesIO()
    libro.save(buffer)

    return buffer.getvalue()


def _contents_de(datos: bytes) -> str:
    """
    String `contents` como lo entrega dcc.Upload.
    """

    return (
        "data:application/vnd.ms-excel;base64,"
        + base64.b64encode(datos).decode()
    )


# ================================================================
# DETECTOR (services/hoja_herramienta.py)
# ================================================================

def test_detector_oferta_formulario_y_resumen():
    """
    En la hoja del formulario el escaneo multi-tabla oferta DOS tablas:
    el formulario (con sus capturas bajo la llave) y el resumen anual
    que pisa las mismas columnas. El menú y la base vacía NO aparecen.
    """

    candidatas = detectar_tablas(_libro_herramienta())

    hojas_y_tablas = {
        (candidata["hoja"], candidata["etiqueta"])
        for candidata in candidatas
    }

    assert ("VENT", "Ingresar Ventas") not in hojas_y_tablas, (
        "El formulario SIN título propio usar el nombre de la hoja"
    )

    # El resumen anual sí se detecta con su titulo.
    assert any(
        hoja == "VENT" and etiqueta == "Ventas Anuales"
        for hoja, etiqueta in hojas_y_tablas
    ), hojas_y_tablas

    # El menú (sin tabla) no aparece nunca.
    assert all(hoja != "MENU" for hoja, _ in hojas_y_tablas)


def test_detector_encabezado_del_formulario_con_llave():
    """
    El formulario con capturas al fondo entra por la regla de llave:
    las filas de ayuda ("dd/mm/aa"), botones y verificación externa
    quedan fuera.
    """

    candidatas = [
        candidata
        for candidata in detectar_tablas(_libro_herramienta())
        if candidata["hoja"] == "VENT"
    ]

    # Dos tablas en VENT: formulario y resumen.
    formulario = [
        candidata
        for candidata in candidatas
        if candidata["fila_encabezado"] == 3    # fila 4 (0-based)
    ]

    assert len(formulario) == 1
    assert formulario[0]["filas"] == 3          # las capturas reales
    assert formulario[0]["columnas"] == 4


def test_extraccion_formulario_limpia():
    """
    La extracción del formulario devuelve las capturas reales con
    columnas limpias (sin '*') y sin la fila de ayuda ni botones.
    """

    datos = _libro_herramienta()

    formulario = next(
        candidata
        for candidata in detectar_tablas(datos)
        if candidata["hoja"] == "VENT"
        and candidata["fila_encabezado"] == 3
    )

    dataframe = extraer_tabla(datos, formulario)

    assert list(dataframe.columns) == [
        "Concepto", "Fecha Venta", "Status", "Monto",
    ]
    assert dataframe.shape[0] == 3
    assert dataframe.iloc[0]["Concepto"] == "Renta local Octubre"

    # Ningún valor es placeholder o botón.
    valores = dataframe.astype(str).values.ravel().tolist()

    for prohibido in ("dd/mm/aa", "EDIT/TEMPLATE", "Video Tutorial"):
        assert not any(valor == prohibido for valor in valores)


def test_detector_sin_tabla_devuelve_vacio():
    """
    Un libro ilegible (bytes inventados) NO rompe el detector: lista
    vacía (la subida debe seguir con el flujo normal).
    """

    assert detectar_tablas(b"no es un excel") == []


def test_etiquetas_repetidas_se_numeran():
    """
    El analizador exige columnas únicas: si la tabla externa repite
    etiquetas ("Total" x2), la segunda se numera.
    """

    libro = openpyxl.Workbook()

    hoja = libro.active
    hoja.title = "DATOS"

    for col, texto in enumerate(
        ["Nombre", "Total", "Parcial", "Total"], start=1
    ):
        hoja.cell(row=1, column=col, value=texto)

    # 5 filas: la regla de la tabla angosta chica exige >= 5 filas
    # para ofertar una tabla sin '*' de 4 columnas.
    for fila in range(2, 7):
        for col in range(1, 5):
            hoja.cell(row=fila, column=col, value=fila * 10 + col)

    buffer = io.BytesIO()
    libro.save(buffer)

    datos = buffer.getvalue()

    candidata = detectar_tablas(datos)[0]

    dataframe = extraer_tabla(datos, candidata)

    assert list(dataframe.columns) == [
        "Nombre", "Total", "Parcial", "Total 2",
    ]


# ================================================================
# COLUMNAS DETECTABLES "SÍ O SÍ" (afinado del 2026-11-09)
# ================================================================

def _libro_columnas_virgenes() -> bytes:
    """
    Replica la vista "Ventas Anuales" del libro VIRGEN del jefe:

        - Columna "Año" que NADIE llena en los datos (el año vive en
          el encabezado): NO se extrae.
        - Columna "Monto" puro-cero (la plantilla sin capturas): SÍ se
          conserva (un 0 es un valor).
        - Una fila suelta de la interfaz que solo llena 1 de 4 celdas:
          NO cuenta como dato (regla de mitad de fila).
    """

    libro = openpyxl.Workbook()

    hoja = libro.active
    hoja.title = "VENT2"

    for col, texto in enumerate(
        ["Concepto", "Periodo", "Año", "Monto"], start=1
    ):
        hoja.cell(row=1, column=col, value=texto)

    capturas = [
        ("Renta local", "Enero"),
        ("Publicidad", "Febrero"),
        ("Nómina", "Marzo"),
        ("Servicios", "Abril"),
        ("Fletes", "Mayo"),
        ("Papelería", "Junio"),
    ]

    for fila, (concepto, periodo) in enumerate(capturas, start=2):
        hoja.cell(row=fila, column=1, value=concepto)
        hoja.cell(row=fila, column=2, value=periodo)
        hoja.cell(row=fila, column=4, value=0.0)

    # Fila suelta del formulario: 1 celda útil de 4 (la mitad son 2).
    hoja.cell(row=8, column=1, value="Nota suelta del formulario")

    buffer = io.BytesIO()
    libro.save(buffer)

    return buffer.getvalue()


def _libro_rejilla_menu() -> bytes:
    """
    Rejilla tipo MENÚ/dashboard (las tarjetas basura "Cac" de la hoja
    MENU y "GRAF" del libro real): una fila Densa de títulos de menú
    que pasa los gates de encabezado y, debajo, filas que sueltan
    texto en 2 de 6 celdas. Con la regla de mitad de fila NO se
    ofertas tarjeta alguna.
    """

    libro = openpyxl.Workbook()

    menu = libro.active
    menu.title = "MENU2"

    titulos = [
        "Ingresar Ventas", "Ingresar Gasto", "Reportes",
        "Carteras", "Balances", "Verificación",
    ]

    for col, titulo in enumerate(titulos, start=1):
        menu.cell(row=3, column=col, value=titulo)

    sueltos = [
        ("Sección A", "Opción 1"),
        ("Sección B", "Opción 2"),
        ("Sección C", "Opción 3"),
        ("Sección D", "Opción 4"),
    ]

    for fila, (a, b) in enumerate(sueltos, start=4):
        menu.cell(row=fila, column=1, value=a)
        menu.cell(row=fila, column=2, value=b)

    buffer = io.BytesIO()
    libro.save(buffer)

    return buffer.getvalue()


def _libro_encabezado_numerico() -> bytes:
    """
    Encabezado con contadores NO textualmente titulados (la tabla
    "Total Ingresado" del libro real trae un "0" de TEXTO que es el
    contador de filas): reciben "Columna N" en la extracción, no "0".
    """

    libro = openpyxl.Workbook()

    cont = libro.active
    cont.title = "CONT"

    cont.cell(row=1, column=1, value="Concepto")
    cont.cell(row=1, column=2, value="Monto")
    cont.cell(row=1, column=3, value="Fecha")
    cont.cell(row=1, column=4, value="0")   # Contador de TEXTO (SALD).
    cont.cell(row=1, column=5, value=0)     # Contador numérico crudo.
    cont.cell(row=1, column=6, value="Status")

    capturas = [
        ("Renta", 100.0, "01/01/2026", 1, 1, "EDIT"),
        ("Luz", 200.0, "02/01/2026", 2, 2, "EDIT"),
        ("Agua", 50.0, "03/01/2026", 3, 3, "EDIT"),
        ("Fletes", 300.0, "04/01/2026", 4, 4, "EDIT"),
        ("Fletes", 300.0, "05/01/2026", 5, 5, "EDIT"),
    ]

    for fila, fila_datos in enumerate(capturas, start=2):
        for col, valor in enumerate(fila_datos, start=1):
            cont.cell(row=fila, column=col, value=valor)

    buffer = io.BytesIO()
    libro.save(buffer)

    return buffer.getvalue()


def test_columnas_vacias_no_se_extraen_y_puro_cero_se_conservan():
    """
    La columna que nadie llena ("Año") DESAPARECE de la tabla extraída;
    la puro-cero ("Monto") se conserva porque un 0 es un valor. La fila
    suelta del formulario no se cuenta como dato.
    """

    datos = _libro_columnas_virgenes()

    candidatas = detectar_tablas(datos)

    assert len(candidatas) == 1

    candidata = candidatas[0]

    # La fila suelta (llenaba 1 de 4) no es data: 6 capturas reales.
    assert candidata["filas"] == 6

    dataframe = extraer_tabla(datos, candidata)

    assert list(dataframe.columns) == ["Concepto", "Periodo", "Monto"]
    assert len(dataframe) == 6
    assert (dataframe["Monto"] == 0).all()


def test_rejilla_de_menu_no_se_oferta():
    """
    Un menú/dashboard con encabezado denso y filas que sueltan texto en
    2 de 6 celdas no genera tarjeta (antes nacía "Cac"/"GRAF").
    """

    assert detectar_tablas(_libro_rejilla_menu()) == []


def test_encabezado_numerico_se_renombra_columna_n():
    """
    La celda numérica del encabezado (el contador "0" de Total
    Ingresado) no se cuela como nombre de columna: recibe "Columna N".
    """

    datos = _libro_encabezado_numerico()

    candidatas = detectar_tablas(datos)

    assert len(candidatas) == 1

    candidata = candidatas[0]

    assert not any(
        etiqueta == "0" for etiqueta in candidata["etiquetas"]
    )

    dataframe = extraer_tabla(datos, candidata)

    assert "Columna 4" in dataframe.columns
    assert list(dataframe["Columna 4"]) == [1, 2, 3, 4, 5]
    assert "Columna 5" in dataframe.columns


def test_badge_plantilla_sin_capturas():
    """
    Las columnas numéricas puro-cero del panel "Columnas detectadas"
    llevan el aviso discreto "Plantilla sin capturas"; una numérica
    con valores > 0 no lo lleva.
    """

    dataframe = pd.DataFrame({
        "Monto": [0.0, 0.0, 0.0, 0.0],
        "Concepto": ["Renta", "Luz", "Agua", "Flete"],
        "Ventas": [10.0, 0.0, 5.0, 2.0],
    })

    resultado = ExcelAnalyzer().analyze(dataframe)

    estado = build_upload_state(dataframe, resultado, "prueba.xlsx")

    texto = str(estado.columns_section)

    assert texto.count("Plantilla sin capturas") == 1


# ================================================================
# REGLA DE LA TABLA ANGOSTA CHICA (afinado 2 del 2026-11-09)
# ================================================================

def _libro_lista_configuracion() -> bytes:
    """
    Lista de CONFIGURACIÓN de la herramienta (los combos de "Tu
    Empresa" en la hoja EDIT del libro real): 4 filas x 4 columnas sin
    '*'. La regla de la tabla angosta chica la excluye del selector.
    """

    libro = openpyxl.Workbook()

    hoja = libro.active
    hoja.title = "EDIT2"

    for col, texto in enumerate(
        ["Combo", "Estado", "Tarjeta", "Puesto"], start=1
    ):
        hoja.cell(row=1, column=col, value=texto)

    filas_base = [
        ("COND-1", "Baja California Sur", "Tarjeta 1", None),
        ("COND-2", "Baja California", None, "Diseño"),
        ("COND-3", "Sonora", "Tarjeta 2", None),
        ("COND-4", "Baja California Sur", None, "Soporte"),
    ]

    for fila, fila_datos in enumerate(filas_base, start=2):
        for col, valor in enumerate(fila_datos, start=1):
            if valor is not None:
                hoja.cell(row=fila, column=col, value=valor)

    buffer = io.BytesIO()
    libro.save(buffer)

    return buffer.getvalue()


def _libro_tabla_ancha_chica() -> bytes:
    """
    Réplica de "Montos De Facturación Y Pagos De Impuestos" del libro
    real: 3 filas x 14 columnas sin '*'. Las tablas anchas conservan
    el umbral de siempre: SÍ se oferta.
    """

    libro = openpyxl.Workbook()

    hoja = libro.active
    hoja.title = "EDOR2"

    meses = [
        "ENERO", "FEBRERO", "MARZO", "ABRIL", "MAYO", "JUNIO",
        "JULIO", "AGOSTO", "SEPTIEMBRE", "OCTUBRE", "NOVIEMBRE",
        "DICIEMBRE",
    ]

    encabezados = ["CONCEPTO"] + meses + ["Total"]

    for col, texto in enumerate(encabezados, start=1):
        hoja.cell(row=1, column=col, value=texto)

    conceptos = ["Emitidos", "Pagados", "Por cobrar"]

    for fila, concepto in enumerate(conceptos, start=2):
        hoja.cell(row=fila, column=1, value=concepto)

        for col in range(2, len(encabezados) + 1):
            hoja.cell(row=fila, column=col, value=0)

    buffer = io.BytesIO()
    libro.save(buffer)

    return buffer.getvalue()


def _libro_formulario_chico() -> bytes:
    """
    Formulario de captura con '*' todavía con pocas filas: la regla de
    la angosta chica NO aplica a tablas con llave, así que se oferta.
    """

    libro = openpyxl.Workbook()

    hoja = libro.active
    hoja.title = "FORM2"

    encabezados = ["Concepto*", "Fecha*", "Monto*", "Status*"]

    for col, texto in enumerate(encabezados, start=1):
        hoja.cell(row=1, column=col, value=texto)

    capturas = [
        ("Renta", "01/01/2026", 100.0, "EDIT"),
        ("Luz", "02/01/2026", 80.0, "EDIT"),
        ("Agua", "03/01/2026", 45.0, "EDIT"),
        ("Fletes", "04/01/2026", 300.0, "EDIT"),
    ]

    for fila, fila_datos in enumerate(capturas, start=2):
        for col, valor in enumerate(fila_datos, start=1):
            hoja.cell(row=fila, column=col, value=valor)

    buffer = io.BytesIO()
    libro.save(buffer)

    return buffer.getvalue()


def test_lista_de_configuracion_no_se_oferta():
    """
    Los combos de la herramienta ("Tu Empresa" en el libro real) NO
    nacen tarjeta: sin '*' y con pocas filas/columnas son listas de
    configuración, no datasets de negocio.
    """

    assert detectar_tablas(_libro_lista_configuracion()) == []


def test_tabla_ancha_con_pocas_filas_se_oferta():
    """
    Respaldo del caso real: "Montos De Facturación" (3 filas) es
    importantísima aunque enana — pero es ANCHA, así que sobrevive.
    """

    candidatas = detectar_tablas(_libro_tabla_ancha_chica())

    assert len(candidatas) == 1
    assert candidatas[0]["filas"] == 3
    assert candidatas[0]["columnas"] == 14


def test_formulario_con_llave_pocas_filas_se_oferta():
    """
    Los formularios de captura (con '*') se escapan de la regla de
    angosta chica: una captura inicial de 4 filas sigue visible.
    """

    candidatas = detectar_tablas(_libro_formulario_chico())

    assert len(candidatas) == 1
    assert candidatas[0]["filas"] == 4


# ================================================================
# PROCESS_EXCEL: SELECTOR DE TABLAS (multi-hoja)
# ================================================================

EXCEL_DATA = 6
EXAMEN_FILE_NAME = 14
RANGO_FILAS = 21
EXCEL_FULL = 22
DUPLICADO = 25


def test_process_excel_multi_hoja_abre_selector():
    """
    Un libro multi-hoja con VARIAS tablas NO se carga: el cuadro de
    estado muestra las tarjetas y el contenido viaja en excel-full-store
    como dict {"herramienta": True, ...}. Nada queda en los stores de
    datos (no hay tabla elegida todavía).
    """

    resultado = appmod.process_excel(
        _contents_de(_libro_herramienta()),
        "Herramienta Financiera México.xlsm",
    )

    assert len(resultado) == 26

    # Sin datos ni análisis: no hay tabla cargada.
    assert resultado[EXCEL_DATA] is None
    assert resultado[7] is None
    assert resultado[EXAMEN_FILE_NAME] is None

    # El dict del selector vive en excel-full-store.
    herramienta = resultado[EXCEL_FULL]

    assert herramienta["herramienta"] is True
    assert herramienta["archivo"] == "Herramienta Financiera México.xlsm"

    tablas = herramienta["tablas"]

    assert len(tablas) >= 1

    for tabla in tablas:
        # Cada tabla trae su DataFrame pre-extracto (elegir NO re-lee
        # el archivo).
        assert tabla["dataframe_json"]

    # Las tarjetas viven en el cuadro de estado (file-status).
    tarjetas_texto = str(resultado[0])

    assert "tablas" in tarjetas_texto.lower()

    # El contexto conserva el libro y su dueño desde el selector: así
    # puede reconstruirse al navegar y cambiar de tabla después.
    assert resultado[RANGO_FILAS]["usuario"] == "test-user-id"
    assert resultado[RANGO_FILAS]["herramienta"] == herramienta

    # Sin barra de duplicado: nada se guardó todavía.
    assert resultado[DUPLICADO] == ""


def test_process_excel_hoja_unica_mantiene_nombre():
    """
    Un archivo NORMAL de una hoja NO entra por la rama multi-tabla: se
    analiza como siempre y su nombre no cambia.
    """

    dataframe = pd.DataFrame({
        "Ventas": [100, 200, 300, 400],
        "Region": ["Norte", "Sur", "Norte", "Sur"],
        "Fecha": pd.date_range("2024-01-01", periods=4, freq="D"),
        "Cliente": ["A", "B", "A", "B"],
    })

    buffer = io.BytesIO()
    dataframe.to_excel(buffer, index=False)

    resultado = appmod.process_excel(
        _contents_de(buffer.getvalue()),
        "ventas.xlsx",
    )

    assert resultado[EXAMEN_FILE_NAME] == "ventas.xlsx"
    assert resultado[EXCEL_FULL] is not None       # json del archivo
    assert isinstance(resultado[EXCEL_FULL], str)  # NO dict herramienta


# ================================================================
# SELECCIONAR TABLA (clic en una tarjeta)
# ================================================================

class _CtxFalso:
    """
    Sustituto de dash.callback_context para las pruebas directas del
    callback: `seleccionar_hoja` lee triggered_id (el id de patrón de
    la tarjeta disparada).
    """

    def __init__(self, indice):
        self._id = {"type": "hoja-card", "index": indice}

    @property
    def triggered_id(self):
        return self._id


def test_seleccionar_hoja_guarda_antifantasma(monkeypatch):
    """
    Sin un clic REAL (todas las n_clicks en None/0) o sin la identidad
    de una tarjeta, se levanta PreventUpdate (no destructivo), como en
    authenticate/navigate/aplicar_rango.
    """

    herramienta = {
        "herramienta": True,
        "archivo": "libro.xlsm",
        "tablas": [],
    }

    monkeypatch.setattr(
        "callbacks.upload.ctx",
        _CtxFalso(0),
    )

    with pytest.raises(PreventUpdate):
        appmod.seleccionar_hoja([None, None], herramienta)

    with pytest.raises(PreventUpdate):
        # Sin dict "herramienta" en excel-full-store: nada que elegir.
        appmod.seleccionar_hoja([1], None)

    with pytest.raises(PreventUpdate):
        # El disparo no vino de una hoja-card.
        appmod.seleccionar_hoja([1], herramienta)


def test_seleccionar_hoja_carga_la_tabla_elegida(monkeypatch):
    """
    Clic en la tarjeta 0 de la Herramienta: el analizador queda cargado
    con la tabla (excel_data/analysisVERY poblados, nombre
    "archivo — etiqueta", rango sellado al usuario).
    """

    datos = _libro_herramienta()

    resultado = appmod.process_excel(
        _contents_de(datos),
        "Herramienta Financiera México.xlsm",
    )

    herramienta = resultado[EXCEL_FULL]

    indice_formulario = next(
        indice
        for indice, tabla in enumerate(herramienta["tablas"])
        if tabla["fila_encabezado"] == 3
    )

    monkeypatch.setattr(
        "callbacks.upload.ctx",
        _CtxFalso(indice_formulario),
    )

    seleccion = appmod.seleccionar_hoja(
        [None] * indice_formulario + [1],
        herramienta,
    )

    assert len(seleccion) == 26

    # La tabla ELEGIDA queda cargada.
    assert seleccion[EXCEL_DATA] is not None
    assert seleccion[7] is not None

    nombre_esperado = (
        "Herramienta Financiera México"
    )

    # El nombre guarda el archivo y la etiqueta de la tabla.
    nombre = seleccion[EXAMEN_FILE_NAME]
    assert nombre.startswith(nombre_esperado)
    assert " — " in nombre

    # La gráfica anterior (o placeholder) se resetea igual que upload.
    assert seleccion[15] is None                  # current-figure-store

    # excel_full-store pasa a contener LA TABLA; el libro original NO
    # muere: queda en el contexto para "Cambiar de tabla".
    assert isinstance(seleccion[EXCEL_FULL], str)
    assert seleccion[RANGO_FILAS]["herramienta"] == herramienta


def test_cambiar_hoja_vuelve_al_selector_sin_subir_el_libro(monkeypatch):
    """La tabla elegida se descarta y el libro original reaparece."""

    resultado = appmod.process_excel(
        _contents_de(_libro_herramienta()),
        "Herramienta Financiera México.xlsm",
    )

    herramienta = resultado[EXCEL_FULL]

    monkeypatch.setattr("callbacks.upload.ctx", _CtxFalso(0))

    seleccion = appmod.seleccionar_hoja([1], herramienta)

    rango = seleccion[RANGO_FILAS]

    # El botón solo se muestra con la tabla cargada (file-info visible).
    from components.analyzer_state import estilo_boton_cambiar_hoja

    assert estilo_boton_cambiar_hoja(rango, {}) == {}

    regreso = appmod.cambiar_hoja(1, rango)

    assert len(regreso) == 26
    assert regreso[EXCEL_DATA] is None
    assert regreso[7] is None
    assert regreso[EXAMEN_FILE_NAME] is None
    assert regreso[EXCEL_FULL] == herramienta
    assert regreso[RANGO_FILAS]["herramienta"] == herramienta
    assert "hoja-card" in str(regreso[0])
    assert regreso[23] == {}  # Nuevo archivo sigue disponible

    # Con el selector visible (file-info oculto), el botón desaparece.
    assert estilo_boton_cambiar_hoja(
        regreso[RANGO_FILAS], {"display": "none"}
    ) == {"display": "none"}


def test_cambiar_hoja_guardas_y_archivo_normal():
    """Sin clic, sin libro o con dueño distinto no se toca el estado."""

    with pytest.raises(PreventUpdate):
        appmod.cambiar_hoja(0, None)

    with pytest.raises(PreventUpdate):
        appmod.cambiar_hoja(1, {"usuario": "test-user-id"})

    herramienta = {
        "herramienta": True,
        "archivo": "libro.xlsm",
        "tablas": [],
    }

    with pytest.raises(PreventUpdate):
        appmod.cambiar_hoja(
            1, {"usuario": "otro-usuario", "herramienta": herramienta}
        )

    # Un archivo normal no ofrece el botón aunque tenga rango.
    from components.analyzer_state import estilo_boton_cambiar_hoja

    assert estilo_boton_cambiar_hoja(
        {"usuario": "test-user-id"}, {}
    ) == {"display": "none"}


def test_layout_repinta_el_boton_al_volver_al_analizador():
    """La navegación no deja el botón oculto si hay libro conservado."""

    dataframe = pd.DataFrame({"Ventas": [1, 2, 3]})
    result = appmod.analyzer.analyze(dataframe)

    herramienta = {
        "herramienta": True,
        "archivo": "libro.xlsm",
        "tablas": [],
    }

    estado = build_upload_state(
        dataframe,
        result,
        "libro — Ventas",
        rango={
            "desde": None,
            "hasta": None,
            "filas": 3,
            "usuario": "test-user-id",
            "herramienta": herramienta,
        },
    )

    layout = appmod.analyzer_layout(estado)

    def buscar(componente):
        if getattr(componente, "id", None) == "change-sheet-button":
            return componente

        hijos = getattr(componente, "children", None)

        if isinstance(hijos, (list, tuple)):
            for hijo in hijos:
                encontrado = buscar(hijo)

                if encontrado is not None:
                    return encontrado
        elif hijos is not None:
            return buscar(hijos)

        return None

    boton = buscar(layout)

    assert boton is not None
    assert boton.style == {}


# ================================================================
# FILTROS DE DATOS (services/filtros_datos.py)
# ================================================================

@pytest.fixture
def datos_filtrables():
    return pd.DataFrame({
        "Concepto": ["Sojas", "Bloque", "Cemento", "Sojas"],
        "Tipo": ["Venta", "Venta", "Gasto", "Gasto"],
        "Monto": [1000.0, 250.0, 80.0, 40.0],
        "Fecha": pd.to_datetime([
            "2026-01-05", "2026-01-06", "2026-01-10", "2026-02-01",
        ]),
    })


def test_filtro_por_columna_y_valor(datos_filtrables):
    filtrado, detalle = aplicar_filtro(
        datos_filtrables,
        "Concepto", "Sojas",
        None, None,
    )

    assert list(filtrado["Concepto"]) == ["Sojas", "Sojas"]
    assert detalle == "Filtro: «Concepto» = Sojas"


def test_filtro_lo_caught_en_inexistente_lanza_error(datos_filtrables):
    with pytest.raises(ValueError):
        aplicar_filtro(
            datos_filtrables,
            "Administración", "X",
            None, None,
        )


def test_filtro_valor_sin_coincidencias(datos_filtrables):
    with pytest.raises(ValueError):
        aplicar_filtro(
            datos_filtrables,
            "Concepto", "no existe",
            None, None,
        )


def test_filtro_por_rango_de_fechas_inclusivo(datos_filtrables):
    filtrado, detalle = aplicar_filtro(
        datos_filtrables,
        None, None,
        "2026-01-05", "2026-01-10",
    )

    # Inclusivo en ambos extremos.
    assert len(filtrado) == 3
    assert "05/01/2026" in detalle
    assert "10/01/2026" in detalle


def test_filtro_fechas_sin_columna_de_fecha(datos_filtrables):
    solo_texto = datos_filtrables[["Concepto", "Tipo", "Monto"]]

    with pytest.raises(ValueError):
        aplicar_filtro(solo_texto, None, None, "2026-01-01", "2026-01-31")


def test_filtro_fechas_invertido_lanza(datos_filtrables):
    with pytest.raises(ValueError):
        aplicar_filtro(
            datos_filtrables, None, None,
            "2026-01-10", "2026-01-05",
        )


def test_prioridad_un_filtro(datos_filtrables):
    """
    UN filtro a la vez: con columna+valor PRESENTE el rango de fechas
    se ignora (aunque ambas entradas vengan llenas).
    """

    filtrado, detalle = aplicar_filtro(
        datos_filtrables,
        "Concepto", "Bloque",
        "2026-01-05", "2026-01-10",
    )

    assert len(filtrado) == 1
    assert "Concepto» = Bloque" in detalle


def test_sin_filtro_devuelve_todo(datos_filtrables):
    filtrado, detalle = aplicar_filtro(
        datos_filtrables, None, None, None, None,
    )

    assert filtrado.shape == datos_filtrables.shape
    assert detalle == ""
