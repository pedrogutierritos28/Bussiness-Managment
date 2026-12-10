"""
Redacción con IA de la introducción, las conclusiones y las PÁGINAS DE
CONTINUACIÓN del reporte (PROTOTIPO "✨ Redactar con IA", 2026-11-10 —
proveedor NVIDIA, build.nvidia.com; continuaciones el 2026-12-07).

REGLAS de la decisión de producto:

    - El LLM SOLO REDACTA: recibe las CIFRAS YA CALCULADAS por la app
      (descripción, comentario y archivo de origen de cada gráfica
      asignada a las ranuras) y devuelve texto. NO calcula nada, NO
      toca gráficas, PDF ni Excel, y NUNCA recibe el archivo crudo ni
      los dataframes.
    - Sin llave configurada (LLM_NVIDIA_API_KEY vacía en .env) la
      feature queda APAGADA: disponible() devuelve False y los botones
      "✨ Redactar con IA" no se pintan (components/reportes.py). Los
      textos automáticos por REGLAS (services/report_summary.py)
      siguen siendo la vía principal.
    - NUNCA lanza: la llamada devuelve (intro|None, conclusiones|None,
      error|None) — o (texto|None, error|None) para una página de
      continuación —, con mensajes de error YA en español de usuario
      (sin trazas, sin rutas, sin nombres de librerías). Un fallo de
      red/cuota es un aviso no destructivo en report-message.
    - TONO (2026-12-05): voz de DIRECTOR en primera persona del plural
      ("vimos", "encontramos", "recomendamos"), cercana y con carácter,
      como si una persona real contara el reporte. Nada de frases
      genéricas de plantilla. La precisión manda: solo cifras del
      contexto, jamás inventadas.
    - La ACCIÓN RECOMENDADA NO se redacta con IA (decisión 2026-12-07):
      la escribe el usuario.
    - Bajo pytest (PYTEST_CURRENT_TEST) la llamada de red es no-op:
      devuelve error sin tocar la red; la suite cubre el flujo con
      servicios falsos monkeypatcheando las funciones de este módulo.
    - La llave vive SOLO en el servidor (.env, junto al .exe en el
      ejecutable). La configuración se lee EN CADA LLAMADA vía el
      módulo config (indirección lazy: la suite puede cambiarla con
      monkeypatch sin recargar nada).
"""

import json
import logging
import os
import re
import urllib.error
import urllib.request

import config

logger = logging.getLogger("ca_li_analyzer")

# Endpoint compatible con OpenAI: la MISMA tubería sirve para mañana
# conectar cualquier proveedor compatible ("pregúntale a tus datos" y
# otras ideas futuras) sin reescribir este módulo.
_URL_COMPLETIONS = "https://integrate.api.nvidia.com/v1/chat/completions"

# Acotación del paquete (prompt) y de la respuesta esperada.
_MAX_PAQUETE_CHARS = 4000
_MAX_RESPUESTA_CHARS = 3000

# El afinado de tono (2026-11-10) pidió 0.7: a 0.4 la redacción salía
# mecánica/fórmula repetida. El punto medio v3 pidió 0.6: a 0.7 a veces
# ignoraba las reglas de precisión (listaba conteos y tiraba el
# hallazgo). 0.6 dio redacción natural Y reglas estables en pruebas.
_TEMPERATURA = 0.6
_MAX_TOKENS = 700

PROMPT_SISTEMA = (
    "Escribes la introducción y las conclusiones de un reporte de la "
    "empresa con la voz del director del área: hablas en primera "
    "persona del plural («vimos», «encontramos», «recomendamos»), como "
    "si una persona real contara lo que descubrió y por qué importa. "
    "Con carácter y cercanía, pero sin inventar datos. Nada de "
    "«Jefe», «estimado» ni «yo»; habla al lector con hechos, no con "
    "fórmulas de cortesía. Español de México claro y directo, frases "
    "cortas, sin emojis, sin jerga de estadístico (no digas "
    "«Pearson», «dispersión», «rango observado» ni «correlación "
    "lineal»). Un hallazgo fuerte se dice «van de la mano (una "
    "relación de 0.99)»; un hallazgo débil, «no se ve una relación "
    "clara (0.11)». Nombres de columnas SIN comillas: di «los montos "
    "de venta», «los costos».\n"
    "Reglas de PUNTO MEDIO entre vago y mecánico:\n"
    "1. Usa EXCLUSIVAMENTE las cifras y hechos del CONTEXTO que se te "
    "entrega; JAMÁS inventes, estimes ni completes números.\n"
    "2. Cada hallazgo EMPIEZA por el comportamiento (lo que va de la "
    "mano, lo que sube, lo que no se relaciona), NUNCA por el conteo: "
    "prohibido empezar una frase con «La gráfica muestra N pares».\n"
    "3. Cada hallazgo lleva SIEMPRE su cifra clave (la medida de "
    "relación y/o los extremos útiles), tal cual va en el contexto.\n"
    "4. Cierra TODO el bloque de conclusiones con una frase de "
    "significado práctico concreta, sin inventar datos.\n"
    "5. La introducción (2 a 4 frases) presenta el alcance: qué "
    "archivos se analizaron y qué gráficas incluye el reporte, contado "
    "con la voz del equipo.\n"
    "6. Las conclusiones (3 a 5 frases) resumen lo que describen los "
    "hallazgos de las gráficas y qué significan para el negocio.\n"
    "7. Huye de frases genéricas de plantilla («el presente reporte "
    "tiene como objetivo…», «a continuación se presentan…»): cuenta lo "
    "que se revisó, lo que se encontró y lo que implica.\n"
    "8. Devuelve EXACTAMENTE dos bloques con estas etiquetas, sin "
    "títulos adicionales ni texto de cortesía:\n\n"
    "INTRODUCCION: <texto>\n"
    "CONCLUSIONES: <texto>"
)

PROMPT_CONTINUACION = (
    "Escribes una PÁGINA DE CONTINUACIÓN de un reporte de la empresa "
    "con la voz del director del área: hablas en primera persona del "
    "plural («vimos», «encontramos», «recomendamos»), como si contaras "
    "lo que descubriste en las gráficas de esta página. Con carácter y "
    "cercanía, pero sin inventar datos. Nada de «Jefe», «estimado» ni "
    "«yo». Español de México claro y directo, frases cortas, sin "
    "emojis, sin jerga de estadístico (no digas «Pearson», "
    "«dispersión», «rango observado» ni «correlación lineal»). Nombres "
    "de columnas SIN comillas: di «los montos de venta», «los costos».\n"
    "Reglas:\n"
    "1. Usa EXCLUSIVAMENTE las cifras y hechos del CONTEXTO que se te "
    "entrega; JAMÁS inventes, estimes ni completes números.\n"
    "2. La página CONTINÚA el reporte: no repitas la introducción ni "
    "resumas todo el documento; empieza directo con el hallazgo de las "
    "gráficas de ESTA página.\n"
    "3. Cada hallazgo EMPIEZA por el comportamiento (lo que va de la "
    "mano, lo que sube, lo que no se relaciona), NUNCA por el conteo, y "
    "lleva SIEMPRE su cifra clave tal cual va en el contexto.\n"
    "4. Escribe de 2 a 4 frases en UN solo párrafo, con una frase de "
    "cierre práctica. Sin títulos, viñetas ni listas.\n"
    "5. Huye de frases genéricas de plantilla («a continuación se "
    "presentan…», «en esta página se muestra…»).\n"
    "6. Devuelve SOLO el texto de la página, sin etiquetas, sin "
    "encabezados y sin comentarios."
)

_BLOQUE_INTRO = re.compile(
    r"INTRODUCCI[ÓO]N\s*[:\-]?\s*", re.IGNORECASE
)
_BLOQUE_CONCLUSIONES = re.compile(
    r"CONCLUSIONES\s*[:\-]?\s*", re.IGNORECASE
)
_ETIQUETA_CONTINUACION = re.compile(
    r"^\s*(?:CONTINUACI[ÓO]N|P[ÁA]GINA\s+\d+)\s*[:\-]?\s*",
    re.IGNORECASE,
)


def disponible() -> bool:
    """True solo si la llave del LLM está configurada en el entorno."""

    return bool((getattr(config, "LLM_NVIDIA_API_KEY", "") or "").strip())


def paquete_de_ranuras(
    items_ranuras,
    titulo: str = "",
    preparado_para: str = "",
    periodo: str = "",
) -> dict | None:
    """
    Paquete de datos YA CALCULADOS por la app entregable al LLM: el
    título del reporte, el destinatario ("Preparado para"), el periodo
    y, por cada gráfica asignada, una línea con su descripción, archivo
    de origen y comentario (el mismo material que usan los textos
    automáticos por reglas).

    Destinatario y periodo son texto que el usuario ya escribió en la
    maqueta: permiten una redacción con voz de director y contexto,
    sin exponer datos crudos.

    Devuelve None si no hay gráficas asignadas: redactar sin datos
    producía texto vacío inventado. Los items provienen de
    `recargar_ranuras` (Bóveda revalidada en servidor).
    """

    items = [item for item in (items_ranuras or []) if item]

    if not items:
        return None

    return {
        "titulo": (titulo or "").strip(),
        "preparado_para": (preparado_para or "").strip(),
        "periodo": (periodo or "").strip(),
        "graficas": _lineas_de_items(items),
    }


def _lineas_de_items(items, lecturas=None) -> str:
    """
    Una línea por gráfica con sus hechos YA CALCULADOS: descripción,
    archivo de origen y comentario. Si se pasa `lecturas` (mapa id de
    Bóveda -> texto), la "Lectura clave" editada en el reporte
    reemplaza al comentario original, igual que en la maqueta.
    """

    lineas = []

    for item in items:

        payload = item.get("payload") or {}

        titulo_grafica = (
            payload.get("descripcion")
            or str(item.get("nombre") or "Gráfica")
        ).removesuffix(".png").strip()

        origen = str(payload.get("archivo") or "")
        archivo = origen.replace("\\", "/").rsplit("/", 1)[-1]
        archivo = archivo.removesuffix(".png").removesuffix(".PNG").strip()

        comentario = str(payload.get("comentario") or "").strip()
        item_id = str(item.get("id") or "")

        if lecturas and item_id in lecturas:
            comentario = str(lecturas.get(item_id) or "").strip()

        linea = f"- «{titulo_grafica}»"

        if archivo:
            linea += f" (archivo: {archivo})"

        if comentario:
            linea += f": {comentario}"

        lineas.append(linea)

    return "\n".join(lineas)


def paquete_de_pagina(
    items_ranuras,
    titulo: str = "",
    numero_pagina: int = 2,
    total_paginas: int = 2,
    titulo_anterior: str = "",
    preparado_para: str = "",
    periodo: str = "",
    lecturas=None,
) -> dict | None:
    """
    Paquete para una PÁGINA DE CONTINUACIÓN (2026-12-07): SOLO los
    hechos de las gráficas de ESA página, más el contexto necesario
    para que el texto fluya (título del reporte, número de página,
    título de la página anterior, destinatario y periodo).

    Devuelve None si la página no tiene gráficas asignadas: redactar
    una continuación sin datos produciría texto inventado. La Acción
    recomendada NO viaja aquí (la escribe el usuario).
    """

    items = [item for item in (items_ranuras or []) if item]

    if not items:
        return None

    return {
        "titulo": (titulo or "").strip(),
        "preparado_para": (preparado_para or "").strip(),
        "periodo": (periodo or "").strip(),
        "pagina": int(numero_pagina or 1),
        "total_paginas": int(total_paginas or numero_pagina or 1),
        "titulo_anterior": (titulo_anterior or "").strip(),
        "graficas": _lineas_de_items(items, lecturas),
    }


def _mensaje_paquete(paquete: dict) -> str:
    """El pedido al LLM: el paquete ya en texto, acotado a su tope."""

    encabezado = "CONTEXTO DEL REPORTE\n"

    if paquete.get("titulo"):
        encabezado += f"Título del reporte: {paquete['titulo']}\n"

    if paquete.get("preparado_para"):
        encabezado += f"Preparado para: {paquete['preparado_para']}\n"

    if paquete.get("periodo"):
        encabezado += f"Periodo: {paquete['periodo']}\n"

    if paquete.get("pagina"):
        numero = paquete["pagina"]
        total = paquete.get("total_paginas") or numero
        encabezado += f"Página de continuación: {numero} de {total}\n"

    if paquete.get("titulo_anterior"):
        encabezado += (
            f"Título de la página anterior: "
            f"{paquete['titulo_anterior']}\n"
        )

    encabezado += f"Gráficas incluidas:\n{paquete['graficas']}"

    return encabezado[:_MAX_PAQUETE_CHARS]


def _extraer_bloques(texto: str) -> tuple[str | None, str | None]:
    """
    Parsea la respuesta del modelo: los dos bloques exigidos por el
    prompt. Tolera mayúsculas/minúsculas y la falta de acento en las
    etiquetas. Devuelve (intro, conclusiones); cada bloque es None si
    no aparece.
    """

    texto = (texto or "").strip()

    if not texto:
        return None, None

    # Ubicación por etiqueta: partes ANTES de CONCLUSIONES y DESPUÉS.
    coincidencia = _BLOQUE_CONCLUSIONES.search(texto)

    if coincidencia:
        intro = texto[: coincidencia.start()]
        conclusiones = texto[coincidencia.end():]
    else:
        intro = texto
        conclusiones = ""

    # Quita la etiqueta de introducción del bloque correspondiente.
    if _BLOQUE_INTRO.search(intro):
        intro = _BLOQUE_INTRO.split(intro, 1)[-1]

    intro = intro.strip() or None
    conclusiones = conclusiones.strip() or None

    # Poda defensiva: un modelo desbocado no debe desbordar las cajas.
    if intro and len(intro) > _MAX_RESPUESTA_CHARS:
        intro = intro[:_MAX_RESPUESTA_CHARS]

    if conclusiones and len(conclusiones) > _MAX_RESPUESTA_CHARS:
        conclusiones = conclusiones[:_MAX_RESPUESTA_CHARS]

    return intro, conclusiones


def _llamar_llm(
    prompt_sistema,
    mensaje,
    api_key: str | None = None,
    modelo: str | None = None,
):
    """
    Llamada HTTP al endpoint compatible con OpenAI (stdlib urllib).

    Devuelve (contenido|None, error|None). NUNCA lanza. Bajo pytest es
    no-op y NO TOCA RED; sin llave devuelve el error de configuración.
    El error ya es texto de usuario (sin trazas ni librerías); el
    detalle técnico queda en el log.
    """

    if "PYTEST_CURRENT_TEST" in os.environ:
        return None, (
            "La redacción con IA no está disponible dentro de la "
            "suite de pruebas."
        )

    llave = (api_key or "").strip() or (
        getattr(config, "LLM_NVIDIA_API_KEY", "") or ""
    ).strip()
    modelo_usado = (modelo or "").strip() or \
        getattr(config, "LLM_NVIDIA_MODEL", "") or "meta/llama-3.1-8b-instruct"
    timeout = int(getattr(config, "LLM_TIMEOUT_SEG", 30) or 30)

    if not llave:
        return None, (
            "La redacción con IA no está configurada en este equipo."
        )

    cuerpo = json.dumps({
        "model": modelo_usado,
        "messages": [
            {"role": "system", "content": prompt_sistema},
            {"role": "user", "content": mensaje},
        ],
        "temperature": _TEMPERATURA,
        "max_tokens": _MAX_TOKENS,
        "stream": False,
    }).encode("utf-8")

    peticion = urllib.request.Request(
        _URL_COMPLETIONS,
        data=cuerpo,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {llave}",
        },
    )

    try:

        with urllib.request.urlopen(peticion, timeout=timeout) as respuesta:
            datos = json.loads(respuesta.read().decode("utf-8"))

        texto = (
            (datos.get("choices") or [{}])[0]
            .get("message", {})
            .get("content")
        )

    except urllib.error.HTTPError as error:
        logger.info("LLM respondió HTTP %s", error.code)
        return None, (
            "El servicio de redacción con IA rechazó la solicitud "
            "(llave, límite de uso o servicio no disponible). Intenta "
            "de nuevo o usa «↺ automático»."
        )

    except (OSError, ValueError, KeyError, IndexError) as error:
        logger.info("LLM falló: %s", error)
        return None, (
            "La redacción con IA no respondió. Revisa tu conexión e "
            "intenta de nuevo, o usa «↺ automático»."
        )

    return (texto or "").strip() or None, None


def redactar_intro_y_conclusiones(
    paquete,
    api_key: str | None = None,
    modelo: str | None = None,
):
    """
    Pide al LLM la introducción y las conclusiones del reporte.

    Devuelve (intro, conclusiones, None) en éxito, o
    (None, None, mensaje_de_error) en cualquier fallo — SIN LANZAR.

    Bajo pytest la llamada es no-op y NO TOCA RED (mismo gating que el
    auto-save de la Bóveda): la suite cala el flujo con falsos.

    El error ya es texto de usuario (sin trazas ni librerías); en el
    log queda el detalle técnico.
    """

    if not paquete:
        return None, None, (
            "Asigna al menos una gráfica en las ranuras antes de "
            "redactar con IA."
        )

    texto, error = _llamar_llm(
        PROMPT_SISTEMA, _mensaje_paquete(paquete), api_key, modelo
    )

    if error:
        return None, None, error

    intro, conclusiones = _extraer_bloques(texto)

    if not intro or not conclusiones:
        return None, None, (
            "La respuesta del servicio de IA no quedó bien formada. "
            "Intenta de nuevo o usa «↺ automático»."
        )

    return intro, conclusiones, None


def _extraer_texto_pagina(texto: str) -> str | None:
    """
    Limpia la respuesta de una página de continuación: quita una
    etiqueta "CONTINUACIÓN:" o "PÁGINA N:" si el modelo la añadió y
    recorta al tope defensivo.
    """

    texto = (texto or "").strip()

    if not texto:
        return None

    texto = _ETIQUETA_CONTINUACION.sub("", texto, count=1).strip() or None

    if texto and len(texto) > _MAX_RESPUESTA_CHARS:
        texto = texto[:_MAX_RESPUESTA_CHARS]

    return texto


def redactar_continuacion(
    paquete,
    api_key: str | None = None,
    modelo: str | None = None,
):
    """
    Pide al LLM el texto de UNA página de continuación.

    Devuelve (texto, None) en éxito o (None, mensaje_de_error) en
    cualquier fallo — SIN LANZAR. Mismo gating de red que la
    introducción: bajo pytest es no-op y no toca la red.

    La Acción recomendada NO se redacta aquí: es decisión del usuario.
    """

    if not paquete:
        return None, (
            "Asigna al menos una gráfica en esta página antes de "
            "redactar con IA."
        )

    texto, error = _llamar_llm(
        PROMPT_CONTINUACION, _mensaje_paquete(paquete), api_key, modelo
    )

    if error:
        return None, error

    texto = _extraer_texto_pagina(texto)

    if not texto:
        return None, (
            "La respuesta del servicio de IA no quedó bien formada. "
            "Intenta de nuevo o escribe la página a mano."
        )

    return texto, None
