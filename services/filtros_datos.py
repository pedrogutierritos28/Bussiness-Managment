"""
Filtros de datos v1 para las gráficas del analizador: UN filtro a la
vez — columna con valor concreto O rango de fechas.

Capa PURA (pandas): sin Dash ni red. La consumen callbacks/chart.py
(generar gráfica) y la suite. Reglas deliberadas:

    - Si columna+valor están presentes, el rango de fechas se IGNORA
      (un filtro a la vez, decidido en la Fase 2); sin columna-valor,
      el rango de fechas entra si tiene desde y hasta.
    - El valor se compara por TEXTO (str del dato real, sin espacios):
      las columnas categóricas de la herramienta ("Tipo", "Área",
      "Status") son texto o números catalogados; la comparación por
      string sobrevive a la serialización JSON del store.
    - Las fechas se comparan normalizando la parte de tiempo
      (inclusivo en ambos extremos).
    - Entradas inválidas (columna inexistente, fechas incoherentes) se
      avisan al usuario con ValueError; NUNCA rompen la generación de
      la gráfica (el callback convierte el mensaje en warning).
"""

import pandas as pd


def aplicar_filtro(dataframe, columna, valor, desde, hasta):
    """
    Aplica el filtro elegido. Devuelve (dataframe_filtrado, detalle)
    donde `detalle` es el texto humano del filtro aplicado ("Filtro:
    «Tipo» = Venta") o "" si no se filtró nada.

    Levanta ValueError con el mensaje de usuario cuando la entrada no
    es coherente (columna que no existe en el archivo, rango de fechas
    invertido).
    """

    hay_valor = bool(columna) and valor not in (None, "")

    hay_fechas = bool(desde) and bool(hasta)

    if hay_valor:

        if columna not in dataframe.columns:
            raise ValueError(
                f"La columna «{columna}» no está en este archivo."
            )

        serie = dataframe[columna]

        # Comparación por texto (tolerante a números guardados como
        # texto y a espacios sobrantes).
        mascara = serie.astype(str).str.strip() == str(valor).strip()

        filtrado = dataframe[mascara]

        if filtrado.shape[0] == 0:
            raise ValueError(
                f"Ninguna fila tiene «{valor}» en «{columna}». "
                "Revisa el valor del filtro."
            )

        return (
            filtrado,
            f"Filtro: «{columna}» = {valor}",
        )

    if hay_fechas:

        fechas_desde = pd.to_datetime(desde, errors="coerce")
        fechas_hasta = pd.to_datetime(hasta, errors="coerce")

        if pd.isna(fechas_desde) or pd.isna(fechas_hasta):
            raise ValueError(
                "Las fechas del filtro no son válidas."
            )

        fechas_desde = fechas_desde.normalize()
        fechas_hasta = fechas_hasta.normalize()

        if fechas_hasta < fechas_desde:
            raise ValueError(
                "El rango de fechas está invertido: 'Desde' debe ser "
                "anterior o igual a 'Hasta'."
            )

        # La columna de referencia: la primera de tipo DATE del
        # análisis (el caller pasa el dataframe con los tipos ya
        # restaurados; basta encontrar una columna datetime).
        columna_fecha = _columna_de_fecha(dataframe)

        if columna_fecha is None:
            raise ValueError(
                "Este archivo no tiene columnas de fecha que filtrar."
            )

        normalizada = pd.to_datetime(
            dataframe[columna_fecha], errors="coerce"
        ).dt.normalize()

        mascara = normalizada.between(
            fechas_desde,
            fechas_hasta,
            inclusive="both",
        )

        filtrado = dataframe[mascara]

        if filtrado.shape[0] == 0:
            raise ValueError(
                "Ninguna fila cae en ese rango de fechas."
            )

        desde_texto = fechas_desde.strftime("%d/%m/%Y")
        hasta_texto = fechas_hasta.strftime("%d/%m/%Y")

        return (
            filtrado,
            f"Filtro: «{columna_fecha}» entre "
            f"{desde_texto} y {hasta_texto}",
        )

    # Sin filtro: los datos como están.
    return (dataframe, "")


def _columna_de_fecha(dataframe):
    """
    Primera columna con tipo datetime/fecha del dataframe (tipos
    restaurados por restore_column_types antes de llamar aquí).
    """

    for columna in dataframe.columns:
        if pd.api.types.is_datetime64_any_dtype(dataframe[columna]):
            return columna

    # Caso tolerante: columna de puras cadenas parseables a fecha (el
    # análisis las marcó date pero el JSON llegó como texto).
    for columna in dataframe.columns:
        parseada = pd.to_datetime(
            dataframe[columna], errors="coerce"
        )

        if parseada.notna().mean() >= 0.9 and (
            dataframe[columna].notna().mean() > 0
        ):
            return columna

    return None
