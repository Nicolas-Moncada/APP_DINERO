# Modelo de Amenazas y Checklist de Seguridad - KoraFin

## Resumen
Aplicación: PWA finanzas personales Colombia (COP)
Stack: FastAPI + Supabase (PostgreSQL + Auth + RLS) + Gemini Vision
Despliegue: Render (contenedor) + Supabase (managed)

## Activos a proteger
- Datos financieros personales (gastos, ingresos, presupuestos)
- Comprobantes escaneados (imágenes, OCR)
- JWT de sesión (acceso a datos del usuario)
- Claves API: GEMINI_API_KEY, SUPABASE_SERVICE_ROLE_KEY
- AUDIT_HASH_SALT (anonimización IPs en auditoría)

## Modelo de amenazas (STRIDE)

### Spoofing (Suplantación)
- **Mitigación**: JWT validado con JWKS de Supabase (ES256/RS256), `user_id` solo desde token validado
- Google OAuth PKCE en frontend, sin password handling propio
- `TrustedHostMiddleware` + `ALLOWED_HOSTS` estricto

### Tampering (Manipulación)
- **Mitigación**: RLS FORCE ROW LEVEL SECURITY en todas las tablas
- Consultas siempre con JWT del usuario (PostgREST auth)
- CSP estricta: `default-src 'self'`, sin `unsafe-inline`, sin CDN externo
- Validación Pydantic en todos los endpoints (`/api/*`)
- Rate limiting por usuario y endpoint

### Repudiation (Repudio)
- **Mitigación**: Tabla `auditoria` con hash de IP (AUDIT_HASH_SALT)
- Logs estructurados JSON con request_id
- Exportación Habeas Data (JSON) para el usuario

### Information Disclosure (Fuga de información)
- **Mitigación**: 
  - `/docs`, `/openapi.json`, `/redoc`, `/styleguide` → 404 en producción
  - `DEMO_MODE=true` rechazado en producción
  - CSP + cabeceras de seguridad (HSTS, X-Frame-Options, etc.)
  - Sin secrets en repo, solo en variables de entorno Render
  - `SUPABASE_SERVICE_ROLE_KEY` solo en backend, nunca en frontend
  - URLs firmadas de comprobantes (TTL 90s, un solo uso)
  - `Cache-Control: no-store` en `/api/*`, sin precache en SW

### Denial of Service (Denegación de servicio)
- **Mitigación**: Rate limiting (limits + slowapi) por IP y usuario
- Body size limit (1MB default)
- Timeouts en cliente HTTP (httpx) y Gemini
- Circuit breaker para Gemini

### Elevation of Privilege (Elevación de privilegios)
- **Mitigación**: 
  - RLS: cada usuario solo ve/modifica sus filas (`user_id = auth.uid()`)
  - 404 ante recursos ajenos (no 403 para no revelar existencia)
  - `REGISTRATION_MODE=allowlist` + `ALLOWLIST_EMAILS` en beta
  - Re-autenticación para acciones sensibles (exportar todo, borrar cuenta)
  - Contenedor non-root (UID 1000), read-only rootfs donde posible

## Checklist de seguridad (pre-deploy)

- [ ] `APP_ENV=production` en Render
- [ ] `DEMO_MODE=false` en producción
- [ ] `ALLOWED_HOSTS` configurado (sin `*`)
- [ ] `CORS_ORIGINS` vacío (mismo origen) o dominios explícitos
- [ ] `SUPABASE_URL` con HTTPS
- [ ] `SUPABASE_ANON_KEY` y `SUPABASE_SERVICE_ROLE_KEY` como secrets en Render
- [ ] `GEMINI_API_KEY` como secret en Render
- [ ] `AUDIT_HASH_SALT` generado aleatorio (64 chars hex)
- [ ] `REGISTRATION_MODE=allowlist` + `ALLOWLIST_EMAILS` configurados
- [ ] RLS habilitado y FORCE en todas las tablas (ver supabase/schema.sql)
- [ ] JWT algorithms: ES256/RS256 (no HS256 salvo legacy)
- [ ] CSP sin `unsafe-inline` ni `unsafe-eval`
- [ ] Rate limits configurados (escritura gastos, escaneo, comparador)
- [ ] Healthcheck `/healthz` responde 200
- [ ] `/docs`, `/openapi.json`, `/styleguide` devuelven 404
- [ ] Cabeceras: `Strict-Transport-Security`, `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`
- [ ] Contenedor non-root, healthcheck, sin secrets en imagen
- [ ] Dependencias auditadas: `pip-audit`, `bandit`, `gitleaks` limpios
- [ ] Tests pasan: `python -m pytest tests/ -q` (`35 passed, 1 skipped`)
- [ ] Analisis estatico limpio: `bandit -c pyproject.toml -r app` (`0 issues`) y `pip-audit -r requirements.txt`
- [ ] Migracion `supabase/migrations/0001_auditoria_v2.sql` aplicada (revocacion inmediata de JWT en `logout-all`)
- [ ] `TRUSTED_PROXY_HOPS=1` en Render (`X-Forwarded-For` validado y normalizado)
- [ ] Allowlist en beta: Google OAuth en modo **Testing** (Test Users) o Auth Hook `before-user-created` activo
- [ ] Prueba real de RLS ejecutada con dos usuarios de prueba: `python scripts/verify_real_rls.py`
- [ ] Auditoria completa documentada en `docs/AUDITORIA_SEGURIDAD.md`

## Verificación post-deploy

1. `curl -I https://<app>.onrender.com/healthz` → 200
2. `curl -I https://<app>.onrender.com/docs` → 404
3. `curl -I https://<app>.onrender.com/openapi.json` → 404
4. `curl -I https://<app>.onrender.com/styleguide` → 404
5. Verificar cabeceras CSP, HSTS, etc.
6. Login Google OAuth → redirección correcta a `/`
7. Crear gasto → visible solo para ese usuario
8. Escanear factura → procesa y guarda
9. Exportar Excel/JSON → descarga correcta
10. Borrar cuenta → elimina todo (RLS + service_role)

## Incidentes
- Fuga de `GEMINI_API_KEY` o `SUPABASE_SERVICE_ROLE_KEY`: rotar inmediatamente (ver KEY_ROTATION.md)
- Fuga de `AUDIT_HASH_SALT`: regenerar, invalidar auditoría previa
- Acceso no autorizado a datos: revisar logs auditoría, revocar sesiones
