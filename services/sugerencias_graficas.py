"""
Sugerencias de gráficas por tipo de dato (2026-12-07).

Capa PURA (sin Dash): a partir del análisis de un archivo propone hasta
cuatro gráficas "ya masticadas", en lenguaje de negocio, para que el
usuario vea algo útil en segundos sin saber qué es un histograma ni qué
columna elegir. La primera de la lista es la que se dibuja sola
("híbrido": valor inmediato + las demás como tarjetas de un clic).

Reglas (2026-12-08: fuera histograma y caja — el usuario no les
encontraba sentido):

- Numérica (no identificador): línea de su evolución. Se prefiere la
  columna "de dinero" (monto, total, importe, venta...) y, dentro de
  esas, la de mayor variación.
- Fecha: línea mensual ("cómo se mueve en el tiempo").
- Categórica (no identificador, entre 2 y 30 valores): barras de
  frecuencia ("quién concentra el volumen").
- Segunda numérica: dispersión (dos variables); con una tercera
  numérica, burbujas (tamaño).
- Booleana: barras de proporción.
- Texto libre e identificadores/folios NO se sugieren.

Solo se proponen tipos que el motor de gráficas soporta para ese tipo
de columna (misma tabla que `ChartGenerator.get_available_charts`).
"""

# Tope de tarjetas: más empieza a estorbar (decisión del usuario: una
# sugerencia no es un catálogo).
MAX_SUGERENCIAS = 4

# Palabras que delatan una columna "de dinero" (se prioriza su
# distribución sobre otras numéricas).
PALABRAS_DINERO = (
    "monto",
    "total",
    "importe",
    "venta",
    "precio",
    "costo",
    "saldo",
    "ingreso",
    "cobro",
    "cobranza",
    "pago",
    "factura",
    "utilidad",
)

# Ventana de categorías "legibles" en una gráfica de barras.
MIN_CATEGORIAS = 2
MAX_CATEGORIAS = 30
MAX_CATEGORIAS_IDEALES = 12


def _nombre(columna) -> str:
    return str((columna or {}).get("name") or "")


def _es_dinero(columna) -> bool:
    nombre = _nombre(columna).lower()
    return any(palabra in nombre for palabra in PALABRAS_DINERO)


def _clave_numerica(columna):
    """
    Orden de preferencia de una columna numérica: primero las de dinero,
    luego las de mayor variación. (-1, 0) = no sirve para sugerir (sin
    estadísticas o con todos los valores iguales: p. ej. una plantilla
    sin capturas).
    """

    estadisticas = (columna or {}).get("statistics") or {}

    minimo = estadisticas.get("min")
    maximo = estadisticas.get("max")

    if minimo is None or maximo is None or minimo == maximo:
        return (-1, 0.0)

    variacion = estadisticas.get("std")

    if variacion is None:
        variacion = abs(float(maximo) - float(minimo))

    return (1 if _es_dinero(columna) else 0, float(variacion))


def _clave_categorica(columna):
    """
    Orden de preferencia de una columna categórica: primero las de
    tamaño "legible" (2–12 valores), después las medianas. Las de un
    solo valor o demasiadas (casi un ID) se descartan.
    """

    unicos = int((columna or {}).get("unique") or 0)

    if unicos < MIN_CATEGORIAS or unicos > MAX_CATEGORIAS:
        return (9, unicos)

    return (0 if unicos <= MAX_CATEGORIAS_IDEALES else 1, unicos)


def sugerir_graficas(analysis) -> list[dict]:
    """
    Devuelve hasta MAX_SUGERENCIAS dicts con:

        {titulo, descripcion, columna, tipo, secundaria, tamano, periodo,
         icono}

    `secundaria`/`tamano`/`periodo` solo aplican a dispersión,
    burbujas y línea temporal. Nunca lanza: un análisis vacío o
    incompleto devuelve [].
    """

    columnas = (analysis or {}).get("column_info") or []

    if not columnas:
        return []

    numericas = [
        columna
        for columna in columnas
        if columna.get("type") == "numeric" and not columna.get("identifier")
    ]

    categoricas = [
        columna
        for columna in columnas
        if columna.get("type") == "categorical"
        and not columna.get("identifier")
    ]

    fechas = [
        columna
        for columna in columnas
        if columna.get("type") == "date" and int(columna.get("unique") or 0) > 1
    ]

    booleanas = [
        columna
        for columna in columnas
        if columna.get("type") == "boolean"
    ]

    numericas.sort(key=_clave_numerica, reverse=True)
    categoricas.sort(key=_clave_categorica)

    numericas = [
        columna for columna in numericas if _clave_numerica(columna)[0] >= 0
    ]

    categoricas = [
        columna for columna in categoricas if _clave_categorica(columna)[0] < 9
    ]

    sugerencias: list[dict] = []
    usadas: set[tuple[str, str]] = set()

    def agregar(sugerencia):
        if len(sugerencias) >= MAX_SUGERENCIAS:
            return

        clave = (sugerencia.get("columna"), sugerencia.get("tipo"))

        if clave in usadas:
            return

        usadas.add(clave)
        sugerencias.append(sugerencia)

    # 1) La numérica principal: su evolución a lo largo del archivo.
    principal = numericas[0] if numericas else None

    if principal:
        dinero = _es_dinero(principal)

        agregar({
            "titulo": f"Evolución de {_nombre(principal)}",
            "descripcion": (
                "Cómo se mueve el dinero fila a fila"
                if dinero
                else "Cómo se mueve esta variable"
            ),
            "columna": _nombre(principal),
            "tipo": "line",
            "secundaria": None,
            "tamano": None,
            "periodo": None,
            "icono": "📈",
        })

    # 2) La fecha: actividad en el tiempo.
    if fechas:
        agregar({
            "titulo": "Actividad mensual",
            "descripcion": "Cómo se mueve en el tiempo",
            "columna": _nombre(fechas[0]),
            "tipo": "line",
            "secundaria": None,
            "tamano": None,
            "periodo": "M",
            "icono": "📈",
        })

    # 3) La categórica legible: quién pesa más.
    if categoricas:
        agregar({
            "titulo": f"{_nombre(categoricas[0])} más frecuentes",
            "descripcion": "Quién concentra el volumen",
            "columna": _nombre(categoricas[0]),
            "tipo": "bar",
            "secundaria": None,
            "tamano": None,
            "periodo": None,
            "icono": "🏷️",
        })

    # 4) Una segunda numérica: dispersión; con una tercera, burbujas.
    restantes = [
        columna for columna in numericas if _nombre(columna) != (
            _nombre(principal) if principal else ""
        )
    ]

    if principal and restantes:
        agregar({
            "titulo": (
                f"{_nombre(principal)} vs {_nombre(restantes[0])}"
            ),
            "descripcion": "Si dos variables se mueven juntas",
            "columna": _nombre(principal),
            "tipo": "scatter",
            "secundaria": _nombre(restantes[0]),
            "tamano": None,
            "periodo": None,
            "icono": "✦",
        })

    if principal and len(restantes) >= 2:
        agregar({
            "titulo": (
                f"{_nombre(principal)} vs {_nombre(restantes[0])} "
                f"por {_nombre(restantes[1])}"
            ),
            "descripcion": "Tres variables en una sola vista",
            "columna": _nombre(principal),
            "tipo": "bubbles",
            "secundaria": _nombre(restantes[0]),
            "tamano": _nombre(restantes[1]),
            "periodo": None,
            "icono": "🫧",
        })

    # 5) Booleana: balance de una condición.
    if booleanas and len(sugerencias) < MAX_SUGERENCIAS:
        agregar({
            "titulo": f"{_nombre(booleanas[0])}: proporción",
            "descripcion": "Balance de una condición",
            "columna": _nombre(booleanas[0]),
            "tipo": "bar",
            "secundaria": None,
            "tamano": None,
            "periodo": None,
            "icono": "☑️",
        })

    return sugerencias
