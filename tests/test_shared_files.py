"""
Pruebas de services/shared_files.py (archivos compartidos).

Cubren las dos capas que el servidor debe garantizar por sí solo:
    - El filtro de visibilidad del lector se aplica EN LA CONSULTA
      (list_shared_files y get_shared_file_by_id), no solo en la UI.
    - La eliminación re-valida dueño o admin+ contra la base de datos.

Todas usan clientes fake: NUNCA se hace una llamada de red real (los
tests cargan .env, así que un mock olvidado consultaría Supabase).
"""

from types import SimpleNamespace

import services.shared_files as shared_files


# ================================================================
# FAKES
# ================================================================

class FakeQuery:
    """
    Cliente falso encadenable que REGISTRA las llamadas: así se puede
    verificar que la consulta aplicó el filtro de visibilidad en el
    servidor (no basta con que el resultado "parezca" filtrado).
    """

    def __init__(self, rows=None):
        self.rows = rows if rows is not None else []
        self.inserted_payload = None
        self.selected = None
        self.filters = []
        self.ordered = None
        self.limited = None
        self.deleted = False
        self.updated = None

    def table(self, name):
        return self

    def insert(self, payload):
        self.inserted_payload = payload
        return self

    def select(self, columns):
        self.selected = columns
        return self

    def eq(self, column, value):
        self.filters.append((column, value))
        return self

    def order(self, column, desc=False):
        self.ordered = (column, desc)
        return self

    def limit(self, cantidad):
        self.limited = cantidad
        return self

    def delete(self):
        self.deleted = True
        return self

    def update(self, cambios):
        self.updated = cambios
        return self

    def execute(self):
        return SimpleNamespace(data=self.rows)


class FakeFailingQuery(FakeQuery):
    def execute(self):
        raise RuntimeError("detalle tecnico que no debe llegar a la UI")


class FakeDeleteFailingQuery(FakeQuery):
    """La lectura funciona; el DELETE falla."""

    def __init__(self, rows):
        super().__init__(rows)
        self._ejecuciones = 0

    def execute(self):
        self._ejecuciones += 1

        if self._ejecuciones == 1:
            return SimpleNamespace(data=self.rows)

        raise RuntimeError("fallo al borrar")


class FakeUpdateFailingQuery(FakeQuery):
    """La lectura funciona; el UPDATE de visibilidad falla."""

    def __init__(self, rows):
        super().__init__(rows)
        self._ejecuciones = 0

    def execute(self):
        self._ejecuciones += 1

        if self._ejecuciones == 1:
            return SimpleNamespace(data=self.rows)

        raise RuntimeError("fallo al actualizar")


def _usar(monkeypatch, fake):
    monkeypatch.setattr(shared_files, "get_admin_client", lambda: fake)
    return fake


ARCHIVO = {
    "id": "archivo-1",
    "nombre_archivo": "ventas.xlsx",
    "uploaded_by": "dueno-id",
    "visible_para_lectores": False,
}


# ================================================================
# GUARDAR
# ================================================================

def test_save_inserta_visibilidad_explicita_true(monkeypatch):
    fake = _usar(monkeypatch, FakeQuery())

    resultado = shared_files.save_shared_file(
        '{"a": 1}', {"rows": 1}, "ventas.xlsx", "u1", 10, 3,
        visible_para_lectores=True,
    )

    assert resultado == {"success": True, "error": None}
    assert fake.inserted_payload["visible_para_lectores"] is True
    assert fake.inserted_payload["nombre_archivo"] == "ventas.xlsx"
    assert fake.inserted_payload["uploaded_by"] == "u1"
    assert fake.inserted_payload["filas"] == 10


def test_save_inserta_visibilidad_explicita_false(monkeypatch):
    # El código SIEMPRE manda el valor; no depende del default de la
    # columna (la migración 002 lo deja en false como segunda barrera).
    fake = _usar(monkeypatch, FakeQuery())

    shared_files.save_shared_file(
        "{}", {}, "x.xlsx", "u1", 1, 1, visible_para_lectores=False,
    )

    assert fake.inserted_payload["visible_para_lectores"] is False


def test_save_rechaza_json_demasiado_grande(monkeypatch):
    fake = _usar(monkeypatch, FakeQuery())

    enorme = "x" * (shared_files.MAX_SHARED_JSON_BYTES + 1)

    resultado = shared_files.save_shared_file(
        enorme, {}, "grande.xlsx", "u1", 1, 1, visible_para_lectores=False,
    )

    assert resultado["success"] is False
    assert "demasiado grande" in resultado["error"]
    # No debe intentar insertar.
    assert fake.inserted_payload is None


def test_save_falla_con_mensaje_generico_sin_detalle_tecnico(monkeypatch):
    _usar(monkeypatch, FakeFailingQuery())

    resultado = shared_files.save_shared_file(
        "{}", {}, "x.xlsx", "u1", 1, 1, visible_para_lectores=False,
    )

    assert resultado["success"] is False
    assert "detalle tecnico" not in resultado["error"]
    assert "Inténtalo de nuevo" in resultado["error"]


# ================================================================
# LISTAR (filtro del lector EN EL SERVIDOR)
# ================================================================

def test_list_sin_rol_lector_no_filtra_visibilidad(monkeypatch):
    filas = [dict(ARCHIVO, visible_para_lectores=False)]
    fake = _usar(monkeypatch, FakeQuery(filas))

    resultado = shared_files.list_shared_files("admin")

    assert resultado == filas
    assert ("visible_para_lectores", True) not in fake.filters
    assert fake.ordered == ("fecha_creacion", True)


def test_list_lector_aplica_filtro_en_la_consulta(monkeypatch):
    fake = _usar(monkeypatch, FakeQuery([]))

    shared_files.list_shared_files("lector")

    assert ("visible_para_lectores", True) in fake.filters


def test_list_lector_solo_recibe_archivos_visibles(monkeypatch):
    # El fake SÍ filtra por las condiciones registradas, emulando a
    # PostgREST: un archivo oculto nunca llega al llamador.
    class FakeFiltrador(FakeQuery):
        def execute(self):
            filas = self.rows

            for columna, valor in self.filters:
                filas = [f for f in filas if f.get(columna) == valor]

            return SimpleNamespace(data=filas)

    filas = [
        dict(ARCHIVO, id="visible", visible_para_lectores=True),
        dict(ARCHIVO, id="oculto", visible_para_lectores=False),
    ]

    _usar(monkeypatch, FakeFiltrador(filas))

    resultado = shared_files.list_shared_files("lector")

    assert [fila["id"] for fila in resultado] == ["visible"]


# ================================================================
# GUARDAR GRÁFICAS Y PDF (save_shared_item, migración 006)
# ================================================================

def test_save_shared_item_grafica_inserta_tipo_y_bytes(monkeypatch):
    fake = _usar(monkeypatch, FakeQuery())

    resultado = shared_files.save_shared_item(
        "grafica",
        "barras.png",
        "u1",
        True,
        datos_base64="aGVsbG8=",
        payload={"tipo": "bar", "columna": "Ventas"},
    )

    assert resultado == {"success": True, "error": None}
    assert fake.inserted_payload["tipo"] == "grafica"
    assert fake.inserted_payload["datos_base64"] == "aGVsbG8="
    assert fake.inserted_payload["payload"] == {"tipo": "bar", "columna": "Ventas"}
    assert fake.inserted_payload["visible_para_lectores"] is True
    assert fake.inserted_payload["uploaded_by"] == "u1"


def test_save_shared_item_pdf_inserta_bytes(monkeypatch):
    fake = _usar(monkeypatch, FakeQuery())

    resultado = shared_files.save_shared_item(
        "pdf", "reporte.pdf", "u1", False, datos_base64="JVBERi0="
    )

    assert resultado["success"] is True
    assert fake.inserted_payload["tipo"] == "pdf"
    assert fake.inserted_payload["datos_base64"] == "JVBERi0="
    assert fake.inserted_payload["visible_para_lectores"] is False


def test_save_shared_item_rechaza_tipo_desconocido(monkeypatch):
    fake = _usar(monkeypatch, FakeQuery())

    resultado = shared_files.save_shared_item(
        "video", "clip.mp4", "u1", True, datos_base64="aGVsbG8="
    )

    assert resultado["success"] is False
    assert fake.inserted_payload is None  # nunca llegó a la red


def test_save_shared_item_rechaza_sin_contenido(monkeypatch):
    """Gráfica/PDF sin datos_base64 NO se comparte (fila sin bytes)."""

    fake = _usar(monkeypatch, FakeQuery())

    resultado = shared_files.save_shared_item(
        "grafica", "vacia.png", "u1", True, datos_base64=None
    )

    assert resultado["success"] is False
    assert fake.inserted_payload is None


def test_save_shared_item_fallo_de_red_mensaje_generico(monkeypatch):
    _usar(monkeypatch, FakeFailingQuery())

    resultado = shared_files.save_shared_item(
        "pdf", "r.pdf", "u1", False, datos_base64="JVBERi0="
    )

    assert resultado["success"] is False
    # El detalle técnico NO se expone al usuario.
    assert "RuntimeError" not in resultado["error"]
    assert "fallo" not in resultado["error"].lower()


# ================================================================
# LISTADO CON DEGRADACIÓN (migración 006 sin aplicar)
# ================================================================

def test_list_degrada_sin_columna_tipo(monkeypatch):
    """
    Si la consulta con `tipo` falla (migración 006 pendiente), el
    listado se reintenta SIN la columna y entrega todo como 'archivo':
    la vista sigue funcionando con el comportamiento previo.
    """

    class FakePrimeroFalla(FakeQuery):
        def execute(self):
            if self.selected and "tipo" in self.selected:
                raise RuntimeError("column tipo does not exist")

            return SimpleNamespace(data=self.rows)

    fake = FakePrimeroFalla([dict(ARCHIVO, id="a1")])
    _usar(monkeypatch, fake)

    resultado = shared_files.list_shared_files("admin")

    assert [fila["id"] for fila in resultado] == ["a1"]
    assert resultado[0]["tipo"] == "archivo"


def test_list_vacio_y_fallo_devuelven_lista(monkeypatch):
    _usar(monkeypatch, FakeQuery(None))
    assert shared_files.list_shared_files("usuario") == []

    _usar(monkeypatch, FakeFailingQuery())
    assert shared_files.list_shared_files("usuario") == []


# ================================================================
# OBTENER POR ID (rechazo del lector EN EL SERVIDOR)
# ================================================================

def test_get_admin_obtiene_cualquier_archivo(monkeypatch):
    _usar(monkeypatch, FakeQuery([ARCHIVO]))

    assert shared_files.get_shared_file_by_id("archivo-1", "admin") == ARCHIVO


def test_get_lector_solo_obtiene_visibles(monkeypatch):
    visible = dict(ARCHIVO, visible_para_lectores=True)
    fake = _usar(monkeypatch, FakeQuery([visible]))

    resultado = shared_files.get_shared_file_by_id("archivo-1", "lector")

    assert resultado == visible
    assert ("visible_para_lectores", True) in fake.filters


def test_get_lector_archivo_oculto_se_rechaza(monkeypatch):
    # Segunda barrera: aunque el fake devolviera la fila (ignorando el
    # filtro), el servicio vuelve a verificar la columna y devuelve None.
    _usar(monkeypatch, FakeQuery([ARCHIVO]))

    assert shared_files.get_shared_file_by_id("archivo-1", "lector") is None


def test_get_inexistente_o_fallo_devuelve_none(monkeypatch):
    _usar(monkeypatch, FakeQuery([]))
    assert shared_files.get_shared_file_by_id("x", "admin") is None

    _usar(monkeypatch, FakeFailingQuery())
    assert shared_files.get_shared_file_by_id("x", "admin") is None


# ================================================================
# ELIMINAR (dueño o admin+)
# ================================================================

def test_delete_dueno_puede_eliminar_su_archivo(monkeypatch):
    fake = _usar(monkeypatch, FakeQuery([{"id": "a", "uploaded_by": "u1"}]))

    resultado = shared_files.delete_shared_file("a", "u1", "usuario")

    assert resultado == {"success": True, "error": None}
    assert fake.deleted is True


def test_delete_admin_puede_eliminar_archivo_ajeno(monkeypatch):
    fake = _usar(monkeypatch, FakeQuery([{"id": "a", "uploaded_by": "otro"}]))

    resultado = shared_files.delete_shared_file("a", "u1", "admin")

    assert resultado["success"] is True
    assert fake.deleted is True


def test_delete_usuario_no_puede_eliminar_archivo_ajeno(monkeypatch):
    fake = _usar(monkeypatch, FakeQuery([{"id": "a", "uploaded_by": "otro"}]))

    resultado = shared_files.delete_shared_file("a", "u1", "usuario")

    assert resultado["success"] is False
    assert "No puedes eliminar" in resultado["error"]
    assert fake.deleted is False


def test_delete_archivo_inexistente(monkeypatch):
    _usar(monkeypatch, FakeQuery([]))

    resultado = shared_files.delete_shared_file("a", "u1", "admin")

    assert resultado["success"] is False
    assert "ya no está disponible" in resultado["error"]


def test_delete_fallo_tecnico_devuelve_generico(monkeypatch):
    _usar(monkeypatch, FakeFailingQuery())

    resultado = shared_files.delete_shared_file("a", "u1", "admin")

    assert resultado["success"] is False
    assert "detalle tecnico" not in resultado["error"]
    assert "Inténtalo de nuevo" in resultado["error"]


def test_delete_fallo_al_borrar_devuelve_generico(monkeypatch):
    _usar(monkeypatch, FakeDeleteFailingQuery([{"id": "a", "uploaded_by": "u1"}]))

    resultado = shared_files.delete_shared_file("a", "u1", "usuario")

    assert resultado["success"] is False
    assert "fallo al borrar" not in resultado["error"]
    assert "Inténtalo de nuevo" in resultado["error"]


# ================================================================
# CAMBIAR VISIBILIDAD SIN BORRAR (2026-11-29)
# ================================================================

def test_update_visibilidad_dueno_puede_mostrar_y_ocultar(monkeypatch):
    fake = _usar(
        monkeypatch, FakeQuery([{"id": "a", "uploaded_by": "u1"}])
    )

    resultado = shared_files.update_shared_visibility(
        "a", "u1", "usuario", True
    )

    assert resultado == {"success": True, "error": None}
    assert fake.updated == {"visible_para_lectores": True}
    # Cambiar la visibilidad NO borra la fila.
    assert fake.deleted is False


def test_update_visibilidad_admin_puede_con_ajenos(monkeypatch):
    fake = _usar(
        monkeypatch, FakeQuery([{"id": "a", "uploaded_by": "otro"}])
    )

    resultado = shared_files.update_shared_visibility(
        "a", "u1", "admin", False
    )

    assert resultado["success"] is True
    assert fake.updated == {"visible_para_lectores": False}


def test_update_visibilidad_usuario_no_puede_con_ajenos(monkeypatch):
    fake = _usar(
        monkeypatch, FakeQuery([{"id": "a", "uploaded_by": "otro"}])
    )

    resultado = shared_files.update_shared_visibility(
        "a", "u1", "usuario", True
    )

    assert resultado["success"] is False
    assert "No puedes cambiar la visibilidad" in resultado["error"]
    assert fake.updated is None


def test_update_visibilidad_inexistente(monkeypatch):
    _usar(monkeypatch, FakeQuery([]))

    resultado = shared_files.update_shared_visibility(
        "a", "u1", "admin", True
    )

    assert resultado["success"] is False
    assert "ya no está disponible" in resultado["error"]


def test_update_visibilidad_fallo_de_lectura_generico(monkeypatch):
    _usar(monkeypatch, FakeFailingQuery())

    resultado = shared_files.update_shared_visibility(
        "a", "u1", "admin", True
    )

    assert resultado["success"] is False
    assert "detalle tecnico" not in resultado["error"]
    assert "Inténtalo de nuevo" in resultado["error"]


def test_update_visibilidad_fallo_al_actualizar_generico(monkeypatch):
    _usar(
        monkeypatch,
        FakeUpdateFailingQuery([{"id": "a", "uploaded_by": "u1"}]),
    )

    resultado = shared_files.update_shared_visibility(
        "a", "u1", "usuario", True
    )

    assert resultado["success"] is False
    assert "fallo al actualizar" not in resultado["error"]
    assert "Inténtalo de nuevo" in resultado["error"]
