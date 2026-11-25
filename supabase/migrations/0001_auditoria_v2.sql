-- Migracion idempotente Auditoria v2: revocacion inmediata de sesiones JWT
-- Seguro ejecutar multiples veces sobre una BD ya provisionada con schema.sql.

BEGIN;

ALTER TABLE public.perfiles
    ADD COLUMN IF NOT EXISTS tokens_revocados_antes_en timestamptz;

CREATE OR REPLACE FUNCTION public.proteger_revocacion_sesiones()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = ''
AS $$
BEGIN
    IF OLD.tokens_revocados_antes_en IS NOT NULL AND (
        NEW.tokens_revocados_antes_en IS NULL
        OR NEW.tokens_revocados_antes_en < OLD.tokens_revocados_antes_en
    ) THEN
        NEW.tokens_revocados_antes_en := OLD.tokens_revocados_antes_en;
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_perfiles_proteger_revocacion ON public.perfiles;
CREATE TRIGGER trg_perfiles_proteger_revocacion
    BEFORE UPDATE ON public.perfiles
    FOR EACH ROW
    EXECUTE FUNCTION public.proteger_revocacion_sesiones();

CREATE OR REPLACE FUNCTION public.revocar_sesiones_usuario()
RETURNS timestamptz
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_uid uuid;
    v_ahora timestamptz;
BEGIN
    v_uid := (SELECT auth.uid());
    IF v_uid IS NULL THEN
        RAISE EXCEPTION 'Autenticacion requerida';
    END IF;

    v_ahora := pg_catalog.now();
    UPDATE public.perfiles
    SET tokens_revocados_antes_en = GREATEST(
        COALESCE(tokens_revocados_antes_en, '-infinity'::timestamptz),
        v_ahora
    )
    WHERE user_id = v_uid;

    RETURN v_ahora;
END;
$$;

REVOKE ALL ON FUNCTION public.revocar_sesiones_usuario() FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.revocar_sesiones_usuario() TO authenticated;

COMMIT;
