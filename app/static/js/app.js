/* Aplicacion principal PWA de KoraFin v2: Onboarding, Auth, Dock, Animaciones y Limpieza Privada. */

import { AuthController } from "./auth.js";
import { DashboardController } from "./dashboard.js";
import { clearEl, el, formatCOP, formatDateCO, generateIdempotencyKey, svgIcon } from "./dom.js";
import { MercadoViewController } from "./mercado.js";
import { openScannerFlow } from "./scanner.js";
import { BottomSheetManager } from "./sheets.js";

const THEME_ORDER = ["auto", "light", "dark"];
const THEME_ICONS = { auto: "laptop", light: "sun", dark: "moon" };
const ONBOARDING_STEPS = [
  {
    title: "1. Control inmediato en COP",
    desc: "Visualiza tu disponible real del mes, gastos hormiga y alertas al 80% antes de pasarte.",
  },
  {
    title: "2. Escaner IA con tirilla flotante",
    desc: "Digitaliza tirillas o pantallazos Nequi sin guardar pines, ni claves ni GPS.",
  },
  {
    title: "3. Lista inteligente de mercado",
    desc: "Compara entre tus compras previas y tiendas online para elegir siempre el mejor precio.",
  },
];

const state = {
  profile: null,
  categories: [],
  expenses: [],
  selectedCategoryId: null,
  activeTab: "inicio",
  privateMode: false,
  onboardingStep: 0,
  theme: localStorage.getItem("korafin_theme") || "auto",
  deferredInstallPrompt: null,
};

const sheets = new BottomSheetManager();
let auth = null;
let mercadoCtrl = null;
let dashboardCtrl = null;

function buildAnimatedCheckSvg() {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("class", "success-check-svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  const path = document.createElementNS(ns, "path");
  path.setAttribute("class", "success-check-path");
  path.setAttribute("d", "M4.5 12.5l5 5L19.5 7");
  svg.appendChild(path);
  return svg;
}

function showToast(message, { success = false } = {}) {
  const container = document.getElementById("toast-container");
  clearEl(container);
  const lead = success
    ? el("span", { class: "success-check-pill" }, [buildAnimatedCheckSvg(), el("span", { text: message })])
    : el("span", { text: message });

  const pill = el("div", { class: "toast-pill" }, [
    lead,
    el(
      "button",
      {
        type: "button",
        class: "icon-btn",
        "aria-label": "Cerrar aviso",
        onClick: () => clearEl(container),
      },
      [svgIcon("x", "icon-sm")]
    ),
  ]);
  container.appendChild(pill);
  setTimeout(() => {
    if (container.firstChild === pill) {
      clearEl(container);
    }
  }, 4200);
}

function hapticTap() {
  if (navigator.vibrate) {
    navigator.vibrate(10);
  }
}

function applyTheme(theme) {
  state.theme = THEME_ORDER.includes(theme) ? theme : "auto";
  localStorage.setItem("korafin_theme", state.theme);
  document.documentElement.dataset.theme = state.theme;
  const useEl = document.getElementById("icon-theme-use");
  if (useEl) {
    useEl.setAttribute("href", `/static/vendor/lucide-sprite.svg#icon-${THEME_ICONS[state.theme]}`);
  }
}

function applyPrivacyMode(enabled) {
  state.privateMode = Boolean(enabled);
  const useEl = document.getElementById("icon-privacy-use");
  if (useEl) {
    useEl.setAttribute("href", `/static/vendor/lucide-sprite.svg#icon-${state.privateMode ? "eye-off" : "eye"}`);
  }
  document.querySelectorAll(".tabular-nums").forEach((node) => {
    node.classList.toggle("private-blur", state.privateMode);
  });
}

function addBanner({ id, variant, icon, text, actionLabel, onAction }) {
  const stack = document.getElementById("banner-stack");
  const existing = document.getElementById(id);
  if (existing) {
    existing.remove();
  }
  const lead = el("div", { class: "status-banner-lead" }, [
    svgIcon(icon, "icon-sm"),
    el("span", { text }),
  ]);
  const children = [lead];
  if (actionLabel && onAction) {
    children.push(
      el("button", { type: "button", class: "btn btn-ghost btn-sm", onClick: onAction }, [
        el("span", { text: actionLabel }),
      ])
    );
  }
  stack.appendChild(el("div", { id, class: `status-banner status-banner--${variant}` }, children));
}

function removeBanner(id) {
  const existing = document.getElementById(id);
  if (existing) {
    existing.remove();
  }
}

async function apiFetch(path, options = {}) {
  const coldTimer = setTimeout(() => {
    addBanner({
      id: "banner-cold-start",
      variant: "info",
      icon: "refresh-cw",
      text: "Despertando servidor en la nube (~30-60s en capa gratuita)...",
    });
  }, 2600);

  try {
    const headers = {
      ...(auth ? auth.getAuthHeaders() : {}),
      ...(options.headers || {}),
    };
    const resp = await fetch(path, { ...options, headers });
    if (resp.status === 401 && auth && !auth.config?.demo_mode) {
      let code = "";
      let message = "Tu sesion expiro. Vuelve a iniciar sesion.";
      try {
        const errJson = await resp.clone().json();
        code = errJson?.error?.code || "";
        message = errJson?.error?.message || message;
      } catch {
        // Ignorar
      }
      if (code === "reauth_required") {
        await auth.signOutLocal("Por seguridad, inicia sesion nuevamente para completar esta accion.");
      } else {
        await auth.signOutLocal(message);
      }
      throw new Error(message);
    }
    if (!resp.ok) {
      let detail = "Error al procesar la solicitud.";
      try {
        const errJson = await resp.json();
        detail = errJson?.error?.message || detail;
      } catch {
        // Ignorar cuerpos no JSON
      }
      throw new Error(detail);
    }
    if (resp.status === 204) {
      return null;
    }
    return await resp.json();
  } finally {
    clearTimeout(coldTimer);
    removeBanner("banner-cold-start");
  }
}

function renderCategoriesCarousel() {
  const container = document.getElementById("category-carousel");
  clearEl(container);

  const allPill = el(
    "button",
    {
      type: "button",
      class: `cat-pill ${state.selectedCategoryId === null ? "is-active" : ""}`,
      onClick: () => {
        hapticTap();
        state.selectedCategoryId = null;
        renderCategoriesCarousel();
        loadExpenses();
      },
    },
    [el("span", { text: "Todas" })]
  );
  container.appendChild(allPill);

  state.categories.forEach((cat) => {
    const pill = el(
      "button",
      {
        type: "button",
        class: `cat-pill ${state.selectedCategoryId === cat.id ? "is-active" : ""}`,
        onClick: () => {
          hapticTap();
          state.selectedCategoryId = cat.id;
          renderCategoriesCarousel();
          loadExpenses();
        },
      },
      [
        el("span", { class: "cat-dot" }),
        svgIcon(cat.icono || "tag", "icon-sm"),
        el("span", { text: cat.nombre }),
      ]
    );
    pill.firstChild.style.backgroundColor = cat.color_hex || "#3BA6FF";
    container.appendChild(pill);
  });
}

function renderExpensesSkeleton() {
  const container = document.getElementById("expenses-container");
  clearEl(container);
  for (let i = 0; i < 3; i += 1) {
    container.appendChild(el("div", { class: "skeleton" }));
  }
}

function isSafeSignedUrl(url) {
  return typeof url === "string" && (url.startsWith("https://") || url.startsWith("/api/v1/escaner/demo-archivo/"));
}

function openExpenseDetailSheet(gasto) {
  const cat = state.categories.find((c) => c.id === gasto.categoria_id);
  const content = el("div", { class: "form-grid" }, [
    el("div", { class: "soft-raised section-card" }, [
      el("div", { class: "expense-merchant", text: gasto.comercio }),
      el("div", { class: "hero-amount tabular-nums", text: formatCOP(gasto.monto_total) }),
      el("div", {
        class: "expense-sub",
        text: `${formatDateCO(gasto.fecha)} · ${gasto.metodo_pago.toUpperCase()}${
          gasto.ultimos_4_digitos ? ` ***${gasto.ultimos_4_digitos}` : ""
        }`,
      }),
      el("div", { class: "expense-sub", text: `Categoria: ${cat ? cat.nombre : "Sin categoria"}` }),
      gasto.descripcion ? el("p", { class: "brand-subtitle", text: gasto.descripcion }) : null,
    ]),
  ]);

  if (gasto.tiene_comprobante) {
    const imgHolder = el("div", { class: "form-grid" });
    const viewBtn = el(
      "button",
      {
        type: "button",
        class: "btn btn-primary btn-block",
        onClick: async () => {
          viewBtn.disabled = true;
          clearEl(imgHolder);
          try {
            const resp = await apiFetch(`/api/v1/escaner/comprobantes/${gasto.id}/url`);
            if (!isSafeSignedUrl(resp.signed_url)) {
              throw new Error("URL de comprobante no confiable.");
            }
            imgHolder.appendChild(
              el("img", {
                src: resp.signed_url,
                alt: `Comprobante de ${gasto.comercio}`,
                class: "receipt-image-preview",
                referrerpolicy: "no-referrer",
              })
            );
            imgHolder.appendChild(
              el("span", {
                class: "brand-subtitle",
                text: `Enlace temporal valido por ${resp.expires_in} s.`,
              })
            );
          } catch (err) {
            showToast(err.message || "No fue posible cargar el comprobante.");
          } finally {
            viewBtn.disabled = false;
          }
        },
      },
      [svgIcon("file-text", "icon-sm"), el("span", { text: "Ver comprobante (enlace seguro)" })]
    );
    content.appendChild(viewBtn);
    content.appendChild(imgHolder);
  }

  content.appendChild(
    el(
      "button",
      {
        type: "button",
        class: "btn btn-danger btn-block",
        onClick: async () => {
          sheets.close();
          scheduleUndoDelete(gasto);
        },
      },
      [svgIcon("trash-2", "icon-sm"), el("span", { text: "Eliminar movimiento" })]
    )
  );

  sheets.open({ title: "Detalle de movimiento", content });
}

function scheduleUndoDelete(gasto) {
  const previousExpenses = [...state.expenses];
  state.expenses = state.expenses.filter((item) => item.id !== gasto.id);
  renderExpenses();

  let undone = false;
  const timerId = setTimeout(async () => {
    if (undone) {
      return;
    }
    try {
      const headers = auth ? auth.getAuthHeaders() : {};
      const resp = await fetch(`/api/v1/gastos/${gasto.id}`, {
        method: "DELETE",
        headers,
      });
      if (!resp.ok && resp.status !== 404) {
        state.expenses = previousExpenses;
        renderExpenses();
        showToast("No fue posible eliminar el movimiento.");
      }
    } catch {
      state.expenses = previousExpenses;
      renderExpenses();
      showToast("Error de red al eliminar el movimiento.");
    }
  }, 4500);

  const container = document.getElementById("toast-container");
  clearEl(container);
  const pill = el("div", { class: "toast-pill" }, [
    el("span", { text: `Eliminado: ${gasto.comercio}` }),
    el(
      "button",
      {
        type: "button",
        class: "btn btn-ghost btn-sm",
        text: "Deshacer",
        onClick: () => {
          undone = true;
          clearTimeout(timerId);
          state.expenses = previousExpenses;
          renderExpenses();
          clearEl(container);
        },
      }
    ),
  ]);
  container.appendChild(pill);
}

function renderExpenses() {
  const container = document.getElementById("expenses-container");
  clearEl(container);

  if (!state.expenses.length) {
    container.appendChild(
      el("div", { class: "state-box" }, [
        el("img", { src: "/static/assets/empty-expenses.svg", alt: "", class: "empty-illustration", "aria-hidden": "true" }),
        el("strong", { text: "Aun no hay gastos en este filtro" }),
        el("p", { class: "brand-subtitle", text: "Usa el boton + para escanear una factura, subir Nequi o anotar un gasto rapido." }),
        el(
          "button",
          {
            type: "button",
            class: "btn btn-primary",
            onClick: () => openQuickExpenseSheet(),
          },
          [svgIcon("plus", "icon-sm"), el("span", { text: "Registrar gasto" })]
        ),
      ])
    );
    applyPrivacyMode(state.privateMode);
    return;
  }

  const catMap = new Map(state.categories.map((c) => [c.id, c]));
  state.expenses.forEach((gasto, idx) => {
    const cat = catMap.get(gasto.categoria_id);
    const subParts = [formatDateCO(gasto.fecha), gasto.metodo_pago.toUpperCase()];
    if (gasto.ultimos_4_digitos) {
      subParts.push(`***${gasto.ultimos_4_digitos}`);
    }

    const row = el(
      "div",
      {
        class: "expense-row stagger-item",
        tabindex: "0",
        role: "button",
        onClick: () => openExpenseDetailSheet(gasto),
        onKeydown: (e) => {
          if (e.key === "Enter" || e.key === " ") {
            e.preventDefault();
            openExpenseDetailSheet(gasto);
          }
        },
      },
      [
        el("div", { class: "expense-left" }, [
          el("div", { class: "expense-icon-badge" }, [svgIcon(cat ? cat.icono : "receipt")]),
          el("div", { class: "expense-meta" }, [
            el("div", { class: "expense-merchant", text: gasto.comercio }),
            el("div", { class: "expense-sub" }, [
              el("span", { text: subParts.join(" · ") }),
              gasto.tiene_comprobante ? svgIcon("file-text", "icon-sm") : null,
              gasto.requiere_revision
                ? el("span", { class: "badge-warn" }, [
                    svgIcon("alert-triangle", "icon-sm"),
                    el("span", { text: "Revisar" }),
                  ])
                : null,
            ]),
          ]),
        ]),
        el("div", { class: "expense-right" }, [
          el("div", { class: "expense-amount tabular-nums", text: formatCOP(gasto.monto_total) }),
          el("div", { class: "expense-sub", text: cat ? cat.nombre : "Sin categoria" }),
        ]),
      ]
    );
    row.style.setProperty("--stagger-i", String(Math.min(idx, 8)));

    let swipeX = null;
    row.addEventListener("touchstart", (e) => {
      if (e.touches.length === 1) {
        swipeX = e.touches[0].clientX;
        row.style.willChange = "transform";
      }
    }, { passive: true });
    row.addEventListener("touchmove", (e) => {
      if (swipeX === null) {
        return;
      }
      const dx = e.touches[0].clientX - swipeX;
      if (dx < -12) {
        row.style.transform = `translate3d(${Math.max(-96, dx)}px, 0, 0)`;
      }
    }, { passive: true });
    row.addEventListener("touchend", (e) => {
      if (swipeX === null) {
        return;
      }
      const dx = (e.changedTouches[0]?.clientX ?? swipeX) - swipeX;
      swipeX = null;
      row.style.transform = "";
      row.style.willChange = "auto";
      if (dx < -78) {
        hapticTap();
        scheduleUndoDelete(gasto);
      }
    });

    container.appendChild(row);
  });

  applyPrivacyMode(state.privateMode);
}

async function loadExpenses() {
  renderExpensesSkeleton();
  try {
    const params = new URLSearchParams({ limit: "25", offset: "0" });
    if (state.selectedCategoryId) {
      params.set("categoria_id", state.selectedCategoryId);
    }
    const data = await apiFetch(`/api/v1/gastos?${params.toString()}`);
    state.expenses = data.items || [];
    renderExpenses();
    if (dashboardCtrl) {
      await dashboardCtrl.load({ renderAnalytics: state.activeTab === "categorias" });
    }
  } catch (err) {
    const container = document.getElementById("expenses-container");
    clearEl(container);
    container.appendChild(
      el("div", { class: "state-box" }, [
        svgIcon("alert-triangle", "icon-lg"),
        el("p", { class: "brand-subtitle", text: err.message || "Error al cargar gastos." }),
        el(
          "button",
          { type: "button", class: "btn btn-ghost btn-sm", onClick: () => loadExpenses() },
          [svgIcon("refresh-cw", "icon-sm"), el("span", { text: "Reintentar" })]
        ),
      ])
    );
  }
}

function openQuickExpenseSheet() {
  const comercioIn = el("input", { type: "text", class: "field-input", required: true, maxlength: 160, placeholder: "Ej. Tiendas D1" });
  const montoIn = el("input", { type: "number", class: "field-input tabular-nums", required: true, min: "0", step: "1", placeholder: "15000" });
  const metodoSel = el("select", { class: "field-select" }, [
    el("option", { value: "nequi", text: "Nequi" }),
    el("option", { value: "efectivo", text: "Efectivo" }),
    el("option", { value: "tarjeta", text: "Tarjeta" }),
    el("option", { value: "otro", text: "Otro" }),
  ]);
  const catSel = el("select", { class: "field-select" }, [
    el("option", { value: "", text: "Sin categoria" }),
    ...state.categories.map((c) => el("option", { value: c.id, text: c.nombre })),
  ]);
  const descIn = el("input", { type: "text", class: "field-input", maxlength: 500, placeholder: "Nota opcional" });
  const submitBtn = el("button", { type: "submit", class: "btn btn-primary btn-block" }, [
    svgIcon("check-circle-2", "icon-sm"),
    el("span", { text: "Guardar gasto rapido" }),
  ]);

  const form = el(
    "form",
    {
      class: "form-grid",
      onSubmit: async (evt) => {
        evt.preventDefault();
        submitBtn.disabled = true;
        try {
          await apiFetch("/api/v1/gastos", {
            method: "POST",
            headers: {
              "Content-Type": "application/json",
              "Idempotency-Key": generateIdempotencyKey(),
            },
            body: JSON.stringify({
              comercio: comercioIn.value.trim(),
              monto_total: Number(montoIn.value),
              metodo_pago: metodoSel.value,
              categoria_id: catSel.value || null,
              descripcion: descIn.value.trim(),
              fuente: "manual",
            }),
          });
          sheets.close();
          await loadExpenses();
          showToast("Gasto registrado.", { success: true });
        } catch (err) {
          showToast(err.message || "No fue posible registrar el gasto.");
        } finally {
          submitBtn.disabled = false;
        }
      },
    },
    [
      el("div", { class: "field-group" }, [el("label", { class: "field-label", text: "Comercio" }), comercioIn]),
      el("div", { class: "field-row-2" }, [
        el("div", { class: "field-group" }, [el("label", { class: "field-label", text: "Monto (COP)" }), montoIn]),
        el("div", { class: "field-group" }, [el("label", { class: "field-label", text: "Metodo" }), metodoSel]),
      ]),
      el("div", { class: "field-group" }, [el("label", { class: "field-label", text: "Categoria" }), catSel]),
      el("div", { class: "field-group" }, [el("label", { class: "field-label", text: "Descripcion" }), descIn]),
      submitBtn,
    ]
  );

  sheets.open({ title: "Gasto rapido (COP)", content: form });
}

function updateDockIndicator() {
  const activeBtn = document.querySelector(".dock-tab.is-active");
  const indicator = document.getElementById("dock-indicator");
  if (!activeBtn || !indicator || activeBtn.offsetWidth === 0) {
    return;
  }
  indicator.style.willChange = "transform, width";
  indicator.style.width = `${activeBtn.offsetWidth}px`;
  indicator.style.transform = `translate3d(${activeBtn.offsetLeft - 6}px, 0, 0)`;
  setTimeout(() => {
    indicator.style.willChange = "auto";
  }, 300);
}

function switchTab(tabName) {
  const applySwitch = () => {
    state.activeTab = tabName;
    ["inicio", "mercado", "categorias", "cuenta"].forEach((name) => {
      document.getElementById(`tab-${name}`).classList.toggle("hidden", name !== tabName);
    });
    document.querySelectorAll(".dock-tab").forEach((btn) => {
      btn.classList.toggle("is-active", btn.dataset.tab === tabName);
    });
    updateDockIndicator();
    if (tabName === "mercado" && mercadoCtrl) {
      mercadoCtrl.load();
    } else if (tabName === "categorias" && dashboardCtrl) {
      dashboardCtrl.load({ renderAnalytics: true });
    }
  };

  if (document.startViewTransition && !globalThis.matchMedia("(prefers-reduced-motion: reduce)").matches) {
    document.startViewTransition(applySwitch);
  } else {
    applySwitch();
  }
}

function toggleFabRadial(forceState) {
  const btn = document.getElementById("btn-fab");
  const menu = document.getElementById("fab-radial");
  const backdrop = document.getElementById("fab-backdrop");
  const nextOpen = typeof forceState === "boolean" ? forceState : menu.classList.contains("hidden");
  menu.classList.toggle("hidden", !nextOpen);
  if (backdrop) {
    backdrop.classList.toggle("hidden", !nextOpen);
  }
  document.body.classList.toggle("has-modal-open", nextOpen);
  requestAnimationFrame(() => {
    menu.classList.toggle("is-open", nextOpen);
  });
  btn.setAttribute("aria-expanded", String(nextOpen));
}

function setupPullToRefresh() {
  const ptr = document.getElementById("ptr-indicator");
  const target = document.getElementById("view-authenticated");
  let startY = null;
  let pulled = 0;

  target.addEventListener("touchstart", (e) => {
    if (globalThis.scrollY <= 2 && e.touches.length === 1) {
      startY = e.touches[0].clientY;
    }
  }, { passive: true });

  target.addEventListener("touchmove", (e) => {
    if (startY === null) {
      return;
    }
    pulled = Math.max(0, e.touches[0].clientY - startY);
    if (pulled > 32) {
      ptr.textContent = pulled > 85 ? "Suelta para actualizar" : "Desliza hacia abajo...";
    }
  }, { passive: true });

  target.addEventListener("touchend", () => {
    if (startY !== null && pulled > 85) {
      loadExpenses();
    }
    startY = null;
    pulled = 0;
    ptr.textContent = "";
  });
}

function setupOnboardingCarousel() {
  const renderStep = (stepIdx) => {
    state.onboardingStep = (stepIdx + ONBOARDING_STEPS.length) % ONBOARDING_STEPS.length;
    const step = ONBOARDING_STEPS[state.onboardingStep];
    document.getElementById("onboarding-title").textContent = step.title;
    document.getElementById("onboarding-desc").textContent = step.desc;
    document.querySelectorAll(".onboarding-dot").forEach((dot, idx) => {
      dot.classList.toggle("is-active", idx === state.onboardingStep);
    });
    document.getElementById("btn-onboarding-next").textContent =
      state.onboardingStep === ONBOARDING_STEPS.length - 1 ? "Aceptar abajo" : "Siguiente";
  };

  document.querySelectorAll(".onboarding-dot").forEach((dot) => {
    dot.addEventListener("click", () => renderStep(Number(dot.dataset.step || 0)));
  });

  document.getElementById("btn-onboarding-next").addEventListener("click", () => {
    if (state.onboardingStep < ONBOARDING_STEPS.length - 1) {
      renderStep(state.onboardingStep + 1);
    } else {
      const chk = document.getElementById("chk-habeas-data");
      chk.focus();
      chk.scrollIntoView({ behavior: "smooth", block: "center" });
    }
  });
}

async function enterAuthenticatedShell() {
  document.body.classList.remove("is-auth-view");
  document.getElementById("view-auth").classList.add("hidden");
  document.getElementById("view-authenticated").classList.remove("hidden");
  document.getElementById("dock-nav").classList.remove("hidden");

  const profile = await apiFetch("/api/v1/auth/me");
  state.profile = profile;
  state.categories = profile.categorias || [];

  document.getElementById("account-email").textContent = profile.email || "Usuario verificado";
  document.getElementById("account-policy").textContent = `Cierre por inactividad: ${auth.config.inactivity_timeout_minutes} min · Zona: ${profile.zona_horaria}`;
  if (profile.is_demo) {
    addBanner({
      id: "banner-demo",
      variant: "info",
      icon: "sparkles",
      text: "Modo Demo Local activo (solo desarrollo).",
    });
  }

  renderCategoriesCarousel();
  requestAnimationFrame(updateDockIndicator);

  dashboardCtrl = new DashboardController({
    heroSlot: document.getElementById("dashboard-hero-slot"),
    analyticsSlot: document.getElementById("tab-categorias"),
    sheets,
    apiFetch,
    getAuthHeaders: () => (auth ? auth.getAuthHeaders() : {}),
    onCategoriesChanged: async () => {
      const refreshed = await apiFetch("/api/v1/auth/me");
      state.categories = refreshed.categorias || [];
      renderCategoriesCarousel();
    },
    onToast: showToast,
    onSyncPrivacy: () => applyPrivacyMode(state.privateMode),
  });
  mercadoCtrl = new MercadoViewController({
    container: document.getElementById("tab-mercado"),
    sheets,
    apiFetch,
    onToast: showToast,
    onSyncPrivacy: () => applyPrivacyMode(state.privateMode),
  });
  await loadExpenses();

  const accion = new URLSearchParams(globalThis.location.search).get("accion");
  if (accion === "escaner") {
    openScannerFlow({
      tipoEscaneo: "factura",
      categories: state.categories,
      sheets,
      apiFetch,
      onSaved: () => loadExpenses(),
      onToast: showToast,
    });
  } else if (accion === "gasto-rapido") {
    openQuickExpenseSheet();
  }
}

function purgeSensitiveClientState() {
  state.profile = null;
  state.categories = [];
  state.expenses = [];
  state.selectedCategoryId = null;

  if (dashboardCtrl) {
    dashboardCtrl.destroy();
    dashboardCtrl = null;
  }
  mercadoCtrl = null;
  clearEl(document.getElementById("expenses-container"));
  clearEl(document.getElementById("category-carousel"));
  clearEl(document.getElementById("dashboard-hero-slot"));
  clearEl(document.getElementById("tab-mercado"));
  clearEl(document.getElementById("tab-categorias"));
  document.getElementById("account-email").textContent = "-";
  removeBanner("banner-demo");
}

function showAuthView() {
  sheets.close();
  toggleFabRadial(false);
  purgeSensitiveClientState();
  document.body.classList.add("is-auth-view");
  document.getElementById("view-authenticated").classList.add("hidden");
  document.getElementById("dock-nav").classList.add("hidden");
  document.getElementById("view-auth").classList.remove("hidden");
}

async function bootstrap() {
  applyTheme(state.theme);
  setupOnboardingCarousel();

  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("/sw.js").catch(() => {});
  }

  // Pausar animaciones pesadas y proteger saldos cuando se oculta la pestana
  document.addEventListener("visibilitychange", () => {
    document.body.classList.toggle("is-tab-hidden", document.hidden);
    if (document.hidden && (!state.profile || state.profile.modo_privado_auto !== false)) {
      applyPrivacyMode(true);
    }
  });

  const syncNetworkBanner = () => {
    if (!navigator.onLine) {
      addBanner({
        id: "banner-offline",
        variant: "danger",
        icon: "wifi-off",
        text: "Sin conexion. Solo podras consultar el shell hasta recuperar red.",
      });
    } else {
      removeBanner("banner-offline");
    }
  };
  globalThis.addEventListener("online", syncNetworkBanner);
  globalThis.addEventListener("offline", syncNetworkBanner);
  syncNetworkBanner();

  globalThis.addEventListener("beforeinstallprompt", (evt) => {
    evt.preventDefault();
    state.deferredInstallPrompt = evt;
    addBanner({
      id: "banner-install",
      variant: "info",
      icon: "download",
      text: "Instala KoraFin en tu pantalla de inicio.",
      actionLabel: "Instalar",
      onAction: async () => {
        if (!state.deferredInstallPrompt) {
          return;
        }
        state.deferredInstallPrompt.prompt();
        await state.deferredInstallPrompt.userChoice;
        state.deferredInstallPrompt = null;
        removeBanner("banner-install");
      },
    });
  });

  document.getElementById("btn-theme").addEventListener("click", () => {
    const nextIdx = (THEME_ORDER.indexOf(state.theme) + 1) % THEME_ORDER.length;
    applyTheme(THEME_ORDER[nextIdx]);
    hapticTap();
  });

  document.getElementById("btn-privacy").addEventListener("click", () => {
    applyPrivacyMode(!state.privateMode);
    hapticTap();
  });

  document.getElementById("btn-refresh").addEventListener("click", () => loadExpenses());

  document.querySelectorAll(".dock-tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      hapticTap();
      toggleFabRadial(false);
      switchTab(btn.dataset.tab);
    });
  });

  document.getElementById("btn-fab").addEventListener("click", () => {
    hapticTap();
    toggleFabRadial();
  });
  document.getElementById("fab-backdrop").addEventListener("click", () => {
    toggleFabRadial(false);
  });

  document.querySelectorAll(".radial-item").forEach((item) => {
    item.addEventListener("click", () => {
      const action = item.dataset.action;
      toggleFabRadial(false);
      hapticTap();
      if (action === "scan-factura") {
        openScannerFlow({
          tipoEscaneo: "factura",
          categories: state.categories,
          sheets,
          apiFetch,
          onSaved: () => loadExpenses(),
          onToast: showToast,
        });
      } else if (action === "scan-nequi") {
        openScannerFlow({
          tipoEscaneo: "nequi",
          categories: state.categories,
          sheets,
          apiFetch,
          onSaved: () => loadExpenses(),
          onToast: showToast,
        });
      } else if (action === "quick-expense") {
        openQuickExpenseSheet();
      }
    });
  });

  document.getElementById("btn-logout-local").addEventListener("click", () => {
    auth.signOutLocal("Sesion cerrada.");
  });
  document.getElementById("btn-logout-all").addEventListener("click", () => {
    auth.signOutAllDevices(apiFetch);
  });
  document.getElementById("btn-export-excel").addEventListener("click", () => {
    if (dashboardCtrl) {
      dashboardCtrl.downloadExcel();
    }
  });
  document.getElementById("btn-export-json").addEventListener("click", async () => {
    try {
      const data = await apiFetch("/api/v1/privacidad/exportar-todo");
      const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "korafin-mis-datos.json";
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      showToast("Exportacion Habeas Data descargada.", { success: true });
    } catch (err) {
      showToast(err.message || "Error al exportar datos.");
    }
  });
  document.getElementById("btn-delete-account").addEventListener("click", () => {
    const confirmIn = el("input", {
      type: "text",
      class: "field-input",
      required: true,
      placeholder: "Escribe ELIMINAR",
    });
    const delBtn = el("button", { type: "submit", class: "btn btn-danger btn-block" }, [
      svgIcon("trash-2", "icon-sm"),
      el("span", { text: "Confirmar eliminacion definitiva" }),
    ]);
    const form = el(
      "form",
      {
        class: "form-grid",
        onSubmit: async (evt) => {
          evt.preventDefault();
          delBtn.disabled = true;
          try {
            await apiFetch("/api/v1/privacidad/cuenta", {
              method: "DELETE",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ confirmacion: confirmIn.value.trim() }),
            });
            sheets.close();
            await auth.signOutLocal("Cuenta y comprobantes eliminados permanentemente.");
          } catch (err) {
            showToast(err.message || "No se pudo eliminar la cuenta.");
          } finally {
            delBtn.disabled = false;
          }
        },
      },
      [
        el("p", {
          class: "brand-subtitle",
          text: "Esta accion elimina permanentemente tu perfil, gastos, listas y comprobantes (Ley 1581). Escribe ELIMINAR para continuar.",
        }),
        confirmIn,
        delBtn,
      ]
    );
    sheets.open({ title: "Eliminar cuenta", content: form });
  });

  setupPullToRefresh();
  globalThis.addEventListener("resize", updateDockIndicator);

  auth = new AuthController({
    onSessionExpired: showAuthView,
    onToast: showToast,
  });

  try {
    const publicConfig = await apiFetch("/api/v1/auth/config");
    document.getElementById("auth-mode-note").textContent =
      publicConfig.registration_mode === "allowlist"
        ? "Acceso beta restringido por lista autorizada (allowlist)."
        : "Registro abierto con cuenta Google.";

    document.getElementById("btn-google-login").addEventListener("click", async () => {
      const chk = document.getElementById("chk-habeas-data");
      if (!chk.checked) {
        showToast("Acepta primero el consentimiento de Habeas Data (Ley 1581).");
        return;
      }
      try {
        await auth.signInWithGoogle(enterAuthenticatedShell);
      } catch (err) {
        showToast(err.message || "No fue posible iniciar sesion con Google.");
      }
    });

    const sessionInfo = await auth.init(publicConfig);
    if (sessionInfo.authenticated) {
      await enterAuthenticatedShell();
    } else {
      showAuthView();
    }
  } catch (err) {
    showAuthView();
    showToast(err.message || "No fue posible inicializar la sesion.");
  }
}

document.addEventListener("DOMContentLoaded", bootstrap);
