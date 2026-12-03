-- ============================================================
-- 001 · Panel de Administración: columnas de public.profiles
-- ============================================================
-- EJECUTAR ESTE ARCHIVO EN EL SQL EDITOR DE SUPABASE (proyecto de la
-- empresa). La vista de Administración (components/administrator.py +
-- services/user_admin.py) depende de estas columnas:
--
--     nombre  -> mostrado en la tarjeta de cada usuario
--     puesto  -> "puesto en la empresa" (formulario de alta/edición)
--     estado -> 'activo' | 'inactivo'; los inactivos NO pueden iniciar
--               sesión (services/supabase_client.py::sign_in lo revisa)
--
-- Sin esta migración la app NO se rompe: el listado degrada (sin
-- nombre/puesto/estado), pero crear/editar/desactivar fallarán con un
-- mensaje claro hasta aplicarla.

ALTER TABLE public.profiles
    ADD COLUMN IF NOT EXISTS nombre text DEFAULT '';

ALTER TABLE public.profiles
    ADD COLUMN IF NOT EXISTS puesto text DEFAULT '';

ALTER TABLE public.profiles
    ADD COLUMN IF NOT EXISTS estado text NOT NULL DEFAULT 'activo';

-- Restricción: solo valores válidos para estado.
ALTER TABLE public.profiles
    DROP CONSTRAINT IF EXISTS profiles_estado_valido;

ALTER TABLE public.profiles
    ADD CONSTRAINT profiles_estado_valido
    CHECK (estado IN ('activo', 'inactivo'));

-- ============================================================
-- OPCIONAL (recomendado): FK con ON DELETE CASCADE
-- ============================================================
-- Al eliminar un usuario desde la vista de Administración se borra el
-- usuario de auth.users (auth.admin.delete_user) y su fila de profiles.
-- Si la FK actual no tiene ON DELETE CASCADE, el servicio también
-- borra la fila de profiles explícitamente, así que esto es opcional.
-- Descomentar SOLO si el constraint se llama distinto (revisar con
-- \d public.profiles o en el editor de SQL):
--
-- ALTER TABLE public.profiles DROP CONSTRAINT profiles_id_fkey;
-- ALTER TABLE public.profiles
--     ADD CONSTRAINT profiles_id_fkey FOREIGN KEY (id)
--     REFERENCES auth.users(id) ON DELETE CASCADE;
