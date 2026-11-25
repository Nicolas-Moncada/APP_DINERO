# Guía de Despliegue - KoraFin en Render + Supabase

## Prerrequisitos
- Cuenta en [Supabase](https://supabase.com)
- Cuenta en [Render](https://render.com)
- Cuenta en [Google Cloud Console](https://console.cloud.google.com)
- Dominio propio (opcional, para HTTPS personalizado)

---

## 1. Crear proyecto Supabase y ejecutar schema.sql

1. En Supabase Dashboard → New Project
2. Región: `us-east-1` (cercana a Render) o `sa-east-1` (São Paulo)
3. Copiar `supabase/schema.sql` y ejecutar en SQL Editor
4. Verificar que RLS está habilitado (`FORCE ROW LEVEL SECURITY`) en todas las tablas
5. Anotar: Project URL, anon key, service_role key (Settings → API)

---

## 2. Configurar Google OAuth

### 2.1 Google Cloud Console
1. Crear proyecto o seleccionar existente
2. APIs & Services → Credentials → Create Credentials → OAuth client ID
3. Application type: Web application
4. Authorized redirect URIs:
   - `https://<tu-proyecto>.supabase.co/auth/v1/callback`
   - `http://localhost:8000/auth/callback` (desarrollo local)
5. Guardar Client ID y Client Secret

### 2.2 Supabase Auth
1. Authentication → Providers → Google → Enable
2. Pegar Client ID y Client Secret de Google
3. Guardar

---

## 3. Variables de entorno en Render

Crear Web Service → Docker → conectar repo → Settings → Environment

### Variables públicas (Environment Variables)
| Key | Value | Notes |
|-----|-------|-------|
| APP_NAME | KoraFin | |
| APP_ENV | production | **Obligatorio** |
| DEMO_MODE | false | **Obligatorio false en prod** |
| TIMEZONE | America/Bogota | |
| TRUST_PROXY_HEADERS | true | Render usa proxy |
| REGISTRATION_MODE | allowlist | |
| SUPABASE_JWT_ALGORITHMS | ES256,RS256 | |
| SUPABASE_JWT_AUDIENCE | authenticated | |
| RATE_LIMIT_STORAGE_URI | memory:// | Free tier = 1 instancia |
| AUDIT_HASH_SALT | *generar nuevo* | Ver abajo |
| ALLOWED_HOSTS | <tu-app>.onrender.com,<dominio-propio> | Sin `*` |
| CORS_ORIGINS | *(vacío)* | Mismo origen estricto |

### Secrets (nunca en Git, solo en Render Dashboard → Environment → Secrets)
| Key | Value | Source |
|-----|-------|--------|
| SUPABASE_URL | https://<proyecto>.supabase.co | Supabase Settings → API |
| SUPABASE_ANON_KEY | eyJ... | Supabase Settings → API |
| SUPABASE_SERVICE_ROLE_KEY | eyJ... | Supabase Settings → API (Service Role) |
| GEMINI_API_KEY | AIza... | Google AI Studio → Get API Key |
| ALLOWLIST_EMAILS | usuario1@gmail.com,usuario2@gmail.com | Lista beta |

### Generar AUDIT_HASH_SALT
```powershell
python -c "import secrets; print(secrets.token_hex(32))"
```
Copiar salida (64 chars hex) → pegar en Render.

---

## 4. Verificar GEMINI_MODEL vigente

En [Google AI Studio](https://aistudio.google.com) → Get API Key → verificar modelo estable actual (según `ai.google.dev/gemini-api/docs/models`, `gemini-2.5-flash` figura deprecado en favor de variantes `gemini-3.5-flash-lite` / `gemini-3.8-flash`).
Actualizar `.env.example` y variable `GEMINI_MODEL` en Render si cambió.
Ejemplo actual: `gemini-3.5-flash-lite` (`VERIFICAR` disponibilidad en tu tier/cuenta)

---

## 5. Despliegue en Supabase y Render

1. En **Supabase SQL Editor**: si ya habias ejecutado `supabase/schema.sql`, aplica la migracion idempotente `supabase/migrations/0001_auditoria_v2.sql` (agrega `tokens_revocados_antes_en` y `revocar_sesiones_usuario()`).
2. En **Google Cloud Auth / Supabase**: mientras uses `REGISTRATION_MODE=allowlist`, manten el cliente Google OAuth en modo **Testing** (Test Users) o configura un Supabase Auth Hook `before-user-created` para bloquear registros fuera de la lista antes de emitir JWTs.
3. En **Render**: New → Web Service → Docker, conectar repositorio (`render.yaml`). Confirmar `TRUSTED_PROXY_HOPS=1`, `APP_ENV=production` y `DEMO_MODE=false`.
4. Deploy → esperar build y healthcheck `/healthz`.
5. Validar aislamiento RLS real sobre el proyecto de pruebas/staging ejecutando `python scripts/verify_real_rls.py` (con `SUPABASE_TEST_URL`, `SUPABASE_TEST_ANON_KEY`, `SUPABASE_TEST_JWT_A`, `SUPABASE_TEST_JWT_B`).

---

## 6. Checklist post-deploy

- [ ] `curl -I https://<app>.onrender.com/healthz` → 200 OK
- [ ] `curl -I https://<app>.onrender.com/docs` → 404
- [ ] `curl -I https://<app>.onrender.com/openapi.json` → 404
- [ ] `curl -I https://<app>.onrender.com/styleguide` → 404
- [ ] Cabeceras: `Strict-Transport-Security`, `Content-Security-Policy`, `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`
- [ ] CSP sin `unsafe-inline` ni `unsafe-eval`
- [ ] Login Google OAuth → redirección a `/`
- [ ] Crear gasto → visible en dashboard
- [ ] Escanear factura → procesa y guarda
- [ ] Mercado/Comparador → carga (adaptadores live desactivados)
- [ ] Exportar Excel/JSON → descarga correcta
- [ ] Borrar cuenta → elimina todo (ver logs auditoría)
- [ ] Monitoreo: configurar ping cada 5 min (UptimeRobot, Better Uptime, etc.)

---

## 7. Límites vigentes a verificar (Render Free + Supabase Free)

| Recurso | Límite | Acción |
|---------|--------|--------|
| Render Free horas/mes | 750 hrs compartidas | Monitorear uso |
| Render cold start | ~1 min tras 15 min inactividad | Ping externo cada 5 min |
| Supabase DB size | 500 MB | Archivar datos antiguos |
| Supabase Auth users | 50k MAU | Verificar en dashboard |
| Supabase Bandwidth | 2 GB/mes | Comprimir imágenes |
| Gemini API | Ver cuota en Google AI Studio | Configurar `GEMINI_DAILY_QUOTA` |

---

## 8. Rollback

```bash
# En Render Dashboard → Deploys → Rollback to previous
# O: git revert <commit> && git push
```
