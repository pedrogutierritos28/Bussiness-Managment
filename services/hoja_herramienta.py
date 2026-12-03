"""
Detector de TABLAS dentro de libros Excel multi-hoja (la "Herramienta
Financiera México" y cualquier archivo similar).

El libro típico de este tipo NO es una tabla: es una APLICACIÓN con
menús, formularios y dashboards (19 hojas: MENU, EDIT, VENT, GAST...).
Una misma hoja puede contener VARIAS tablas apiladas (el formulario de
captura arriba, su resumen en medio y la "BASE DE DATOS" abajo, que
muestran las mismas columnas en otras filas). Este módulo recorre cada
hoja FILA POR FILA y localiza cada bloque de datos real: una fila de
encabezados con suficientes celdas llenas y, debajo, filas que llenen
su campo de captura.

Capa PURA (pandas/openpyxl): sin Dash, sin red. La consumen
callbacks/upload.py (subida de un multi-hoja) y la suite.

Reglas deliberadas (no "mejorables" a gusto):

    - Las macros NUNCA se ejecutan: openpyxl lee datos, no código VBA.
    - Escaneo MULTI-TABLA: cada encabezado detectado reclama su bloque
      (el escaneo salta las filas de esa tabla); el resto se sigue
      revisando. Así la tabla de resumen que pisa las columnas del
      formulario no se cuenta dos veces ni contamina el formulario.
    - Encabezado real: fila con MIN_CELDAS_ENCABEZADO o más celdas
      llenas (títulos, botones y menús tienen 1-2 sueltas; una fila de
      botones suelta puede llegar a 5, pero sin filas de datos debajo
      no se oferta).
    - Regla de LLAVE: si el encabezado marca campos obligatorios
      (sufijo '*'), una fila es dato SOLO si llena la PRIMERA columna
      obligatoria (el orden natural de captura). Probada contra la
      herramienta real: la fila de AYUDA del formulario ("dd/mm/aa" /
      "EDIT"), la fila de BOTONES ("Video Tutorial") y las filas de
      plantilla con fórmulas calculadas NO llenan la primera
      obligatoria ("Concepto*"/"Fecha*") y quedan fuera. Sin
      obligatorios: basta una celda útil.
    - Los placeholders de formato ("dd/mm/aa") NO cuentan como dato en
      ninguna columna: son leyenda de la herramienta, no valores.
    - Horizonte acotado (HORIZONTE_DATOS): los datos capturados viven
      pegados al encabezado; la plantilla de miles de filas vacías no
      se lee completa.
    - Los sufijos '*' se limpian: la columna se llama "Concepto" en el
      analizador (el asterisco es una marca de la herramienta, no del
      dato), y las etiquetas repetidas se numeran ("Total", "Total 2"):
      el analizador exige columnas únicas para dataframe[col].
    - Regla de MITAD de fila (2026-11-09): si la tabla no marca campos
      obligatorios ('*'), una fila es dato SOLO si llena al menos la
      mitad de las columnas del span (mínimo 2). Los menús y gráficos
      internos de la herramienta (hojas tipo MENU/GRAF) ponen su texto
      suelto en 1-3 celdas de una rejilla con encabezado denso: con
      "cualquier celda útil" pasaban por tablas y nacían tarjetas
      basura ("Cac", "GRAF" del libro real). Con obligatorios manda la
      regla de LLAVE (protege los formularios de captura).
    - Las columnas 100% VACÍAS no se extraen (2026-11-09): si ninguna
      fila de datos trae un valor útil, esa columna era encabezado de
      sección de la herramienta (el "2023" de las tablas anuales anota
      el año; "Verificación" es una aide externa). Una columna
      puro-cero SÍ se conserva: un 0 es un valor (es la plantilla de la
      herramienta sin capturas todavía; las filas reales las captura
      el jefe).
    - Solo los TEXTOS titulan columnas (2026-11-09): una celda numérica
      en la fila de encabezado, o un texto de puros dígitos corto (el
      contador "0" de Total Ingresado), recibe el default "Columna N".
      Un año ("2023") se respeta: sí es etiqueta del propio jefe.
    - Regla de la TABLA ANGOSTA CHICA (2026-11-09): sin obligatorios,
      6 columnas o menos y menos de 5 filas de datos = lista de
      CONFIGURACIÓN de la herramienta (los combos de "Tu Empresa" en
      EDIT), no un dataset: no se oferta. Los formularios ('*') y las
      tablas anchas conservan el umbral de siempre.
"""

import io
import re

import pandas as pd


# Lectura acotada por hoja (plantillas declaran miles de filas vacías).
MAX_FILAS_LECTURA = 3000

# Una tabla solo se OFERTA si tiene al menos estas filas de datos.
MIN_FILAS_DATOS = 3

# Regla de la TABLA ANGOSTA CHICA (2026-11-09): sin campos obligatorios
# ('*'), con pocas columnas y pocas filas, NO es un dataset de negocio:
# es una lista de CONFIGURACIÓN de la herramienta (los combos de "Tu
# Empresa" en la hoja EDIT: estados, tarjetas y puestos). Excepciones
# deliberadas: los formularios de captura (marcan '*' y mandan por la
# regla de LLAVE) y las tablas anchas ("Montos De Facturación": 3 filas
# x 14 columnas conserva el umbral de siempre).
MIN_FILAS_TABLA_ANGOSTA = 5
MAX_COLUMNAS_ANGOSTA = 6

# Un encabezado real exige celdas de TEXTO (títulos de columna), no
# números: las filas de fórmula/plantilla con puros ceros ("0", "0.0",
# "Error No. de Venta") no deben disfrazarse de encabezado.
MIN_TEXTOS_ENCABEZADO = 4

# ... y de esos textos, al menos esto tantos con >= 5 letras: la
# leyenda del formulario ("EDIT", "VTXC", "dd/mm/aa") se queda fuera.
MIN_TITULOS_LARGOS = 3

# Densidad mínima del encabezado (celdas llenas / ancho del span). Los
# botones sueltos de la herramienta (5 celdas con huecos) quedan fuera.
DENSIDAD_MINIMA = 0.6

# Span máximo de columnas de una tabla ofertable (los dashboards de la
# herramienta son rejillas de >100 columnas; los datos capturables
# reales son tablas angostas).
MAX_COLUMNAS_TABLA = 40

# Horizonte de búsqueda de datos debajo del encabezado (en filas). Los
# datos capturados viven pegados al encabezado; recortar el horizonte
# evita leer/contar toda la plantilla vacía.
HORIZONTE_DATOS = 200

# Placeholders de formato de la herramienta (leyenda, no valores):
# "dd/mm/aa", "dd/mm/aaaa", "$x.x". Un valor que SOLO documenta el
# formato no cuenta como dato capturado.
PATRON_PLACEHOLDER = re.compile(
    r"^(dd?/mm/[aá]{2,4}|\$[xX]\.[xX])$"
)

# Palabras de la INTERFAZ del formulario (botones/ayuda): si aparecen
# como valor de celda, son crumb puestos por la herramienta, no datos
# capturados por el usuario. En minúsculas para comparar con .lower().
PALABRAS_UI = {
    "video tutorial",
    "añadir ejemplo",
    "remover ejemplo",
    "ver reporte",
    "volver al menú",
}


def _es_valor_util(valor) -> bool:
    """
    Celda con DATO capturado: no NaN, no texto vacío/de puros espacios,
    no un placeholder de formato ("dd/mm/aa", "$x.x") y no un botón de
    la interfaz ("Volver al MENÚ").
    """

    if not pd.notna(valor):
        return False

    if isinstance(valor, str):
        texto = valor.strip()

        if not texto:
            return False

        if PATRON_PLACEHOLDER.match(texto):
            return False

        if texto.lower() in PALABRAS_UI:
            return False

    return True


def _encabezado_de_fila(matriz, fila):
    """
    Si la fila `fila` parece encabezado de tabla, devuelve
    (col_inicio, col_fin, etiquetas, obligatorias):

        - col_inicio/col_fin: span POSICIONAL de columnas del encabezado
          (primera a última celda llena, exclusivo el fin). Las columnas
          de fórmula que viven FUERA de la tabla real quedan fuera.
        - etiquetas: textos de las celdas; los huecos y las celdas NO
          textuales (números) renombrados "Columna N"; sufijo '*' de
          obligatorio limpiado.
        - obligatorias: índices (locales al span) de las columnas
          marcadas '*' en el crudo.

    None si la fila no parece encabezado. Doble gate deliberado:

        1. Al menos MIN_TEXTOS_ENCABEZADO celdas de TEXTO (sin contar
           placeholders "dd/mm/aa"/"$x.x"): las filas de fórmula con
           puros ceros no son encabezado aunque tengan celdas llenas.
        2. Al menos MIN_TITULOS_LARGOS textos "con sentido" (≥5 letras):
           la leyenda del formulario (tokens de 4 letras tipo
           "EDIT"/"VTXC" o puros "dd/mm/aa") no es encabezado, aunque
           tenga mucha celda llena; los encabezados reales titulan
           "Concepto", "Enero", "No. de Ventas".
        3. Densidad del span >= DENSIDAD_MINIMA: un encabezado real
           llena casi todas sus columnas; una fila de botones sueltos
           ("Video Tutorial", "Ver REPORTE") tiene huecos brillantes.

    Y un span de a lo más MAX_COLUMNAS_TABLA columnas.

    El span es el CLUSTER CONTIGUO desde la primera celda llena (hueco
    mayor a 2 columnas corta): los dashboard/anotaciones de la
    herramienta ("Verificación", col 37 con hueco de 3 desde col 34)
    viven FUERA de la tabla real — y las filas de plantilla que llenan
    solo esas columnas externas no deben contar como datos.
    """

    llenas = [
        posicion
        for posicion, valor in enumerate(matriz.iloc[fila])
        if pd.notna(valor)
    ]

    if len(llenas) < MIN_TEXTOS_ENCABEZADO:
        return None

    col_inicio = llenas[0]

    ultimo = llenas[0]

    for posicion in llenas[1:]:
        if posicion - ultimo > 2:
            break

        ultimo = posicion

    col_fin = ultimo + 1

    if col_fin - col_inicio > MAX_COLUMNAS_TABLA:
        return None

    titulos = 0

    largos = 0

    for col in range(col_inicio, col_fin):
        valor = matriz.iloc[fila, col]

        if not isinstance(valor, str):
            continue

        texto = valor.strip()

        if not texto or PATRON_PLACEHOLDER.match(texto):
            continue

        titulos += 1

        if len(texto) >= 5:
            largos += 1

    if titulos < MIN_TEXTOS_ENCABEZADO or largos < MIN_TITULOS_LARGOS:
        return None

    densidad = len(llenas) / (col_fin - col_inicio)

    if densidad < DENSIDAD_MINIMA:
        return None

    crudos = []

    for col in range(col_inicio, col_fin):
        valor = matriz.iloc[fila, col]

        # Solo los TEXTOS titulan: una celda numérica en el encabezado
        # no nombra una columna. Y un texto de puros dígitos corto
        # (el "0" del contador de filas de Total Ingresado) tampoco
        # es un título; un año ("2023") SÍ se respeta porque es
        # etiqueta del propio jefe.
        texto = valor.strip() if isinstance(valor, str) else ""

        if texto.isdigit() and len(texto) <= 2:
            texto = ""

        crudos.append(texto)

    obligatorias = []

    etiquetas = []

    for indice, crudo in enumerate(crudos):
        if crudo.endswith("*"):
            obligatorias.append(indice)

            crudo = crudo[:-1].strip()

        etiquetas.append(crudo or f"Columna {indice + 1}")

    return col_inicio, col_fin, etiquetas, obligatorias


def _etiqueta_encima(matriz, fila_encabezado) -> str:
    """
    Busca el TÍTULO de la sección en las filas superiores al encabezado.
    Se barre de ABAJO hacia arriba (el más cercano a la tabla es el
    título real: "BASE DE DATOS DE LAS VENTAS", "VENTAS ANUALES"; el
    branding de la herramienta vive arriba de todo). Preferencia
    deliberada: texto EN MAYÚSCULAS puras (título de sección) gana
    antes que cualquier texto ("Disruptivxs!" no es mayúsculas puras).
    Sin nada legible: "" (la tarjeta muestra el nombre de la hoja).
    """

    inicio = max(0, fila_encabezado - 10)

    filas = range(fila_encabezado - 1, inicio - 1, -1)

    for preferir_mayusculas in (True, False):
        for indice in filas:
            for valor in matriz.iloc[indice]:
                if not isinstance(valor, str):
                    continue

                texto = valor.strip()

                if len(texto) < 3 or texto.startswith("="):
                    continue

                es_mayusculas = texto == texto.upper()

                if preferir_mayusculas and not es_mayusculas:
                    continue

                return texto.title()

    return ""


def _filas_de_datos(matriz, fila_encabezado, col_inicio, col_fin,
                    obligatorias) -> list[int]:
    """
    Índices ABSOLUTOS de fila (para .iloc sobre la matriz completa) de
    las filas de datos debajo del encabezado, acotadas al horizonte. Los
    huecos entre registros NO cortan la tabla.

    Regla de LLAVE (ver docstring del módulo): con obligatorias, la fila
    debe llenar la PRIMERA de esas columnas; sin obligatorias, al menos
    la MITAD de las columnas del span (véase la regla de mitad de fila
    del docstring del módulo: mata menús y dashboards sueltos).

    El barrido se DETIENE en los linderos de la region: la primera fila
    que ya parece ENCABEZADO de otra tabla (dense/llena de títulos) o
    una fila-TÍTULO aislada en mayúsculas ("BASE DE DATOS DE LAS
    VENTAS") pertenecen a la siguiente región, no a esta tabla.
    """

    inicio = fila_encabezado + 1

    fin = min(len(matriz), inicio + HORIZONTE_DATOS)

    llave = obligatorias[0] if obligatorias else None

    # Regla de MITAD de fila (solo sin obligatorias): los datos reales
    # de captura llenan sus columnas; los menús/dashboards sueltan
    # texto en 1-3 celdas de una rejilla densa.
    minimo_celdas = max(2, (col_fin - col_inicio + 1) // 2)

    posiciones = []

    for numero in range(inicio, fin):
        # Lindero 1: otra tabla empieza aquí (su encabezado reclama
        # las filas siguientes; el escaneo de _tablas_de_hoja la
        # retomará desde esa fila).
        if _encabezado_de_fila(matriz, numero) is not None:
            break

        # Lindero 2: título aislado de la siguiente región (1-2 celdas
        # llenas, en MAYÚSCULAS, largo). Los registros reales capturados
        # son de captura normal-case; un registro de UNA celda suele ser
        # corto.
        fila_actual = matriz.iloc[numero]

        celdas = [
            valor for valor in fila_actual if pd.notna(valor)
        ]

        if len(celdas) <= 2:
            largos_caps = [
                isinstance(v, str) and len(v.strip()) >= 12
                and v.strip() == v.strip().upper()
                and not PATRON_PLACEHOLDER.match(v.strip())
                for v in celdas
            ]

            if largos_caps and any(largos_caps):
                break

        linea = fila_actual.iloc[col_inicio:col_fin]

        celdas_utiles = [
            _es_valor_util(valor) for valor in linea
        ]

        if llave is not None:
            indice = min(llave, len(celdas_utiles) - 1)

            tiene_dato = celdas_utiles[indice]
        else:
            tiene_dato = sum(celdas_utiles) >= minimo_celdas

        if not tiene_dato:
            continue

        posiciones.append(numero)

    return posiciones


def _tablas_de_hoja(nombre_hoja, matriz) -> list[dict]:
    """
    Escanea UNA hoja fila por fila (multi-tabla: una hoja puede tener
    formulario + resumen + base de datos apilados) y devuelve los
    candidatos de tabla con forma:

        {"hoja", "etiqueta", "fila_encabezado", "col_inicio", "col_fin",
         "obligatorias", "filas", "columnas"}

    Cada tabla detectada reclama su bloque (encabezado + filas de
    datos): el escaneo retoma DESPUÉS de las filas de datos, para que
    los resúmenes/encabezados internos de la misma tabla no vuelvan a
    generarse. Las regiones sin tabla (títulos, botones, plantilla
    vacía) se siguen revisando.
    """

    candidatos = []

    fila = 0

    total = len(matriz)

    while fila < total:
        encabezado = _encabezado_de_fila(matriz, fila)

        if encabezado is None:
            fila += 1

            continue

        col_inicio, col_fin, etiquetas, obligatorias = encabezado

        filas = _filas_de_datos(
            matriz, fila, col_inicio, col_fin, obligatorias
        )

        if len(filas) < MIN_FILAS_DATOS:
            fila += 1

            continue

        # Regla de la TABLA ANGOSTA CHICA: sin llave ('*'), angosta y
        # con pocas filas es una lista de configuración de la
        # herramienta, no un dataset de negocio (ver docstring del
        # módulo). Los formularios ('*') y las tablas anchas pasan.
        if (
            not obligatorias
            and col_fin - col_inicio <= MAX_COLUMNAS_ANGOSTA
            and len(filas) < MIN_FILAS_TABLA_ANGOSTA
        ):
            fila += 1

            continue

        candidatos.append({
            "hoja": nombre_hoja,
            "etiqueta": _etiqueta_encima(matriz, fila),
            "fila_encabezado": fila,
            "col_inicio": col_inicio,
            "col_fin": col_fin,
            "etiquetas": etiquetas,
            "obligatorias": obligatorias,
            "filas": len(filas),
            "columnas": len(etiquetas),
        })

        fila = filas[-1] + 1

    return candidatos


def detectar_tablas(datos: bytes) -> list[dict]:
    """
    Recorre TODAS las hojas del libro (a partir de los bytes crudos del
    archivo subido) y devuelve la lista de candidatas de
    _tablas_de_hoja, en orden de hoja y de posición.

    Las hojas sin tabla legible (menús, formularios sin capturas,
    dashboards de solo fórmulas) NO aparecen. Nunca lanza: un libro
    ilegible devuelve [] (la subida debe seguir utilizándose con
    normalidad).
    """

    try:
        libro = pd.ExcelFile(io.BytesIO(datos))
    except Exception:
        return []

    candidatas = []

    for nombre in libro.sheet_names:
        try:
            matriz = pd.read_excel(
                libro,
                sheet_name=nombre,
                header=None,
                nrows=MAX_FILAS_LECTURA,
            )
        except Exception:
            continue

        candidatas.extend(_tablas_de_hoja(nombre, matriz))

    return candidatas


def _extraer_de_matriz(matriz, candidata) -> pd.DataFrame:
    """
    Extracción PURA sobre la matriz ya leída (una hoja se lee UNA vez
    aunque tenga varias tablas; la usan extraer_tabla y
    callbacks/upload.py al armar el selector de hojas).

    Re-deriva los datos con la configuración guardada en la candidata
    (fila de encabezado, span de columnas, obligatorias): determinista,
    detección y extracción coinciden.

    Lanza ValueError si la matriz ya no concuerda o ya no hay datos.
    """

    fila_encabezado = int(candidata["fila_encabezado"])

    col_inicio = int(candidata["col_inicio"])
    col_fin = int(candidata["col_fin"])

    obligatorias = candidata.get("obligatorias") or []

    if fila_encabezado >= len(matriz):
        raise ValueError("La hoja ya no tiene encabezado.")

    filas = _filas_de_datos(
        matriz, fila_encabezado, col_inicio, col_fin, obligatorias
    )

    if not filas:
        raise ValueError("La tabla seleccionada ya no tiene datos.")

    bloque = matriz.iloc[
        [fila_encabezado] + filas, col_inicio:col_fin
    ]

    dataframe = bloque.copy()

    # Etiquetas ÚNICAS (el analizador exige dataframe[col] = Serie): la
    # segunda repetición se numera ("Total", "Total 2").
    usadas: dict[str, int] = {}

    etiquetas_finales = []

    for texto in candidata.get("etiquetas") or []:
        if texto in usadas:
            usadas[texto] += 1

            etiqueta = f"{texto} {usadas[texto]}"
        else:
            usadas[texto] = 1

            etiqueta = texto

        etiquetas_finales.append(etiqueta)

    dataframe.columns = etiquetas_finales

    # Columnas 100% VACÍAS fuera (regla del docstring del módulo): se
    # mira SOLO el bloque de datos (la fila 0 es el encabezado). Una
    # columna puro-cero se conserva (un 0 es un valor útil).
    con_dato = [
        columna
        for columna in dataframe.columns
        if dataframe[columna].iloc[1:].map(_es_valor_util).any()
    ]

    dataframe = dataframe[con_dato]
    dataframe = dataframe.iloc[1:]           # el encabezado sale de los datos
    dataframe = dataframe.reset_index(drop=True)

    return dataframe


def _matriz_de_hoja(libro, nombre_hoja) -> pd.DataFrame:
    """
    Matriz (header=None) de UNA hoja, acotada al máximo de lectura.
    Lanza si la hoja no se puede leer (quien llama decide).
    """

    return pd.read_excel(
        libro,
        sheet_name=nombre_hoja,
        header=None,
        nrows=MAX_FILAS_LECTURA,
    )


def extraer_tabla(datos: bytes, candidata: dict) -> pd.DataFrame:
    """
    Extrae el DataFrame LIMPIO de una candidata ya detectada
    (detectar_tablas), leyendo la hoja a partir de los bytes crudos.

    Lanza ValueError si la hoja ya no se puede leer o ya no tiene
    datos (el callback lo convierte en aviso al usuario).
    """

    try:
        libro = pd.ExcelFile(io.BytesIO(datos))

        try:
            matriz = _matriz_de_hoja(libro, candidata["hoja"])
        except Exception as error:
            raise ValueError(
                f"No se pudo leer la hoja '{candidata.get('hoja')}'."
            ) from error

    except ValueError:
        raise
    except Exception as error:
        raise ValueError("No se pudo leer el archivo.") from error

    return _extraer_de_matriz(matriz, candidata)
