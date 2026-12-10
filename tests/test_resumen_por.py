"""
Pruebas de "Resumen por" (services/resumen_por.py y callbacks/resumen.py,
pestaña del analizador, 2026-12-07).

Sin red ni kaleido: se invoca la lógica pura y los callbacks directos
con un contexto de petición Flask ya autenticado.
"""

import pandas as pd
import pytest
from flask import session
from types import SimpleNamespace
from unittest.mock import patch

import app as appmod
from callbacks.resumen import (
    actualizar_controles_resumen,
    generar_resumen,
    guardar_resumen_boveda,
)
from services.excel_analyzer import ExcelAnalyzer
from services.resumen_por import (
    OPCION_CONTEO,
    agregar,
    figura_resumen,
    opciones_dimension,
    opciones_medida,
)


@pytest.fixture()
def sesion_autenticada():
    ctx = appmod.app.server.test_request_context()
    ctx.push()
    session["authenticated"] = True
    session["user_id"] = "u-resumen"
    yield session
    ctx.pop()


def _datos():
    dataframe = pd.DataFrame(
        {
            "Cliente": ["A", "B", "A", "C", "B", "A", "C", "B", "A", "C", "B", "A"],
            "Monto": [10.0, 20.0, 10.0, 40.0, 20.0, 10.0, 40.0, 20.0, 10.0, 40.0, 20.0, 10.0],
            "Region": [
                "Norte", "Norte", "Sur", "Sur", "Norte", "Sur",
                "Sur", "Norte", "Norte", "Sur", "Norte", "Sur",
            ],
            "Folio": list(range(12)),
        }
    )

    return dataframe, ExcelAnalyzer().analyze(dataframe)


def test_opciones_de_dimension_y_medida():
    _, analisis = _datos()

    dimensiones = [
        opcion["value"] for opcion in opciones_dimension(analisis)
    ]
    medidas = [opcion["value"] for opcion in opciones_medida(analisis)]

    assert "Cliente" in dimensiones
    assert "Region" in dimensiones
    assert "Folio" not in dimensiones  # identificador: no se agrupa por folio

    assert "Monto" in medidas
    assert medidas[-1] == OPCION_CONTEO
    assert "Folio" not in medidas


def test_suma_por_cliente_ordenada():
    dataframe, _ = _datos()

    resultado = agregar(dataframe, "Cliente", "Monto", "suma")

    valores = {
        fila["dimension"]: fila["valor"] for fila in resultado["filas"]
    }

    assert valores == {"A": 50.0, "B": 80.0, "C": 120.0}
    assert resultado["filas"][0]["dimension"] == "C"
    assert resultado["total"] == 250.0
    assert resultado["categorias"] == 3
    assert resultado["etiqueta"] == "Total"


def test_promedio_por_cliente():
    dataframe, _ = _datos()

    resultado = agregar(dataframe, "Cliente", "Monto", "promedio")

    valores = {
        fila["dimension"]: round(fila["valor"], 2)
        for fila in resultado["filas"]
    }

    assert valores == {"A": 10.0, "B": 20.0, "C": 40.0}
    assert resultado["filas"][0]["dimension"] == "C"


def test_conteo_de_registros_sin_medida_numerica():
    dataframe, _ = _datos()

    resultado = agregar(dataframe, "Region", OPCION_CONTEO, "suma")

    valores = {
        fila["dimension"]: fila["valor"] for fila in resultado["filas"]
    }

    assert valores == {"Norte": 6.0, "Sur": 6.0}
    assert resultado["etiqueta"] == "Registros"
    assert resultado["medida_etiqueta"] == "Número de registros"


def test_agrupar_vacios_como_sin_dato():
    dataframe = pd.DataFrame(
        {
            "Cliente": ["A", None, "", "B"],
            "Monto": [10.0, 20.0, 30.0, 40.0],
        }
    )

    resultado = agregar(dataframe, "Cliente", "Monto", "suma")

    valores = {
        fila["dimension"]: fila["valor"] for fila in resultado["filas"]
    }

    assert valores["(sin dato)"] == 50.0


def test_parametros_invalidos_lanzan_valueerror():
    dataframe, _ = _datos()

    with pytest.raises(ValueError):
        agregar(dataframe, "NoExiste", "Monto", "suma")

    with pytest.raises(ValueError):
        agregar(dataframe, "Cliente", "NoExiste", "suma")


def test_tabla_se_acota_al_tope_y_conserva_el_total():
    dataframe = pd.DataFrame(
        {
            "Cliente": [f"Cliente {i}" for i in range(40)],
            "Monto": [float(i + 1) for i in range(40)],
        }
    )

    resultado = agregar(dataframe, "Cliente", "Monto", "suma")

    assert len(resultado["filas"]) == 15
    assert resultado["categorias"] == 40
    assert resultado["total"] == sum(range(1, 41))


def test_figura_del_resumen():
    dataframe, _ = _datos()

    resultado = agregar(dataframe, "Cliente", "Monto", "suma")
    figura = figura_resumen(resultado)

    assert figura is not None
    assert "por Cliente" in figura.layout.title.text


def test_callback_actualiza_controles_y_limpia(
    sesion_autenticada,
):
    _, analisis = _datos()

    salidas = actualizar_controles_resumen(analisis)

    assert len(salidas) == 9
    assert any(
        opcion["value"] == "Cliente" for opcion in salidas[0]
    )
    assert any(
        opcion["value"] == "Monto" for opcion in salidas[1]
    )
    # El resultado anterior se limpia (valores y figura).
    assert salidas[2] is None
    assert salidas[3] is None
    assert salidas[4] == []
    assert salidas[5] == {}
    assert salidas[6] == {"display": "none"}
    assert salidas[8] is None


def test_callback_genera_tabla_figura_y_payload(
    sesion_autenticada,
):
    dataframe, analisis = _datos()

    salidas = generar_resumen(
        1,
        "Cliente",
        "Monto",
        "suma",
        dataframe.to_json(date_format="iso", orient="split"),
        analisis,
        "ventas.xlsx",
    )

    assert len(salidas) == 6

    mensaje, tabla, figura, estilo, boton, payload = salidas

    assert "Total de Monto por «Cliente»" in str(mensaje)
    assert tabla is not None
    assert figura is not None
    assert estilo == {"width": "100%", "height": "420px"}
    assert boton == {}

    assert payload["archivo"] == "ventas.xlsx"
    assert payload["figura"]
    assert payload["params"]["columna"] == "Cliente"
    assert payload["params"]["descripcion"] == "Total de Monto por Cliente"


def test_callback_sin_archivo_solo_avisa(sesion_autenticada):
    salidas = generar_resumen(
        1,
        "Cliente",
        "Monto",
        "suma",
        None,
        None,
        None,
    )

    assert "carga un archivo" in str(salidas[0])
    # El resto no se destruye.
    assert len(salidas) == 6


def test_guardar_en_boveda_reutiliza_el_guardado(
    sesion_autenticada,
    monkeypatch,
):
    llamada = {}

    def falso_guardado(figura, params, archivo, user_id, confirmado):
        llamada.update(
            figura=figura,
            params=params,
            archivo=archivo,
            user_id=user_id,
            confirmado=confirmado,
        )
        return {"display": "none"}, "guardado"

    monkeypatch.setattr(
        "callbacks.resumen._guardar_grafica_puro",
        falso_guardado,
    )

    datos = {
        "figura": {"data": [], "layout": {}},
        "params": {"descripcion": "Total por Cliente"},
        "archivo": "ventas.xlsx",
    }

    with patch(
        "callbacks.resumen.ctx",
        SimpleNamespace(triggered_id="resumen-guardar-confirmar"),
    ):
        salidas = guardar_resumen_boveda(1, 1, datos)

    assert salidas == ({"display": "none"}, "guardado")
    assert llamada["confirmado"] is True
    assert llamada["user_id"] == "u-resumen"
    assert llamada["archivo"] == "ventas.xlsx"
