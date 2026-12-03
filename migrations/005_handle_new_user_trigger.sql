-- ============================================================
-- 005 · Trigger handle_new_user (fila de profiles al crear usuario)
-- ============================================================
-- La ALTA de usuarios ya NO es por invitación por correo (el SMTP
-- integrado del free tier de Supabase solo permite unos pocos correos
-- por hora y devolvía HTTP 429 "email rate limit exceeded"): la app
-- GENERA la contraseña server-side y crea al usuario YA CONFIRMADO
-- con la Admin API (services/user_admin.py::crear_usuario).
--
-- Para que el login funcione, public.profiles DEBE tener una fila por
-- cada usuario de auth.users: este trigger la crea automáticamente y
-- por defecto (rol 'usuario', estado 'activo', correo desde new.email,
-- nombre desde el metadata); después la app actualiza nombre/rol/
-- puesto con un upsert (services/user_admin.py::_guardar_perfil).
--
-- OJO: el esquema REAL de este proyecto ya tenía este trigger aplicado
-- a mano (función handle_new_user, verificado el 2026-11-05); este
-- archivo lo deja idéntico para tenerlo versionado en el repo.
--
-- SIN esta migración aplicada: crear usuario da HTTP 500 "Database
-- error saving new user" y el perfil nunca aparece en el panel.
--
-- Necesita las columnas de 001_panel_administracion.sql (nombre, rol,
-- puesto, estado). Ejecutar en el SQL EDITOR de Supabase.
-- ============================================================

CREATE OR REPLACE FUNCTION public.handle_new_user()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
BEGIN
    -- Esquema REAL de profiles (verificado el 2026-11-05 con
    -- information_schema): id/nombre/correo/rol/estado son NOT NULL;
    -- nombre y correo sin default (por eso el INSERT debe cubrirlos),
    -- rol default 'usuario' y estado default 'activo'.
    -- nombre sale del metadata si la Admin API lo trae; el listado del
    -- panel toma el correo de auth.users, pero la columna local es
    -- obligatoria y se llena desde new.email.
    INSERT INTO public.profiles (id, nombre, correo, rol, estado)
    VALUES (
        new.id,
        coalesce(new.raw_user_meta_data ->> 'nombre', ''),
        new.email,
        'usuario',
        'activo'
    );
    RETURN new;
END;
$$;

-- Recrear el trigger en auth.users. Si existía una versión vieja
-- (p. ej. apuntando a una función ya eliminada — causa del 500
-- "Database error saving new user" observado el 27-oct-2026), el
-- DROP la limpia primero.
DROP TRIGGER IF EXISTS on_auth_user_created ON auth.users;

CREATE TRIGGER on_auth_user_created
    AFTER INSERT ON auth.users
    FOR EACH ROW
    EXECUTE FUNCTION public.handle_new_user();

-- ------------------------------------------------------------
-- GRANTS de public.profiles: la app lee/escribe perfiles con la
-- service_role key (get_admin_client()); sin este GRANT el panel
-- degrada y las escrituras fallan.
-- ------------------------------------------------------------

GRANT SELECT, INSERT, UPDATE, DELETE ON public.profiles TO service_role;
