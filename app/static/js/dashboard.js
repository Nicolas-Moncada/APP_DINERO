/* Modulo D: Dashboard Hero wedge-card, Tabs segmentadas, Mosaicos, Chart.js con IntersectionObserver y Excel. */

import { clearEl, el, formatCOP, svgIcon } from "./dom.js";

const ICON_OPTIONS = [
  "shopping-cart",
  "utensils",
  "gamepad-2",
  "graduation-cap",
  "paw-print",
  "package",
  "tag",
  "home",
  "receipt",
  "smartphone",
  "sparkles",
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

function buildSparklineSvg(values, color = "#3BA6FF") {
  const nums = (values || []).map((v) => Number(v || 0));
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 120 28");
  svg.setAttribute("class", "kpi-sparkline");
  svg.setAttribute("aria-hidden", "true");
  if (!nums.length) {
    return svg;
  }
  const max = Math.max(...nums, 1);
  const stepX = nums.length > 1 ? 120 / (nums.length - 1) : 120;
  const pts = nums
    .map((val, i) => {
      const x = Math.round(i * stepX * 10) / 10;
      const y = Math.round((24 - (val / max) * 20) * 10) / 10;
      return `${x},${y}`;
    })
    .join(" ");

  const poly = document.createElementNS("http://www.w3.org/2000/svg", "polyline");
  poly.setAttribute("fill", "none");
  poly.setAttribute("stroke", color);
  poly.setAttribute("stroke-width", "2.4");
  poly.setAttribute("stroke-linecap", "round");
  poly.setAttribute("stroke-linejoin", "round");
  poly.setAttribute("points", pts);
  svg.appendChild(poly);
  return svg;
}

function animateCountUp(node, targetValue) {
  const reduced = globalThis.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const finalNum = Number(targetValue || 0);
  if (reduced || !Number.isFinite(finalNum) || finalNum <= 0) {
    node.textContent = formatCOP(finalNum);
    return;
  }
  const duration = 380;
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
        el("div", { class: "soft-surface section-card state-box" }, [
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

  renderHero() {
    const s = this.summary;
    if (!s) {
      return;
    }
    clearEl(this.heroSlot);

    // 1. Alerta compacta 80%/100% (pulso controlado, nunca abruma el primer pliegue)
    const alerts = s.alertas || [];
    if (alerts.length) {
      const firstAlert = alerts[0];
      const hasDanger = alerts.some((a) => a.nivel === "excedido");
      const extraCount = alerts.length > 1 ? ` (+${alerts.length - 1} mas)` : "";
      this.heroSlot.appendChild(
        el(
          "div",
          {
            class: `status-banner ${hasDanger ? "status-banner--danger" : "status-banner--warning"} budget-alert-banner--pulse`,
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

    // 2. Hero card con cuna diagonal interna + anillo con trazo degradado SVG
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
    const c1 = s.alerta_estado === "excedido_100" ? "#F87171" : s.alerta_estado === "aviso_80" ? "#FBBF24" : "#3BA6FF";
    const c2 = s.alerta_estado === "excedido_100" ? "#DC2626" : s.alerta_estado === "aviso_80" ? "#D97706" : "#1F5BFF";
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
        : "Te quedan del mes";

    const heroAmountEl = el("div", { class: "hero-amount tabular-nums" });
    animateCountUp(heroAmountEl, periodValue);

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

    const heroCard = el("article", { class: "wedge-card" }, [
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
      el("div", { class: "hero-kpis-3" }, [
        el("div", { class: "hero-kpi-mini" }, [
          el("span", { class: "field-label", text: "Gastado" }),
          el("strong", { class: "tabular-nums", text: formatCOP(s.gastado_mes) }),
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
      el("div", { class: "kpi-grid" }, [
        el("div", { class: "kpi-card" }, [
          el("span", { class: "field-label", text: "Ritmo mensual" }),
          buildSparklineSvg(s.sparkline_mensual, "#10B981"),
        ]),
        el("div", { class: "kpi-card" }, [
          el("span", { class: "field-label", text: "Tendencia 7d" }),
          buildSparklineSvg(s.sparkline_semanal, "#3BA6FF"),
        ]),
      ]),
      segTabs,
    ]);
    this.heroSlot.appendChild(heroCard);

    // 3. Tarjeta de Gastos Hormiga en .soft-surface (0 backdrop-filter extra)
    const hormiga = s.gastos_hormiga;
    const hormigaCard = el("article", { class: "soft-surface section-card" }, [
      el("div", { class: "section-header" }, [
        el("div", { class: "status-banner-lead" }, [
          svgIcon("sparkles", "icon-sm"),
          el("h2", { class: "section-title", text: "Gastos hormiga" }),
        ]),
        el("span", {
          class: "field-label tabular-nums",
          text: `<= ${formatCOP(hormiga.umbral_monto)}`,
        }),
      ]),
      el("div", { class: "kpi-grid" }, [
        el("div", { class: "kpi-card" }, [
          el("span", { class: "field-label", text: `${hormiga.cantidad_compras} compras este mes` }),
          el("strong", { class: "num-blue tabular-nums", text: formatCOP(hormiga.total_mes) }),
        ]),
        el("div", { class: "kpi-card" }, [
          el("span", { class: "field-label", text: "Proyeccion anual" }),
          el("strong", { class: "tabular-nums", text: formatCOP(hormiga.proyeccion_anual) }),
        ]),
      ]),
      hormiga.patrones_frecuentes.length
        ? el("p", {
            class: "brand-subtitle tabular-nums",
            text: `Frecuentes: ${hormiga.patrones_frecuentes
              .map((p) => `${p.comercio} (${p.cantidad}x · ${formatCOP(p.total_mes)})`)
              .join(", ")}`,
          })
        : el("p", {
            class: "brand-subtitle",
            text: `Sin patrones repetidos (>= ${hormiga.umbral_frecuencia} veces) este mes.`,
          }),
    ]);
    this.heroSlot.appendChild(hormigaCard);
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

    // 1. Acciones superiores (corregido con .btn-sm sin pisar colores)
    const headerCard = el("article", { class: "soft-surface section-card" }, [
      el("div", { class: "section-header" }, [
        el("h2", { class: "section-title", text: `Analitica y Categorias (${s.mes})` }),
        el("button", { type: "button", class: "btn btn-primary btn-sm", onClick: () => this.openCategorySheet() }, [
          svgIcon("plus", "icon-sm"),
          el("span", { text: "Categoria" }),
        ]),
      ]),
      el("div", { class: "field-row-2" }, [
        el("button", { type: "button", class: "btn btn-emerald btn-sm", onClick: () => this.downloadExcel() }, [
          svgIcon("download", "icon-sm"),
          el("span", { text: "Exportar .xlsx" }),
        ]),
        el("button", { type: "button", class: "btn btn-ghost btn-sm", onClick: () => this.openConfigSheet() }, [
          svgIcon("settings", "icon-sm"),
          el("span", { text: "Configurar alertas" }),
        ]),
      ]),
    ]);
    this.analyticsSlot.appendChild(headerCard);

    // 2. Mosaicos cuadrados de categorias con relieve (referencia visual) + progreso
    const tilesGrid = el("div", { class: "cat-tile-grid" });
    s.por_categoria.forEach((cat) => {
      const isSelected = this.selectedTileCategoryId === cat.id;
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
          [
            el("span", { class: "cat-tile-box" }, [svgIcon(cat.icono || "tag")]),
            el("span", { text: cat.nombre.split(" ")[0] }),
          ]
        )
      );
    });

    const catsCard = el("article", { class: "soft-surface section-card" }, [
      el("h3", { class: "section-title", text: "Presupuesto por categoria" }),
      tilesGrid,
    ]);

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
        bar.firstChild.style.backgroundColor = cat.color_hex;
      }

      const badge = el("div", { class: "expense-icon-badge" }, [svgIcon(cat.icono || "tag")]);
      badge.style.borderLeft = `4px solid ${cat.color_hex || "#3BA6FF"}`;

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

    // 3. Graficas Chart.js en .soft-surface con degradados azul electrico y tooltips cristal
    const cCat = el("canvas", { id: "chart-categories" });
    const cLine = el("canvas", { id: "chart-daily" });
    const cMethod = el("canvas", { id: "chart-methods" });

    const chartsGrid = el("div", { class: "form-grid desktop-split" }, [
      el("article", { class: "soft-surface section-card" }, [
        el("h3", { class: "section-title", text: "Distribucion por categoria" }),
        el("div", { class: "chart-canvas-wrap" }, [cCat]),
      ]),
      el("article", { class: "soft-surface section-card" }, [
        el("h3", { class: "section-title", text: "Evolucion diaria (COP)" }),
        el("div", { class: "chart-canvas-wrap" }, [cLine]),
      ]),
      el("article", { class: "soft-surface section-card" }, [
        el("h3", { class: "section-title", text: "Nequi vs Efectivo vs Tarjeta" }),
        el("div", { class: "chart-canvas-wrap" }, [cMethod]),
      ]),
    ]);
    this.analyticsSlot.appendChild(chartsGrid);

    // 4. Mapa de calor calendario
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
          class: `heatmap-cell heatmap-lvl-${day.nivel}`,
          title: `${day.fecha}: ${formatCOP(day.total)}`,
          "aria-label": `${day.fecha}, gastado ${formatCOP(day.total)}`,
          text: String(day.dia_num),
        })
      );
    });
    this.analyticsSlot.appendChild(
      el("article", { class: "soft-surface section-card" }, [
        el("h3", { class: "section-title", text: "Mapa de calor del gasto diario" }),
        heatGrid,
      ])
    );

    try {
      const Chart = await ensureChartJsLoaded();
      const isDark = document.documentElement.dataset.theme === "dark" ||
        (document.documentElement.dataset.theme !== "light" &&
          globalThis.matchMedia("(prefers-color-scheme: dark)").matches);
      const labelColor = isDark ? "#A8B6CC" : "#3E4C63";
      const gridColor = isDark ? "rgba(255, 255, 255, 0.06)" : "rgba(15, 23, 42, 0.06)";
      const reducedMotion = globalThis.matchMedia("(prefers-reduced-motion: reduce)").matches;
      const animOpt = reducedMotion ? false : { duration: 400 };
      const glassTooltip = {
        backgroundColor: "rgba(20, 26, 38, 0.94)",
        titleColor: "#F8FAFC",
        bodyColor: "#66BAFF",
        borderColor: "rgba(59, 166, 255, 0.45)",
        borderWidth: 1,
        cornerRadius: 12,
        padding: 10,
      };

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
        grad.addColorStop(0, "rgba(59, 166, 255, 0.48)");
        grad.addColorStop(1, "rgba(31, 91, 255, 0.02)");

        this.chartInstances.push(
          new Chart(lineCtx, {
            type: "line",
            data: {
              labels: s.evolucion_diaria.map((d) => String(d.dia_num)),
              datasets: [
                {
                  label: "Gasto diario COP",
                  data: s.evolucion_diaria.map((d) => Number(d.total)),
                  borderColor: "#3BA6FF",
                  backgroundColor: grad,
                  fill: true,
                  tension: 0.38,
                  pointRadius: 2,
                  pointBackgroundColor: "#66BAFF",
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
        barBlue.addColorStop(0, "#3BA6FF");
        barBlue.addColorStop(1, "#1F5BFF");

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
      value: existing ? existing.color_hex : "#1F5BFF",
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
