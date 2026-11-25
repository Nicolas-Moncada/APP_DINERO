-- Migracion idempotente: reembolso controlado de cuota IA ante fallo del proveedor
-- Seguro ejecutar multiples veces sobre una BD provisionada con schema.sql + 0001.

BEGIN;

CREATE OR REPLACE FUNCTION public.reembolsar_cuota_uso(
    p_user_id uuid,
    p_tipo_recurso text
)
RETURNS integer
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_hoy date;
    v_nuevo_contador integer;
BEGIN
    IF p_user_id IS NULL THEN
        RAISE EXCEPTION 'p_user_id requerido';
    END IF;

    IF p_tipo_recurso NOT IN ('escaner_ia', 'comparador_precios') THEN
        RAISE EXCEPTION 'Tipo de recurso invalido';
    END IF;

    v_hoy := (pg_catalog.now() AT TIME ZONE 'America/Bogota')::date;

    UPDATE public.cuotas_uso
    SET contador = GREATEST(0, contador - 1)
    WHERE user_id = p_user_id
      AND dia = v_hoy
      AND tipo_recurso = p_tipo_recurso
      AND contador > 0
    RETURNING contador INTO v_nuevo_contador;

    RETURN COALESCE(v_nuevo_contador, 0);
END;
$$;

REVOKE ALL ON FUNCTION public.reembolsar_cuota_uso(uuid, text) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.reembolsar_cuota_uso(uuid, text) TO service_role;

COMMIT;
