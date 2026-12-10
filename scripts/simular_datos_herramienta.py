"""
Simulador de datos para probar la app con la "Herramienta Financiera
México" (2026-12-07).

La herramienta original es un libro .xlsm lleno de fórmulas (19,370
celdas) y sin capturas: pandas lee Excel con `data_only=True`, así que
la app solo ve los valores cacheados de esas fórmulas. Rellenar las
celdas de captura no actualizaría nada para la app y guardar con
openpyxl perdería los valores cacheados, los slicers y el formato
condicional.

Por eso este script NO toca el original: genera libros NUEVOS con
valores literales que reproducen la misma estructura que detecta
services/hoja_herramienta.py (mismas hojas, títulos de sección,
encabezados y bloques de tabla), con datos de negocio coherentes entre
sí (los totales de clientes, ventas y gastos cuadran).

Uso:

    .\\venv\\Scripts\\python.exe scripts\\simular_datos_herramienta.py
    .\\venv\\Scripts\\python.exe scripts\\simular_datos_herramienta.py --semilla 7
    .\\venv\\Scripts\\python.exe scripts\\simular_datos_herramienta.py --variante problemas

Salidas (por defecto en samples/):

    herramienta_simulada_realista.xlsx  -> flujo feliz, calidad en verde
    herramienta_simulada_problemas.xlsx -> suciedad deliberada para la
                                           pestaña "Calidad"

El script se AUTOVERIFICA: al terminar corre `detectar_tablas()` sobre
lo generado y exige las mismas 9 tarjetas que ofrece el libro real. Si
la estructura deja de coincidir, falla en vez de dejar archivos que la
app ya no sabría leer.
"""

from __future__ import annotations

import argparse
import random
import sys
from pathlib import Path
from statistics import quantiles

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

RAIZ = Path(__file__).resolve().parents[1]

# Permite importar los servicios de la app al ejecutar el script desde
# cualquier carpeta.
if str(RAIZ) not in sys.path:
    sys.path.insert(0, str(RAIZ))

def _libro_original():
    """
    Localiza el .xlsm real. En Windows el nombre del archivo puede venir
    con el acento descompuesto (e + U+0301), así que no se compara por
    cadena: se busca por patrón y se devuelve lo que exista de verdad.
    """

    try:
        for candidato in RAIZ.glob("Herramienta*.xlsm"):
            return candidato.resolve()
    except OSError:
        pass

    return None

SALIDA_POR_DEFECTO = RAIZ / "samples"

ANIO = 2023

MESES = [
    "Enero",
    "Febrero",
    "Marzo",
    "Abril",
    "Mayo",
    "Junio",
    "Julio",
    "Agosto",
    "Septiembre",
    "Octubre",
    "Noviembre",
    "Diciembre",
]

MESES_MAYUS = [mes.upper() for mes in MESES]

# Estacionalidad suave de un año en crecimiento: diciembre cierra
# fuerte y enero arranca flojo, sin saltos que la pestaña "Calidad"
# marque como atípicos en la variante limpia.
FACTORES_MES = [
    0.88,
    0.90,
    0.93,
    0.96,
    1.00,
    1.03,
    1.05,
    1.04,
    1.06,
    1.09,
    1.11,
    1.14,
]

INGRESO_ANUAL_OBJETIVO = 6_480_000.0

CATEGORIAS_GASTO = [
    "G Fijos",
    "G Variables",
    "Administrativos",
    "Ventas",
    "Costos",
    "Fiscal",
    "Otros",
    "Publicidad",
    "Nómina",
]

# Participación de cada gasto sobre el ingreso del mes. "Costos" se
# reemplaza por el costo de producción real de Ventas (coherencia).
PESOS_GASTO = {
    "G Fijos": 0.030,
    "G Variables": 0.030,
    "Administrativos": 0.060,
    "Ventas": 0.040,
    "Costos": 0.520,
    "Fiscal": 0.015,
    "Otros": 0.005,
    "Publicidad": 0.020,
    "Nómina": 0.110,
}

AREAS = [
    "Ventas",
    "Marketing",
    "Producción",
    "Logística",
    "Compras",
    "Administración",
    "Finanzas",
    "Recursos Humanos",
    "Tecnología",
    "Servicio al Cliente",
    "Almacén",
    "Dirección",
]

PESOS_AREA = [
    0.30,
    0.12,
    0.18,
    0.08,
    0.06,
    0.05,
    0.04,
    0.04,
    0.04,
    0.04,
    0.03,
    0.02,
]

PAQUETERIAS = [
    "DHL",
    "FedEx",
    "Estafeta",
    "Paquetexpress",
    "UPS",
    "Envíos Locales",
]

PREFIJOS_CLIENTE = [
    "Comercializadora",
    "Grupo",
    "Distribuidora",
    "Industrias",
    "Servicios",
    "Constructora",
    "Logística",
    "Alimentos",
    "Textiles",
    "Tecnología",
]

SUFIJOS_CLIENTE = [
    "del Norte",
    "del Bajío",
    "Azteca",
    "del Valle",
    "Nacional",
    "del Pacífico",
    "Metropolitana",
    "del Golfo",
    "de Monterrey",
    "de Guadalajara",
    "del Centro",
    "de Puebla",
    "del Sureste",
    "de Occidente",
    "del Noreste",
    "de Querétaro",
    "del Desierto",
    "de la Frontera",
    "del Caribe",
    "de Tijuana",
]

# Nombres ficticios: 10 prefijos x 20 sufijos = 200 clientes únicos.
NOMBRES_CLIENTE = [
    f"{prefijo} {sufijo}"
    for prefijo in PREFIJOS_CLIENTE
    for sufijo in SUFIJOS_CLIENTE
]

ETIQUETAS_ESPERADAS = [
    "Inversión Anual",
    "Ventas Anuales",
    "Presupuesto De Envíos",
    "Total Ingresado",
    "Resultados Por Áreas (Ingresos)",
    "Resultados Por Áreas (Gastos)",
    "Resultados De La Utilidad",
    "Montos De Facturación Y Pagos De Impuestos",
    "Montos Por Cuentas",
]

# ---------------------------------------------------------------
# Formatos de celda
# ---------------------------------------------------------------

CENT = "#,##0.00"
PCT = "0.0%"
ENT = "#,##0"

RELLENO_CABECERA = PatternFill("solid", fgColor="B00020")

FUENTE_CABECERA = Font(bold=True, color="FFFFFF")

FUENTE_TITULO = Font(bold=True, size=12, color="B00020")

ALINEACION_CABECERA = Alignment(
    horizontal="center",
    vertical="center",
    wrap_text=True,
)


# ---------------------------------------------------------------
# Utilidades numéricas
# ---------------------------------------------------------------


def _r2(valor) -> float:
    """Redondeo a centavos (dinero)."""

    return round(float(valor), 2)


def _suma(valores) -> float:
    """Suma tolerante a vacíos (la variante sucia deja huecos)."""

    return _r2(sum(valor for valor in valores if valor is not None))


def _repartir(total, pesos, rng=None, ruido=0.0):
    """
    Reparte `total` entre los `pesos` y devuelve una lista que suma
    EXACTO `total` (el último valor absorbe el redondeo).
    """

    if rng is not None and ruido:
        pesos = [
            max(0.0, peso * (1.0 + rng.gauss(0.0, ruido)))
            for peso in pesos
        ]

    suma = sum(pesos) or 1.0

    valores = [round(total * (peso / suma), 2) for peso in pesos]

    valores[-1] = round(total - sum(valores[:-1]), 2)

    return valores


def _clamp(valor, minimo, maximo):
    return max(minimo, min(maximo, valor))


# ---------------------------------------------------------------
# Construcción de los datos (pura, sin Excel)
# ---------------------------------------------------------------


def _serie_ingresos(rng):
    """Ingreso mensual con estacionalidad; suma el objetivo anual."""

    ajuste = 12.0 / sum(FACTORES_MES)

    serie = []

    for factor in FACTORES_MES:
        base = (INGRESO_ANUAL_OBJETIVO / 12.0) * factor * ajuste

        serie.append(_r2(base * (1.0 + rng.gauss(0.0, 0.015))))

    return serie


def _ventas_mensuales(ingresos, rng):
    """
    Una fila por mes con las MISMA métricas que "Ventas Anuales":

        # de Ventas, Ingreso, IngresoxVenta, Anticipo, Costo Prod,
        CostoxVenta, Monto Pdte, Costo Envío, CostEnvxVent, Facturas,
        Ganancia, GanancxVenta, Margen
    """

    filas = []

    for ingreso in ingresos:

        ticket = _clamp(rng.gauss(4500.0, 550.0), 2200.0, 7000.0)

        unidades = max(1, int(round(ingreso / ticket)))

        ingreso_por_venta = ingreso / unidades

        anticipo = ingreso * 0.12

        costo_prod = ingreso * _clamp(rng.gauss(0.555, 0.012), 0.50, 0.62)

        costo_por_venta = costo_prod / unidades

        monto_pdte = ingreso * _clamp(rng.gauss(0.22, 0.02), 0.12, 0.34)

        costo_envio = ingreso * _clamp(rng.gauss(0.040, 0.004), 0.02, 0.07)

        envio_por_venta = costo_envio / unidades

        facturas = max(0, int(round(unidades * _clamp(rng.gauss(0.86, 0.05), 0.6, 1.0))))

        ganancia = ingreso - costo_prod - costo_envio

        ganancia_por_venta = ganancia / unidades

        margen = ganancia / ingreso

        filas.append({
            "unidades": unidades,
            "ingreso": _r2(ingreso),
            "ingreso_por_venta": _r2(ingreso_por_venta),
            "anticipo": _r2(anticipo),
            "costo_prod": _r2(costo_prod),
            "costo_por_venta": _r2(costo_por_venta),
            "monto_pdte": _r2(monto_pdte),
            "costo_envio": _r2(costo_envio),
            "envio_por_venta": _r2(envio_por_venta),
            "facturas": facturas,
            "ganancia": _r2(ganancia),
            "ganancia_por_venta": _r2(ganancia_por_venta),
            "margen": round(margen, 4),
        })

    return filas


def _gastos_mensuales(ingresos, costo_prod, rng):
    """
    Gasto por categoría y mes. "Costos" toma el costo de producción de
    Ventas para que las dos tablas cuenten la misma historia.
    """

    gastos = {categoria: [] for categoria in CATEGORIAS_GASTO}

    for mes, ingreso in enumerate(ingresos):

        for categoria in CATEGORIAS_GASTO:

            if categoria == "Costos":
                gastos[categoria].append(_r2(costo_prod[mes]))
                continue

            base = ingreso * PESOS_GASTO[categoria]

            gastos[categoria].append(
                _r2(base * (1.0 + rng.gauss(0.0, 0.03)))
            )

    return gastos


def _gasto_total(gastos):
    return [
        _r2(sum(gastos[categoria][mes] for categoria in CATEGORIAS_GASTO))
        for mes in range(12)
    ]


def _clientes(ingreso_anual, rng):
    """
    Base de clientes con concentración suave (lognormal): el top pesa,
    pero sin colas que disparen falsos atípicos en la variante limpia.
    """

    # Distribución ACOTADA (triangular): concentración leve sin cola
    # larga. Con una lognormal, el 1.5 IQR marca clientes grandes como
    # "atípicos" y la variante limpia dejaría de estarlo.
    pesos = [
        rng.triangular(0.72, 1.28, 0.96) for _ in NOMBRES_CLIENTE
    ]

    ventas = _repartir(ingreso_anual, pesos)

    clientes = []
    acumulado = 0.0

    for indice, (nombre, venta) in enumerate(zip(NOMBRES_CLIENTE, ventas)):

        ticket = _clamp(rng.gauss(6500.0, 1100.0), 2500.0, 14000.0)

        cantidad = max(1, int(round(venta / ticket)))

        cobranza = _clamp(rng.gauss(0.88, 0.045), 0.72, 1.0)
        ingresado = _r2(venta * cobranza)

        acumulado = _r2(acumulado + venta)

        clientes.append({
            "numero": indice + 1,
            "nombre": nombre,
            "ventas": _r2(venta),
            "acumulado": acumulado,
            "ingresado": ingresado,
            "cobranza": round(ingresado / venta, 4) if venta else 0.0,
            "saldo": _r2(venta - ingresado),
            "ticket": _r2(venta / cantidad),
            "verificacion": None,
        })

    _acotar_derivados(clientes)

    return clientes


def _rango_tipico(valores):
    """Límites de 1.5 IQR (la MISMA regla de la pestaña Calidad)."""

    ordenados = sorted(valores)

    if len(ordenados) < 8:
        return min(ordenados), max(ordenados)

    q1, _, q3 = quantiles(ordenados, n=4, method="inclusive")

    iqr = q3 - q1

    return q1 - 1.5 * iqr, q3 + 1.5 * iqr


def _acotar_derivados(clientes):
    """
    "Saldo Pdte." y "Ticket Promed" son razón/producto de otras
    columnas: por el redondeo, unos pocos clientes caen fuera del 1.5
    IQR y la variante LIMPIA mostraría "valores atípicos" sin que haya
    nada raro. Se acotan al rango típico (siempre dentro de lo
    plausible) y se recalcula el cobro, para que el archivo limpio
    quede impecable de verdad.

    Se repite unas cuantas veces: al recortar la cola, los cuantiles se
    mueven y el borde se recalcula; con un margen hacia dentro, el
    chequeo de la app (que vuelve a calcular el IQR) ya no marca nada.
    """

    for _ in range(5):

        hubo_cambios = False

        for clave in ("saldo", "ticket"):

            valores = [cliente[clave] for cliente in clientes]

            bajo, alto = _rango_tipico(valores)

            margen = (alto - bajo) * 0.05

            bajo, alto = bajo + margen, alto - margen

            for cliente in clientes:

                if bajo <= cliente[clave] <= alto:
                    continue

                cliente[clave] = _r2(
                    min(max(cliente[clave], bajo), alto)
                )

                if clave == "saldo":

                    cliente["ingresado"] = _r2(
                        cliente["ventas"] - cliente[clave]
                    )

                    cliente["cobranza"] = round(
                        cliente["ingresado"] / cliente["ventas"], 4
                    ) if cliente["ventas"] else 0.0

                hubo_cambios = True

        if not hubo_cambios:
            break


def _matriz_areas(totales_mes, rng):
    """Reparte cada mes entre las áreas y agrega la columna Total."""

    matriz = [[] for _ in AREAS]

    for total in totales_mes:

        valores = _repartir(total, PESOS_AREA, rng, ruido=0.07)

        for indice, valor in enumerate(valores):
            matriz[indice].append(valor)

    filas = [
        fila + [_r2(sum(fila))]
        for fila in matriz
    ]

    return filas


def _edora(ingresos, gastos, gasto_total, rng):
    """
    Estado de resultados mensual: saldo inicial -> ingresos cobrados ->
    egresos por categoría -> flujo. El saldo inicial del mes siguiente
    es el final estimado del anterior.
    """

    saldo = 1_250_000.0

    utilidad = []
    facturacion = []
    cuentas = {
        "Tarjeta 1": {"Ingreso": [], "Egreso": []},
        "Tarjeta 2": {"Ingreso": [], "Egreso": []},
        "Tarjeta 3": {"Ingreso": [], "Egreso": []},
        "Efectivo": {"Ingreso": [], "Egreso": []},
    }

    pesos_ingreso_cuentas = [0.45, 0.25, 0.18, 0.12]
    pesos_egreso_cuentas = [0.40, 0.30, 0.20, 0.10]

    for mes in range(12):

        ventas_pagadas = _r2(ingresos[mes] * 0.80)

        abonos = _r2(ingresos[mes] * 0.15)

        extras = _r2(max(0.0, ingresos[mes] * rng.gauss(0.01, 0.004)))

        total_ingresos = _r2(ventas_pagadas + abonos + extras)

        administrativos = _r2(
            gastos["G Fijos"][mes]
            + gastos["G Variables"][mes]
            + gastos["Administrativos"][mes]
            + gastos["Nómina"][mes]
        )

        ventas_egreso = _r2(
            gastos["Ventas"][mes] + gastos["Publicidad"][mes]
        )

        total_egresos = _r2(gasto_total[mes])

        flujo = _r2(total_ingresos - total_egresos)

        final_estimado = _r2(saldo + flujo)

        utilidad.append({
            "saldo_inicial": _r2(saldo),
            "ventas_pagadas": ventas_pagadas,
            "abonos": abonos,
            "extras": extras,
            "total_ingresos": total_ingresos,
            "monto_esperado": _r2(saldo + total_ingresos),
            "pdte_acumulado": total_egresos,
            "final_estimado": final_estimado,
            "administrativos": administrativos,
            "ventas_egreso": ventas_egreso,
            "costos": _r2(gastos["Costos"][mes]),
            "fiscal": _r2(gastos["Fiscal"][mes]),
            "otros": _r2(gastos["Otros"][mes]),
            "total_egresos": total_egresos,
            "flujo": flujo,
            "burn": round(total_egresos / total_ingresos, 4),
        })

        saldo = final_estimado

        emitidos = _r2(ingresos[mes] * 0.92)

        gastados = _r2(total_egresos * 0.85)

        facturacion.append({
            "emitidos": emitidos,
            "gastados": gastados,
            "total": _r2(emitidos - gastados),
        })

        reparto_ingreso = _repartir(
            total_ingresos, pesos_ingreso_cuentas, rng, ruido=0.04
        )

        reparto_egreso = _repartir(
            total_egresos, pesos_egreso_cuentas, rng, ruido=0.04
        )

        for indice, nombre in enumerate(cuentas):
            cuentas[nombre]["Ingreso"].append(reparto_ingreso[indice])
            cuentas[nombre]["Egreso"].append(reparto_egreso[indice])

    return {
        "utilidad": utilidad,
        "facturacion": facturacion,
        "cuentas": cuentas,
    }


def construir_datos(rng) -> dict:
    """Todo el contenido simulado, coherente entre tablas."""

    ingresos = _serie_ingresos(rng)

    ventas = _ventas_mensuales(ingresos, rng)

    costo_prod = [fila["costo_prod"] for fila in ventas]

    gastos = _gastos_mensuales(ingresos, costo_prod, rng)

    gasto_total = _gasto_total(gastos)

    clientes = _clientes(sum(ingresos), rng)

    areas_ingreso = _matriz_areas(ingresos, rng)

    areas_gasto = _matriz_areas(gasto_total, rng)

    estados = _edora(ingresos, gastos, gasto_total, rng)

    envios = []

    for paqueteria in PAQUETERIAS:

        invertido = _r2(rng.uniform(18_000, 60_000))

        gastado = _r2(invertido * rng.uniform(0.55, 0.96))

        envios.append({
            "paqueteria": paqueteria,
            "invertido": invertido,
            "gastado": gastado,
            "disponible": _r2(invertido - gastado),
        })

    return {
        "ingresos": ingresos,
        "ventas": ventas,
        "gastos": gastos,
        "gasto_total": gasto_total,
        "clientes": clientes,
        "areas_ingreso": areas_ingreso,
        "areas_gasto": areas_gasto,
        "areas_ingreso_nombres": list(AREAS),
        "areas_gasto_nombres": list(AREAS),
        "estados": estados,
        "envios": envios,
    }


# ---------------------------------------------------------------
# Suciedad deliberada para la variante "problemas"
# ---------------------------------------------------------------


def ensuciar(datos, rng):
    """
    Aplica los problemas que la pestaña "Calidad" debe señalar. Todo se
    hace sobre las estructuras en memoria: nunca sobre el Excel del
    usuario.
    """

    clientes = datos["clientes"]

    # El detector solo recorre 200 filas de datos por tabla
    # (HORIZONTE_DATOS): se recorta la base para que las duplicadas
    # quepan dentro del horizonte y se cuenten como duplicados.
    del clientes[188:]

    # Clientes sin nombre (completitud de una columna de texto).
    for indice in range(20, 40):
        clientes[indice]["nombre"] = None

    # Cobros sin registrar.
    for indice in range(60, 85):
        clientes[indice]["ingresado"] = None
        clientes[indice]["cobranza"] = None
        clientes[indice]["saldo"] = None

    # Saldos negativos: se cobró más de lo vendido.
    for indice in range(120, 124):
        clientes[indice]["ingresado"] = _r2(
            clientes[indice]["ventas"] * 1.15
        )
        clientes[indice]["cobranza"] = 1.15
        clientes[indice]["saldo"] = _r2(
            clientes[indice]["ventas"] - clientes[indice]["ingresado"]
        )

    # Ventas diez veces mayores: atípicos claros.
    for indice in (5, 44, 150):
        clientes[indice]["ventas"] = _r2(clientes[indice]["ventas"] * 10)

    # Columna de verificación a medio llenar.
    for indice, cliente in enumerate(clientes):
        cliente["verificacion"] = (
            "Revisar" if indice % 7 == 0 else "OK"
        ) if indice % 2 == 0 else None

    # Categorías inconsistentes: la misma área escrita de dos formas en
    # la MISMA columna ("Ventas"/"ventas", "Marketing"/"marketing").
    datos["areas_ingreso_nombres"][-1] = "marketing"

    datos["areas_gasto_nombres"][-1] = "ventas"

    # Agosto sin capturar en gastos por área: la columna queda vacía y
    # el chequeo de "plantilla sin capturas" la señala.
    for fila in datos["areas_gasto"]:
        fila[7] = None

    # Ventas de dos meses en cero (plantilla sin capturas).
    for mes in (8, 9):
        fila = datos["ventas"][mes]
        for clave in fila:
            if clave != "facturas":
                fila[clave] = 0.0
        fila["facturas"] = 0

    # Categoría de gasto constante en cero: el chequeo de "plantilla sin
    # capturas" solo dispara cuando la columna ENTERA vale cero.
    datos["gastos"]["Otros"] = [0.0] * 12

    # Un flujo mensual negativo.
    datos["estados"]["utilidad"][6]["flujo"] = -18_450.30

    # Al FINAL: filas duplicadas completas. Si se duplican antes de
    # llenar "Verificación", las copias dejan de ser idénticas y el
    # chequeo de duplicados no las cuenta.
    for indice in range(12):
        clientes.append(dict(clientes[indice]))

    return datos


# ---------------------------------------------------------------
# Escritura del libro
# ---------------------------------------------------------------


def _nueva_hoja(libro, nombre, primera=False):
    hoja = libro.active if primera else libro.create_sheet(nombre)

    hoja.title = nombre
    hoja.sheet_view.showGridLines = False

    return hoja


def _titulo(hoja, fila, columna, texto):
    celda = hoja.cell(row=fila, column=columna, value=texto)
    celda.font = FUENTE_TITULO


def _tabla(hoja, fila, columna, etiquetas, filas, formatos=None):
    """
    Escribe encabezado (estilo de marca) + filas desde `fila`/`columna`
    (1-based). `formatos` es una lista alineada con las columnas.
    """

    for indice, etiqueta in enumerate(etiquetas):

        celda = hoja.cell(row=fila, column=columna + indice, value=etiqueta)

        celda.font = FUENTE_CABECERA
        celda.fill = RELLENO_CABECERA
        celda.alignment = ALINEACION_CABECERA

    for desplazamiento, valores in enumerate(filas, start=1):

        # Fila en blanco (separador de secciones de la herramienta).
        if valores is None:
            continue

        # Fila de un solo rótulo ("Ingresos", "Tarjeta 2"...).
        if isinstance(valores, str):
            valores = [valores]

        for indice, valor in enumerate(valores):

            celda = hoja.cell(
                row=fila + desplazamiento,
                column=columna + indice,
                value=valor,
            )

            if formatos and indice < len(formatos) and formatos[indice]:
                celda.number_format = formatos[indice]

    # Anchos legibles: la primera columna suele ser la etiqueta.
    for indice in range(len(etiquetas)):

        letra = get_column_letter(columna + indice)

        ancho = 30 if indice == 0 else 15

        hoja.column_dimensions[letra].width = max(
            hoja.column_dimensions[letra].width or 0,
            ancho,
        )


def _hoja_menu(libro):
    hoja = _nueva_hoja(libro, "MENU", primera=True)

    hoja["B2"] = "DISRUPTIVXS!"
    hoja["B2"].font = Font(bold=True, size=18, color="B00020")

    hoja["B4"] = "SIMULACIÓN DE DATOS PARA PRUEBAS"
    hoja["B4"].font = Font(bold=True, size=13)

    hoja["B6"] = (
        "Este libro NO es la herramienta original: es una réplica con "
        "valores literales para probar CA&LI Analyzer."
    )

    hoja["B8"] = "Súbelo en la app y elige cualquiera de las 9 tablas."


def _hoja_gastos(libro, datos):
    hoja = _nueva_hoja(libro, "GAST")

    hoja["B14"] = "Año"
    hoja["B14"].font = Font(bold=True)
    _titulo(hoja, 14, 3, "INVERSIÓN ANUAL")

    etiquetas = [ANIO, "Mes", "#"] + CATEGORIAS_GASTO + ["Total"]

    filas = []

    for mes, nombre in enumerate(MESES):

        fila = [None, nombre, mes + 1]

        fila += [datos["gastos"][categoria][mes] for categoria in CATEGORIAS_GASTO]

        fila.append(_r2(sum(fila[3:])))

        filas.append(fila)

    totales = [
        _r2(sum(datos["gastos"][categoria])) for categoria in CATEGORIAS_GASTO
    ]

    filas.append([None, "Total", None] + totales + [_r2(sum(totales))])

    _tabla(
        hoja,
        15,
        4,
        etiquetas,
        filas,
        [None, None, "0"] + [CENT] * len(CATEGORIAS_GASTO) + [CENT],
    )


def _hoja_ventas(libro, datos):
    hoja = _nueva_hoja(libro, "VENT")

    hoja["B14"] = "Año"
    hoja["B14"].font = Font(bold=True)
    _titulo(hoja, 14, 3, "VENTAS ANUALES")

    etiquetas = [
        ANIO,
        "Mes",
        "#",
        "# de Ventas",
        "Ingreso",
        "IngresoxVenta",
        "Anticipo",
        "Costo Prod",
        "CostoxVenta",
        "Monto Pdte",
        "Costo Envío",
        "CostEnvxVent",
        "Facturas",
        "Ganancia",
        "GanancxVenta",
        "Margen",
    ]

    filas = []

    for mes, nombre in enumerate(MESES):

        venta = datos["ventas"][mes]

        filas.append([
            None,
            nombre,
            mes + 1,
            venta["unidades"],
            venta["ingreso"],
            venta["ingreso_por_venta"],
            venta["anticipo"],
            venta["costo_prod"],
            venta["costo_por_venta"],
            venta["monto_pdte"],
            venta["costo_envio"],
            venta["envio_por_venta"],
            venta["facturas"],
            venta["ganancia"],
            venta["ganancia_por_venta"],
            venta["margen"],
        ])

    unidades = sum(fila["unidades"] for fila in datos["ventas"])
    ingreso = _r2(sum(fila["ingreso"] for fila in datos["ventas"]))
    costo = _r2(sum(fila["costo_prod"] for fila in datos["ventas"]))
    envio = _r2(sum(fila["costo_envio"] for fila in datos["ventas"]))
    ganancia = _r2(sum(fila["ganancia"] for fila in datos["ventas"]))
    facturas = sum(fila["facturas"] for fila in datos["ventas"])

    filas.append([
        None,
        "Total",
        None,
        unidades,
        ingreso,
        _r2(ingreso / unidades),
        _r2(sum(fila["anticipo"] for fila in datos["ventas"])),
        costo,
        _r2(costo / unidades),
        _r2(sum(fila["monto_pdte"] for fila in datos["ventas"])),
        envio,
        _r2(envio / unidades),
        facturas,
        ganancia,
        _r2(ganancia / unidades),
        round(ganancia / ingreso, 4),
    ])

    _tabla(
        hoja,
        15,
        11,
        etiquetas,
        filas,
        [None, None, "0", "0", CENT, CENT, CENT, CENT, CENT, CENT, CENT, CENT, "0", CENT, CENT, PCT],
    )


def _hoja_envios(libro, datos):
    hoja = _nueva_hoja(libro, "ENVI")

    _titulo(hoja, 7, 7, "PRESUPUESTO DE ENVÍOS")

    filas = [
        [envio["paqueteria"], envio["invertido"], envio["gastado"], envio["disponible"]]
        for envio in datos["envios"]
    ]

    filas.append([
        "Total",
        _r2(sum(fila[1] for fila in filas)),
        _r2(sum(fila[2] for fila in filas)),
        _r2(sum(fila[3] for fila in filas)),
    ])

    _tabla(hoja, 8, 7, ["Paquetería", "Invertido", "Gastado", "Disponible"], filas, [None, CENT, CENT, CENT])


def _hoja_saldos(libro, datos):
    hoja = _nueva_hoja(libro, "SALD")

    _titulo(hoja, 5, 4, "TOTAL INGRESADO")

    etiquetas = [
        "0",
        "Cliente",
        "Ventas",
        "Acumulado",
        "Ingresado",
        "% Cobranza",
        "Saldo Pdte.",
        "Ticket Promed",
        "Verificación",
    ]

    filas = []

    for cliente in datos["clientes"]:

        filas.append([
            cliente["numero"],
            cliente["nombre"],
            cliente["ventas"],
            cliente["acumulado"],
            cliente["ingresado"],
            cliente["cobranza"],
            cliente["saldo"],
            cliente["ticket"],
            cliente["verificacion"],
        ])

    _tabla(hoja, 11, 4, etiquetas, filas, ["0", None, CENT, CENT, CENT, PCT, CENT, CENT, None])

    hoja.column_dimensions["E"].width = 36


def _hoja_resultados(libro, datos):
    hoja = _nueva_hoja(libro, "RESU")

    hoja["C4"] = "INGRESOS Y GASTOS POR ÁREA"
    hoja["C4"].font = Font(bold=True, size=13)

    etiquetas = ["ÁREA"] + MESES_MAYUS + ["Total"]

    formatos = [None] + [CENT] * 12 + [CENT]

    _titulo(hoja, 8, 3, "RESULTADOS POR ÁREAS (INGRESOS)")

    filas = []

    for nombre, fila in zip(datos["areas_ingreso_nombres"], datos["areas_ingreso"]):
        filas.append([nombre] + fila)

    total_ingreso = [
        _suma(
            datos["areas_ingreso"][indice][mes]
            for indice in range(len(AREAS))
        )
        for mes in range(12)
    ]

    filas.append(["Total"] + total_ingreso + [_suma(total_ingreso)])

    _tabla(hoja, 9, 3, etiquetas, filas, formatos)

    _titulo(hoja, 24, 3, "RESULTADOS POR ÁREAS (GASTOS)")

    filas = []

    for nombre, fila in zip(datos["areas_gasto_nombres"], datos["areas_gasto"]):
        filas.append([nombre] + fila)

    total_gasto = [
        _suma(
            datos["areas_gasto"][indice][mes]
            for indice in range(len(AREAS))
        )
        for mes in range(12)
    ]

    filas.append(["Total"] + total_gasto + [_suma(total_gasto)])

    _tabla(hoja, 25, 3, etiquetas, filas, formatos)


def _hoja_estados(libro, datos):
    hoja = _nueva_hoja(libro, "EDOR")

    hoja["C4"] = "SITUACIÓN FINANCIERA DE LA EMPRESA"
    hoja["C4"].font = Font(bold=True, size=13)

    etiquetas = ["CONCEPTO"] + MESES_MAYUS + ["Total"]

    formatos = [None] + [CENT] * 12 + [CENT]

    utilidad = datos["estados"]["utilidad"]

    def fila_concepto(etiqueta, clave):
        valores = [estado[clave] for estado in utilidad]
        return [etiqueta] + valores + [_r2(sum(valores))]

    _titulo(hoja, 8, 3, "RESULTADOS DE LA UTILIDAD")

    filas = [
        fila_concepto("Saldo inicial", "saldo_inicial"),
        None,
        ["Ingresos"],
        fila_concepto("Ventas Pagadas", "ventas_pagadas"),
        fila_concepto("Abonos Pdtes.", "abonos"),
        fila_concepto("Pagos Extras", "extras"),
        fila_concepto("Total Ingresos", "total_ingresos"),
        None,
        fila_concepto("Monto Esperado", "monto_esperado"),
        fila_concepto("Pdte. Acumulado", "pdte_acumulado"),
        fila_concepto("Final Estimado", "final_estimado"),
        None,
        ["Egresos"],
        fila_concepto("Administrativos", "administrativos"),
        fila_concepto("Ventas", "ventas_egreso"),
        fila_concepto("Costos", "costos"),
        fila_concepto("Fiscal", "fiscal"),
        fila_concepto("Otros", "otros"),
        fila_concepto("Total Egresos", "total_egresos"),
        None,
        ["Flujo"],
        fila_concepto("Flujo del mes", "flujo"),
        fila_concepto("Burn Rate Tend", "burn"),
    ]

    _tabla(hoja, 9, 3, etiquetas, filas, formatos)

    _titulo(hoja, 51, 3, "MONTOS DE FACTURACIÓN Y PAGOS DE IMPUESTOS")

    facturacion = datos["estados"]["facturacion"]

    filas = [
        ["Emitidos"] + [fila["emitidos"] for fila in facturacion] + [_r2(sum(fila["emitidos"] for fila in facturacion))],
        None,
        ["Gastados"] + [fila["gastados"] for fila in facturacion] + [_r2(sum(fila["gastados"] for fila in facturacion))],
        None,
        ["Total"] + [fila["total"] for fila in facturacion] + [_r2(sum(fila["total"] for fila in facturacion))],
    ]

    _tabla(hoja, 52, 3, etiquetas, filas, formatos)

    _titulo(hoja, 67, 3, "MONTOS POR CUENTAS")

    cuentas = datos["estados"]["cuentas"]

    filas = []

    for nombre, movimientos in cuentas.items():

        filas.append([nombre])
        filas.append(["Ingreso"] + movimientos["Ingreso"] + [_r2(sum(movimientos["Ingreso"]))])
        filas.append(["Egreso"] + movimientos["Egreso"] + [_r2(sum(movimientos["Egreso"]))])
        filas.append(
            ["Subtotal"]
            + [
                _r2(movimientos["Ingreso"][mes] - movimientos["Egreso"][mes])
                for mes in range(12)
            ]
            + [
                _r2(
                    sum(movimientos["Ingreso"])
                    - sum(movimientos["Egreso"])
                )
            ]
        )

    total_mes = [
        _r2(sum(cuentas[nombre]["Ingreso"][mes] for nombre in cuentas))
        for mes in range(12)
    ]

    filas.append(["Total"] + total_mes + [_r2(sum(total_mes))])

    _tabla(hoja, 68, 3, etiquetas, filas, formatos)


def _hoja_simple(libro, nombre, titulo, descripcion=None):
    hoja = _nueva_hoja(libro, nombre)

    hoja["B2"] = titulo
    hoja["B2"].font = Font(bold=True, size=12)

    if descripcion:
        hoja["B4"] = descripcion


def escribir_libro(datos, ruta):
    """Arma el libro completo y lo guarda en `ruta`."""

    libro = Workbook()

    _hoja_menu(libro)

    _hoja_simple(
        libro,
        "EDIT",
        "CONFIGURACIÓN DE LA EMPRESA",
        "Datos de configuración de la herramienta (sin tabla de negocio).",
    )

    _hoja_gastos(libro, datos)
    _hoja_simple(libro, "PROV", "PROVEEDORES", "Catálogo de proveedores.")
    _hoja_simple(libro, "PRSE", "PRODUCTOS Y SERVICIOS", "Catálogo.")
    _hoja_simple(libro, "CLIE", "CLIENTES", "Catálogo de clientes.")
    _hoja_simple(libro, "NOMI", "NÓMINA", "Nómina del personal.")

    _hoja_ventas(libro, datos)
    _hoja_envios(libro, datos)
    _hoja_saldos(libro, datos)

    _hoja_simple(libro, "VTXC", "VENTAS POR COBRAR", "Auxiliar de cobranza.")

    _hoja_resultados(libro, datos)
    _hoja_estados(libro, datos)

    _hoja_simple(libro, "GRAF", "DASHBOARD", "Gráficas de la herramienta.")
    _hoja_simple(libro, "REPG", "REPORTE DE GASTOS", "Reporte imprimible.")
    _hoja_simple(libro, "REPV", "REPORTE DE VENTAS", "Reporte imprimible.")
    _hoja_simple(libro, "META", "METAS DEL AÑO", "Objetivos por mes.")
    _hoja_simple(libro, "REPE", "REPORTE EJECUTIVO", "Resumen ejecutivo.")
    _hoja_simple(libro, "CALE", "CALENDARIO", "Calendario fiscal.")

    libro.save(ruta)


# ---------------------------------------------------------------
# Autoverificación con el detector REAL de la app
# ---------------------------------------------------------------


def verificar(ruta, exigir_limpio):
    """
    Corre el detector y el analizador de la app sobre el archivo
    generado. Devuelve True si todo cuadra; lanza SystemExit si la
    estructura ya no coincide con la esperada.
    """

    from services.calidad_datos import evaluar
    from services.excel_analyzer import ExcelAnalyzer
    from services.hoja_herramienta import detectar_tablas, extraer_tabla

    datos = ruta.read_bytes()

    tablas = detectar_tablas(datos)

    etiquetas = [tabla["etiqueta"] for tabla in tablas]

    if etiquetas != ETIQUETAS_ESPERADAS:

        print("\n[ERROR] La estructura generada ya no coincide.")
        print("  esperadas:", ETIQUETAS_ESPERADAS)
        print("  obtenidas:", etiquetas)

        raise SystemExit(1)

    print(f"\n{ruta.name}")
    print(f"  · {len(tablas)} tablas detectadas, en el orden esperado")

    analizador = ExcelAnalyzer()

    resumen = {}

    for tabla in tablas:

        dataframe = extraer_tabla(datos, tabla)

        analisis = analizador.analyze(dataframe)

        informe = analisis.get("calidad") or evaluar(dataframe, analisis)

        resumen[tabla["etiqueta"]] = (dataframe.shape, informe)

        print(
            f"  · {tabla['etiqueta']}: "
            f"{dataframe.shape[0]} filas x {dataframe.shape[1]} columnas — "
            f"semáforo {informe['semaforo']}, "
            f"{len(informe['hallazgos'])} hallazgo(s)"
        )

    forma, informe = resumen["Total Ingresado"]

    if forma[0] < 50:

        print(f"\n[ERROR] 'Total Ingresado' trae {forma[0]} filas: no "
              "dispararía el intervalo de filas (umbral 50).")

        raise SystemExit(1)

    if exigir_limpio:

        if informe["semaforo"] != "verde":

            print("\n[ERROR] La variante limpia no está en verde.")

            raise SystemExit(1)

        # El detalle de clientes debe quedar impecable: es la tabla con
        # la que se prueban gráficas, reporte e intervalo de filas.
        if informe["hallazgos"]:

            print(
                "\n[ERROR] 'Total Ingresado' limpio no debería traer "
                "hallazgos:"
            )

            for hallazgo in informe["hallazgos"]:
                print(f"    - [{hallazgo['severidad']}] {hallazgo['titulo']}")

            raise SystemExit(1)

    else:

        if informe["semaforo"] == "verde" and not informe["hallazgos"]:

            print("\n[ERROR] La variante de problemas no trae hallazgos.")

            raise SystemExit(1)

        print("\n  Hallazgos por tabla (variante con problemas):")

        for etiqueta, (_, reporte) in resumen.items():

            if not reporte["hallazgos"]:
                continue

            print(f"   {etiqueta}:")

            for hallazgo in reporte["hallazgos"]:
                print(f"    - [{hallazgo['severidad']}] {hallazgo['titulo']}")

    return resumen


# ---------------------------------------------------------------
# CLI
# ---------------------------------------------------------------


def _parsear():
    parser = argparse.ArgumentParser(
        description=(
            "Genera libros de prueba con datos simulados a partir de la "
            "estructura de la Herramienta Financiera México."
        )
    )

    parser.add_argument(
        "--semilla",
        type=int,
        default=42,
        help="Semilla aleatoria (misma semilla = mismos datos).",
    )

    parser.add_argument(
        "--variante",
        choices=("todas", "realista", "problemas"),
        default="todas",
        help="Qué libro(s) generar.",
    )

    parser.add_argument(
        "--salida",
        type=Path,
        default=SALIDA_POR_DEFECTO,
        help="Carpeta de salida (por defecto samples/).",
    )

    return parser.parse_args()


def main() -> int:

    opciones = _parsear()

    salida = opciones.salida.resolve()

    original = _libro_original()

    if original is not None and salida == original:

        print("[ERROR] La salida no puede ser el libro original.")

        return 1

    salida.mkdir(parents=True, exist_ok=True)

    generados = []

    def _ruta_segura(nombre):
        ruta = (salida / nombre).resolve()

        if original is not None and ruta == original:
            raise SystemExit(
                "[ERROR] El archivo generado apuntaría al libro original."
            )

        return ruta

    if opciones.variante in ("todas", "realista"):

        ruta = _ruta_segura("herramienta_simulada_realista.xlsx")

        rng = random.Random(opciones.semilla)

        escribir_libro(construir_datos(rng), ruta)

        generados.append((ruta, True))

    if opciones.variante in ("todas", "problemas"):

        ruta = _ruta_segura("herramienta_simulada_problemas.xlsx")

        rng = random.Random(opciones.semilla)

        datos = ensuciar(construir_datos(rng), rng)

        escribir_libro(datos, ruta)

        generados.append((ruta, False))

    for ruta, exigir_limpio in generados:
        verificar(ruta, exigir_limpio)

    print("\nListo. Archivos para probar la app a mano:")
    for ruta, _ in generados:
        print(f"  - {ruta}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
