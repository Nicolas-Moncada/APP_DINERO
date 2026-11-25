
# Style Guide Visual - KoraFin

**Versión**: 1.0 (Aprobada)
**Endpoint**: `/styleguide` (solo `APP_ENV=development`)
**Archivos**: `tokens.css`, `components.css`, `glass.css`, `styleguide.css`

---

## Identidad visual

### Paleta principal (Modo Oscuro - identidad)
- **Canvas**: `#141A26` → `#1C2434` (gradiente 160°)
- **Superficie elevada**: `#222B3D` (Soft UI)
- **Superficie hundida**: `#121824` (inputs, tabs)
- **Azul eléctrico (marca/acciones)**: `#3BA6FF` → `#1F5BFF` → `#3B3FE0`
  - CTA: `linear-gradient(135deg, #1E66FF, #1F5BFF, #3B3FE0)` (contraste AA ≥ 4.5:1)
  - Mosaico activo: `linear-gradient(145deg, #3BA6FF, #1F5BFF, #3B3FE0)`
  - Cuña decorativa: `linear-gradient(135deg, #3BA6FF, #1F5BFF, #3B3FE0)`

### Estados semánticos (solo para significado, nunca decoración)
- **Emerald/Ingreso/Ahorro/Mejor precio**: `#10B981` / `rgba(16,185,129,0.16)` soft
- **Amber/Aviso 80%/Por revisar**: `#F59E0B` / `rgba(245,158,11,0.16)` soft
- **Danger/Excedido 100%/Alerta crítica**: `#EF4444` / `rgba(239,68,68,0.18)` soft

### Modo Claro (variante `data-theme="light"` o `prefers-color-scheme: light`)
- Canvas: `#E9EEF7` → `#F4F7FC`
- Superficie: `#F5F8FE` / `#DCE4F2`
- Texto primario: `#0F172A`
- Azul acento: `#1449C4`
- Cristales: blancos semi-transparentes

---

## Tipografía

- **Fuente**: Plus Jakarta Sans (400, 600, 700) - `font-display: swap`
- **Jerarquía**:
  - Hero: `clamp(1.75rem, 5vw, 2.35rem)` / 700 / -0.03em
  - Título: `1.375rem` / 700
  - Base: `1rem` / 400
  - Numerales: `tabular-nums` + `font-variant-numeric: tabular-nums`
  - Etiquetas: `0.75rem` / 600 / uppercase / 0.04em letter-spacing

---

## Espaciado y radios

- **Espaciado**: escala 4px (`--space-1`=4px ... `--space-8`=32px)
- **Radios generosos** (mobile-first):
  - Controles: 14px (`--radius-control`)
  - Mosaicos: 18px (`--radius-tile`)
  - Tarjetas: 24px (`--radius-card`)
  - Sheets/hero: 28-32px (`--radius-hero`, `--radius-sheet`)
  - Píldoras: 9999px (`--radius-pill`)

---

## Efectos de cristal (Liquid Glass)

- **Blur**: `--glass-blur: 18px` + `saturate(155%)`
- **Máximo 3 capas** con `backdrop-filter` simultáneas en móvil (GPU budget)
- **Fallback sólido**: `@supports not (backdrop-filter: blur(1px))` → `--glass-solid-fallback`
- **Bordes especulares**: luz arriba (`rgba(255,255,255,0.22)`), sombra abajo
- **Scrim de contraste**: `--glass-scrim` garantiza WCAG AA sobre fondos translúcidos

---

## Relieve Soft UI (Neumorfismo oscuro)

- **Luz**: arriba-izquierda (`-3px -3px 8px rgba(255,255,255,0.045)`)
- **Sombra**: abajo-derecha (`6px 8px 18px rgba(5,8,16,0.62)`)
- **Inset**: `inset 1px 1px 0 rgba(255,255,255,0.09)`
- **Variantes**:
  - `.soft-raised` / `.glass-surface` → elevado
  - `.soft-inset` / `.glass-subsurface` → hundido (inputs, tabs)
  - `.shadow-protruding` → elementos salientes (fotos, FAB)
  - `.shadow-cta-glow` → botones primarios (glow azul)

---

## Componentes clave

| Componente | Clase base | Variante activa | Notas |
|------------|------------|-----------------|-------|
| Botón primario | `.btn-primary` | degradado CTA + glow | `--shadow-cta-glow` |
| Botón secundario | `.btn-ghost` | Soft UI elevado | `--shadow-soft-raised` |
| Mosaico categoría | `.cat-pill`, `.cat-tile` | `.is-active` → degradado azul | relieve |
| Dock inferior | `.glass-dock` | `.dock-indicator` animado | fixed, safe-area |
| FAB central | `.fab-main` | degradado CTA + pulse | `translateY(-12px)` |
| Radial menu | `.fab-radial` | `.is-open` → scale + fade | cristal 22px blur |
| Bottom sheet | `.glass-sheet` | handle drag | max 90dvh |
| Input/Select | `.field-input` | `.field-needs-review` → amber | hundido (inset) |
| Tabs segmentadas | `.segmented-tabs` | `.is-active` → CTA | hundidas |
| Tarjeta gasto | `.expense-row` | Soft UI elevado | clickable |
| Anillo presupuesto | `.budget-ring-fill` | warn/danger → color estado | stroke-dashoffset |
| Badge estado | `.badge-*` | emerald/amber/danger | nunca solo color |

---

## Accesibilidad (WCAG 2.2 AA)

- **Contraste**: Todos los textos ≥ 4.5:1 (ver tokens: `--text-primary` vs `--bg-canvas`, `--text-secondary` vs superficies)
- **Foco visible**: `:focus-visible { box-shadow: var(--focus-ring) }` (anillo azul 3px)
- **Objetivos táctiles**: `min-height: 44px` (`--touch-target-min`) en todo interactivo
- **Indicadores no solo color**: Badges incluyen icono + texto; estados usan color + patrón + label
- **Reducción de movimiento**: `@media (prefers-reduced-motion: reduce)` → duraciones 1ms, sin animaciones
- **Escalado de texto**: `rem`/`clamp`, viewport fit cover, safe-area insets

---

## Actualización Sistema de Diseño v2

- **Liquid Glass y Blur controlado**: `--glass-blur: 16px` con máximo **3 capas simultáneas** con `backdrop-filter` en móvil; secciones secundarias usan `.soft-surface` sin blur (`body.has-modal-open` suspende el blur de fondo cuando hay sheet o FAB abierto) y fallback `@supports` sólido.
- **Fondo atmosférico y Cuñas**: `body` usa fondo transparente para dejar visible `.ambient-backdrop` (`z-index: 0`) con cuñas diagonales azul eléctrico y deriva GPU-safe (`transform`) pausada en `document.hidden` (`is-tab-hidden`).
- **Componentes v2**: tarjetas hero `.wedge-card`, mosaicos de categorías `.cat-tile-grid`, productos salientes en Mercado `.product-thumb-protruding`, tirilla flotante en preview del escáner `.floating-receipt-img`, y botones diferenciados `.btn-sm` (texto compacto) y `.stepper-btn` (`+/-`).

---

## Motion (v2)

- **Curvas y duraciones**: tokens `--dur-instant`, `--dur-fast`, `--dur-base`, `--dur-slow` y curvas `linear()` tipo spring en `tokens.css` (solo animando `transform`/`opacity`).
- **Coreografía**: View Transitions entre vistas, entrada escalonada (`40 ms`), `IntersectionObserver` para gráficas, indicador deslizante del dock, física de bottom sheets, swipe con "Deshacer" y check SVG animado al guardar.
- **Respeto `prefers-reduced-motion`**: desactiva deriva, count-up y parallax dejando transiciones instantáneas o fades breves.

---

## Z-index y Capas

- `.ambient-backdrop` en `z-index: 0` bajo el contenido principal, dock flotante, radial del FAB, bottom sheets y `.toast-container` (en vista auth `.toast-container` anclada arriba para no tapar `#btn-google-login`).

---

## CSP Compliance

- **Sin estilos inline**: Todo en `.css` cargado via `<link>` (estilos dinámicos solo por clases o `element.style.setProperty`)
- **Sin scripts inline**: Todo en `.js` cargado via `<script type="module">` o `defer`
- **Fuentes**: `font-src 'self' data:` (Plus Jakarta Sans woff2 locales)
- **Imágenes**: `img-src 'self' data: blob: https://exitocol.vtexassets.com https://jumbocolombiaio.vtexassets.com https://olimpica.vtexassets.com`
- **Conectividad**: `connect-src 'self' https://<supabase>.supabase.co https://generativelanguage.googleapis.com`

---

## Checklist de aplicación a pantallas (v2)

- [x] `index.html` carga `tokens.css` → `glass.css` → `components.css` (orden)
- [x] `styleguide.html` carga `tokens.css` → `styleguide.css` (`.sg-logo-tile` con `flex-shrink: 0`)
- [x] Modo claro completo (`data-theme="light"` en `<html>`) y responsive 320 px a >= 768 px
- [x] `prefers-reduced-motion` y pausa en pestaña oculta (`is-tab-hidden`)
- [x] Objetivos táctiles >= 44 px verificados en 320 px, 390 px y 1024 px
- [x] Máx 3 `backdrop-filter` simultáneos en móvil
- [x] Service Worker `CACHE_VERSION` actualizado (`korafin-shell-v6`, `chart.umd.min.js` en cache runtime bajo demanda)
- [x] Evaluacion visual y de rendimiento documentada en [`AUDITORIA_DISENO.md`](AUDITORIA_DISENO.md)
