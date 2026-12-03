-- ============================================================
-- 002 · Archivos compartidos: visibilidad para lectores
-- ============================================================
-- La columna public.shared_files.visible_para_lectores decide qué
-- archivos puede ver el rol "lector". El filtro se aplica SIEMPRE en
-- el servidor (services/shared_files.py: list_shared_files y
-- get_shared_file_by_id), nunca solo en la UI.
--
-- El código envía el valor explícito al compartir (save_shared_file);
-- este DEFAULT false es la segunda barrera: un INSERT que olvide el
-- campo no expone el archivo a los lectores.
--
-- EJECUTAR EN EL SQL EDITOR DE SUPABASE. La tabla ya existía con 0
-- filas al escribir esta migración (verificado el 2026-10-23), así que
-- el backfill no modifica datos existentes; solo deja consistentes los
-- NULL que pudieran aparecer en el futuro.

ALTER TABLE public.shared_files
    ALTER COLUMN visible_para_lectores SET DEFAULT false;

UPDATE public.shared_files
SET visible_para_lectores = false
WHERE visible_para_lectores IS NULL;
