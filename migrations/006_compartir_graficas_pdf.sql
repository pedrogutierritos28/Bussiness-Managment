-- ============================================================
-- 006: Compartir GRÁFICAS y PDF desde la Bóveda (2026-11-11)
-- ============================================================
-- Hasta hoy `shared_files` solo guardaba ARCHIVOS (dataframe_json +
-- analysis_json). Con esta migración la tabla también sostiene:
--   - tipo 'grafica': PNG ya renderizado en datos_base64 + payload
--     (params de la gráfica: descripción, comentario, archivo...).
--   - tipo 'pdf': bytes del reporte en datos_base64.
-- Las filas existentes son archivos: default 'archivo' + backfill.

ALTER TABLE public.shared_files
    ADD COLUMN IF NOT EXISTS tipo text NOT NULL DEFAULT 'archivo';

ALTER TABLE public.shared_files
    ADD COLUMN IF NOT EXISTS datos_base64 text;

ALTER TABLE public.shared_files
    ADD COLUMN IF NOT EXISTS payload jsonb;

-- Backfill defensivo (el default ya lo cubre; es idempotente).
UPDATE public.shared_files
SET tipo = 'archivo'
WHERE tipo IS NULL;

-- Índice para el filtro por tipo en la vista "Archivos compartidos".
CREATE INDEX IF NOT EXISTS idx_shared_files_tipo
    ON public.shared_files (tipo);

-- ============================================================
-- AÑADIDO (2026-11-11, tras el primer intento real): las columnas
-- PREEXISTENTES dataframe_json / analysis_json son NOT NULL en la
-- tabla real. Al compartir una GRÁFICA o un PDF esas columnas van
-- vacías por diseño (solo llenan datos_base64/payload) y el INSERT
-- fallaba con 23502. Se relajan: idempotente y sin riesgo para los
-- archivos (siguen guardando sus JSON como siempre).
-- ============================================================

ALTER TABLE public.shared_files
    ALTER COLUMN dataframe_json DROP NOT NULL;

ALTER TABLE public.shared_files
    ALTER COLUMN analysis_json DROP NOT NULL;
