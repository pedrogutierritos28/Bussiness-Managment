"""
Configuración global de la aplicación leída del entorno (.env).

Centraliza las constantes que antes vivían al inicio de app.py para que
cualquier módulo (callbacks, components, app_instance) las importe desde
un solo lugar sin importar el módulo principal.
"""

import logging
import logging.handlers
import os
import sys
from pathlib import Path

from dotenv import load_dotenv


# MODO EJECUTABLE: True cuando corre el .exe de escritorio (PyInstaller).
EN_EJECUTABLE = getattr(sys, "frozen", False)

# Carga las variables de entorno desde .env (SUPABASE_URL,
# SUPABASE_ANON_KEY, SECRET_KEY, etc.). Antes .env existía pero nadie lo
# leía: os.getenv() solo ve variables realmente exportadas al proceso.
#
# En el ejecutable el directorio de trabajo NO es la carpeta del proyecto
# (un proceso lanzado por doble clic arranca donde apunte el .lnk), así
# que el .env se lee JUNTO AL .EXE. En desarrollo se conserva el
# comportamiento normal: buscar el .env hacia arriba desde el CWD.
if EN_EJECUTABLE:
    load_dotenv(Path(sys.executable).parent / ".env")
else:
    load_dotenv()

# El modo debug de Werkzeug habilita un debugger interactivo que permite
# ejecutar código Python arbitrario desde el navegador si queda expuesto.
# Por eso NUNCA debe estar activo por defecto en un entorno real: se
# controla con la variable de entorno DASH_DEBUG (por defecto "false").
DEBUG_MODE = os.getenv("DASH_DEBUG", "false").strip().lower() == "true"

# Tamaño máximo de archivo aceptado (en bytes). Evita que un Excel muy
# grande bloquee el proceso (Dash corre en un solo hilo por defecto) o
# agote la memoria del servidor/navegador.
MAX_FILE_SIZE_MB = int(os.getenv("MAX_UPLOAD_SIZE_MB", "20"))
MAX_FILE_SIZE_BYTES = MAX_FILE_SIZE_MB * 1024 * 1024

# Extensiones de archivo aceptadas por la UI de carga.
ALLOWED_UPLOAD_EXTENSIONS = (".xlsx", ".xls", ".xlsm")

# Tope de opciones del dropdown de atributos (acotado): valores únicos
# de la columna elegida que se ofertan como filtro. Columnas de texto
# de la herramienta no llegan a 300 valores únicos.
MAX_OPCIONES_FILTRO = 300

# ============================================================
# REPORTE PDF
# ============================================================
# Identidad de la empresa que estampan los PDF de plantilla
# (encabezado y pie). Vivir AQUÍ (y no en la base de datos) es
# decisión del usuario (2026-11-05): es un dato fijo de la propia
# empresa, cambio en un solo lugar si algún día se renombra.
NOMBRE_EMPRESA = "CA & LI Consorcio en Ingeniería"

# Ruta del logo que va al PDF (el mismo de assets/logo.png). Si la
# carpeta no existe (p. ej. en un exe mal empacado) la plantilla lo
# omito con gracia en vez de explotar.
RUTA_LOGO = Path(__file__).resolve().parent / "assets" / "logo.png"

# Tope de gráficas por reporte. Se valida en la UI (no se puede agregar
# la novena) y OTRA VEZ en el servidor al construir el PDF: lo que manda
# el navegador no se confía.
MAX_FIGURAS_REPORTE = int(os.getenv("MAX_FIGURAS_REPORTE", "8"))

# Tope de peso de las imágenes de un reporte (12 MB). Cada PNG pesa
# ~70-90 KB, así que el tope real lo pone MAX_FIGURAS_REPORTE; este es
# una segunda barrera por si el store llegara manipulado.
MAX_REPORTE_BYTES = 12 * 1024 * 1024

# Dimensiones aceptadas para un PNG del reporte. Un PNG de 1x1 px o de
# 100000 px no es una gráfica: es un intento de romper el generador.
PNG_ANCHO_MIN, PNG_ANCHO_MAX = 200, 4000
PNG_ALTO_MIN, PNG_ALTO_MAX = 100, 4000

# Tope de píxeles por imagen (8 MP). Nuestro render real es de 2.1 MP
# (2000x1040); 8 MP deja margen de sobra y descarta "bombas" de
# descompresión que, dentro de los límites de ancho/alto, aún podrían
# reventar la memoria de un visor de PDF.
PNG_PIXELES_MAX = 8_000_000

# ============================================================
# INTERVALO DE FILAS (analizador)
# ============================================================
# Archivos con MÁS de esta cantidad de filas muestran el control
# "Intervalo de filas" para que el usuario elija desde/hasta qué fila
# analizar. El análisis completo sigue siendo el default; este es solo
# el umbral del aviso/entrada.
#
# 2026-12-08: subió de 50 a 2,000. Con 50 el control salía en archivos
# normales (p. ej. 999 filas) y estorbaba al final de la pestaña
# "Análisis"; ahora solo aparece en archivos de verdad grandes, y además
# nace PLEGADO (components/analyzer.py). Decisión de producto: A + B.
MIN_FILAS_PARA_INTERVALO = int(os.getenv("MIN_FILAS_PARA_INTERVALO", "2000"))

# ============================================================
# BÓVEDA
# ============================================================
# Tope de elementos (archivos/gráficas/PDF) por usuario. Al Guardar se
# revalida en el SERVIDOR (services/boveda.py): no se confía en la UI.
MAX_ITEMS_BOVEDA = int(os.getenv("MAX_ITEMS_BOVEDA", "50"))

# Tope del JSON de un archivo guardado en la Bóveda (mismo criterio que
# MAX_SHARED_JSON_BYTES en services/shared_files.py).
MAX_BOVEDA_JSON_BYTES = 5 * 1024 * 1024

# ============================================================
# LLM — "✨ Redactar con IA" (PROTOTIPO, 2026-11-10)
# ============================================================
# La redacción con IA de la introducción y las conclusiones del
# reporte es OPCIONAL: sin llave configurada el botón no aparece y la
# vista Reportes queda idéntica a hoy (los textos automáticos por
# REGLAS de services/report_summary.py siguen siendo la vía
# principal). La llave NUNCA llega al navegador: services/llm.py la
# lee server-side. El proveedor tentativo es NVIDIA (build.nvidia.com)
# con un endpoint compatible con OpenAI, de modo que mañana se pueda
# cambiar de proveedor sin reescribir la capa.
LLM_NVIDIA_API_KEY = (os.getenv("LLM_NVIDIA_API_KEY") or "").strip()

LLM_NVIDIA_MODEL = (os.getenv("LLM_NVIDIA_MODEL") or "").strip() or (
    "meta/llama-3.1-8b-instruct"
)

# Timeout de la llamada HTTP del prototipo (redacción de 2 textos).
LLM_TIMEOUT_SEG = int(os.getenv("LLM_TIMEOUT_SEG", "30"))

# En el ejecutable NO hay consola (windowed): los logs van a un archivo
# rotativo en %LOCALAPPDATA%\CAyLIAnalyzer\app.log (2 MB x 3). Así el
# usuario de negocio no ve una terminal, pero el equipo tiene el detalle
# técnico para soporte. Sin archivo de log se degrada a stderr (invisible;
# mejor sin log que sin arrancar). En desarrollo todo queda en la terminal.
_manejadores: list[logging.Handler] = []

if EN_EJECUTABLE:
    try:
        _dir_logs = Path(
            os.getenv("LOCALAPPDATA") or Path.home() / "AppData" / "Local"
        ) / "CAyLIAnalyzer"
        _dir_logs.mkdir(parents=True, exist_ok=True)
        _manejadores.append(
            logging.handlers.RotatingFileHandler(
                _dir_logs / "app.log",
                maxBytes=2 * 1024 * 1024,
                backupCount=3,
                encoding="utf-8",
            )
        )
    except Exception as error:
        print(f"WARNING: no se pudo crear el archivo de log: {error}", file=sys.stderr)
else:
    # Bajo pythonw.exe (el acceso directo sin consola del Escritorio)
    # sys.stderr es None: un StreamHandler apuntando ahí lanza errores
    # silenciosos en cada mensaje. Solo se agrega si hay consola real.
    if sys.stderr is not None:
        _manejadores.append(logging.StreamHandler())

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=_manejadores,
)
logger = logging.getLogger("ca_li_analyzer")
