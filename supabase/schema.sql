-- ============================================================================
-- KoraFin - Esquema completo de base de datos PostgreSQL / Supabase
-- Reglas: identificadores en espanol, snake_case, sin tildes.
-- Seguridad: RLS + FORCE en todas las tablas, FKs compuestas (id, user_id),
--            triggers inmutables, SECURITY DEFINER endurecido y Storage privado.
-- Requiere PostgreSQL 15+ (soportado por Supabase) por ON DELETE SET NULL (col).
-- ============================================================================

BEGIN;

-- Extension para UUIDs aleatorios
CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- ----------------------------------------------------------------------------
-- 1. TIPOS ENUMERADOS (sin tildes)
-- ----------------------------------------------------------------------------
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'metodo_pago_enum') THEN
        CREATE TYPE public.metodo_pago_enum AS ENUM ('nequi', 'efectivo', 'tarjeta', 'otro');
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'fuente_gasto_enum') THEN
        CREATE TYPE public.fuente_gasto_enum AS ENUM ('manual', 'escaner_factura', 'pantallazo_nequi');
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'tienda_comparador_enum') THEN
        CREATE TYPE public.tienda_comparador_enum AS ENUM ('exito', 'jumbo', 'olimpica', 'historial_propio', 'manual');
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'evento_auditoria_enum') THEN
        CREATE TYPE public.evento_auditoria_enum AS ENUM (
            'login_exitoso',
            'login_rechazado',
            'cierre_sesion_global',
            'exportacion_datos',
            'eliminacion_cuenta',
            'fallo_autorizacion',
            'limite_excedido',
            'validacion_archivo_fallida',
            'revision_ia_requerida'
        );
    END IF;
END
$$;

-- ----------------------------------------------------------------------------
-- 2. FUNCIONES UTILITARIAS DE TRIGGER (endurecidas con search_path vacio)
-- ----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.bloquear_cambio_user_id()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = ''
AS $$
BEGIN
    IF NEW.user_id IS DISTINCT FROM OLD.user_id THEN
        RAISE EXCEPTION 'Operacion rechazada: user_id es inmutable';
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION public.actualizar_marca_tiempo()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = ''
AS $$
BEGIN
    NEW.actualizado_en := pg_catalog.now();
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION public.proteger_auditoria_append_only()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = ''
AS $$
BEGIN
    IF TG_OP = 'UPDATE' THEN
        RAISE EXCEPTION 'La tabla auditoria es append-only: no permite UPDATE';
    END IF;
    -- Permitir borrado unicamente por cascada de eliminacion de cuenta en auth.users
    -- (ejecutado por rol privilegiado de Supabase, nunca por anon/authenticated).
    IF TG_OP = 'DELETE' AND current_user IN ('anon', 'authenticated') THEN
        RAISE EXCEPTION 'La tabla auditoria es append-only: no permite DELETE directo';
    END IF;
    RETURN OLD;
END;
$$;

-- ----------------------------------------------------------------------------
-- 3. TABLAS PRINCIPALES (9 tablas en espanol, snake_case, sin tildes)
-- ----------------------------------------------------------------------------

-- 3.1 Perfiles de usuario
CREATE TABLE IF NOT EXISTS public.perfiles (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL UNIQUE REFERENCES auth.users(id) ON DELETE CASCADE,
    nombre_completo text NOT NULL DEFAULT '' CHECK (char_length(nombre_completo) <= 120),
    moneda text NOT NULL DEFAULT 'COP' CHECK (moneda = 'COP'),
    zona_horaria text NOT NULL DEFAULT 'America/Bogota' CHECK (char_length(zona_horaria) <= 64),
    presupuesto_mensual numeric(14,2) NOT NULL DEFAULT 0 CHECK (presupuesto_mensual >= 0),
    umbral_alerta_pct integer NOT NULL DEFAULT 80 CHECK (umbral_alerta_pct BETWEEN 1 AND 100),
    umbral_hormiga_monto numeric(14,2) NOT NULL DEFAULT 15000 CHECK (umbral_hormiga_monto >= 0),
    umbral_hormiga_frecuencia integer NOT NULL DEFAULT 3 CHECK (umbral_hormiga_frecuencia BETWEEN 1 AND 100),
    modo_privado_auto boolean NOT NULL DEFAULT true,
    tema_preferido text NOT NULL DEFAULT 'auto' CHECK (tema_preferido IN ('claro', 'oscuro', 'auto')),
    consentimiento_habeas_data boolean NOT NULL DEFAULT false,
    consentimiento_en timestamptz,
    ultima_reautenticacion_en timestamptz,
    tokens_revocados_antes_en timestamptz,
    creado_en timestamptz NOT NULL DEFAULT now(),
    actualizado_en timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT uq_perfiles_id_user UNIQUE (id, user_id)
);

CREATE INDEX IF NOT EXISTS idx_perfiles_user_creado_desc
    ON public.perfiles (user_id, creado_en DESC);

-- 3.2 Categorias por usuario
CREATE TABLE IF NOT EXISTS public.categorias (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    nombre text NOT NULL CHECK (char_length(btrim(nombre)) BETWEEN 1 AND 60),
    slug text NOT NULL CHECK (char_length(btrim(slug)) BETWEEN 1 AND 60),
    color_hex text NOT NULL DEFAULT '#6366F1' CHECK (color_hex ~ '^#[0-9A-Fa-f]{6}$'),
    icono text NOT NULL DEFAULT 'tag' CHECK (char_length(btrim(icono)) BETWEEN 1 AND 40),
    presupuesto_mensual numeric(14,2) NOT NULL DEFAULT 0 CHECK (presupuesto_mensual >= 0),
    es_predeterminada boolean NOT NULL DEFAULT false,
    orden integer NOT NULL DEFAULT 0 CHECK (orden BETWEEN 0 AND 1000),
    creado_en timestamptz NOT NULL DEFAULT now(),
    actualizado_en timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT uq_categorias_id_user UNIQUE (id, user_id),
    CONSTRAINT uq_categorias_user_slug UNIQUE (user_id, slug)
);

CREATE INDEX IF NOT EXISTS idx_categorias_user_creado_desc
    ON public.categorias (user_id, creado_en DESC);

-- 3.3 Gastos
CREATE TABLE IF NOT EXISTS public.gastos (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    categoria_id uuid,
    comercio text NOT NULL CHECK (char_length(btrim(comercio)) BETWEEN 1 AND 160),
    descripcion text NOT NULL DEFAULT '' CHECK (char_length(descripcion) <= 500),
    monto_total numeric(14,2) NOT NULL CHECK (monto_total >= 0),
    metodo_pago public.metodo_pago_enum NOT NULL DEFAULT 'nequi',
    fuente public.fuente_gasto_enum NOT NULL DEFAULT 'manual',
    fecha timestamptz NOT NULL DEFAULT now(),
    ultimos_4_digitos text CHECK (ultimos_4_digitos IS NULL OR ultimos_4_digitos ~ '^[0-9]{4}$'),
    comprobante_ruta text CHECK (
        comprobante_ruta IS NULL OR (
            char_length(comprobante_ruta) <= 255
            AND comprobante_ruta ~ '^[0-9a-f-]+/[0-9a-f-]+\.jpg$'
        )
    ),
    comprobante_sha256 text CHECK (comprobante_sha256 IS NULL OR comprobante_sha256 ~ '^[0-9a-f]{64}$'),
    requiere_revision boolean NOT NULL DEFAULT false,
    confianza_ia numeric(4,3) CHECK (confianza_ia IS NULL OR (confianza_ia >= 0 AND confianza_ia <= 1)),
    notas_revision text NOT NULL DEFAULT '' CHECK (char_length(notas_revision) <= 300),
    clave_idempotencia text CHECK (
        clave_idempotencia IS NULL OR char_length(btrim(clave_idempotencia)) BETWEEN 8 AND 128
    ),
    creado_en timestamptz NOT NULL DEFAULT now(),
    actualizado_en timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT uq_gastos_id_user UNIQUE (id, user_id),
    CONSTRAINT fk_gastos_categoria_usuario
        FOREIGN KEY (categoria_id, user_id)
        REFERENCES public.categorias(id, user_id)
        ON DELETE SET NULL (categoria_id)
);

CREATE INDEX IF NOT EXISTS idx_gastos_user_fecha_desc
    ON public.gastos (user_id, fecha DESC);

CREATE UNIQUE INDEX IF NOT EXISTS idx_gastos_user_idempotencia
    ON public.gastos (user_id, clave_idempotencia)
    WHERE clave_idempotencia IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_gastos_user_sha256
    ON public.gastos (user_id, comprobante_sha256)
    WHERE comprobante_sha256 IS NOT NULL;

-- 3.4 Items detallados de cada gasto (FK compuesta impide apuntar a gastos/categorias ajenas)
CREATE TABLE IF NOT EXISTS public.gasto_items (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    gasto_id uuid NOT NULL,
    categoria_id uuid,
    nombre_producto text NOT NULL CHECK (char_length(btrim(nombre_producto)) BETWEEN 1 AND 160),
    cantidad numeric(10,3) NOT NULL DEFAULT 1 CHECK (cantidad > 0),
    unidad text NOT NULL DEFAULT 'und' CHECK (char_length(btrim(unidad)) BETWEEN 1 AND 24),
    precio_unitario numeric(14,2) NOT NULL CHECK (precio_unitario >= 0),
    subtotal numeric(14,2) NOT NULL CHECK (subtotal >= 0),
    fecha timestamptz NOT NULL DEFAULT now(),
    creado_en timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT uq_gasto_items_id_user UNIQUE (id, user_id),
    CONSTRAINT fk_gasto_items_gasto_usuario
        FOREIGN KEY (gasto_id, user_id)
        REFERENCES public.gastos(id, user_id)
        ON DELETE CASCADE,
    CONSTRAINT fk_gasto_items_categoria_usuario
        FOREIGN KEY (categoria_id, user_id)
        REFERENCES public.categorias(id, user_id)
        ON DELETE SET NULL (categoria_id)
);

CREATE INDEX IF NOT EXISTS idx_gasto_items_user_fecha_desc
    ON public.gasto_items (user_id, fecha DESC);

CREATE INDEX IF NOT EXISTS idx_gasto_items_gasto_user
    ON public.gasto_items (gasto_id, user_id);

-- 3.5 Listas de mercado
CREATE TABLE IF NOT EXISTS public.listas_mercado (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    nombre text NOT NULL CHECK (char_length(btrim(nombre)) BETWEEN 1 AND 120),
    presupuesto_objetivo numeric(14,2) NOT NULL DEFAULT 0 CHECK (presupuesto_objetivo >= 0),
    fecha timestamptz NOT NULL DEFAULT now(),
    archivada boolean NOT NULL DEFAULT false,
    creado_en timestamptz NOT NULL DEFAULT now(),
    actualizado_en timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT uq_listas_mercado_id_user UNIQUE (id, user_id)
);

CREATE INDEX IF NOT EXISTS idx_listas_mercado_user_fecha_desc
    ON public.listas_mercado (user_id, fecha DESC);

-- 3.6 Items de listas de mercado (FK compuesta hacia listas_mercado)
CREATE TABLE IF NOT EXISTS public.lista_mercado_items (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    lista_id uuid NOT NULL,
    nombre_producto text NOT NULL CHECK (char_length(btrim(nombre_producto)) BETWEEN 1 AND 160),
    presentacion text NOT NULL DEFAULT '' CHECK (char_length(presentacion) <= 80),
    cantidad numeric(10,3) NOT NULL DEFAULT 1 CHECK (cantidad > 0),
    en_carrito boolean NOT NULL DEFAULT false,
    tienda_seleccionada public.tienda_comparador_enum NOT NULL DEFAULT 'manual',
    precio_estimado numeric(14,2) NOT NULL DEFAULT 0 CHECK (precio_estimado >= 0),
    imagen_url text CHECK (
        imagen_url IS NULL OR (char_length(imagen_url) <= 500 AND imagen_url ~ '^https://')
    ),
    fecha timestamptz NOT NULL DEFAULT now(),
    creado_en timestamptz NOT NULL DEFAULT now(),
    actualizado_en timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT uq_lista_items_id_user UNIQUE (id, user_id),
    CONSTRAINT fk_lista_items_lista_usuario
        FOREIGN KEY (lista_id, user_id)
        REFERENCES public.listas_mercado(id, user_id)
        ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_lista_mercado_items_user_fecha_desc
    ON public.lista_mercado_items (user_id, fecha DESC);

-- 3.7 Historial propio de precios (alimentado por facturas y compras)
CREATE TABLE IF NOT EXISTS public.historial_precios (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    gasto_item_id uuid,
    categoria_id uuid,
    producto_normalizado text NOT NULL CHECK (char_length(btrim(producto_normalizado)) BETWEEN 1 AND 160),
    producto_original text NOT NULL CHECK (char_length(btrim(producto_original)) BETWEEN 1 AND 160),
    presentacion text NOT NULL DEFAULT '' CHECK (char_length(presentacion) <= 80),
    comercio text NOT NULL CHECK (char_length(btrim(comercio)) BETWEEN 1 AND 120),
    precio_unitario numeric(14,2) NOT NULL CHECK (precio_unitario >= 0),
    fecha timestamptz NOT NULL DEFAULT now(),
    creado_en timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT uq_historial_precios_id_user UNIQUE (id, user_id),
    CONSTRAINT fk_historial_gasto_item_usuario
        FOREIGN KEY (gasto_item_id, user_id)
        REFERENCES public.gasto_items(id, user_id)
        ON DELETE SET NULL (gasto_item_id),
    CONSTRAINT fk_historial_categoria_usuario
        FOREIGN KEY (categoria_id, user_id)
        REFERENCES public.categorias(id, user_id)
        ON DELETE SET NULL (categoria_id)
);

CREATE INDEX IF NOT EXISTS idx_historial_precios_user_fecha_desc
    ON public.historial_precios (user_id, fecha DESC);

CREATE INDEX IF NOT EXISTS idx_historial_precios_busqueda
    ON public.historial_precios (user_id, producto_normalizado, fecha DESC);

-- 3.8 Auditoria de seguridad (append-only, sin PII ni tokens)
CREATE TABLE IF NOT EXISTS public.auditoria (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid REFERENCES auth.users(id) ON DELETE CASCADE,
    evento public.evento_auditoria_enum NOT NULL,
    recurso text NOT NULL DEFAULT '' CHECK (char_length(recurso) <= 80),
    codigo_resultado integer NOT NULL DEFAULT 200 CHECK (codigo_resultado BETWEEN 100 AND 599),
    request_id text NOT NULL DEFAULT '' CHECK (char_length(request_id) <= 64),
    ip_hash text NOT NULL DEFAULT '' CHECK (ip_hash = '' OR ip_hash ~ '^[0-9a-f]{64}$'),
    detalle_seguro jsonb NOT NULL DEFAULT '{}'::jsonb CHECK (pg_column_size(detalle_seguro) <= 2048),
    fecha timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_auditoria_user_fecha_desc
    ON public.auditoria (user_id, fecha DESC);

-- 3.9 Cuotas de uso diarias (escaneos IA y comparaciones)
CREATE TABLE IF NOT EXISTS public.cuotas_uso (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    dia date NOT NULL DEFAULT ((now() AT TIME ZONE 'America/Bogota')::date),
    tipo_recurso text NOT NULL CHECK (tipo_recurso IN ('escaner_ia', 'comparador_precios')),
    contador integer NOT NULL DEFAULT 0 CHECK (contador BETWEEN 0 AND 10000),
    fecha timestamptz NOT NULL DEFAULT now(),
    actualizado_en timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT uq_cuotas_uso_user_dia_tipo UNIQUE (user_id, dia, tipo_recurso)
);

CREATE INDEX IF NOT EXISTS idx_cuotas_uso_user_fecha_desc
    ON public.cuotas_uso (user_id, fecha DESC);

-- ----------------------------------------------------------------------------
-- 4. TRIGGERS DE INTEGRIDAD, TIMESTAMPS Y AUDITORIA
-- ----------------------------------------------------------------------------
DO $$
DECLARE
    tbl text;
BEGIN
    FOREACH tbl IN ARRAY ARRAY[
        'perfiles',
        'categorias',
        'gastos',
        'gasto_items',
        'listas_mercado',
        'lista_mercado_items',
        'historial_precios',
        'auditoria',
        'cuotas_uso'
    ]
    LOOP
        EXECUTE format(
            'DROP TRIGGER IF EXISTS trg_%I_inmutable_user_id ON public.%I;',
            tbl, tbl
        );
        EXECUTE format(
            'CREATE TRIGGER trg_%I_inmutable_user_id
             BEFORE UPDATE ON public.%I
             FOR EACH ROW
             EXECUTE FUNCTION public.bloquear_cambio_user_id();',
            tbl, tbl
        );
    END LOOP;
END
$$;

DROP TRIGGER IF EXISTS trg_perfiles_actualizado ON public.perfiles;
CREATE TRIGGER trg_perfiles_actualizado
    BEFORE UPDATE ON public.perfiles
    FOR EACH ROW EXECUTE FUNCTION public.actualizar_marca_tiempo();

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
    FOR EACH ROW EXECUTE FUNCTION public.proteger_revocacion_sesiones();

DROP TRIGGER IF EXISTS trg_categorias_actualizado ON public.categorias;
CREATE TRIGGER trg_categorias_actualizado
    BEFORE UPDATE ON public.categorias
    FOR EACH ROW EXECUTE FUNCTION public.actualizar_marca_tiempo();

DROP TRIGGER IF EXISTS trg_gastos_actualizado ON public.gastos;
CREATE TRIGGER trg_gastos_actualizado
    BEFORE UPDATE ON public.gastos
    FOR EACH ROW EXECUTE FUNCTION public.actualizar_marca_tiempo();

DROP TRIGGER IF EXISTS trg_listas_mercado_actualizado ON public.listas_mercado;
CREATE TRIGGER trg_listas_mercado_actualizado
    BEFORE UPDATE ON public.listas_mercado
    FOR EACH ROW EXECUTE FUNCTION public.actualizar_marca_tiempo();

DROP TRIGGER IF EXISTS trg_lista_mercado_items_actualizado ON public.lista_mercado_items;
CREATE TRIGGER trg_lista_mercado_items_actualizado
    BEFORE UPDATE ON public.lista_mercado_items
    FOR EACH ROW EXECUTE FUNCTION public.actualizar_marca_tiempo();

DROP TRIGGER IF EXISTS trg_cuotas_uso_actualizado ON public.cuotas_uso;
CREATE TRIGGER trg_cuotas_uso_actualizado
    BEFORE UPDATE ON public.cuotas_uso
    FOR EACH ROW EXECUTE FUNCTION public.actualizar_marca_tiempo();

DROP TRIGGER IF EXISTS trg_auditoria_append_only ON public.auditoria;
CREATE TRIGGER trg_auditoria_append_only
    BEFORE UPDATE OR DELETE ON public.auditoria
    FOR EACH ROW EXECUTE FUNCTION public.proteger_auditoria_append_only();

-- ----------------------------------------------------------------------------
-- 5. INICIALIZACION AUTOMATICA AL PRIMER LOGIN (robusta, nunca bloquea registro)
-- ----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION public._sembrar_datos_usuario(
    p_user_id uuid,
    p_nombre text DEFAULT ''
)
RETURNS void
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
BEGIN
    INSERT INTO public.perfiles (user_id, nombre_completo)
    VALUES (
        p_user_id,
        pg_catalog.left(pg_catalog.btrim(COALESCE(p_nombre, '')), 120)
    )
    ON CONFLICT (user_id) DO NOTHING;

    INSERT INTO public.categorias (
        user_id, nombre, slug, color_hex, icono, es_predeterminada, orden
    )
    VALUES
        (p_user_id, 'Mercado y Hogar', 'mercado-y-hogar', '#10B981', 'shopping-cart', true, 1),
        (p_user_id, 'Comida y Golosinas', 'comida-y-golosinas', '#F59E0B', 'utensils', true, 2),
        (p_user_id, 'Videojuegos y Entretenimiento', 'videojuegos-y-entretenimiento', '#6366F1', 'gamepad-2', true, 3),
        (p_user_id, 'Universidad y Transporte', 'universidad-y-transporte', '#06B6D4', 'graduation-cap', true, 4),
        (p_user_id, 'Mascotas', 'mascotas', '#EC4899', 'paw-print', true, 5),
        (p_user_id, 'Otros', 'otros', '#64748B', 'package', true, 6)
    ON CONFLICT (user_id, slug) DO NOTHING;
END;
$$;

REVOKE ALL ON FUNCTION public._sembrar_datos_usuario(uuid, text) FROM PUBLIC, anon, authenticated;

CREATE OR REPLACE FUNCTION public.inicializar_usuario_nuevo()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_nombre text;
BEGIN
    v_nombre := COALESCE(
        NEW.raw_user_meta_data ->> 'full_name',
        NEW.raw_user_meta_data ->> 'name',
        ''
    );
    PERFORM public._sembrar_datos_usuario(NEW.id, v_nombre);
    RETURN NEW;
EXCEPTION
    WHEN OTHERS THEN
        -- Jamas bloquear el registro en auth.users si la siembra falla
        RAISE WARNING 'KoraFin: fallo no bloqueante al inicializar usuario % (SQLSTATE %)', NEW.id, SQLSTATE;
        RETURN NEW;
END;
$$;

REVOKE ALL ON FUNCTION public.inicializar_usuario_nuevo() FROM PUBLIC, anon, authenticated;

DROP TRIGGER IF EXISTS on_auth_user_created_korafin ON auth.users;
CREATE TRIGGER on_auth_user_created_korafin
    AFTER INSERT ON auth.users
    FOR EACH ROW
    EXECUTE FUNCTION public.inicializar_usuario_nuevo();

-- RPC de auto-reparacion idempotente para usuario autenticado
CREATE OR REPLACE FUNCTION public.asegurar_perfil_inicial()
RETURNS void
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_uid uuid;
BEGIN
    v_uid := (SELECT auth.uid());
    IF v_uid IS NULL THEN
        RAISE EXCEPTION 'Autenticacion requerida';
    END IF;
    PERFORM public._sembrar_datos_usuario(v_uid, '');
END;
$$;

REVOKE ALL ON FUNCTION public.asegurar_perfil_inicial() FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.asegurar_perfil_inicial() TO authenticated;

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

-- ----------------------------------------------------------------------------
-- 6. FUNCIONES SEGURAS PARA CUOTAS, AUDITORIA Y CREACION ATOMICA DE GASTOS
-- ----------------------------------------------------------------------------

-- Consumo atomico de cuota diaria en America/Bogota (solo incrementa si < p_limite)
CREATE OR REPLACE FUNCTION public.consumir_cuota_uso(
    p_tipo_recurso text,
    p_limite integer
)
RETURNS integer
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_uid uuid;
    v_hoy date;
    v_nuevo_contador integer;
BEGIN
    v_uid := (SELECT auth.uid());
    IF v_uid IS NULL THEN
        RAISE EXCEPTION 'Autenticacion requerida';
    END IF;

    IF p_tipo_recurso NOT IN ('escaner_ia', 'comparador_precios') THEN
        RAISE EXCEPTION 'Tipo de recurso invalido';
    END IF;

    IF p_limite IS NULL OR p_limite < 1 OR p_limite > 10000 THEN
        RAISE EXCEPTION 'Limite diario fuera de rango';
    END IF;

    v_hoy := (pg_catalog.now() AT TIME ZONE 'America/Bogota')::date;

    INSERT INTO public.cuotas_uso (user_id, dia, tipo_recurso, contador)
    VALUES (v_uid, v_hoy, p_tipo_recurso, 1)
    ON CONFLICT (user_id, dia, tipo_recurso)
    DO UPDATE SET contador = public.cuotas_uso.contador + 1
    WHERE public.cuotas_uso.contador < p_limite
    RETURNING contador INTO v_nuevo_contador;

    IF v_nuevo_contador IS NULL THEN
        RAISE EXCEPTION 'Cuota diaria excedida para %', p_tipo_recurso
            USING ERRCODE = 'P0001';
    END IF;

    RETURN v_nuevo_contador;
END;
$$;

REVOKE ALL ON FUNCTION public.consumir_cuota_uso(text, integer) FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.consumir_cuota_uso(text, integer) TO authenticated;

-- Reembolso exclusivo backend (service_role) ante fallo de proveedor externo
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

-- Creacion atomica de gasto + items (+ historial_precios opcional) bajo RLS del invocador (SECURITY INVOKER)
DROP FUNCTION IF EXISTS public.crear_gasto_con_items(
    text, text, numeric, public.metodo_pago_enum, public.fuente_gasto_enum,
    timestamptz, uuid, text, text, jsonb
);

CREATE OR REPLACE FUNCTION public.crear_gasto_con_items(
    p_comercio text,
    p_descripcion text,
    p_monto_total numeric(14,2),
    p_metodo_pago public.metodo_pago_enum,
    p_fuente public.fuente_gasto_enum,
    p_fecha timestamptz,
    p_categoria_id uuid DEFAULT NULL,
    p_ultimos_4_digitos text DEFAULT NULL,
    p_clave_idempotencia text DEFAULT NULL,
    p_items jsonb DEFAULT '[]'::jsonb,
    p_comprobante_ruta text DEFAULT NULL,
    p_comprobante_sha256 text DEFAULT NULL,
    p_requiere_revision boolean DEFAULT false,
    p_confianza_ia numeric(4,3) DEFAULT NULL,
    p_notas_revision text DEFAULT '',
    p_alimentar_historial boolean DEFAULT false
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = ''
AS $$
DECLARE
    v_uid uuid;
    v_gasto public.gastos;
    v_item jsonb;
    v_items_creados jsonb := '[]'::jsonb;
    v_item_row public.gasto_items;
    v_cantidad numeric(10,3);
    v_precio numeric(14,2);
    v_subtotal numeric(14,2);
    v_cat_item uuid;
    v_nombre_item text;
BEGIN
    v_uid := (SELECT auth.uid());
    IF v_uid IS NULL THEN
        RAISE EXCEPTION 'Autenticacion requerida';
    END IF;

    IF p_clave_idempotencia IS NOT NULL THEN
        SELECT *
        INTO v_gasto
        FROM public.gastos g
        WHERE g.user_id = v_uid
          AND g.clave_idempotencia = p_clave_idempotencia;

        IF FOUND THEN
            SELECT COALESCE(pg_catalog.jsonb_agg(pg_catalog.to_jsonb(gi)), '[]'::jsonb)
            INTO v_items_creados
            FROM public.gasto_items gi
            WHERE gi.gasto_id = v_gasto.id
              AND gi.user_id = v_uid;

            RETURN pg_catalog.jsonb_build_object(
                'gasto', pg_catalog.to_jsonb(v_gasto),
                'items', v_items_creados,
                'idempotente', true
            );
        END IF;
    END IF;

    INSERT INTO public.gastos (
        user_id,
        categoria_id,
        comercio,
        descripcion,
        monto_total,
        metodo_pago,
        fuente,
        fecha,
        ultimos_4_digitos,
        comprobante_ruta,
        comprobante_sha256,
        requiere_revision,
        confianza_ia,
        notas_revision,
        clave_idempotencia
    )
    VALUES (
        v_uid,
        p_categoria_id,
        p_comercio,
        COALESCE(p_descripcion, ''),
        p_monto_total,
        p_metodo_pago,
        p_fuente,
        COALESCE(p_fecha, pg_catalog.now()),
        p_ultimos_4_digitos,
        p_comprobante_ruta,
        p_comprobante_sha256,
        COALESCE(p_requiere_revision, false),
        p_confianza_ia,
        COALESCE(p_notas_revision, ''),
        p_clave_idempotencia
    )
    RETURNING * INTO v_gasto;

    IF p_items IS NOT NULL AND pg_catalog.jsonb_typeof(p_items) = 'array' THEN
        IF pg_catalog.jsonb_array_length(p_items) > 200 THEN
            RAISE EXCEPTION 'Maximo 200 items permitidos por gasto';
        END IF;
        FOR v_item IN SELECT * FROM pg_catalog.jsonb_array_elements(p_items)
        LOOP
            v_cantidad := (v_item ->> 'cantidad')::numeric(10,3);
            v_precio := (v_item ->> 'precio_unitario')::numeric(14,2);
            v_subtotal := pg_catalog.round(v_cantidad * v_precio, 2);
            v_cat_item := COALESCE(NULLIF(v_item ->> 'categoria_id', '')::uuid, p_categoria_id);
            v_nombre_item := pg_catalog.btrim(v_item ->> 'nombre_producto');

            INSERT INTO public.gasto_items (
                user_id,
                gasto_id,
                categoria_id,
                nombre_producto,
                cantidad,
                unidad,
                precio_unitario,
                subtotal,
                fecha
            )
            VALUES (
                v_uid,
                v_gasto.id,
                v_cat_item,
                v_nombre_item,
                v_cantidad,
                COALESCE(NULLIF(v_item ->> 'unidad', ''), 'und'),
                v_precio,
                v_subtotal,
                v_gasto.fecha
            )
            RETURNING * INTO v_item_row;

            IF p_alimentar_historial THEN
                INSERT INTO public.historial_precios (
                    user_id,
                    gasto_item_id,
                    categoria_id,
                    producto_normalizado,
                    producto_original,
                    presentacion,
                    comercio,
                    precio_unitario,
                    fecha
                )
                VALUES (
                    v_uid,
                    v_item_row.id,
                    v_cat_item,
                    pg_catalog.lower(pg_catalog.regexp_replace(v_nombre_item, '\s+', ' ', 'g')),
                    v_nombre_item,
                    v_item_row.unidad,
                    p_comercio,
                    v_precio,
                    v_gasto.fecha
                );
            END IF;

            v_items_creados := v_items_creados || pg_catalog.jsonb_build_array(pg_catalog.to_jsonb(v_item_row));
        END LOOP;
    END IF;

    RETURN pg_catalog.jsonb_build_object(
        'gasto', pg_catalog.to_jsonb(v_gasto),
        'items', v_items_creados,
        'idempotente', false
    );
END;
$$;

REVOKE ALL ON FUNCTION public.crear_gasto_con_items(
    text, text, numeric, public.metodo_pago_enum, public.fuente_gasto_enum,
    timestamptz, uuid, text, text, jsonb, text, text, boolean, numeric, text, boolean
) FROM PUBLIC, anon;

GRANT EXECUTE ON FUNCTION public.crear_gasto_con_items(
    text, text, numeric, public.metodo_pago_enum, public.fuente_gasto_enum,
    timestamptz, uuid, text, text, jsonb, text, text, boolean, numeric, text, boolean
) TO authenticated;

-- ----------------------------------------------------------------------------
-- 7. VISTA ANALITICA CON security_invoker = true
-- ----------------------------------------------------------------------------
CREATE OR REPLACE VIEW public.v_resumen_gastos_categoria
WITH (security_invoker = true) AS
SELECT
    c.user_id,
    c.id AS categoria_id,
    c.nombre AS categoria_nombre,
    c.color_hex,
    c.icono,
    c.presupuesto_mensual,
    COALESCE(SUM(g.monto_total), 0)::numeric(14,2) AS total_mes_actual,
    COUNT(g.id)::integer AS cantidad_gastos
FROM public.categorias c
LEFT JOIN public.gastos g
    ON g.categoria_id = c.id
    AND g.user_id = c.user_id
    AND date_trunc('month', g.fecha AT TIME ZONE 'America/Bogota')
      = date_trunc('month', now() AT TIME ZONE 'America/Bogota')
GROUP BY c.user_id, c.id, c.nombre, c.color_hex, c.icono, c.presupuesto_mensual;

REVOKE ALL ON public.v_resumen_gastos_categoria FROM PUBLIC, anon;
GRANT SELECT ON public.v_resumen_gastos_categoria TO authenticated;

-- ----------------------------------------------------------------------------
-- 8. ROW LEVEL SECURITY (ENABLE + FORCE) Y POLITICAS ESTRICTAS
--    Ninguna politica para anon; privilegios minimos por tabla.
-- ----------------------------------------------------------------------------
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM anon, PUBLIC;

GRANT SELECT, INSERT, UPDATE, DELETE ON
    public.perfiles,
    public.categorias,
    public.gastos,
    public.gasto_items,
    public.listas_mercado,
    public.lista_mercado_items,
    public.historial_precios
TO authenticated;

GRANT SELECT, INSERT ON public.auditoria TO authenticated;
GRANT SELECT ON public.cuotas_uso TO authenticated;

-- Habilitar y forzar RLS en TODAS las tablas
ALTER TABLE public.perfiles ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.perfiles FORCE ROW LEVEL SECURITY;

ALTER TABLE public.categorias ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.categorias FORCE ROW LEVEL SECURITY;

ALTER TABLE public.gastos ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.gastos FORCE ROW LEVEL SECURITY;

ALTER TABLE public.gasto_items ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.gasto_items FORCE ROW LEVEL SECURITY;

ALTER TABLE public.listas_mercado ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.listas_mercado FORCE ROW LEVEL SECURITY;

ALTER TABLE public.lista_mercado_items ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.lista_mercado_items FORCE ROW LEVEL SECURITY;

ALTER TABLE public.historial_precios ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.historial_precios FORCE ROW LEVEL SECURITY;

ALTER TABLE public.auditoria ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.auditoria FORCE ROW LEVEL SECURITY;

ALTER TABLE public.cuotas_uso ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.cuotas_uso FORCE ROW LEVEL SECURITY;

-- Macro para tablas CRUD completas (perfiles, categorias, gastos, gasto_items,
-- listas_mercado, lista_mercado_items, historial_precios)
DO $$
DECLARE
    tbl text;
BEGIN
    FOREACH tbl IN ARRAY ARRAY[
        'perfiles',
        'categorias',
        'gastos',
        'gasto_items',
        'listas_mercado',
        'lista_mercado_items',
        'historial_precios'
    ]
    LOOP
        EXECUTE format('DROP POLICY IF EXISTS %I ON public.%I;', 'pol_' || tbl || '_select', tbl);
        EXECUTE format(
            'CREATE POLICY %I ON public.%I FOR SELECT TO authenticated USING ((SELECT auth.uid()) = user_id);',
            'pol_' || tbl || '_select', tbl
        );

        EXECUTE format('DROP POLICY IF EXISTS %I ON public.%I;', 'pol_' || tbl || '_insert', tbl);
        EXECUTE format(
            'CREATE POLICY %I ON public.%I FOR INSERT TO authenticated WITH CHECK ((SELECT auth.uid()) = user_id);',
            'pol_' || tbl || '_insert', tbl
        );

        EXECUTE format('DROP POLICY IF EXISTS %I ON public.%I;', 'pol_' || tbl || '_update', tbl);
        EXECUTE format(
            'CREATE POLICY %I ON public.%I FOR UPDATE TO authenticated USING ((SELECT auth.uid()) = user_id) WITH CHECK ((SELECT auth.uid()) = user_id);',
            'pol_' || tbl || '_update', tbl
        );

        EXECUTE format('DROP POLICY IF EXISTS %I ON public.%I;', 'pol_' || tbl || '_delete', tbl);
        EXECUTE format(
            'CREATE POLICY %I ON public.%I FOR DELETE TO authenticated USING ((SELECT auth.uid()) = user_id);',
            'pol_' || tbl || '_delete', tbl
        );
    END LOOP;
END
$$;

-- Politicas especificas para auditoria (solo SELECT e INSERT, sin UPDATE ni DELETE)
DROP POLICY IF EXISTS pol_auditoria_select ON public.auditoria;
CREATE POLICY pol_auditoria_select
    ON public.auditoria
    FOR SELECT
    TO authenticated
    USING ((SELECT auth.uid()) = user_id);

DROP POLICY IF EXISTS pol_auditoria_insert ON public.auditoria;
CREATE POLICY pol_auditoria_insert
    ON public.auditoria
    FOR INSERT
    TO authenticated
    WITH CHECK ((SELECT auth.uid()) = user_id);

-- Politicas especificas para cuotas_uso (solo SELECT; escritura via RPC consumir_cuota_uso)
DROP POLICY IF EXISTS pol_cuotas_uso_select ON public.cuotas_uso;
CREATE POLICY pol_cuotas_uso_select
    ON public.cuotas_uso
    FOR SELECT
    TO authenticated
    USING ((SELECT auth.uid()) = user_id);

-- ----------------------------------------------------------------------------
-- 9. STORAGE PRIVADO: BUCKET 'comprobantes' Y POLITICAS EN storage.objects
-- ----------------------------------------------------------------------------
INSERT INTO storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
VALUES (
    'comprobantes',
    'comprobantes',
    false,
    8388608,
    ARRAY['image/jpeg', 'image/png', 'image/webp']
)
ON CONFLICT (id) DO UPDATE
SET
    public = EXCLUDED.public,
    file_size_limit = EXCLUDED.file_size_limit,
    allowed_mime_types = EXCLUDED.allowed_mime_types;

DROP POLICY IF EXISTS pol_comprobantes_select ON storage.objects;
CREATE POLICY pol_comprobantes_select
    ON storage.objects
    FOR SELECT
    TO authenticated
    USING (
        bucket_id = 'comprobantes'
        AND (storage.foldername(name))[1] = (SELECT auth.uid()::text)
        AND name ~ '^[0-9a-f-]+/[0-9a-f-]+\.jpg$'
    );

DROP POLICY IF EXISTS pol_comprobantes_insert ON storage.objects;
CREATE POLICY pol_comprobantes_insert
    ON storage.objects
    FOR INSERT
    TO authenticated
    WITH CHECK (
        bucket_id = 'comprobantes'
        AND (storage.foldername(name))[1] = (SELECT auth.uid()::text)
        AND name ~ '^[0-9a-f-]+/[0-9a-f-]+\.jpg$'
    );

DROP POLICY IF EXISTS pol_comprobantes_update ON storage.objects;
CREATE POLICY pol_comprobantes_update
    ON storage.objects
    FOR UPDATE
    TO authenticated
    USING (
        bucket_id = 'comprobantes'
        AND (storage.foldername(name))[1] = (SELECT auth.uid()::text)
    )
    WITH CHECK (
        bucket_id = 'comprobantes'
        AND (storage.foldername(name))[1] = (SELECT auth.uid()::text)
        AND name ~ '^[0-9a-f-]+/[0-9a-f-]+\.jpg$'
    );

DROP POLICY IF EXISTS pol_comprobantes_delete ON storage.objects;
CREATE POLICY pol_comprobantes_delete
    ON storage.objects
    FOR DELETE
    TO authenticated
    USING (
        bucket_id = 'comprobantes'
        AND (storage.foldername(name))[1] = (SELECT auth.uid()::text)
    );

COMMIT;
