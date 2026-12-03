-- ============================================================
-- 004 · Bóveda: carpeta personal del usuario
-- ============================================================
-- La Bóveda persiste archivos analizados (auto-save al subirlos),
-- gráficas confirmadas (PNG ya renderizado) y reportes PDF guardados.
-- Estrictamente PERSONAL: cada fila pertenece a un usuario y las
-- consultas del servicio (services/boveda.py) filtran SIEMPRE por
-- user_id en el servidor — a diferencia de shared_files, no hay
-- visibilidad entre usuarios ni roles especiales.
--
-- Ejecutar en el SQL EDITOR de Supabase.
-- ============================================================

-- ------------------------------------------------------------
-- TABLA
-- ------------------------------------------------------------

CREATE TABLE IF NOT EXISTS public.boveda_items (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id       uuid NOT NULL REFERENCES auth.users (id) ON DELETE CASCADE,
    tipo          text NOT NULL CHECK (tipo IN ('archivo', 'grafica', 'pdf')),
    nombre        text NOT NULL DEFAULT '',
    payload       jsonb NOT NULL DEFAULT '{}'::jsonb,
    -- Graficas: PNG en base64. PDFs: bytes del reporte en base64.
    -- Archivos: NULL (los datos viven en payload.dataframe_json).
    datos_base64  text,
    tamano_bytes  integer,
    fecha_creacion timestamptz NOT NULL DEFAULT now()
);

-- ------------------------------------------------------------
-- ÍNDICES
-- ------------------------------------------------------------

CREATE INDEX IF NOT EXISTS boveda_items_user_id_idx
    ON public.boveda_items (user_id);
CREATE INDEX IF NOT EXISTS boveda_items_tipo_idx
    ON public.boveda_items (tipo);

-- ------------------------------------------------------------
-- RLS: defensa en profundidad ADEMÁS del filtro de la consulta
-- ------------------------------------------------------------

ALTER TABLE public.boveda_items ENABLE ROW LEVEL SECURITY;

CREATE POLICY "boveda_solo_dueno_select"
    ON public.boveda_items
    FOR SELECT
    TO anon, authenticated
    USING (
        user_id::text =
        auth.uid()::text
    );

CREATE POLICY "boveda_solo_dueno_insert"
    ON public.boveda_items
    FOR INSERT
    TO anon, authenticated
    WITH CHECK (
        user_id::text =
        auth.uid()::text
    );

CREATE POLICY "boveda_solo_dueno_delete"
    ON public.boveda_items
    FOR DELETE
    TO anon, authenticated
    USING (
        user_id::text =
        auth.uid()::text
    );

-- ------------------------------------------------------------
-- COMENTARIOS
-- ------------------------------------------------------------

COMMENT ON TABLE public.boveda_items IS
    'Bóveda personal: archivos analizados, gráficas guardadas y reportes '
    'PDF de cada usuario (services/boveda.py filtra siempre por user_id).';
