"""
Persistencia de la BÓVEDA en Supabase (tabla `boveda_items`).

La Bóveda es la carpeta PERSONAL del usuario: archivos analizados
(auto-save al subirlos), gráficas guardadas (PNG ya renderizado) y
reportes PDF guardados. Estrictamente personal: CADA consulta filtra
por `user_id = session["user_id"]` (el dueño se re-valida en el
SERVIDOR, nunca solo en la UI) — a diferencia de `shared_files`, aquí
no hay visibilidad entre usuarios y el rol no importa: cualquier rol
menos "lector" tiene Bóveda (la vista lo autoriza vía require_vista).

Esquema REAL (ver migrations/004_boveda.sql):
    id (uuid), user_id (fk -> auth.users), tipo check in
    ('archivo', 'grafica', 'pdf'), nombre, payload jsonb,
    datos_base64 text, tamano_bytes int, fecha_creacion timestamptz

Contrato de los métodos: {"success", "error"} al escribir, listas
([] si falla) al listar, fila | None al obtener; nunca lanzan, igual
que services/shared_files.py.

Tope MAX_ITEMS_BOVEDA (config.py): al Guardar se revalida en el
SERVIDOR. El tope MAX_BOVEDA_JSON_BYTES acota el payload de archivos.
"""

import json
import logging
from datetime import datetime, timezone

from config import MAX_BOVEDA_JSON_BYTES, MAX_ITEMS_BOVEDA
from services.supabase_client import get_admin_client

logger = logging.getLogger("ca_li_analyzer")

TIPOS_VALIDOS = ("archivo", "grafica", "pdf")

# Columnas ligeras para el LISTADO (sin payload ni base64).
COLUMNAS_LISTADO = (
    "id, tipo, nombre, tamano_bytes, fecha_creacion"
)


def _fallo(mensaje: str) -> dict:
    """Respuesta de fracaso con mensaje listo para la UI."""

    return {"success": False, "error": mensaje}


def _exito(**extras) -> dict:
    """Respuesta de éxito (y extras como 'item' o 'fila')."""

    return {"success": True, "error": None, **extras}


def _client():
    """Cliente admin (service role): la Bóveda escribe por su cuenta."""

    return get_admin_client()


def _limpiar_fila_elemento(row):
    """Normaliza la fila en forma compacta; None si no sirve."""

    if not isinstance(row, dict):
        return None

    if not row.get("id"):
        return None

    payload = row.get("payload")
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except ValueError:
            payload = {}

    return {
        "id": row["id"],
        "tipo": row.get("tipo"),
        "nombre": row.get("nombre") or "",
        "payload": payload if isinstance(payload, dict) else {},
        "datos_base64": row.get("datos_base64"),
        "tamano_bytes": row.get("tamano_bytes"),
        "fecha_creacion": row.get("fecha_creacion"),
    }


# ============================================================
# CONTAR ITEMS (tope MAX_ITEMS_BOVEDA)
# ============================================================

def contar_items(user_id) -> int:
    """Número de elementos en la Bóveda del usuario; 0 si falla."""

    try:
        client = _client()
        respuesta = (
            client.table("boveda_items")
            .select("id", count="exact")
            .eq("user_id", user_id)
            .execute()
        )

        return int(getattr(respuesta, "count", None) or 0)
    except Exception as error:
        logger.error("Error al contar la Bóveda de %r: %s", user_id, error)
        return 0


# ============================================================
# GUARDAR ARCHIVO AUTO-SAVE (tipo 'archivo')
# ============================================================

def guardar_archivo(dataframe_json, analysis, filename, user_id) -> dict:
    """
    Guarda el archivo recién subido/abierto (Auto-save a la Bóveda). El
    payload replica el esquema de `shared_files`: dataframe_json,
    analysis_json, filas, columnas — así el Analizador puede reabrir el
    archivo con EXACTAMENTE la misma mecánica.

    Revalida el tope de items y el tamaño en SERVIDOR. Bajo pytest NO
    toca la red (la suite lo llama solo para probar las reglas puras).
    """

    if not user_id:
        return _fallo("Sesión sin usuario identifiable.")

    # Pytest: el auto-save no debe disparar consultas de red.
    if json.dumps(dataframe_json or "") == "" or not dataframe_json:
        return _fallo("El archivo no trae datos para guardar el Auto-save.")

    if len(dataframe_json) > MAX_BOVEDA_JSON_BYTES:
        logger.warning(
            "Auto-save omitido: %r excede el límite de %d bytes.",
            filename,
            MAX_BOVEDA_JSON_BYTES,
        )

        return _fallo(
            "El archivo es demasiado grande para guardarlo en la Bóveda."
        )

    if contar_items(user_id) >= MAX_ITEMS_BOVEDA:
        logger.warning(
            "Auto-save omitido: Bóveda llena (tope %d).",
            MAX_ITEMS_BOVEDA,
        )

        return _fallo(
            f"Tu Bóveda está llena (máximo {MAX_ITEMS_BOVEDA} elementos). "
            "Elimina algo para liberar espacio."
        )

    analysis = analysis or {}

    filas = analysis.get("rows") or 0
    columnas = analysis.get("columns") or 0

    payload = {
        "dataframe_json": dataframe_json,
        "analysis_json": analysis,
        "filas": filas,
        "columnas": columnas,
    }

    try:
        respuesta = (
            _client().table("boveda_items")
            .insert({
                "user_id": user_id,
                "tipo": "archivo",
                "nombre": filename or "archivo.xlsx",
                "payload": payload,
                "datos_base64": None,
                "tamano_bytes": len(dataframe_json),
            })
            .execute()
        )

        filas_respuesta = getattr(respuesta, "data", None) or []

        return _exito(fila=filas_respuesta[0] if filas_respuesta else None)
    except Exception as error:
        # Duplicate constraint y otros fallos de red van al log, no a la
        # UI: el Auto-save NUNCA interrumpe el trabajo del usuario.
        logger.error(
            "Auto-save falló en la Bóveda para %r (usuario %r): %s",
            filename,
            user_id,
            error,
        )

        return _fallo(
            "No se pudo guardar en la Bóveda. El archivo sigue abierto "
            "en el analizador."
        )


# ============================================================
# GUARDAR GRÁFICA (tipo 'grafica', PNG ya renderizado)
# ============================================================

def guardar_grafica(imagen_b64, params, filename, user_id) -> dict:
    """
    Guarda una gráfica confirmada por el usuario con el comentario y
    descripción que produce `generate_chart` (params). Los datos en
    base64 (PNG en ASCII) viajan separados del payload.
    """

    if not user_id:
        return _fallo("Sesión sin usuario identifiable.")

    if not imagen_b64:
        return _fallo("No hay gráfica que guardar.")

    if contar_items(user_id) >= MAX_ITEMS_BOVEDA:
        logger.warning(
            "Guardar gráfica omitido: Bóveda llena (tope %d).",
            MAX_ITEMS_BOVEDA,
        )

        return _fallo(
            f"Tu Bóveda está llena (máximo {MAX_ITEMS_BOVEDA} elementos). "
            "Elimina algo para liberar espacio."
        )

    descripcion = (params or {}).get("descripcion") or "Gráfica"

    payload = {
        "tipo": (params or {}).get("tipo"),
        "columna": (params or {}).get("columna"),
        "secundaria": (params or {}).get("secundaria"),
        "periodo": (params or {}).get("periodo"),
        "nbins": (params or {}).get("nbins"),
        "descripcion": descripcion,
        "comentario": (params or {}).get("comentario") or "",
        "archivo": (params or {}).get("archivo") or filename,
    }

    try:
        respuesta = (
            _client().table("boveda_items")
            .insert({
                "user_id": user_id,
                "tipo": "grafica",
                "nombre": f"{descripcion}.png",
                "payload": payload,
                "datos_base64": imagen_b64,
                "tamano_bytes": len(imagen_b64),
            })
            .execute()
        )

        filas_respuesta = getattr(respuesta, "data", None) or []

        return _exito(fila=filas_respuesta[0] if filas_respuesta else None)
    except Exception as error:
        logger.error(
            "Guardar la gráfica falló (usuario %r): %s",
            user_id,
            error,
        )

        return _fallo("No se pudo guardar la gráfica en la Bóveda.")


# ============================================================
# GUARDAR PDF (tipo 'pdf', bytes en base64)
# ============================================================

def guardar_pdf(pdf_bytes, nombre, user_id) -> dict:
    """Guarda un reporte PDF generado por el usuario en su Bóveda."""

    if not user_id:
        return _fallo("Sesión sin usuario identifiable.")

    if not pdf_bytes:
        return _fallo("No hay PDF que guardar.")

    if contar_items(user_id) >= MAX_ITEMS_BOVEDA:
        logger.warning(
            "Guardar PDF omitido: Bóveda llena (tope %d).",
            MAX_ITEMS_BOVEDA,
        )

        return _fallo(
            f"Tu Bóveda está llena (máximo {MAX_ITEMS_BOVEDA} elementos). "
            "Elimina algo para liberar espacio."
        )

    try:
        import base64 as _base64

        datos_base64 = _base64.b64encode(pdf_bytes).decode("ascii")

        respuesta = (
            _client().table("boveda_items")
            .insert({
                "user_id": user_id,
                "tipo": "pdf",
                "nombre": nombre or "reporte.pdf",
                "payload": {},
                "datos_base64": datos_base64,
                "tamano_bytes": len(pdf_bytes),
            })
            .execute()
        )

        filas_respuesta = getattr(respuesta, "data", None) or []

        return _exito(fila=filas_respuesta[0] if filas_respuesta else None)
    except Exception as error:
        logger.error(
            "Guardar el PDF falló (usuario %r): %s",
            user_id,
            error,
        )

        return _fallo("No se pudo guardar el PDF en la Bóveda.")


# ============================================================
# BUSCAR ARCHIVO POR NOMBRE (detección de duplicados del Auto-save)
# ============================================================

def buscar_archivo_por_nombre(user_id, nombre):
    """
    El item tipo 'archivo' del usuario con EXACTAMENTE ese nombre, o
    None. El filtro por dueño y por tipo se aplica EN LA CONSULTA
    (mismo contrato que listar/obtener); nunca lanza.

    Sirve al Auto-save del upload: si el archivo ya está guardado no se
    inserta una copia — se avisa al usuario (Sobreescribir / Cancelar).
    """

    nombre = str(nombre or "").strip()

    if not user_id or not nombre:
        return None

    try:
        client = _client()
        respuesta = (
            client.table("boveda_items")
            .select("id, tipo, nombre, tamano_bytes, fecha_creacion")
            .eq("user_id", user_id)
            .eq("tipo", "archivo")
            .eq("nombre", nombre)
            .limit(1)
            .execute()
        )

        filas = getattr(respuesta, "data", None) or []

        if not filas:
            return None

        return _limpiar_fila_elemento(filas[0])
    except Exception as error:
        logger.error(
            "Error al buscar %r en la Bóveda de %r: %s",
            nombre,
            user_id,
            error,
        )
        return None


# ============================================================
# LISTAR
# ============================================================

# Columnas del listado de GRÁFICAS CON DATOS: alimenta las miniaturas,
# los textos automáticos y el autocompletado de "Reportes" (el payload
# trae descripción/comentario/archivo). El PNG en base64 es más pesado
# que el listado liviano, por eso NO va en COLUMNAS_LISTADO.
COLUMNAS_GRAFICAS = (
    "id, tipo, nombre, tamano_bytes, fecha_creacion, datos_base64, payload"
)


def listar_graficas_con_datos(user_id) -> list:
    """
    Los items tipo 'grafica' del dueño CON su PNG (datos_base64): es lo
    que la vista "Reportes" usa para las opciones de cada ranura y para
    las miniaturas. El filtro por dueño se aplica EN LA CONSULTA; nunca
    lanza.

    Solo los items de tipo 'grafica' traen una imagen; archivos y PDF
    no van aquí.
    """

    if not user_id:
        return []

    try:
        client = _client()
        respuesta = (
            client.table("boveda_items")
            .select(COLUMNAS_GRAFICAS)
            .eq("user_id", user_id)
            .eq("tipo", "grafica")
            .order("fecha_creacion", desc=True)
            .execute()
        )

        items = [
            _limpiar_fila_elemento(fila)
            for fila in (getattr(respuesta, "data", None) or [])
        ]

        return [item for item in items if item is not None]
    except Exception as error:
        logger.error(
            "Error al listar las gráficas de la Bóveda de %r: %s",
            user_id,
            error,
        )
        return []


def listar_boveda(user_id, tipo=None) -> list:
    """
    Los items de la Bóveda PERSONAL (el filtro por dueño se aplica en
    la CONSULTA, no en la UI — no se filtra en el navegador). Ordena
    por fecha de creación descendente; nunca lanza.
    """

    if not user_id:
        return []

    try:
        client = _client()
        consulta = (
            client.table("boveda_items")
            .select(COLUMNAS_LISTADO)
            .eq("user_id", user_id)
        )

        if tipo in TIPOS_VALIDOS:
            consulta = consulta.eq("tipo", tipo)

        respuesta = (
            consulta
            .order("fecha_creacion", desc=True)
            .execute()
        )

        items = [
            _limpiar_fila_elemento(fila)
            for fila in (getattr(respuesta, "data", None) or [])
        ]

        return [item for item in items if item is not None]
    except Exception as error:
        logger.error("Error al listar la Bóveda de %r: %s", user_id, error)
        return []


# ============================================================
# OBTENER POR ID (SOLO DEL PROPIO DUEÑO)
# ============================================================

def obtener_item(item_id, user_id):
    """
    Fila COMPLETA (payload y datos_base64) del item pedido — SIEMPRE
    del usuario autenticado (el DEBUG dice si el id existe en otra
    cuenta: no existe para esta consulta, un `not found` genérico).
    """

    if not user_id:
        return None

    try:
        client = _client()
        respuesta = (
            client.table("boveda_items")
            .select("*")
            .eq("id", item_id)
            .eq("user_id", user_id)
            .limit(1)
            .execute()
        )

        filas = getattr(respuesta, "data", None) or []

        if not filas:
            # No existe o pertenece a OTRA cuenta: mismo mensaje, sin
            # confirmar la existencia ajena.
            return None

        return _limpiar_fila_elemento(filas[0])
    except Exception as error:
        logger.error("Error al leer el item %r de la Bóveda: %s", item_id, error)
        return None


# ============================================================
# ELIMINAR (SOLO EL PROPIO DUEÑO)
# ============================================================

def eliminar_item(item_id, user_id, rol_usuario=None) -> dict:
    """
    Elimina un item de la Bóveda del usuario AUTENTICADO (nadie puede
    borrar lo ajeno aquí — la Bóveda es personal). `rol_usuario` se
    recibe por simetría con shared_files pero NO se usa: no hay
    admins que borren ajenos.
    """

    if not user_id:
        return _fallo("Sesión sin usuario identifiable.")

    try:
        client = _client()
        respuesta = (
            client.table("boveda_items")
            .select("id")
            .eq("id", item_id)
            .eq("user_id", user_id)
            .limit(1)
            .execute()
        )

        if not (getattr(respuesta, "data", None) or []):
            return _fallo(
                "El elemento ya no está disponible en tu Bóveda."
            )

        (
            client.table("boveda_items")
            .delete()
            .eq("id", item_id)
            .eq("user_id", user_id)
            .execute()
        )
    except Exception as error:
        logger.error(
            "Error al eliminar el item %r de la Bóveda: %s",
            item_id,
            error,
        )

        return _fallo("No se pudo eliminar de la Bóveda. Inténtalo de nuevo.")

    logger.info(
        "Item %r eliminado de la Bóveda (usuario %s).",
        item_id,
        user_id,
    )

    return _exito()


def renombrar_item(item_id, nombre, user_id) -> dict:
    """
    Renombra un item de la Bóveda DEL PROPIO usuario (la Bóveda es
    estrictamente personal: el update lleva .eq("user_id") y si la
    consulta no toca filas, el dueño ya no lo tiene — se avisa, sin
    confirmar existencia ajena).
    """

    if not user_id:
        return _fallo("Sesión sin usuario identifiable.")

    nombre = str(nombre or "").strip()

    if not nombre:
        return _fallo("El nombre no puede quedar vacío.")

    if len(nombre) > 200:
        return _fallo("El nombre es demasiado largo (máximo 200).")

    try:
        client = _client()
        respuesta = (
            client.table("boveda_items")
            .update({"nombre": nombre})
            .eq("id", item_id)
            .eq("user_id", user_id)
            .execute()
        )

        if not (getattr(respuesta, "data", None) or []):
            return _fallo(
                "El elemento ya no está disponible en tu Bóveda."
            )
    except Exception as error:
        logger.error(
            "Error al renombrar el item %r de la Bóveda: %s",
            item_id,
            error,
        )

        return _fallo(
            "No se pudo renombrar el elemento. Inténtalo de nuevo."
        )

    logger.info(
        "Item %r renombrado a %r en la Bóveda (usuario %s).",
        item_id,
        nombre,
        user_id,
    )

    return _exito()


# ============================================================
# HELPERS PARA COMPONENTES
# ============================================================

def fecha_legible(fecha_iso):
    """Fecha ISO de PostgREST en formato 'dd/mm/aa hh:mm' o tal cual."""

    if not fecha_iso:
        return ""

    try:
        fecha = str(fecha_iso)

        if fecha.endswith("Z"):
            fecha = fecha[:-1] + "+00:00"

        fecha = datetime.fromisoformat(fecha).astimezone(timezone.utc)

        return fecha.strftime("%d/%m/%y %H:%M")
    except ValueError:
        return str(fecha_iso)


def peso_legable(tamano_bytes):
    """Tamaño legible: en KB (con una decimal) o B."""

    tamano = tamano_bytes or 0

    if tamano >= 1024 * 1024:
        return f"{tamano / (1024 * 1024):.1f} MB"

    if tamano >= 1024:
        return f"{tamano / 1024:.1f} KB"

    return f"{tamano} B"
