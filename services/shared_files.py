"""
Persistencia de archivos compartidos en Supabase (tabla `shared_files`).

Mientras `supabase_client.py` se encarga de la AUTENTICACIÓN (login y rol
del usuario), este módulo concentra las operaciones de DATOS sobre la
tabla `shared_files`: guardar, listar, recuperar y eliminar archivos
Excel que los usuarios comparten entre sí.

Esquema REAL de la tabla (verificado contra Supabase):
    id, uploaded_by (FK -> profiles.id), nombre_archivo,
    dataframe_json (jsonb), analysis_json (jsonb), filas, columnas,
    visible_para_lectores (bool), fecha_creacion

Autorización en dos capas:
    1. Los callbacks validan sesión/rol ANTES de llamar aquí
       (`require_role` para compartir; `require_vista` para abrir).
    2. Este módulo RE-VALIDA lo que depende de los datos y no puede
       decidirse en el callback:
         - `list_shared_files` y `get_shared_file_by_id` filtran por
           `visible_para_lectores` cuando el rol es "lector"; NUNCA se
           filtra solo en la UI.
         - `delete_shared_file` comprueba dueño o admin+ con
           `core.security.puede_eliminar_archivo`.
         - `update_shared_visibility` (cambiar visible/hidden sin
           borrar) re-valida dueño o admin+ contra la BD con
           `core.security.puede_cambiar_visibilidad`.
       Las funciones que no mencionan rol asumen llamador ya autorizado.

Todas las operaciones usan el cliente admin (service_role key) de
`supabase_client.get_admin_client()`; esa key NUNCA llega al navegador.
"""

import io
import json
import logging

from core.security import puede_cambiar_visibilidad, puede_eliminar_archivo
from services.supabase_client import get_admin_client

logger = logging.getLogger("ca_li_analyzer")

# Tope del JSON del DataFrame al compartir. Un Excel de 20 MB puede
# expandirse 3-10x al convertirse a JSON; sin tope, la tabla y las
# consultas se degradan. 5 MB es holgado para los archivos de negocio
# típicos y sigue siendo seguro para PostgREST.
MAX_SHARED_JSON_BYTES = 5 * 1024 * 1024

# Columnas ligeras del listado (sin datos_base64 ni payload) más el
# autor embebido. `profiles` tiene `nombre` y `correo` reales: el join
# por `uploaded_by` es válido. `tipo` (migración 006) decide qué
# acciones muestra la tarjeta; sin la migración, el listado degrada
# (ver list_shared_files).
COLUMNAS_LISTADO = (
    "id, tipo, nombre_archivo, filas, columnas, fecha_creacion, "
    "visible_para_lectores, uploaded_by, profiles(nombre, correo)"
)

COLUMNAS_LISTADO_SIN_TIPO = (
    "id, nombre_archivo, filas, columnas, fecha_creacion, "
    "visible_para_lectores, uploaded_by, profiles(nombre, correo)"
)


# ============================================================
# GUARDAR
# ============================================================

def save_shared_file(
    json_data,
    analysis,
    filename,
    user_id,
    num_rows,
    num_columns,
    visible_para_lectores,
):
    """
    Inserta una fila nueva en `shared_files`.

    `visible_para_lectores` se recibe SIEMPRE de forma explícita (el
    callback lo toma del checkbox): nunca se depende del default de la
    columna. El DEFAULT false de la migración 002 es solo una segunda
    barrera.

    Contrato: no lanza excepciones hacia quien llama; devuelve
    {"success", "error"}. Los fallos técnicos se registran en el log y
    el usuario recibe un mensaje genérico.
    """

    tamano = _tamano_json(json_data)

    if tamano is not None and tamano > MAX_SHARED_JSON_BYTES:
        logger.info(
            "Archivo %r no compartido: el JSON pesa %s bytes (máximo %s).",
            filename,
            tamano,
            MAX_SHARED_JSON_BYTES,
        )
        return _fallo(
            "El archivo es demasiado grande para compartirlo "
            f"(máximo {MAX_SHARED_JSON_BYTES // (1024 * 1024)} MB de datos)."
        )

    try:
        client = get_admin_client()
        client.table("shared_files").insert({
            "nombre_archivo": filename,
            "dataframe_json": json_data,
            "analysis_json": analysis,
            "uploaded_by": user_id,
            "filas": num_rows,
            "columnas": num_columns,
            "visible_para_lectores": bool(visible_para_lectores),
        }).execute()
    except Exception as error:
        logger.error("Error al guardar archivo compartido: %s", error)
        return _fallo("No se pudo compartir el archivo. Inténtalo de nuevo.")

    logger.info("Archivo compartido: %r (usuario %s).", filename, user_id)

    return {"success": True, "error": None}


# Tipos que puede sostener shared_files (migración 006).
TIPOS_COMPARTIBLES = ("archivo", "grafica", "pdf")


def save_shared_item(
    tipo,
    nombre,
    user_id,
    visible_para_lectores,
    dataframe_json=None,
    analysis_json=None,
    filas=0,
    columnas=0,
    datos_base64=None,
    payload=None,
):
    """
    Inserta una fila nueva en `shared_files` para CUALQUIER tipo
    (migración 006): 'archivo' (datos tabulares), 'grafica' (PNG en
    `datos_base64` + params en `payload`) y 'pdf' (bytes en
    `datos_base64`).

    La revalidación de quién puede compartir vive en los callbacks
    (require_role usuario+); aquí se valida lo que depende del DATO:
    tipo soportado y contenido presente para grafica/pdf.

    Contrato: {"success", "error"}; nunca lanza.
    """

    if tipo not in TIPOS_COMPARTIBLES:
        return _fallo("Tipo de elemento no soportado para compartir.")

    if tipo in ("grafica", "pdf") and not datos_base64:
        return _fallo(
            "El elemento no tiene contenido descargable y no se puede "
            "compartir."
        )

    try:
        client = get_admin_client()
        client.table("shared_files").insert({
            "tipo": tipo,
            "nombre_archivo": nombre,
            "dataframe_json": dataframe_json,
            "analysis_json": analysis_json,
            "filas": filas,
            "columnas": columnas,
            "uploaded_by": user_id,
            "visible_para_lectores": bool(visible_para_lectores),
            "datos_base64": datos_base64,
            "payload": payload,
        }).execute()
    except Exception as error:
        logger.error("Error al guardar %r compartido: %s", tipo, error)
        return _fallo(
            "No se pudo compartir el elemento. Inténtalo de nuevo."
        )

    logger.info(
        "Elemento compartido: %r %r (usuario %s).", tipo, nombre, user_id
    )

    return {"success": True, "error": None}


def _tamano_json(valor):
    """
    Tamaño en bytes de `valor` ya serializado como JSON; None si no se
    puede medir (el INSERT fallará igual y devuelve mensaje genérico).
    """

    try:
        if isinstance(valor, str):
            return len(valor.encode("utf-8"))

        return len(
            json.dumps(valor, ensure_ascii=False, default=str).encode("utf-8")
        )
    except Exception:
        return None


# ============================================================
# LISTAR
# ============================================================

def list_shared_files(rol_usuario):
    """
    Lista los archivos compartidos (columnas ligeras, sin los JSON ni
    los base64). Ordena por fecha de creación descendente.

    Si `rol_usuario` es "lector", la consulta se filtra EN EL SERVIDOR
    por `visible_para_lectores = true`: el lector nunca recibe filas
    ocultas, aunque inspeccione la respuesta HTTP.

    Degradación (migración 006 sin aplicar): si la consulta con la
    columna `tipo` falla, se reintenta SIN ella y todas las filas se
    entregan como tipo 'archivo' — la vista sigue funcionando con el
    comportamiento previo.

    Devuelve una lista ([] si falla la consulta); nunca lanza.
    """

    def _consultar(columnas):
        client = get_admin_client()
        consulta = client.table("shared_files").select(columnas)

        if rol_usuario == "lector":
            consulta = consulta.eq("visible_para_lectores", True)

        respuesta = consulta.order("fecha_creacion", desc=True).execute()

        return list(getattr(respuesta, "data", None) or [])

    try:
        return _consultar(COLUMNAS_LISTADO)
    except Exception as error_sin_tipo:
        # Sin la columna `tipo` (migración 006 pendiente): la vista no
        # se rompe; todo se muestra como archivo hasta aplicar el SQL.
        logger.warning(
            "listado sin columna tipo (¿migración 006 pendiente?): %s",
            error_sin_tipo,
        )

    try:
        filas = _consultar(COLUMNAS_LISTADO_SIN_TIPO)
        return [{**fila, "tipo": "archivo"} for fila in filas]
    except Exception as error:
        logger.error("Error al listar archivos compartidos: %s", error)
        return []


# ============================================================
# OBTENER POR ID
# ============================================================

def get_shared_file_by_id(file_id, rol_usuario):
    """
    Devuelve la fila completa de `shared_files` (incluidos
    dataframe_json, analysis_json y el autor embebido), o None si no
    existe, si la consulta falla, o si el rol es "lector" y el archivo
    NO está marcado como visible para lectores.

    Que el lector reciba None (en vez de la fila) es deliberado: el
    rechazo ocurre en el servidor y no confirma si el archivo existe.
    """

    try:
        client = get_admin_client()
        consulta = (
            client.table("shared_files")
            .select("*, profiles(nombre, correo)")
            .eq("id", file_id)
        )

        if rol_usuario == "lector":
            consulta = consulta.eq("visible_para_lectores", True)

        respuesta = consulta.limit(1).execute()
        filas = getattr(respuesta, "data", None) or []
    except Exception as error:
        logger.error("Error al obtener archivo compartido por ID: %s", error)
        return None

    fila = filas[0] if filas else None

    # Segunda barrera: aunque la consulta ya filtró, se re-verifica la
    # fila para que un cambio de filtro no abra el archivo por error.
    if (
        fila
        and rol_usuario == "lector"
        and not fila.get("visible_para_lectores")
    ):
        logger.warning(
            "Acceso denegado: lector intentó abrir el archivo %r no "
            "visible.",
            file_id,
        )
        return None

    return fila


# ============================================================
# ELIMINAR
# ============================================================

def delete_shared_file(file_id, user_id, rol_usuario) -> dict:
    """
    Elimina un archivo compartido validando en SERVIDOR que quien lo
    pide sea su dueño o admin/superadmin (core.security.
    puede_eliminar_archivo). No se confía en la UI.

    Contrato: {"success", "error"}; nunca lanza.
    """

    try:
        client = get_admin_client()
        respuesta = (
            client.table("shared_files")
            .select("id, uploaded_by")
            .eq("id", file_id)
            .limit(1)
            .execute()
        )
        filas = getattr(respuesta, "data", None) or []
    except Exception as error:
        logger.error("Error al leer archivo compartido %r: %s", file_id, error)
        return _fallo("No se pudo eliminar el archivo. Inténtalo de nuevo.")

    if not filas:
        return _fallo("El archivo ya no está disponible.")

    fila = filas[0]

    if not puede_eliminar_archivo(
        rol_usuario, user_id, fila.get("uploaded_by")
    ):
        logger.warning(
            "Acceso denegado (403): el rol %r intentó eliminar el "
            "archivo %r de %r.",
            rol_usuario,
            file_id,
            fila.get("uploaded_by"),
        )
        return _fallo("No puedes eliminar este archivo.")

    try:
        client.table("shared_files").delete().eq("id", file_id).execute()
    except Exception as error:
        logger.error("Error al eliminar archivo compartido %r: %s", file_id, error)
        return _fallo("No se pudo eliminar el archivo. Inténtalo de nuevo.")

    logger.info(
        "Archivo compartido %r eliminado (usuario %s, rol %r).",
        file_id,
        user_id,
        rol_usuario,
    )

    return {"success": True, "error": None}


# ============================================================
# CAMBIAR LA VISIBILIDAD SIN BORRAR
# ============================================================

def update_shared_visibility(file_id, user_id, rol_usuario, visible) -> dict:
    """
    Cambia `visible_para_lectores` de un elemento YA compartido sin
    eliminarlo ni volver a compartirlo (2026-11-29).

    La autorización se re-valida EN SERVIDOR leyendo `uploaded_by` de la
    base de datos con la MISMA regla que eliminar (dueño o admin+,
    core.security.puede_cambiar_visibilidad). No se confía en la UI: el
    botón solo se oculta, pero el callback puede invocarse a mano.

    Contrato: {"success", "error"}; nunca lanza.
    """

    try:
        client = get_admin_client()
        respuesta = (
            client.table("shared_files")
            .select("id, uploaded_by")
            .eq("id", file_id)
            .limit(1)
            .execute()
        )
        filas = getattr(respuesta, "data", None) or []
    except Exception as error:
        logger.error(
            "Error al leer el compartido %r para visibilidad: %s",
            file_id,
            error,
        )
        return _fallo(
            "No se pudo cambiar la visibilidad. Inténtalo de nuevo."
        )

    if not filas:
        return _fallo("El elemento ya no está disponible.")

    fila = filas[0]

    if not puede_cambiar_visibilidad(
        rol_usuario, user_id, fila.get("uploaded_by")
    ):
        logger.warning(
            "Acceso denegado (403): el rol %r intentó cambiar la "
            "visibilidad del compartido %r de %r.",
            rol_usuario,
            file_id,
            fila.get("uploaded_by"),
        )
        return _fallo("No puedes cambiar la visibilidad de este elemento.")

    try:
        (
            client.table("shared_files")
            .update({"visible_para_lectores": bool(visible)})
            .eq("id", file_id)
            .execute()
        )
    except Exception as error:
        logger.error(
            "Error al cambiar la visibilidad de %r: %s", file_id, error
        )
        return _fallo(
            "No se pudo cambiar la visibilidad. Inténtalo de nuevo."
        )

    logger.info(
        "Compartido %r ahora %s para lectores (usuario %s, rol %r).",
        file_id,
        "visible" if visible else "oculto",
        user_id,
        rol_usuario,
    )

    return {"success": True, "error": None}


# ============================================================
# RECONSTRUIR EL XLSX PARA DESCARGA
# ============================================================

def generar_xlsx(dataframe) -> bytes:
    """
    Genera los bytes de un .xlsx (una hoja, sin índice) a partir de un
    DataFrame ya deserializado y con tipos restaurados.

    Los archivos compartidos NO conservan el binario original (solo el
    dataframe_json): la descarga reconstruye los datos — sin fórmulas ni
    estilos del archivo fuente, pero fieles en los valores y tipos.

    Devuelve b"" ante cualquier fallo o DataFrame vacío (el callback
    decide el mensaje para el usuario); nunca lanza.
    """

    if dataframe is None or getattr(dataframe, "empty", True):
        return b""

    try:
        buffer = io.BytesIO()
        dataframe.to_excel(buffer, index=False, engine="openpyxl")
        return buffer.getvalue()
    except Exception as error:
        logger.error("Error al generar XLSX para descarga: %s", error)
        return b""


def _fallo(mensaje: str) -> dict:
    """Respuesta de fracaso con mensaje listo para la UI."""

    return {"success": False, "error": mensaje}
