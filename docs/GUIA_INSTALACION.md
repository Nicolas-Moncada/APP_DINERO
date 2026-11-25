# Guía Final de Instalación, Claves y Verificación — KoraFin

Fuente de verdad de configuración: [`.env.example`](../.env.example), [`app/config.py`](../app/config.py) y [`render.yaml`](../render.yaml). **Nunca pegues claves ni tokens reales en archivos o commits.**

---

## 1. Tabla completa de variables de entorno

| Variable | Requisito | Para qué sirve | Dónde se obtiene | Dónde se coloca | ¿Secreta? |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `APP_NAME` | Opcional (`KoraFin`) | Nombre visible de la app y PWA | Valor fijo `KoraFin` | `.env` / `render.yaml` | No |
| `APP_ENV` | Obligatoria | Modo de ejecución (`development`, `test`, `production`) | Elegir según entorno | `.env` / Render Env | No |
| `DEMO_MODE` | Solo desarrollo | Datos ficticios locales sin Supabase (`false` en prod) | Manual (`true`/`false`) | `.env` (prod=`false`) | No |
| `TIMEZONE` | Opcional (`America/Bogota`) | Cortes mensuales y cuotas diarias | Zona IANA (`America/Bogota`) | `.env` / `render.yaml` | No |
| `LOG_LEVEL` | Opcional (`INFO`) | Nivel de logs JSON redactados | `DEBUG`/`INFO`/`WARNING` | `.env` / Render Env | No |
| `ALLOWED_HOSTS` | Obligatoria en prod | Protección `TrustedHostMiddleware` (prohibido `*` en prod) | Dominio de Render / local | `.env` / Render Env | No |
| `CORS_ORIGINS` | Opcional (vacío) | Orígenes CORS (vacío = mismo origen estricto) | URL frontend si difiere | `.env` / Render Env | No |
| `TRUST_PROXY_HEADERS` | Recomendada en Render | Habilita lectura de IP detrás de proxy inverso | `true` en Render / `false` local | `.env` / `render.yaml` | No |
| `TRUSTED_PROXY_HOPS` | Opcional (`1`) | Saltos confiables desde la derecha en `X-Forwarded-For` | `1` detrás de Render | `.env` / `render.yaml` | No |
| `MAX_BODY_BYTES` | Opcional (`1048576`) | Tope global para payloads JSON (1 MB) | Valor numérico bytes | `.env` / Render Env | No |
| `MAX_PAGINATION_LIMIT` | Opcional (`100`) | Límite superior en listados | Valor numérico (1–200) | `.env` / Render Env | No |
| `SUPABASE_URL` | Obligatoria (sin demo) | Endpoint base HTTPS del proyecto Supabase y verificación `iss`/JWKS | Supabase → Project Settings → API | `.env` / Render Env | No |
| `SUPABASE_ANON_KEY` | Obligatoria (sin demo) | Clave pública cliente (`anon` JWT o `Publishable sb_publishable_...`; `VERIFICAR` SDK) | Supabase → Project Settings → API Keys | `.env` / Render Env | Pública (restringida por RLS; va al front via `/auth/config`) |
| `SUPABASE_SERVICE_ROLE_KEY` | Opcional / requerida p. borrado cuenta y reembolso cuota IA | Bypasea RLS solo en borrado definitivo (`privacy.py`) y `reembolsar_cuota_uso` (`escaner.py`) | Supabase → Project Settings → API Keys (`service_role` o `Secret sb_secret_...`; `VERIFICAR` SDK) | `.env` / Render Env (Secret) | **SÍ (CRÍTICA)** — Nunca en front ni Git |
| `SUPABASE_JWT_ALGORITHMS` | Obligatoria (`ES256,RS256`) | Algoritmos permitidos al validar JWT vía JWKS (sin `none`) | Supabase → Auth / API Settings | `.env` / `render.yaml` | No |
| `SUPABASE_JWT_AUDIENCE` | Opcional (`authenticated`) | Claim `aud` requerido en JWT de Supabase | Valor estándar `authenticated` | `.env` / `render.yaml` | No |
| `SUPABASE_JWT_SECRET` | Solo si usas `HS256` legado | Secreto HMAC (`>= 32` chars) si el proyecto Supabase usa `HS256` | Supabase → Project Settings → API → JWT Secret | `.env` / Render Env (Secret) | **SÍ (CRÍTICA)** — Nunca exponer |
| `SUPABASE_TIMEOUT_SECONDS` | Opcional (`10.0`) | Timeout HTTP hacia Supabase | Valor en segundos (1–30) | `.env` / Render Env | No |
| `REGISTRATION_MODE` | Opcional (`allowlist`) | `allowlist` (beta cerrada) u `open` | Elegir según etapa | `.env` / `render.yaml` | No |
| `ALLOWLIST_EMAILS` | Recomendada en beta | Correos Google autorizados (coma-separados) | Tu(s) correo(s) Gmail | `.env` / Render Env | Sensible (privacidad) |
| `INACTIVITY_TIMEOUT_MINUTES` | Opcional (`15`) | Cierre automático por inactividad en navegador | Minutos (1–240) | `.env` / Render Env | No |
| `REAUTH_MAX_AGE_SECONDS` | Opcional (`300`) | Exige login reciente para exportar todo o borrar cuenta | Segundos (60–3600) | `.env` / Render Env | No |
| `AUDIT_HASH_SALT` | Obligatoria en prod (`>=32` chars) | Anonimiza direcciones IP en tabla `auditoria` | Generar: `python -c "import secrets; print(secrets.token_hex(32))"` | `.env` / Render Env (`generateValue: true`) | **SÍ** — Guardar solo en servidor |
| `RATE_LIMIT_STORAGE_URI` | Opcional (`memory://`) | Backend de `limits` (`memory://` 1 instancia, `redis://...` multi-instancia) | `memory://` en Render Free | `.env` / `render.yaml` | No (sí si Redis con password) |
| `RATE_LIMIT_DEFAULT` / `_GASTOS_WRITE` / `_SCAN` / `_COMPARE` | Opcional | Cuotas de peticiones por minuto (`60/m`, `20/m`, `10/m`, `15/m`) | Límites ajustables | `.env` / Render Env | No |
| `GEMINI_API_KEY` | Requerida para escáner IA | Autenticación contra Google Gemini Vision | Google AI Studio (`aistudio.google.com`) → Create API Key | `.env` / Render Env (Secret) | **SÍ (CRÍTICA)** — Solo backend |
| `GEMINI_MODEL` | Opcional (`gemini-3.5-flash-lite`) | Alias del modelo multimodal (`VERIFICAR` alias vigente en tu cuenta; `gemini-2.5-flash` figura deprecado) | Google AI Studio → Models / API Docs | `.env` / Render Env | No |
| `GEMINI_DAILY_QUOTA` | Opcional (`20`) | Máximo escaneos por usuario/día (`America/Bogota`) | Manual según presupuesto | `.env` / Render Env | No |
| `COMPARATOR_DAILY_QUOTA` | Opcional (`30`) | Máximo comparaciones por usuario/día | Manual | `.env` / Render Env | No |
| `ENABLE_LIVE_STORE_ADAPTERS` | Mantener `false` | Activa adaptadores HTML/API en vivo de tiendas (`VERIFICAR` autorización previa) | `false` por defecto | `.env` / Render Env | No |
| `STORE_*_BASE_URL` / `_SEARCH_PATH` / `STORE_ALLOWED_HOSTS` / `STORE_ALLOWED_IMAGE_HOSTS` / `COMPARATOR_CACHE_TTL_SECONDS` | Opcional | Allowlist anti-SSRF y `img-src` CSP para Éxito, Jumbo y Olímpica (`VERIFICAR` rutas si se habilitan) | Dominios oficiales | `.env` / Render Env | No |

---

## 2. Configuraciones externas (fuera de `.env`)

1. **Base de datos y Storage en Supabase**:
   - En **Supabase SQL Editor**, ejecuta [`supabase/schema.sql`](../supabase/schema.sql) (crea 9 tablas con `RLS + FORCE`, FKs compuestas, funciones seguras, vista `security_invoker`, auditoría *append-only* y el bucket privado `comprobantes`).
   - Si ya habías provisionado previamente la BD, ejecuta en orden las migraciones idempotentes: [`0001_auditoria_v2.sql`](../supabase/migrations/0001_auditoria_v2.sql) y [`0002_reembolso_cuota_gemini.sql`](../supabase/migrations/0002_reembolso_cuota_gemini.sql).
2. **Google Cloud Console + Supabase Auth (Google OAuth PKCE)**:
   - En Google Cloud Console → *APIs & Services* → *OAuth consent screen*: mientras uses `REGISTRATION_MODE=allowlist`, mantén la app en **Testing** y añade manualmente en **Test Users** únicamente los correos autorizados (también puedes reforzarlo en Supabase con un Auth Hook `before-user-created`).
   - En *Credentials* → *Create OAuth client ID (Web application)*:
     - **Authorized redirect URIs**: copia el Callback URL de Supabase (`https://TU_PROYECTO.supabase.co/auth/v1/callback`).
   - Copia **Client ID** y **Client Secret** hacia Supabase → *Authentication* → *Providers* → *Google* (activar).
   - En Supabase → *Authentication* → *URL Configuration*:
     - **Site URL**: `https://TU-APP.onrender.com` (o `http://127.0.0.1:8000` en local).
     - **Redirect URLs**: añade tanto `http://127.0.0.1:8000` (desarrollo) como `https://TU-APP.onrender.com` (producción).
3. **Render (Web Service Docker)**:
   - Conecta el repo GitHub; Render detecta [`render.yaml`](../render.yaml) y configura *Health Check Path* `/healthz`.
   - Añade las variables marcadas `sync: false` (`SUPABASE_URL`, `SUPABASE_ANON_KEY`, `SUPABASE_SERVICE_ROLE_KEY`, `GEMINI_API_KEY`, `ALLOWED_HOSTS`, `ALLOWLIST_EMAILS`).
   - Configura un monitor externo HTTP GET a `https://TU-APP.onrender.com/healthz` cada 5–10 minutos (ej. UptimeRobot) para mitigar el *spin-down* tras 15 min de inactividad del plan gratuito (`VERIFICAR` límites de cuota mensual de 750 h compartidas).

---

## 3. Tres rutas de uso en Windows (PowerShell)

### Ruta A — Demo local sin credenciales (2 minutos)

```powershell
git clone https://github.com/Nicolas-Moncada/APP_DINERO.git
cd APP_DINERO
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt -r requirements-dev.txt

$env:APP_ENV = "development"
$env:DEMO_MODE = "true"
python -m uvicorn app.main:app --reload --port 8000
```

Abre `http://127.0.0.1:8000`. Verás datos sintéticos (`demo@korafin.local`) sin conectar a Supabase ni Gemini.

### Ruta B — Local con Supabase y Gemini reales

```powershell
# Con .venv activo y tras aplicar schema.sql + Google OAuth en Supabase:
Copy-Item .env.example .env
python -c "import secrets; print(secrets.token_hex(32))"
# Edita .env: APP_ENV=development, DEMO_MODE=false, SUPABASE_URL, SUPABASE_ANON_KEY,
# SUPABASE_SERVICE_ROLE_KEY, AUDIT_HASH_SALT, GEMINI_API_KEY, GEMINI_MODEL y ALLOWLIST_EMAILS

python -m uvicorn app.main:app --reload --port 8000
```

Abre `http://127.0.0.1:8000`, acepta Habeas Data e inicia sesión con un correo incluido en `ALLOWLIST_EMAILS` y *Test Users*.

### Ruta C — Producción en Render

1. En Render → *New* → *Web Service* → selecciona `Nicolas-Moncada/APP_DINERO` (`branch: main`, runtime Docker).
2. Verifica en *Environment*: `APP_ENV=production`, `DEMO_MODE=false`, `TRUST_PROXY_HEADERS=true`, `TRUSTED_PROXY_HOPS=1`, `ALLOWED_HOSTS=tu-app.onrender.com` y secretos completos.
3. Espera a que el build pase `/healthz` (`200 OK`) y confirma `/docs` y `/styleguide` en `404`.

---

## 4. Checklist «Funciona al 100 %» (orden recomendado)

1. **Endpoints públicos bloqueados en prod**: `GET /healthz` responde `200 {"status":"ok"}`; `GET /docs`, `/openapi.json` y `/styleguide` responden `404`.
2. **Login con Google**: sin marcar Habeas Data no permite avanzar; al marcarlo e iniciar con correo autorizado, redirige a `/` y carga perfil/categorías iniciales.
3. **Crear gasto manual**: desde `+` → *Gasto rápido*, crea un gasto en COP y verifica que aparezca en Inicio y actualice el disponible del mes.
4. **Escanear una factura**: desde `+` → *Escanear factura*, sube una foto `.jpg`/`.png`; verifica que muestre la miniatura + preview editable sin guardar todavía, y al pulsar **Guardar** aparezca en movimientos y se genere URL firmada temporal (`<= 120 s`) al abrir el comprobante.
5. **Ver el dashboard y mercado**: revisa que *Categorías* dibuje las gráficas (`Distribucion por categoria`, `Evolucion diaria`) y *Mercado* calcule total estimado vs. carrito usando historial propio.
6. **Exportar Excel**: en *Categorías* → `Exportar .xlsx`, descarga el archivo y verifica en Excel/LibreOffice que montos y comercios sean correctos y textos que inicien por `=`, `+`, `-`, `@` queden neutralizados con `'`.
7. **Cerrar sesión**: en *Cuenta* → `Cerrar sesión`, confirma que vuelve a Bienvenida y el DOM previo queda vacío (puedes probar también `Cerrar sesión en todos los dispositivos` para verificar invalidación inmediata del JWT).

---

## 5. Qué funciona y qué no todavía

- **Funciona hoy**: registro/login Google PKCE con allowlist, CRUD de gastos idempotente, escáner Gemini Vision con sanitizador anti-polyglot/sin-EXIF y reembolso automático de cuota ante error del proveedor, listas de mercado e historial propio de precios, alertas 80 % / 100 %, gastos hormiga, modo privado, exportación `.xlsx` segura, exportación JSON y borrado total Habeas Data.
- **No activo todavía**: comparación de precios en vivo contra sitios web de Éxito, Jumbo y Olímpica (`ENABLE_LIVE_STORE_ADAPTERS=false` hasta autorización expresa por sus Términos de Uso; hoy usa únicamente tu historial propio de precios).

---

## 6. Pruebas manuales que te corresponden

1. **Aislamiento RLS real en Supabase (dos usuarios)**:
   - Inicia sesión en tu app o Supabase Auth con dos cuentas reales distintas (**Usuario A** y **Usuario B**) y obtén temporalmente el `access_token` (JWT) de cada sesión en DevTools (Application/Storage).
   - **Advertencia**: esos JWT caducan (~1 hora) y dan acceso completo a cada cuenta mientras estén vigentes — **úsalos solo en variables temporales de PowerShell, nunca los guardes en archivos, capturas ni commits**.
   ```powershell
   $env:SUPABASE_TEST_URL = "https://TU_PROYECTO.supabase.co"
   $env:SUPABASE_TEST_ANON_KEY = "TU_CLAVE_PUBLICA_SUPABASE"
   $env:SUPABASE_TEST_JWT_A = "TU_JWT_USUARIO_A"
   $env:SUPABASE_TEST_JWT_B = "TU_JWT_USUARIO_B"
   python scripts/verify_real_rls.py
   ```
   - Debe terminar con código `0` verificando bloqueo `anon`, aislamiento entre A y B, inmutabilidad de `auditoria` y bloqueo cruzado en Storage `comprobantes`.
2. **Lighthouse y accesibilidad en staging/producción**:
   - Abre Chrome DevTools (`F12`) sobre `https://TU-APP.onrender.com` → pestaña **Lighthouse** → modo **Mobile** (*Performance*, *Accessibility*, *Best Practices*, *PWA*) + verificación manual de contraste y foco por teclado (`axe` DevTools si lo deseas).
3. **Celular real (cámara + PWA)**:
   - Abre la URL HTTPS en Chrome (Android) o Safari (iOS), prueba **Instalar aplicación / Agregar a inicio** y captura una factura real con la cámara física para validar enfoque, compresión y vista previa.
4. **Escáneres CI locales opcionales (si instalas Docker / Trivy / Gitleaks)**:
   ```powershell
   docker build -t korafin:local .
   trivy image korafin:local
   gitleaks detect --source . -v
   ```
