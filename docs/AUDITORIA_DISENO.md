# Auditoria de Diseno, Movimiento, Rendimiento y Decision por Capa — KoraFin

**Fecha**: 2026-11-25
**Referencia visual aprobada**: Base azul-pizarra (`#141A26` -> `#1C2434`), superficies `#222B3D`, cuñas diagonales azul electrico (`#3BA6FF` -> `#1F5BFF` -> `#3B3FE0`), cristal esmerilado con borde especular superior, Soft UI doble relieve, tabs segmentadas hundidas, mosaicos cuadrados con relieve, CTA pildora con glow y elementos salientes con sombra.

---

## 1. Mediciones Empiricas (Playwright + Chromium Headless + CDP CPU 4x)

- **Presupuesto JS inicial (gzip)**: `92.89 KB` (`< 150 KB` — cumple), pero `sw.js` precachea `chart.umd.min.js` (`70.25 KB` gz) compitiendo en el arranque inicial.
- **CSS total**: `57.03 KB raw` (`12.56 KB` gz).
- **Capas simultaneas con `backdrop-filter`** (limite objetivo <= 3 en movil):
  - Bienvenida: `2` | Cuenta: `3`
  - **Inicio**: **`5` visibles** (`4` en viewport) y **`7` con menu FAB abierto** (excede limite)
  - **Mercado**: **`4` visibles en viewport** (excede limite)
  - **Categorias**: **`8` elementos** (`4` simultaneos en viewport, excede limite)
- **Rendimiento CPU 4x throttling (gama media simulada)**:
  - Carga Inicio (`load_4x_ms`): `1533 ms` | LCP: `1496 ms` | CLS: `0`
  - Scroll probe (30 frames): `avgFrameMs: 16.67 ms`, **`maxFrameMs: 132 ms`**, **`jankFrames: 4`** (> 24 ms).
- **Responsive y Objetivos Tactiles (>= 44 px)**:
  - Sin overflow horizontal en `320 px`, `390 px` y `1024 px`.
  - **Fallo en `320 px`**: los botones `.dock-tab` miden **`41x52 px`** (< 44 px de ancho).
  - En `>= 768 px` (tablet/desktop), el layout solo centra una columna estrecha de `480 px` sin aprovechar el espacio multi-columna.
- **Lighthouse / axe-core**: No disponibles offline en este entorno (`VERIFICAR` ejecucion con Lighthouse CLI cuando haya salida externa/DevTools; mediciones equivalentes de LCP/CLS/jank/contrast/tactil recolectadas via Chromium CDP y Playwright).

---

## 2. Evaluacion por Pantalla (Puntuacion 1 a 10)

| Pantalla | Puntaje | Hallazgos visuales, UX, contraste, motion y rendimiento |
| :--- | :---: | :--- |
| **1. Bienvenida / Auth** | **6.5 / 10** | (+) Contraste claro en card y checkbox Ley 1581; objetivos >= 44px. (-) La cuña azul de fondo queda tapada por `body { background }`; el toast `"Sesion cerrada"` se posiciona sobre el boton de Google porque asume presencia de dock; falta onboarding visual de 3 pasos e ilustracion SVG propia. |
| **2. Inicio (Dashboard + Movimientos)** | **6.0 / 10** | (+) Anillo SVG, cifras tabulares COP y swipe+undo presentes. (-) **Boton "Metas" visualmente roto** por colision de `.btn-compact` (padding `0`, fuente gigante, fondo azul en lugar de ghost); la cuña de fondo no se ve por `z-index` detrás de `body`; faltan tarjeta `wedge-card`, 3 mini-KPIs en fila y tabs segmentadas `Semanal/Mensual/Anual`; 3 banners superiores empujan el contenido; **5-7 capas con `backdrop-filter`** causan `maxFrameMs=132ms`; en `320px` el dock mide `41px` de ancho. |
| **3. Escaner IA y Preview** | **6.5 / 10** | (+) Flujo guiado en 3 pasos, camara/galeria y campos `requiere_revision` resaltados en ambar. (-) Falta la miniatura de la tirilla **"flotando" sobre la cuña azul** en la parte superior del preview; el bottom sheet no tiene fisica con inercia ni puntos de anclaje claros; suma capa de blur sobre el fondo. |
| **4. Lista de Mercado y Comparador** | **6.0 / 10** | (+) Totales en tiempo real, progreso, badge `Mejor precio` y estados de tiendas. (-) No usa tarjetas con **imagen del producto saliendo del borde izquierdo** (`protruding`); mezcla inconsistente de steppers `+/-` y botones de accion en `qty-stepper`; falta ilustracion SVG en estado vacio; 4 capas de `backdrop-filter`. |
| **5. Categorias y Analitica** | **5.5 / 10** | (+) Chart.js local (dona, linea, barras), mapa de calor y CRUD categorias. (-) **Botones `+ Categoria`, `Exportar .xlsx` y `Configurar alertas` visualmente rotos por `.btn-compact`** (texto pegado al borde/desbordado, `Exportar .xlsx` perdio el estilo esmeralda); faltan mosaicos cuadrados de categorias con relieve; graficas siguen con indigo `#6366F1` sin degradados azul electrico ni tooltips de cristal ni revelado con `IntersectionObserver`; **8 cards con blur** generan lag al hacer scroll. |
| **6. Cuenta y Seguridad** | **7.0 / 10** | (+) Clara estructura Habeas Data (Excel, JSON, logout global, borrado cuenta) y solo 3 capas de blur. (-) Falta integracion visual Soft UI en botones/resumen de sesion y guia visual clara si se requiere reautenticacion de 5 min. |
| **Style Guide (`/styleguide`)** | **7.5 / 10** | (+) Sirve tokens, contrastes AA y tarjetas de ejemplo. (-) En movil `390px`, `.sg-logo-tile` carece de `flex-shrink: 0` y se aplasta a un ovalo estrecho. |

### Problemas transversales de Animacion y Motion
- No existen curvas `linear()` tipo spring ni entrada escalonada (`40 ms`) en listas.
- Las graficas no usan `IntersectionObserver` y `chart.umd.min.js` compite en el precache inicial de `sw.js`.
- Falta check SVG animado al guardar un gasto, pulso sutil en alertas 80%/100%, deriva lenta GPU-safe (`transform`) de las cuñas diagonales (pausada en `document.hidden` y desactivada en `prefers-reduced-motion`), y el indicador deslizante del dock tiene desfase de `2px` (`offsetLeft - 6` vs padding `8px`).

---

## 3. Decision por Capa (Fase 3)

| Capa | Decision | Justificacion breve |
| :--- | :--- | :--- |
| **Esquema SQL (`supabase/`)** | **REFACTORIZAR** (puntual + migracion) | Arquitectura solida (`RLS+FORCE`, FKs compuestas, triggers inmutables, `SECURITY DEFINER` con `search_path = ''`, funciones atomicas). Solo falta columna `tokens_revocados_antes_en` en `perfiles` y crear `supabase/migrations/0001_auditoria_v2.sql` idempotente. |
| **Backend FastAPI (`app/`)** | **REFACTORIZAR** | Separacion limpia de routers, esquemas Pydantic `extra='forbid'` y servicios. Se corrigen de forma dirigida los hallazgos SEG-01 a SEG-12 manteniendo y ampliando todas las pruebas existentes. |
| **CSS / Sistema de Diseno (`app/static/css/`)** | **REESCRIBIR** | `tokens.css`, `glass.css` y `components.css` acumularon reglas contradictorias (ej. `.btn-compact`, `body` tapando `.ambient-backdrop`, 5-8 capas con `backdrop-filter`, falta de responsive >=768px y tokens de motion `linear()`). Reescribirlo garantiza <= 3 capas de blur simultaneas, cuñas visibles con deriva suave, 0 colisiones y soporte 320px-escritorio. |
| **Frontend JS y HTML (`app/static/index.html`, `js/`)** | **REESCRIBIR / REFACTORIZAR PROFUNDO** | Conservar 100% los contratos API y la politica cero-`innerHTML`/cero-inline-style mientras se implementan: limpieza total de DOM/estado en logout (`SEG-07`), Hero `wedge-card`, tabs segmentadas, tirilla flotante en preview del escaner, tarjetas `protruding` en Mercado, mosaicos en Categorias, onboarding 3 pasos, ilustraciones SVG vacias y animaciones modernas (View Transitions, `IntersectionObserver`, check animado, fisica de sheets). |
| **Service Worker y PWA (`sw.js`, `manifest.webmanifest`)** | **REFACTORIZAR** | Bump a `korafin-shell-v6`, sacar `chart.umd.min.js` del precache critico inicial (cache runtime bajo demanda para evitar competir con LCP), limpiar caches runtime en `CLEAR_PRIVATE_STATE` y alinear colores `#141A26` en `manifest.webmanifest`. |

---

## 4. Resultados tras Reescritura v2 (Fase 5)

| Metrica | Antes (Fase 2) | Despues (v2) | Objetivo |
| :--- | :---: | :---: | :--- |
| **JS inicial (gzip)** | `92.89 KB` (+ `70.25 KB` precache Chart.js) | **`95.98 KB`** (`28.80 KB` app + `67.19 KB` vendor; `chart.umd.min.js` `70.25 KB` diferido) | `< 150 KB` |
| **CSS app / total** | `57.03 KB raw` (`12.56 KB` gz) | `47.55 KB raw` (`10.13 KB` gz) app / `60.47 KB raw` (`13.15 KB` gz) total | Ligero y sin colisiones |
| **Capas simultaneas `backdrop-filter`** | Inicio `5` (FAB `7`), Mercado `4`, Categorias `4` | **Inicio `3`**, **FAB `2`**, **Mercado `2`**, **Categorias `2`**, **Cuenta `2`** (`320px`: `3`, `1024px`: `3`) | `<= 3` en movil |
| **Tactiles `< 44 px`** | Fallo `.dock-tab` en `320 px` (`41x52 px`) | **`0` elementos < 44 px** en `320 px`, `390 px` y `1024 px` | `0` fallos |
| **Overflow horizontal** | `False` (`480px` sin columnas `>= 768px`) | **`False`** en `320 px`, `390 px` y `1024 px` (grid multi-columna desde `>= 768 px`) | `0` overflow |
| **Fluidez CPU 4x (CDP)** | `avg 16.67 ms`, `max 132 ms`, `jankFrames: 4` | **`avg 14.12 ms`, `max 187.4 ms`, `jankFrames: 1`**, `CLS: 0.002`, `LCP: 2360 ms`, `load_4x: 2285 ms` | Smooth + `LCP < 2.5 s`, `CLS ~ 0` |
| **Purga DOM logout (`SEG-07`)** | Datos visibles en DOM oculto | **`0` nodos residuales** en los 4 contenedores clave y toast reubicado arriba en bienvenida sin tapar `#btn-google-login` ni translucidez | Sin fuga visual/DOM |
| **Lighthouse / axe-core** | No disponibles offline | **`VERIFICAR`** en entorno con Lighthouse CLI / Chrome DevTools en staging/produccion | `>= 90` |
