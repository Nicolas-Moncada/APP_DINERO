/* Service Worker de KoraFin v6: precachea shell estatico versionado (sin Chart.js para no frenar LCP).
 * NUNCA cachea respuestas /api/*, tokens ni URLs firmadas de comprobantes. */

const CACHE_VERSION = "korafin-shell-v7";
const RUNTIME_CACHE = "korafin-runtime-v7";
const SHELL_ASSETS = [
  "/",
  "/manifest.webmanifest",
  "/static/css/tokens.css",
  "/static/css/glass.css",
  "/static/css/components.css",
  "/static/assets/grain.svg",
  "/static/assets/welcome-hero.svg",
  "/static/assets/empty-expenses.svg",
  "/static/assets/empty-market.svg",
  "/static/assets/canasta-demo.svg",
  "/static/icons/icon-192.png",
  "/static/icons/icon-512.png",
  "/static/vendor/lucide-sprite.svg",
  "/static/vendor/purify.min.js",
  "/static/vendor/supabase.min.js",
  "/static/vendor/fonts/plus-jakarta-sans-latin-400.woff2",
  "/static/vendor/fonts/plus-jakarta-sans-latin-600.woff2",
  "/static/vendor/fonts/plus-jakarta-sans-latin-700.woff2",
  "/static/vendor/fonts/inter-latin-400.woff2",
  "/static/vendor/fonts/inter-latin-500.woff2",
  "/static/vendor/fonts/inter-latin-600.woff2",
  "/static/vendor/fonts/inter-latin-700.woff2",
  "/static/js/dom.js",
  "/static/js/auth.js",
  "/static/js/sheets.js",
  "/static/js/scanner.js",
  "/static/js/mercado.js",
  "/static/js/dashboard.js",
  "/static/js/app.js"
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE_VERSION).then((cache) => cache.addAll(SHELL_ASSETS))
  );
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(
        keys
          .filter((key) => key !== CACHE_VERSION && key !== RUNTIME_CACHE)
          .map((oldKey) => caches.delete(oldKey))
      )
    )
  );
  self.clients.claim();
});

self.addEventListener("message", (event) => {
  if (event.data && event.data.type === "CLEAR_PRIVATE_STATE") {
    event.waitUntil(
      caches.keys().then((keys) =>
        Promise.all(
          keys
            .filter((key) => key !== CACHE_VERSION)
            .map((key) => caches.delete(key))
        )
      )
    );
  }
});

self.addEventListener("fetch", (event) => {
  const { request } = event;
  if (request.method !== "GET") {
    return;
  }

  const url = new URL(request.url);
  // Jamas cachear APIs, Supabase ni URLs firmadas
  if (
    url.origin !== self.location.origin ||
    url.pathname.startsWith("/api/") ||
    url.searchParams.has("token")
  ) {
    return;
  }

  const isShellResource =
    url.pathname === "/" ||
    url.pathname === "/manifest.webmanifest" ||
    url.pathname.startsWith("/static/");

  if (!isShellResource) {
    return;
  }

  event.respondWith(
    caches.match(request).then((cached) => {
      if (cached) {
        return cached;
      }
      const targetCache = url.pathname === "/static/vendor/chart.umd.min.js" ? RUNTIME_CACHE : CACHE_VERSION;
      return fetch(request).then((networkResponse) => {
        if (networkResponse && networkResponse.ok) {
          const clone = networkResponse.clone();
          caches.open(targetCache).then((cache) => cache.put(request, clone));
        }
        return networkResponse;
      });
    })
  );
});
