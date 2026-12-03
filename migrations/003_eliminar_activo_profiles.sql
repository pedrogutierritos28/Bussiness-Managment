-- ============================================================
-- 003 · public.profiles: una sola fuente de verdad para el estado
-- ============================================================
-- public.profiles tenía DOS columnas para lo mismo:
--
--     activo (boolean)   -> legado, sin uso en la app
--     estado (text)      -> 'activo' | 'inactivo' (la usa toda la app)
--
-- El login, el panel de Administración y los servicios leen/escriben
-- ÚNICAMENTE estado. Mantener activo era una fuente de confusión: poner
-- activo = false no bloqueaba nada, porque ninguna consulta lo miraba.
--
-- Fuente de verdad: estado. Un usuario con estado = 'inactivo' NO puede
-- iniciar sesión (services/supabase_client.py::sign_in lo rechaza).
-- Ver AGENTS.md, "Decisiones de diseño".
--
-- PRECAUCIÓN: confirmar antes que NINGÚN sistema externo a esta app lee
-- public.profiles.activo. La app no lo usa en ninguna parte.

ALTER TABLE public.profiles
    DROP COLUMN IF EXISTS activo;
