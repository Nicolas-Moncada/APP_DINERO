# KoraFin — Finanzas Personales para Colombia (COP)

**PWA móvil-first de control de gastos en pesos colombianos (`COP`, `America/Bogota`) con escáner IA de tirillas/Nequi, lista de mercado inteligente y privacidad por diseño.**

KoraFin resuelve el desorden cotidiano de microgastos, facturas en papel y capturas de transferencias en Colombia: convierte una foto en un gasto categorizado y editable antes de guardarlo, detecta gastos hormiga, alerta cuando te acercas al límite del presupuesto y compara tus compras contra tu historial de precios.

---

## Funciones principales

- **Escáner IA de facturas y pantallazos Nequi**: extrae comercio, fecha, ítems, total en COP y últimos 4 dígitos (nunca números completos de cuenta ni PIN) mediante Gemini Vision.
- **Lista de mercado y comparador**: calcula total estimado vs. valor en carrito en tiempo real, compara con tu historial propio de precios y marca el mejor precio por producto.
- **Dashboard financiero móvil**: disponible real del mes, anillo de presupuesto, mini-KPIs, tendencias y tabs `Semanal / Mensual / Anual`.
- **Gastos hormiga y alertas 80 % / 100 %**: identifica microgastos frecuentes bajo umbral configurable y avisa visualmente antes de exceder tu presupuesto general o por categoría.
- **Analítica y exportación Excel (`.xlsx`)**: gráficas interactivas locales (dona, evolución diaria y barras) con exportación protegida contra inyección de fórmulas.
- **Modo privado rápido**: oculta montos en pantalla con un toque para uso en espacios públicos.
- **Habeas Data (Ley 1581 de 2012)**: consentimiento explícito al ingresar, descarga integral de datos en JSON, cierre de sesión en todos los dispositivos y eliminación completa de cuenta y comprobantes.

---

## Galería de capturas (Modo Demo con datos ficticios)

### Modo oscuro (principal)

| Bienvenida y Ley 1581 | Inicio y disponible del mes | Menú rápido radial (FAB) | Escáner IA con preview |
| :---: | :---: | :---: | :---: |
| ![Pantalla de bienvenida KoraFin con onboarding de tres pasos, consentimiento Habeas Data y botón de acceso con Google](docs/screenshots/bienvenida.webp) | ![Dashboard principal KoraFin con anillo de presupuesto al 86 por ciento, saldo disponible en COP y gráficas de tendencia](docs/screenshots/inicio.webp) | ![Menú radial del botón central con accesos a escáner de factura, pantallazo Nequi y gasto rápido](docs/screenshots/fab-radial.webp) | ![Previsualización editable tras escaneo IA mostrando miniatura flotante de tirilla sintética y campos resaltados para revisión](docs/screenshots/escaner-preview.webp) |

| Lista de mercado | Categorías y gráficas | Cuenta y Habeas Data |
| :---: | :---: | :---: |
| ![Lista de mercado quincenal con total estimado, barra de meta y tarjetas con control de cantidad](docs/screenshots/mercado.webp) | ![Gráficas analíticas locales de distribución por categoría y evolución diaria en pesos colombianos](docs/screenshots/categorias-graficas.webp) | ![Panel de cuenta y privacidad con exportación Excel, descarga JSON, cierre global de sesiones y borrado definitivo](docs/screenshots/cuenta.webp) |

### Variante en modo claro

| Inicio (claro) | Escáner preview (claro) | Lista de mercado (claro) |
| :---: | :---: | :---: |
| ![Dashboard principal KoraFin en tema claro con cuñas azules y tarjetas translúcidas](docs/screenshots/inicio-claro.webp) | ![Previsualización de comprobante en tema claro destacando campo por revisar en ámbar](docs/screenshots/escaner-preview-claro.webp) | ![Lista de mercado en tema claro con indicadores de mejor precio](docs/screenshots/mercado-claro.webp) |

---

## Cómo funciona

### Flujo principal de un gasto escaneado

1. **Ingreso con Google**: aceptas el tratamiento de datos (Ley 1581 de 2012) e inicias sesión mediante Google OAuth PKCE en Supabase Auth.
2. **Escanear**: tomas foto a una tirilla o seleccionas un pantallazo Nequi; el servidor valida formato/dimensiones, elimina metadatos EXIF y consulta Gemini Vision.
3. **Revisar y editar**: ves la miniatura del comprobante y un formulario precargado donde los campos con baja confianza quedan marcados en ámbar.
4. **Guardar**: al confirmar, el gasto y sus ítems se almacenan de forma atómica con clave de idempotencia y alimentan tu historial de precios.
5. **Dashboard**: tu disponible del mes, gastos hormiga, alertas 80 % / 100 % y gráficas se actualizan al instante.

> **¿Por qué la IA nunca guarda nada sin tu confirmación?**
> Los modelos de visión pueden malinterpretar un cero borroso, confundir propina con total o verse expuestos a texto atípico impreso en una factura. Por eso `/api/v1/escaner/analizar` únicamente devuelve una previsualización temporal verificada contra tu lista de categorías; ningún monto impacta tu contabilidad ni tu historial de precios hasta que revisas los campos y pulsas **Guardar**. Además, si el proveedor IA falla (timeout o error 5xx), el intento de cuota diaria se reembolsa automáticamente sin afectar el límite de peticiones por minuto.

### Arquitectura

```mermaid
flowchart LR
    U["Navegador / PWA (HTML + CSS + JS + Chart.js local)"]
    SW["Service Worker (Shell cacheado; sin cachear /api ni URLs firmadas)"]
    API["Backend FastAPI (Unico servicio en Render)"]
    AUTH["Supabase Auth (Google OAuth PKCE + JWKS)"]
    DB[("Supabase PostgreSQL + RLS FORCE")]
    ST[("Supabase Storage Privado 'comprobantes'")]
    IA["Google Gemini Vision API"]

    U <--> SW
    U -- "HTTPS + Bearer JWT" --> API
    U -. "Flujo PKCE directo" .-> AUTH
    API -- "Verifica JWT (ES256/RS256) y allowlist" --> AUTH
    API -- "Consultas RLS con JWT del usuario" --> DB
    API -- "Comprobantes saneados sin EXIF + URLs firmadas <= 120s" --> ST
    API -- "JPEG limpio + esquema JSON estricto" --> IA
```

---

## Stack tecnológico

- **Backend**: Python 3.11+, FastAPI, Uvicorn, Pydantic v2, `httpx`, `Pillow`, `openpyxl`, `limits`, `google-genai`.
- **Base de datos y autenticación**: Supabase (PostgreSQL con Row Level Security `ENABLE + FORCE`, Auth Google PKCE, Storage privado).
- **Frontend PWA**: HTML5, CSS Design System v2 (Liquid Glass / Soft UI, Plus Jakarta Sans autoalojada), JavaScript modular ES, Chart.js y DOMPurify autoalojados (cero CDN).
- **Despliegue**: Contenedor Docker único (`non-root`) para Render + Supabase; CI de seguridad con GitHub Actions ([`.github/workflows/security-ci.yml`](.github/workflows/security-ci.yml)).

---

## Seguridad (resumen de diseño)

Ningún sistema debe asumirse invulnerable; KoraFin aplica defensa en profundidad para reducir la superficie de ataque:

- **Aislamiento por usuario**: cada consulta a PostgreSQL porta el JWT verificado del usuario (`ES256`/`RS256` por JWKS) sobre tablas con `RLS + FORCE` y claves foráneas compuestas, devolviendo `404` ante recursos ajenos.
- **Subidas e IA defensivas**: verificación de cabecera y cola de imagen anti-polyglot, re-codificación JPEG sin EXIF, esquema de salida estricto sin *function calling*, enmascaramiento a últimos 4 dígitos y reembolso controlado de cuota ante fallos del proveedor IA.
- **Protección web y de red**: CSP estricta sin `unsafe-inline` ni `unsafe-eval`, cabeceras de seguridad estándar, `TrustedHost`, protección anti-SSRF con fijación de IP pública para el módulo comparador, rate limiting por IP (con `TRUSTED_PROXY_HOPS` detrás de proxy) y por usuario, y exclusión de `/api` y URLs firmadas en el Service Worker.
- **Buenas prácticas operativas**: sin secretos versionados, auditoría *append-only* con IP anonimizada mediante salt, y documentación adicional en [`docs/SECURITY.md`](docs/SECURITY.md) y [`docs/KEY_ROTATION.md`](docs/KEY_ROTATION.md).

---

## Instalación y ejecución (Windows / PowerShell)

### Opción A — Demo local sin credenciales (en 2 minutos)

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

Abre `http://127.0.0.1:8000`. En producción (`APP_ENV=production`), `DEMO_MODE=true` se rechaza al arrancar.

### Opción B — Entorno local con Supabase y Gemini reales

1. Crea un proyecto en Supabase y ejecuta en **SQL Editor** el archivo [`supabase/schema.sql`](supabase/schema.sql) (y las migraciones de [`supabase/migrations/`](supabase/migrations/) en orden numérico).
2. Activa el proveedor **Google** en Supabase Authentication y agrega `http://127.0.0.1:8000` en *Redirect URLs*.
3. Prepara tu archivo `.env` local (nunca lo subas a Git):

```powershell
Copy-Item .env.example .env
# Edita .env con tus claves reales y genera AUDIT_HASH_SALT:
python -c "import secrets; print(secrets.token_hex(32))"
```

4. Arranca la app:

```powershell
python -m uvicorn app.main:app --reload --port 8000
```

### Opción C — Producción en Render + Supabase

1. Sube tu repositorio a GitHub y crea un **Web Service (Docker)** en Render apuntando a [`render.yaml`](render.yaml) con *Health Check Path* `/healthz`.
2. Aplica [`supabase/schema.sql`](supabase/schema.sql) (o, si ya existía, [`0001_auditoria_v2.sql`](supabase/migrations/0001_auditoria_v2.sql) y [`0002_reembolso_cuota_gemini.sql`](supabase/migrations/0002_reembolso_cuota_gemini.sql)) en Supabase.
3. Configura las variables secretas en el panel de Render (`SUPABASE_URL`, `SUPABASE_ANON_KEY`, `SUPABASE_SERVICE_ROLE_KEY`, `GEMINI_API_KEY`, `ALLOWED_HOSTS`, `ALLOWLIST_EMAILS`, `AUDIT_HASH_SALT`, `TRUSTED_PROXY_HOPS=1`).
4. Añade `https://TU-APP.onrender.com` en **Redirect URLs** de Supabase Authentication y verifica la guía detallada en [`docs/DEPLOY.md`](docs/DEPLOY.md).

---

## Variables de entorno

Fuente de verdad: [`.env.example`](.env.example) y [`app/config.py`](app/config.py). Usa siempre placeholders locales o variables seguras de Render; nunca pegues claves en archivos versionados.

| Variable | Requisito | Uso principal | Valor ejemplo / Placeholder |
| :--- | :--- | :--- | :--- |
| `APP_ENV` | Obligatoria | Entorno (`development` / `test` / `production`) | `production` |
| `DEMO_MODE` | Solo desarrollo | Activa datos demo sin Supabase (`false` en prod) | `false` |
| `TIMEZONE` | Opcional (`America/Bogota`) | Zona horaria IANA para cortes y cuotas | `America/Bogota` |
| `LOG_LEVEL` | Opcional (`INFO`) | Verbosidad de logs JSON redactados | `INFO` |
| `ALLOWED_HOSTS` | Obligatoria en prod | Hosts aceptados por `TrustedHost` (sin `*` en prod) | `tu-app.onrender.com` |
| `CORS_ORIGINS` | Opcional (vacío) | Orígenes CORS explícitos (vacío = mismo origen) | `` |
| `TRUST_PROXY_HEADERS` | Recomendada en Render | Lee `X-Forwarded-For` detrás de proxy confiable | `true` (Render) / `false` (local) |
| `TRUSTED_PROXY_HOPS` | Opcional (`1`) | Saltos confiables desde la derecha en `X-Forwarded-For` | `1` |
| `MAX_BODY_BYTES` | Opcional (`1048576`) | Límite de payloads JSON | `1048576` |
| `SUPABASE_URL` | Obligatoria (sin demo) | URL HTTPS de tu proyecto Supabase | `https://TU_PROYECTO.supabase.co` |
| `SUPABASE_ANON_KEY` | Obligatoria (sin demo) | Clave pública (`anon` o `Publishable sb_publishable_...`) | `TU_CLAVE_PUBLICA_SUPABASE` |
| `SUPABASE_SERVICE_ROLE_KEY` | Opcional / requerida p. borrado y reembolso cuota | Clave privilegiada solo servidor (`service_role` o `Secret sb_secret_...`) | `TU_CLAVE_SECRETA_SERVIDOR` |
| `SUPABASE_JWT_ALGORITHMS` | Obligatoria (`ES256,RS256`) | Algoritmos JWT admitidos (sin `none`) | `ES256,RS256` |
| `SUPABASE_JWT_AUDIENCE` | Opcional (`authenticated`) | Claim `aud` requerido | `authenticated` |
| `SUPABASE_JWT_SECRET` | Solo si usas `HS256` | Secreto JWT legado (`>=32` chars) | `TU_JWT_SECRET_SOLO_HS256` |
| `REGISTRATION_MODE` | Opcional (`allowlist`) | `allowlist` (beta cerrada) u `open` | `allowlist` |
| `ALLOWLIST_EMAILS` | Recomendada en beta | Correos Google permitidos separados por coma | `correo1@gmail.com,correo2@gmail.com` |
| `INACTIVITY_TIMEOUT_MINUTES` | Opcional (`15`) | Cierre automático en cliente por inactividad | `15` |
| `REAUTH_MAX_AGE_SECONDS` | Opcional (`300`) | Ventana para exportar todo o borrar cuenta | `300` |
| `AUDIT_HASH_SALT` | Obligatoria en prod | Salt hexadecimal de 64 chars para anonimizar IPs | `TU_SALT_HEX_64_CARACTERES` |
| `RATE_LIMIT_STORAGE_URI` | Opcional (`memory://`) | Almacenamiento de límites (`memory://` o `redis://...`) | `memory://` |
| `GEMINI_API_KEY` | Requerida para escáner IA | Clave de Google AI Studio (solo backend) | `TU_CLAVE_GEMINI_AQUI` |
| `GEMINI_MODEL` | Opcional (`VERIFICAR` activo) | Alias Flash vigente en Google AI Studio | `gemini-3.5-flash-lite` |
| `GEMINI_DAILY_QUOTA` | Opcional (`20`) | Límite diario de escaneos por usuario | `20` |
| `COMPARATOR_DAILY_QUOTA` | Opcional (`30`) | Límite diario del comparador por usuario | `30` |
| `ENABLE_LIVE_STORE_ADAPTERS` | Mantener `false` | Adaptadores en vivo de tiendas (desactivados sin permiso) | `false` |

---

## Pruebas y verificación

```powershell
# Suite automatizada completa (esperado sin credenciales Supabase: 37 passed, 1 skipped)
python -m pytest tests/ -q

# Analisis estatico de seguridad y dependencias
python -m bandit -c pyproject.toml -r app
python -m pip_audit -r requirements.txt

# Prueba real de aislamiento RLS entre dos usuarios en Supabase (requiere SUPABASE_TEST_*)
python scripts/verify_real_rls.py
```

---

## Estructura del proyecto

```text
app/
  adapters/          # Contratos de tiendas (desactivados por defecto)
  core/              # Seguridad JWT, cabeceras CSP, rate limit, errores y logging
  db/                # Clientes PostgREST con JWT de usuario y service_role puntual
  demo/              # Datos ficticios aislados para modo desarrollo demo
  routers/           # Endpoints FastAPI (auth, gastos, escaner, mercado, dashboard, privacidad)
  schemas/           # Contratos Pydantic v2 con extra='forbid'
  services/          # Sanitizador Pillow, Gemini Vision, SSRF guard, Excel, Storage
  static/            # PWA autoalojada (CSS tokens/glass, JS modular, SVG, fuentes, SW)
docs/                # Guias tecnicas, estilo y capturas demo (docs/screenshots/)
scripts/             # Utilidades de verificacion RLS real y generacion de capturas demo
supabase/            # schema.sql completo y migraciones idempotentes (0001, 0002)
tests/               # Pruebas unitarias, aislamiento RLS, SSRF, XSS/Excel y seguridad v2
```

---

## Despliegue y documentación adicional

- Guía completa paso a paso (variables, Google OAuth, Render, checklist 100 % y pruebas reales): [`docs/GUIA_INSTALACION.md`](docs/GUIA_INSTALACION.md)
- Seguridad y rotación de claves: [`docs/SECURITY.md`](docs/SECURITY.md) y [`docs/KEY_ROTATION.md`](docs/KEY_ROTATION.md)
- Privacidad (Ley 1581 de 2012): [`docs/DATA_POLICY.md`](docs/DATA_POLICY.md)
- Despliegue técnico y sistema visual: [`docs/DEPLOY.md`](docs/DEPLOY.md) y [`docs/STYLE_GUIDE.md`](docs/STYLE_GUIDE.md)

---

## Limitaciones actuales y hoja de ruta

- **Comparador de tiendas**: los adaptadores en vivo hacia Éxito, Jumbo y Olímpica permanecen desactivados (`ENABLE_LIVE_STORE_ADAPTERS=false`) hasta contar con autorización formal o API oficial conforme a sus términos de uso; mientras tanto compara contra tu historial propio de precios.
- **Capa gratuita (Render + Supabase)**: el plan gratuito de Render entra en suspensión tras ~15 min sin tráfico (arranque en frío cercano a 1 min), y Supabase Free pausa proyectos tras 7 días de inactividad.
- **Modelo Gemini y claves Supabase (`VERIFICAR`)**: confirma periódicamente el alias Flash activo en Google AI Studio (`gemini-2.5-flash` figura deprecado en documentación reciente) y valida la compatibilidad de tu versión de `supabase-py` si migras de claves `anon`/`service_role` a `sb_publishable_`/`sb_secret_`.
- **Hoja de ruta**: integración oficial con APIs de supermercados autorizadas, presupuestos recurrentes automáticos y alertas push opcionales.

---

## Aviso legal, privacidad y licencia

- **No constituye asesoría financiera ni tributaria**: las cifras, proyecciones de gastos hormiga y comparaciones son herramientas informativas de control personal.
- **Protección de datos (Colombia)**: KoraFin trata datos personales y comprobantes financieros bajo consentimiento previo conforme a la **Ley 1581 de 2012 (Habeas Data)**; consulta [`docs/DATA_POLICY.md`](docs/DATA_POLICY.md).
- **Licencia**: pendiente de definir por el autor.
