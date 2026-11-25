/* Modulo D: Dashboard Glass Nivel 2, 2 mini-KPIs, Count-Up 550ms, Chart.js Dark Glasspad y Excel. */

import { applyCategoryTint, clearEl, el, formatCOP, svgIcon } from "./dom.js";

const ICON_OPTIONS = [
  "shopping-cart",
  "shopping-bag",
  "utensils",
  "coffee",
  "gamepad-2",
  "graduation-cap",
  "bus",
  "paw-print",
  "zap",
  "home",
  "smartphone",
  "arrow-up-right",
  "scan-line",
  "file-spreadsheet",
  "tag",
  "package",
  "sparkles",
  "receipt",
];

let chartLibPromise = null;

function ensureChartJsLoaded() {
  if (globalThis.Chart) {
    return Promise.resolve(globalThis.Chart);
  }
  if (!chartLibPromise) {
    chartLibPromise = new Promise((resolve, reject) => {
      const script = document.createElement("script");
      script.src = "/static/vendor/chart.umd.min.js";
      script.async = true;
      script.onload = () => resolve(globalThis.Chart);
      script.onerror = () => reject(new Error("No se pudo cargar Chart.js local."));
      document.head.appendChild(script);
    });
  }
  return chartLibPromise;
}

function animateCountUp(node, targetValue) {
  const reduced = globalThis.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const finalNum = Number(targetValue || 0);
  if (reduced || !Number.isFinite(finalNum) || finalNum <= 0) {
    node.textContent = formatCOP(finalNum);
    return;
  }
  const duration = 550;
  const start = performance.now();
  const frame = (now) => {
    const progress = Math.min(1, (now - start) / duration);
    const eased = 1 - Math.pow(1 - progress, 3);
    node.textContent = formatCOP(Math.round(finalNum * eased));
    if (progress < 1) {
      requestAnimationFrame(frame);
    } else {
      node.textContent = formatCOP(finalNum);
    }
  };
  requestAnimationFrame(frame);
}

function createGlassTooltipConfig() {
  return {
    backgroundColor: "rgba(15, 23, 42, 0.94)",
    titleColor: "#F8FAFC",
    bodyColor: "#94A3B8",
    borderColor: "rgba(59, 130, 246, 0.42)",
    borderWidth: 1,
    cornerRadius: 12,
    padding: 10,
  };
}

export class DashboardController {
  constructor({ heroSlot, analyticsSlot, sheets, apiFetch, getAuthHeaders, onCategoriesChanged, onToast, onSyncPrivacy }) {
    this.heroSlot = heroSlot;
    this.analyticsSlot = analyticsSlot;
    this.sheets = sheets;
    this.apiFetch = apiFetch;
    this.getAuthHeaders = getAuthHeaders || (() => ({}));
    this.onCategoriesChanged = onCategoriesChanged;
    this.onToast = onToast;
    this.onSyncPrivacy = onSyncPrivacy;
    this.summary = null;
    this.chartInstances = [];
    this.chartObservers = [];
    this.activePeriod = "mensual";
    this.selectedTileCategoryId = null;
  }

  destroy() {
    this._destroyCharts();
    this.summary = null;
    if (this.heroSlot) {
      clearEl(this.heroSlot);
    }
    if (this.analyticsSlot) {
      clearEl(this.analyticsSlot);
    }
  }

  _destroyCharts() {
    this.chartObservers.forEach((obs) => {
      try {
        obs.disconnect();
      } catch {
        // Ignorar
      }
    });
    this.chartObservers = [];
    this.chartInstances.forEach((ch) => {
      try {
        ch.destroy();
      } catch {
        // Ignorar destruccion previa
      }
    });
    this.chartInstances = [];
  }

  async load({ renderAnalytics = false } = {}) {
    try {
      const data = await this.apiFetch("/api/v1/dashboard/resumen");
      this.summary = data;
      this.renderHero();
      if (renderAnalytics) {
        await this.renderAnalytics();
      }
      if (this.onSyncPrivacy) {
        this.onSyncPrivacy();
      }
    } catch (err) {
      clearEl(this.heroSlot);
      this.heroSlot.appendChild(
        el("div", { class: "glass-surface section-card state-box" }, [
          svgIcon("alert-triangle", "icon-lg"),
          el("p", { class: "brand-subtitle", text: err.message || "Error al cargar dashboard." }),
          el(
            "button",
            { type: "button", class: "btn btn-ghost btn-sm", onClick: () => this.load({ renderAnalytics }) },
            [svgIcon("refresh-cw", "icon-sm"), el("span", { text: "Reintentar" })]
          ),
        ])
      );
    }
  }

  _observeChartReveal(canvasEl, renderFn) {
    if (typeof IntersectionObserver !== "function") {
      renderFn();
      return;
    }
    let rendered = false;
    const obs = new IntersectionObserver(
      (entries) => {
        if (!rendered && entries.some((e) => e.isIntersecting)) {
          rendered = true;
          obs.disconnect();
          renderFn();
        }
      },
      { threshold: 0.08 }
    );
    obs.observe(canvasEl);
    this.chartObservers.push(obs);
  }

  async renderHero() {
    const s = this.summary;
    if (!s) {
      return;
    }
    if (!this.analyticsSlot || this.analyticsSlot.classList.contains("hidden")) {
      this._destroyCharts();
    }
    clearEl(this.heroSlot);

    // 1. Alerta compacta 80 % / 100 %
    const alerts = s.alertas || [];
    if (alerts.length) {
      const firstAlert = alerts[0];
      const hasDanger = alerts.some((a) => a.nivel === "excedido");
      const extraCount = alerts.length > 1 ? ` (+${alerts.length - 1} mas)` : "";
      this.heroSlot.appendChild(
        el(
          "div",
          {
            class: `status-banner ${hasDanger ? "status-banner--danger" : "status-banner--warning"} budget-alert-banner--pulse stagger-item`,
          },
          [
            el("div", { class: "status-banner-lead" }, [
              svgIcon("alert-triangle", "icon-sm"),
              el("span", { text: `${firstAlert.alcance}: ${firstAlert.mensaje}${extraCount}` }),
            ]),
          ]
        )
      );
    }

    // 2. Hero Card Glass Nivel 2 (balance + anillo + barra global + tabs)
    const pctClamped = Math.min(100, Math.max(0, Number(s.porcentaje_usado || 0)));
    const radius = 38;
    const circumference = 2 * Math.PI * radius;
    const targetOffset = circumference - (pctClamped / 100) * circumference;

    const svgNS = "http://www.w3.org/2000/svg";
    const ringSvg = document.createElementNS(svgNS, "svg");
    ringSvg.setAttribute("class", "budget-ring-svg");
    ringSvg.setAttribute("viewBox", "0 0 96 96");
    ringSvg.setAttribute("aria-hidden", "true");

    const defs = document.createElementNS(svgNS, "defs");
    const ringGrad = document.createElementNS(svgNS, "linearGradient");
    ringGrad.setAttribute("id", "kf-ring-grad");
    ringGrad.setAttribute("x1", "0%");
    ringGrad.setAttribute("y1", "0%");
    ringGrad.setAttribute("x2", "100%");
    ringGrad.setAttribute("y2", "100%");
    const c1 = s.alerta_estado === "excedido_100" ? "#F87171" : s.alerta_estado === "aviso_80" ? "#FBBF24" : "#3B82F6";
    const c2 = s.alerta_estado === "excedido_100" ? "#DC2626" : s.alerta_estado === "aviso_80" ? "#D97706" : "#2563EB";
    const stop1 = document.createElementNS(svgNS, "stop");
    stop1.setAttribute("offset", "0%");
    stop1.setAttribute("stop-color", c1);
    const stop2 = document.createElementNS(svgNS, "stop");
    stop2.setAttribute("offset", "100%");
    stop2.setAttribute("stop-color", c2);
    ringGrad.appendChild(stop1);
    ringGrad.appendChild(stop2);
    defs.appendChild(ringGrad);
    ringSvg.appendChild(defs);

    const cTrack = document.createElementNS(svgNS, "circle");
    cTrack.setAttribute("class", "budget-ring-track");
    cTrack.setAttribute("cx", "48");
    cTrack.setAttribute("cy", "48");
    cTrack.setAttribute("r", String(radius));

    const cFill = document.createElementNS(svgNS, "circle");
    cFill.setAttribute("class", "budget-ring-fill");
    cFill.setAttribute("stroke", "url(#kf-ring-grad)");
    cFill.setAttribute("cx", "48");
    cFill.setAttribute("cy", "48");
    cFill.setAttribute("r", String(radius));
    cFill.setAttribute("stroke-dasharray", String(circumference));

    const reducedMotion = globalThis.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (reducedMotion) {
      cFill.setAttribute("stroke-dashoffset", String(targetOffset));
    } else {
      cFill.setAttribute("stroke-dashoffset", String(circumference));
      requestAnimationFrame(() => {
        cFill.setAttribute("stroke-dashoffset", String(targetOffset));
      });
    }
    ringSvg.appendChild(cTrack);
    ringSvg.appendChild(cFill);

    const periodValue =
      this.activePeriod === "semanal"
        ? s.gasto_semanal
        : this.activePeriod === "anual"
        ? Number(s.gastado_mes || 0) * 12
        : s.disponible_real;
    const periodLabel =
      this.activePeriod === "semanal"
        ? "Gasto ultimos 7 dias"
        : this.activePeriod === "anual"
        ? "Proyeccion anual"
        : "Disponible este mes";

    const heroAmountEl = el("div", { class: "hero-amount tabular-nums" });
    animateCountUp(heroAmountEl, periodValue);

    const gastadoHeroEl = el("strong", { class: "tabular-nums" });
    animateCountUp(gastadoHeroEl, s.gastado_mes);

    const globalFillClass =
      s.alerta_estado === "excedido_100"
        ? "progress-fill progress-fill--danger"
        : s.alerta_estado === "aviso_80"
        ? "progress-fill progress-fill--warn"
        : "progress-fill";
    const globalBar = el("div", { class: "progress-track" }, [el("div", { class: globalFillClass })]);
    globalBar.firstChild.style.width = `${pctClamped}%`;

    const segTabs = el("div", { class: "segmented-tabs", role: "tablist", "aria-label": "Periodo de resumen" }, [
      ...["semanal", "mensual", "anual"].map((period) =>
        el(
          "button",
          {
            type: "button",
            role: "tab",
            "aria-selected": String(this.activePeriod === period),
            class: `seg-btn ${this.activePeriod === period ? "is-active" : ""}`,
            onClick: () => {
              this.activePeriod = period;
              this.renderHero();
              if (this.onSyncPrivacy) {
                this.onSyncPrivacy();
              }
            },
          },
          [el("span", { text: period.charAt(0).toUpperCase() + period.slice(1) })]
        )
      ),
    ]);

    const heroCard = el("article", { class: "glass-hero stagger-item form-grid" }, [
      el("div", { class: "section-header" }, [
        el("span", { class: "field-label", text: `Resumen ${s.mes} · COP` }),
        el(
          "button",
          {
            type: "button",
            class: "btn btn-ghost btn-sm",
            onClick: () => this.openConfigSheet(),
          },
          [svgIcon("settings", "icon-sm"), el("span", { text: "Metas" })]
        ),
      ]),
      el("div", { class: "hero-budget-row" }, [
        el("div", { class: "budget-ring-wrap", title: `${s.porcentaje_usado}% del presupuesto` }, [
          ringSvg,
          el("span", { class: "budget-ring-label tabular-nums", text: `${s.porcentaje_usado}%` }),
        ]),
        el("div", {}, [
          el("div", { class: "field-label", text: periodLabel }),
          heroAmountEl,
          el("p", { class: "brand-subtitle tabular-nums", text: s.mensaje_contextual }),
        ]),
      ]),
      globalBar,
      el("div", { class: "hero-kpis-3" }, [
        el("div", { class: "hero-kpi-mini" }, [
          el("span", { class: "field-label", text: "Gastado" }),
          gastadoHeroEl,
        ]),
        el("div", { class: "hero-kpi-mini" }, [
          el("span", { class: "field-label", text: "Disponible" }),
          el("strong", { class: "num-blue tabular-nums", text: formatCOP(s.disponible_real) }),
        ]),
        el("div", { class: "hero-kpi-mini" }, [
          el("span", { class: "field-label", text: "7 dias" }),
          el("strong", { class: "tabular-nums", text: formatCOP(s.gasto_semanal) }),
        ]),
      ]),
      segTabs,
    ]);
    heroCard.style.setProperty("--stagger-i", "0");
    this.heroSlot.appendChild(heroCard);

    // 3. Fila de 2 mini-KPIs: (1) Nequi vs Efectivo y (2) Gastos Hormiga
    const byMethod = new Map(
      (s.por_metodo_pago || []).map((m) => [String(m.metodo_pago || "").toLowerCase(), Number(m.total || 0)])
    );
    const nequiTotal = byMethod.get("nequi") || 0;
    const cashTotal = byMethod.get("efectivo") || 0;
    const hormiga = s.gastos_hormiga;
    const hormigaAmountEl = el("strong", { class: "tabular-nums" });
    animateCountUp(hormigaAmountEl, hormiga.total_mes);

    const miniKpisRow = el("div", { class: "kpi-grid stagger-item" }, [
      el("article", { class: "glass-surface section-card" }, [
        el("div", { class: "section-header" }, [
          el("span", { class: "field-label", text: "Nequi vs Efectivo" }),
          svgIcon("smartphone", "icon-sm"),
        ]),
        el("div", { class: "expense-sub tabular-nums" }, [
          el("span", { text: "Nequi:" }),
          el("strong", { class: "num-blue tabular-nums", text: formatCOP(nequiTotal) }),
        ]),
        el("div", { class: "expense-sub tabular-nums" }, [
          el("span", { text: "Efectivo:" }),
          el("strong", { class: "tabular-nums", text: formatCOP(cashTotal) }),
        ]),
      ]),
      el("article", { class: "glass-surface section-card" }, [
        el("div", { class: "section-header" }, [
          el("span", { class: "field-label", text: "Gastos hormiga" }),
          svgIcon("sparkles", "icon-sm"),
        ]),
        hormigaAmountEl,
        el("span", {
          class: "expense-sub tabular-nums",
          text: `${hormiga.cantidad_compras}x · Anual ${formatCOP(hormiga.proyeccion_anual)}`,
        }),
      ]),
    ]);
    miniKpisRow.style.setProperty("--stagger-i", "1");
    this.heroSlot.appendChild(miniKpisRow);

    // 4. Grafica compacta Chart.js en Dashboard con tooltips glasspad (sin fondo blanco)
    const homeDonutCanvas = el("canvas", { id: "chart-home-donut" });
    const homeChartCard = el("article", { class: "glass-surface section-card stagger-item" }, [
      el("div", { class: "section-header" }, [
        el("h2", { class: "section-title", text: "Distribucion del mes" }),
        el("span", { class: "field-label", text: "Por categoria" }),
      ]),
      el("div", { class: "chart-canvas-wrap chart-canvas-wrap--compact" }, [homeDonutCanvas]),
    ]);
    homeChartCard.style.setProperty("--stagger-i", "2");
    this.heroSlot.appendChild(homeChartCard);

    try {
      const Chart = await ensureChartJsLoaded();
      const activeCats = (s.por_categoria || []).filter((c) => Number(c.gastado_mes) > 0);
      const labels = activeCats.length ? activeCats.map((c) => c.nombre) : ["Sin movimientos"];
      const values = activeCats.length ? activeCats.map((c) => Number(c.gastado_mes)) : [1];
      const colors = activeCats.length ? activeCats.map((c) => c.color_hex) : ["rgba(148, 163, 184, 0.3)"];
      const animOpt = reducedMotion ? false : { duration: 420 };
      const glassTooltip = createGlassTooltipConfig();

      this._observeChartReveal(homeDonutCanvas, () => {
        this.chartInstances.push(
          new Chart(homeDonutCanvas.getContext("2d"), {
            type: "doughnut",
            data: {
              labels,
              datasets: [{ data: values, backgroundColor: colors, borderWidth: 0 }],
            },
            options: {
              responsive: true,
              maintainAspectRatio: false,
              cutout: "66%",
              animation: animOpt,
              plugins: {
                legend: { position: "right", labels: { color: "#94A3B8", boxWidth: 10, padding: 10 } },
                tooltip: glassTooltip,
              },
            },
          })
        );
      });
    } catch {
      // Ignorar si Chart.js aun no cargo offline
    }
  }

  async renderAnalytics() {
    if (!this.summary) {
      await this.load({ renderAnalytics: false });
    }
    const s = this.summary;
    if (!s) {
      return;
    }
    this._destroyCharts();
    clearEl(this.analyticsSlot);

    const headerCard = el("article", { class: "glass-surface section-card stagger-item" }, [
      el("div", { class: "section-header" }, [
        el("h2", { class: "section-title", text: `Analitica y Categorias (${s.mes})` }),
        el("button", { type: "button", class: "btn btn-primary btn-sm", onClick: () => this.openCategorySheet() }, [
          svgIcon("plus", "icon-sm"),
          el("span", { text: "Categoria" }),
        ]),
      ]),
      el("div", { class: "field-row-2" }, [
        el("button", { type: "button", class: "btn btn-emerald btn-sm", onClick: () => this.downloadExcel() }, [
          svgIcon("file-spreadsheet", "icon-sm"),
          el("span", { text: "Exportar .xlsx" }),
        ]),
        el("button", { type: "button", class: "btn btn-ghost btn-sm", onClick: () => this.openConfigSheet() }, [
          svgIcon("settings", "icon-sm"),
          el("span", { text: "Configurar alertas" }),
        ]),
      ]),
    ]);
    this.analyticsSlot.appendChild(headerCard);

    const tilesGrid = el("div", { class: "cat-tile-grid" });
    s.por_categoria.forEach((cat) => {
      const isSelected = this.selectedTileCategoryId === cat.id;
      const tileBox = el("span", { class: "cat-tile-box" }, [svgIcon(cat.icono || "tag")]);
      if (cat.color_hex) {
        applyCategoryTint(tileBox, cat.color_hex);
      }
      tilesGrid.appendChild(
        el(
          "button",
          {
            type: "button",
            class: `cat-tile ${isSelected ? "is-active" : ""}`,
            onClick: () => {
              this.selectedTileCategoryId = isSelected ? null : cat.id;
              this.renderAnalytics();
            },
          },
          [tileBox, el("span", { text: cat.nombre.split(" ")[0] })]
        )
      );
    });

    const catsCard = el("article", { class: "glass-surface section-card stagger-item" }, [
      el("h3", { class: "section-title", text: "Presupuesto por categoria" }),
      tilesGrid,
    ]);
    catsCard.style.setProperty("--stagger-i", "1");

    const catsList = el("div", { class: "expense-list" });
    const visibleCats = this.selectedTileCategoryId
      ? s.por_categoria.filter((c) => c.id === this.selectedTileCategoryId)
      : s.por_categoria;

    visibleCats.forEach((cat, idx) => {
      const fillClass =
        cat.alerta_estado === "excedido_100"
          ? "progress-fill progress-fill--danger"
          : cat.alerta_estado === "aviso_80"
          ? "progress-fill progress-fill--warn"
          : "progress-fill";
      const bar = el("div", { class: "progress-track" }, [el("div", { class: fillClass })]);
      bar.firstChild.style.width = `${Math.min(100, cat.porcentaje_usado)}%`;
      if (cat.alerta_estado === "normal" && cat.color_hex) {
        bar.firstChild.style.background = cat.color_hex;
      }

      const badge = el("div", { class: "category-squircle" }, [svgIcon(cat.icono || "tag")]);
      if (cat.color_hex) {
        applyCategoryTint(badge, cat.color_hex);
      }

      const catCard = el("div", { class: "cat-progress-card stagger-item" }, [
        el("div", { class: "section-header" }, [
          el("div", { class: "expense-left" }, [
            badge,
            el("div", { class: "expense-meta" }, [
              el("div", { class: "expense-merchant", text: cat.nombre }),
              el("div", {
                class: "expense-sub tabular-nums",
                text: `${formatCOP(cat.gastado_mes)} de ${formatCOP(cat.presupuesto_mensual)} (${cat.porcentaje_usado}%)`,
              }),
            ]),
          ]),
          el("div", { class: "action-strip" }, [
            el(
              "button",
              {
                type: "button",
                class: "icon-btn",
                "aria-label": `Editar ${cat.nombre}`,
                onClick: () => this.openCategorySheet(cat),
              },
              [svgIcon("edit-3", "icon-sm")]
            ),
            el(
              "button",
              {
                type: "button",
                class: "icon-btn",
                "aria-label": `Eliminar ${cat.nombre}`,
                onClick: async () => {
                  try {
                    await this.apiFetch(`/api/v1/dashboard/categorias/${cat.id}`, { method: "DELETE" });
                    await this.load({ renderAnalytics: true });
                    if (this.onCategoriesChanged) {
                      await this.onCategoriesChanged();
                    }
                    this.onToast("Categoria eliminada.");
                  } catch (err) {
                    this.onToast(err.message || "Error al eliminar categoria.");
                  }
                },
              },
              [svgIcon("trash-2", "icon-sm")]
            ),
          ]),
        ]),
        bar,
      ]);
      catCard.style.setProperty("--stagger-i", String(Math.min(idx, 6)));
      catsList.appendChild(catCard);
    });
    catsCard.appendChild(catsList);
    this.analyticsSlot.appendChild(catsCard);

    const cCat = el("canvas", { id: "chart-categories" });
    const cLine = el("canvas", { id: "chart-daily" });
    const cMethod = el("canvas", { id: "chart-methods" });

    const chartsGrid = el("div", { class: "form-grid desktop-split" }, [
      el("article", { class: "glass-surface section-card" }, [
        el("h3", { class: "section-title", text: "Distribucion por categoria" }),
        el("div", { class: "chart-canvas-wrap" }, [cCat]),
      ]),
      el("article", { class: "glass-surface section-card" }, [
        el("h3", { class: "section-title", text: "Evolucion diaria (COP)" }),
        el("div", { class: "chart-canvas-wrap" }, [cLine]),
      ]),
      el("article", { class: "glass-surface section-card" }, [
        el("h3", { class: "section-title", text: "Nequi vs Efectivo vs Tarjeta" }),
        el("div", { class: "chart-canvas-wrap" }, [cMethod]),
      ]),
    ]);
    this.analyticsSlot.appendChild(chartsGrid);

    const heatGrid = el("div", { class: "heatmap-grid" });
    ["L", "M", "X", "J", "V", "S", "D"].forEach((d) => {
      heatGrid.appendChild(el("div", { class: "field-label", text: d }));
    });
    const firstWeekday = s.mapa_calor.length ? s.mapa_calor[0].dia_semana : 0;
    for (let i = 0; i < firstWeekday; i += 1) {
      heatGrid.appendChild(el("div"));
    }
    s.mapa_calor.forEach((day) => {
      heatGrid.appendChild(
        el("div", {
          class: `heatmap-cell heatmap-lvl-${day.nivel} tabular-nums`,
          title: `${day.fecha}: ${formatCOP(day.total)}`,
          "aria-label": `${day.fecha}, gastado ${formatCOP(day.total)}`,
          text: String(day.dia_num),
        })
      );
    });
    this.analyticsSlot.appendChild(
      el("article", { class: "glass-surface section-card" }, [
        el("h3", { class: "section-title", text: "Mapa de calor del gasto diario" }),
        heatGrid,
      ])
    );

    try {
      const Chart = await ensureChartJsLoaded();
      const labelColor = "#94A3B8";
      const gridColor = "rgba(255, 255, 255, 0.06)";
      const reducedMotion = globalThis.matchMedia("(prefers-reduced-motion: reduce)").matches;
      const animOpt = reducedMotion ? false : { duration: 420 };
      const glassTooltip = createGlassTooltipConfig();

      const activeCats = s.por_categoria.filter((c) => Number(c.gastado_mes) > 0);
      this._observeChartReveal(cCat, () => {
        this.chartInstances.push(
          new Chart(cCat.getContext("2d"), {
            type: "doughnut",
            data: {
              labels: activeCats.map((c) => c.nombre),
              datasets: [
                {
                  data: activeCats.map((c) => Number(c.gastado_mes)),
                  backgroundColor: activeCats.map((c) => c.color_hex),
                  borderWidth: 0,
                },
              ],
            },
            options: {
              responsive: true,
              maintainAspectRatio: false,
              animation: animOpt,
              plugins: {
                legend: { position: "bottom", labels: { color: labelColor, boxWidth: 12 } },
                tooltip: glassTooltip,
              },
            },
          })
        );
      });

      this._observeChartReveal(cLine, () => {
        const lineCtx = cLine.getContext("2d");
        const grad = lineCtx.createLinearGradient(0, 0, 0, 200);
        grad.addColorStop(0, "rgba(59, 130, 246, 0.48)");
        grad.addColorStop(1, "rgba(37, 99, 235, 0.02)");

        this.chartInstances.push(
          new Chart(lineCtx, {
            type: "line",
            data: {
              labels: s.evolucion_diaria.map((d) => String(d.dia_num)),
              datasets: [
                {
                  label: "Gasto diario COP",
                  data: s.evolucion_diaria.map((d) => Number(d.total)),
                  borderColor: "#3B82F6",
                  backgroundColor: grad,
                  fill: true,
                  tension: 0.38,
                  pointRadius: 2,
                  pointBackgroundColor: "#60A5FA",
                },
              ],
            },
            options: {
              responsive: true,
              maintainAspectRatio: false,
              animation: animOpt,
              plugins: { legend: { display: false }, tooltip: glassTooltip },
              scales: {
                x: { ticks: { color: labelColor }, grid: { color: gridColor } },
                y: { ticks: { color: labelColor }, grid: { color: gridColor } },
              },
            },
          })
        );
      });

      this._observeChartReveal(cMethod, () => {
        const barCtx = cMethod.getContext("2d");
        const barBlue = barCtx.createLinearGradient(0, 0, 0, 200);
        barBlue.addColorStop(0, "#3B82F6");
        barBlue.addColorStop(1, "#2563EB");

        this.chartInstances.push(
          new Chart(barCtx, {
            type: "bar",
            data: {
              labels: s.por_metodo_pago.map((m) => m.etiqueta),
              datasets: [
                {
                  label: "COP",
                  data: s.por_metodo_pago.map((m) => Number(m.total)),
                  backgroundColor: [barBlue, "#10B981", "#F59E0B", "#64748B"],
                  borderRadius: 10,
                },
              ],
            },
            options: {
              responsive: true,
              maintainAspectRatio: false,
              animation: animOpt,
              plugins: { legend: { display: false }, tooltip: glassTooltip },
              scales: {
                x: { ticks: { color: labelColor }, grid: { color: gridColor } },
                y: { ticks: { color: labelColor }, grid: { color: gridColor } },
              },
            },
          })
        );
      });
    } catch (err) {
      this.onToast(err.message || "Error al dibujar graficas.");
    }
  }

  openCategorySheet(existing = null) {
    const isEdit = Boolean(existing);
    const nameIn = el("input", {
      type: "text",
      class: "field-input",
      required: true,
      maxlength: 60,
      value: existing ? existing.nombre : "",
    });
    const colorIn = el("input", {
      type: "color",
      class: "field-input",
      value: existing ? existing.color_hex : "#3B82F6",
    });
    const iconSel = el(
      "select",
      { class: "field-select" },
      ICON_OPTIONS.map((ic) =>
        el("option", { value: ic, text: ic, selected: existing ? existing.icono === ic : ic === "tag" })
      )
    );
    const budgetIn = el("input", {
      type: "number",
      class: "field-input tabular-nums",
      min: "0",
      step: "1000",
      value: existing ? String(Math.round(Number(existing.presupuesto_mensual || 0))) : "150000",
    });
    const btn = el("button", { type: "submit", class: "btn btn-primary btn-block" }, [
      svgIcon("check-circle-2", "icon-sm"),
      el("span", { text: isEdit ? "Guardar cambios" : "Crear categoria" }),
    ]);

    const form = el(
      "form",
      {
        class: "form-grid",
        onSubmit: async (evt) => {
          evt.preventDefault();
          btn.disabled = true;
          try {
            const payload = {
              nombre: nameIn.value.trim(),
              color_hex: colorIn.value,
              icono: iconSel.value,
              presupuesto_mensual: Number(budgetIn.value || 0),
            };
            if (isEdit) {
              await this.apiFetch(`/api/v1/dashboard/categorias/${existing.id}`, {
                method: "PATCH",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(payload),
              });
            } else {
              await this.apiFetch("/api/v1/dashboard/categorias", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(payload),
              });
            }
            this.sheets.close();
            await this.load({ renderAnalytics: true });
            if (this.onCategoriesChanged) {
              await this.onCategoriesChanged();
            }
            this.onToast(isEdit ? "Categoria actualizada." : "Categoria creada.", { success: true });
          } catch (err) {
            this.onToast(err.message || "Error al guardar categoria.");
          } finally {
            btn.disabled = false;
          }
        },
      },
      [
        el("div", { class: "field-group" }, [el("label", { class: "field-label", text: "Nombre" }), nameIn]),
        el("div", { class: "field-row-2" }, [
          el("div", { class: "field-group" }, [el("label", { class: "field-label", text: "Color" }), colorIn]),
          el("div", { class: "field-group" }, [el("label", { class: "field-label", text: "Icono" }), iconSel]),
        ]),
        el("div", { class: "field-group" }, [el("label", { class: "field-label", text: "Presupuesto mensual (COP)" }), budgetIn]),
        btn,
      ]
    );
    this.sheets.open({ title: isEdit ? "Editar categoria" : "Nueva categoria", content: form });
  }

  openConfigSheet() {
    const s = this.summary;
    const budgetIn = el("input", {
      type: "number",
      class: "field-input tabular-nums",
      min: "0",
      step: "10000",
      value: s ? String(Math.round(Number(s.presupuesto_mensual || 0))) : "0",
    });
    const warnIn = el("input", {
      type: "number",
      class: "field-input tabular-nums",
      min: "1",
      max: "100",
      value: s ? String(s.umbral_alerta_pct || 80) : "80",
    });
    const hormigaAmtIn = el("input", {
      type: "number",
      class: "field-input tabular-nums",
      min: "0",
      step: "1000",
      value: s ? String(Math.round(Number(s.gastos_hormiga?.umbral_monto || 15000))) : "15000",
    });
    const hormigaFreqIn = el("input", {
      type: "number",
      class: "field-input tabular-nums",
      min: "1",
      max: "100",
      value: s ? String(s.gastos_hormiga?.umbral_frecuencia || 3) : "3",
    });
    const btn = el("button", { type: "submit", class: "btn btn-primary btn-block" }, [
      svgIcon("check-circle-2", "icon-sm"),
      el("span", { text: "Guardar metas" }),
    ]);

    const form = el(
      "form",
      {
        class: "form-grid",
        onSubmit: async (evt) => {
          evt.preventDefault();
          btn.disabled = true;
          try {
            await this.apiFetch("/api/v1/dashboard/configuracion", {
              method: "PATCH",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({
                presupuesto_mensual: Number(budgetIn.value || 0),
                umbral_alerta_pct: Number(warnIn.value || 80),
                umbral_hormiga_monto: Number(hormigaAmtIn.value || 15000),
                umbral_hormiga_frecuencia: Number(hormigaFreqIn.value || 3),
              }),
            });
            this.sheets.close();
            await this.load({ renderAnalytics: true });
            this.onToast("Configuracion actualizada.", { success: true });
          } catch (err) {
            this.onToast(err.message || "Error al guardar metas.");
          } finally {
            btn.disabled = false;
          }
        },
      },
      [
        el("div", { class: "field-row-2" }, [
          el("div", { class: "field-group" }, [el("label", { class: "field-label", text: "Presupuesto mes (COP)" }), budgetIn]),
          el("div", { class: "field-group" }, [el("label", { class: "field-label", text: "Alerta (%)" }), warnIn]),
        ]),
        el("div", { class: "field-row-2" }, [
          el("div", { class: "field-group" }, [el("label", { class: "field-label", text: "Umbral hormiga (COP)" }), hormigaAmtIn]),
          el("div", { class: "field-group" }, [el("label", { class: "field-label", text: "Frecuencia minima" }), hormigaFreqIn]),
        ]),
        btn,
      ]
    );
    this.sheets.open({ title: "Presupuesto y alertas", content: form });
  }

  async downloadExcel() {
    try {
      const mes = this.summary ? `?mes=${encodeURIComponent(this.summary.mes)}` : "";
      const resp = await fetch(`/api/v1/dashboard/exportar-excel${mes}`, { headers: this.getAuthHeaders() });
      if (!resp.ok) {
        throw new Error("No fue posible generar el archivo Excel.");
      }
      const blob = await resp.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `korafin-reporte-${this.summary ? this.summary.mes : "mes"}.xlsx`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      this.onToast("Reporte .xlsx descargado.", { success: true });
    } catch (err) {
      this.onToast(err.message || "Error al exportar Excel.");
    }
  }
}
