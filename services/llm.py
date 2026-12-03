"""
Redacción con IA de la introducción y las conclusiones del reporte
(PROTOTIPO "✨ Redactar con IA", 2026-11-10 — proveedor NVIDIA,
build.nvidia.com).

REGLAS de la decisión de producto:

    - El LLM SOLO REDACTA: recibe las CIFRAS YA CALCULADAS por la app
      (descripción, comentario y archivo de origen de cada gráfica
      asignada a las ranuras) y devuelve texto. NO calcula nada, NO
      toca gráficas, PDF ni Excel, y NUNCA recibe el archivo crudo ni
      los dataframes.
    - Sin llave configurada (LLM_NVIDIA_API_KEY vacía en .env) la
      feature queda APAGADA: disponible() devuelve False y el botón
      "✨ Redactar con IA" no se pinta (components/reportes.py). Los
      textos automáticos por REGLAS (services/report_summary.py)
      siguen siendo la vía principal.
    - NUNCA lanza: la llamada devuelve (intro|None, conclusiones|None,
      error|None), con mensajes de error YA en español de usuario (sin
      trazas, sin rutas, sin nombres de librerías). Un fallo de
      red/cuota es un aviso no destructivo en report-message.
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
    "Redactas la introducción y las conclusiones de un reporte impreso "
    "de la empresa. DOCUMENTO formal: nadie dirige la palabra a nadie "
    "(nada de «Jefe», «estimado», «yo»). Español de México claro y "
    "directo, frases cortas, sin emojis, sin jerga de estadístico (no "
    "digas «Pearson», «dispersión», «rango observado» ni «correlación "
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
    "archivos se analizaron y qué gráficas incluye el reporte.\n"
    "6. Las conclusiones (3 a 5 frases) resumen lo que describen los "
    "hallazgos de las gráficas.\n"
    "7. Devuelve EXACTAMENTE dos bloques con estas etiquetas, sin "
    "títulos adicionales ni texto de cortesía:\n\n"
    "INTRODUCCION: <texto>\n"
    "CONCLUSIONES: <texto>"
)

_BLOQUE_INTRO = re.compile(
    r"INTRODUCCI[ÓO]N\s*[:\-]?\s*", re.IGNORECASE
)
_BLOQUE_CONCLUSIONES = re.compile(
    r"CONCLUSIONES\s*[:\-]?\s*", re.IGNORECASE
)


def disponible() -> bool:
    """True solo si la llave del LLM está configurada en el entorno."""

    return bool((getattr(config, "LLM_NVIDIA_API_KEY", "") or "").strip())


def paquete_de_ranuras(items_ranuras, titulo: str = "") -> dict | None:
    """
    Paquete de datos YA CALCULADOS por la app entregable al LLM: el
    título del reporte y, por cada gráfica asignada, una línea con su
    descripción, archivo de origen y comentario (el mismo material que
    usan los textos automáticos por reglas).

    Devuelve None si no hay gráficas asignadas: redactar sin datos
    producía texto vacío inventado. Los items provienen de
    `recargar_ranuras` (Bóveda revalidada en servidor).
    """

    items = [item for item in (items_ranuras or []) if item]

    if not items:
        return None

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

        linea = f"- «{titulo_grafica}»"

        if archivo:
            linea += f" (archivo: {archivo})"

        if comentario:
            linea += f": {comentario}"

        lineas.append(linea)

    return {
        "titulo": (titulo or "").strip(),
        "graficas": "\n".join(lineas),
    }


def _mensaje_paquete(paquete: dict) -> str:
    """El pedido al LLM: el paquete ya en texto, acotado a su tope."""

    encabezado = "CONTEXTO DEL REPORTE\n"

    if paquete.get("titulo"):
        encabezado += f"Título del reporte: {paquete['titulo']}\n"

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

    if "PYTEST_CURRENT_TEST" in os.environ:
        return None, None, (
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
        return None, None, (
            "La redacción con IA no está configurada en este equipo."
        )

    if not paquete:
        return None, None, (
            "Asigna al menos una gráfica en las ranuras antes de "
            "redactar con IA."
        )

    cuerpo = json.dumps({
        "model": modelo_usado,
        "messages": [
            {"role": "system", "content": PROMPT_SISTEMA},
            {"role": "user", "content": _mensaje_paquete(paquete)},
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

        intro, conclusiones = _extraer_bloques(texto)

    except urllib.error.HTTPError as error:
        logger.info("LLM respondió HTTP %s", error.code)
        return None, None, (
            "El servicio de redacción con IA rechazó la solicitud "
            "(llave, límite de uso o servicio no disponible). Intenta "
            "de nuevo o usa «↺ automático»."
        )

    except (OSError, ValueError, KeyError, IndexError) as error:
        logger.info("LLM falló: %s", error)
        return None, None, (
            "La redacción con IA no respondió. Revisa tu conexión e "
            "intenta de nuevo, o usa «↺ automático»."
        )

    if not intro or not conclusiones:
        return None, None, (
            "La respuesta del servicio de IA no quedó bien formada. "
            "Intenta de nuevo o usa «↺ automático»."
        )

    return intro, conclusiones, None
