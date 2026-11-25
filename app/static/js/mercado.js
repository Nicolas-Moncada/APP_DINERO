/* Modulo B: Comparador de Mercado Dark Glass, barra flotante del carrito en tiempo real y badges Mejor Precio. */

import { clearEl, el, formatCOP, svgIcon } from "./dom.js";

const STORE_LABELS = {
  exito: "Exito",
  jumbo: "Jumbo",
  olimpica: "Olimpica",
  historial_propio: "Tu factura (D1/Ara)",
  manual: "Manual",
};

export class MercadoViewController {
  constructor({ container, sheets, apiFetch, onToast, onSyncPrivacy }) {
    this.container = container;
    this.sheets = sheets;
    this.apiFetch = apiFetch;
    this.onToast = onToast;
    this.onSyncPrivacy = onSyncPrivacy;
    this.lists = [];
    this.activeListId = null;
  }

  getActiveList() {
    return this.lists.find((l) => l.id === this.activeListId) || this.lists[0] || null;
  }

  renderLoading() {
    clearEl(this.container);
    this.container.appendChild(el("div", { class: "skeleton" }));
    this.container.appendChild(el("div", { class: "skeleton" }));
  }

  async load() {
    this.renderLoading();
    try {
      const data = await this.apiFetch("/api/v1/mercado/listas");
      this.lists = data.items || [];
      if (this.lists.length && !this.lists.some((l) => l.id === this.activeListId)) {
        this.activeListId = this.lists[0].id;
      }
      this.render();
    } catch (err) {
      clearEl(this.container);
      this.container.appendChild(
        el("div", { class: "glass-surface section-card state-box" }, [
          svgIcon("alert-triangle", "icon-lg"),
          el("p", { class: "brand-subtitle", text: err.message || "Error al cargar listas." }),
          el(
            "button",
            { type: "button", class: "btn btn-ghost btn-sm", onClick: () => this.load() },
            [svgIcon("refresh-cw", "icon-sm"), el("span", { text: "Reintentar" })]
          ),
        ])
      );
    }
  }

  render() {
    clearEl(this.container);
    const active = this.getActiveList();

    const pillsRow = el("div", { class: "category-carousel" });
    this.lists.forEach((lst) => {
      pillsRow.appendChild(
        el(
          "button",
          {
            type: "button",
            class: `cat-pill ${active && active.id === lst.id ? "is-active" : ""}`,
            onClick: () => {
              this.activeListId = lst.id;
              this.render();
            },
          },
          [svgIcon("shopping-bag", "icon-sm"), el("span", { text: lst.nombre })]
        )
      );
    });
    pillsRow.appendChild(
      el(
        "button",
        {
          type: "button",
          class: "cat-pill",
          onClick: () => this.openNewListSheet(),
        },
        [svgIcon("plus", "icon-sm"), el("span", { text: "Nueva lista" })]
      )
    );

    if (!active) {
      this.container.appendChild(
        el("div", { class: "glass-surface section-card state-box" }, [
          el("img", { src: "/static/assets/empty-market.svg", alt: "", class: "empty-illustration", "aria-hidden": "true" }),
          el("strong", { text: "Crea tu primera lista de mercado" }),
          el("p", {
            class: "brand-subtitle",
            text: "Compara precios entre Exito, Jumbo, Olimpica y tus compras anteriores en D1 o Ara.",
          }),
          el(
            "button",
            { type: "button", class: "btn btn-primary", onClick: () => this.openNewListSheet() },
            [svgIcon("plus", "icon-sm"), el("span", { text: "Crear lista" })]
          ),
        ])
      );
      return;
    }

    const presupuesto = Number(active.presupuesto_objetivo || 0);
    const totalEst = Number(active.total_estimado || 0);
    const pct = presupuesto > 0 ? Math.min(100, Math.round((totalEst / presupuesto) * 100)) : 0;
    const fillClass =
      pct >= 100 ? "progress-fill progress-fill--danger" : pct >= 80 ? "progress-fill progress-fill--warn" : "progress-fill";

    const progressBar = el("div", { class: "progress-track" }, [el("div", { class: fillClass })]);
    progressBar.firstChild.style.width = `${pct}%`;

    const summaryCard = el("article", { class: "glass-hero section-card stagger-item" }, [
      el("div", { class: "section-header" }, [
        el("h2", { class: "section-title", text: active.nombre }),
        el("span", {
          class: "field-label tabular-nums",
          text: `${active.items_en_carrito || 0}/${active.total_items || 0} en carrito`,
        }),
      ]),
      pillsRow,
      el("div", { class: "mercado-totals-grid" }, [
        el("div", { class: "mercado-metric" }, [
          el("div", { class: "field-label", text: "Total estimado" }),
          el("div", { class: "mercado-metric-val tabular-nums", text: formatCOP(active.total_estimado) }),
        ]),
        el("div", { class: "mercado-metric" }, [
          el("div", { class: "field-label", text: "En el carrito" }),
          el("div", { class: "mercado-metric-val tabular-nums", text: formatCOP(active.total_en_carrito) }),
        ]),
      ]),
      presupuesto > 0 ? progressBar : null,
      presupuesto > 0
        ? el("div", {
            class: "expense-sub tabular-nums",
            text: `Meta lista: ${formatCOP(presupuesto)} (${pct}% usado)`,
          })
        : null,
      el("div", { class: "field-row-2" }, [
        el(
          "button",
          {
            type: "button",
            class: "btn btn-primary btn-sm",
            onClick: () => this.openComparatorSheet({ initialQuery: "" }),
          },
          [svgIcon("search", "icon-sm"), el("span", { text: "Comparar precio" })]
        ),
        el(
          "button",
          {
            type: "button",
            class: "btn btn-ghost btn-sm",
            onClick: () => this.openManualItemSheet(active.id),
          },
          [svgIcon("plus", "icon-sm"), el("span", { text: "Agregar manual" })]
        ),
      ]),
    ]);

    const itemsCard = el("article", { class: "glass-surface section-card stagger-item" }, [
      el("div", { class: "section-header" }, [
        el("h3", { class: "section-title", text: "Productos en la lista" }),
        el("span", { class: "field-label", text: "Toca check para carrito" }),
      ]),
    ]);
    itemsCard.style.setProperty("--stagger-i", "1");

    const itemsWrap = el("div", { class: "expense-list" });
    const items = active.items || [];
    if (!items.length) {
      itemsWrap.appendChild(
        el("div", { class: "state-box" }, [
          el("img", { src: "/static/assets/empty-market.svg", alt: "", class: "empty-illustration", "aria-hidden": "true" }),
          el("p", {
            class: "brand-subtitle",
            text: "Lista vacia. Busca un producto en el comparador para elegir el mejor precio.",
          }),
        ])
      );
    } else {
      items.forEach((item, idx) => itemsWrap.appendChild(this._buildItemRow(active.id, item, idx)));
    }
    itemsCard.appendChild(itemsWrap);

    const cartBar = el("div", { class: "mercado-cart-bar stagger-item", role: "status", "aria-live": "polite" }, [
      el("div", {}, [
        el("div", { class: "field-label", text: "Total estimado del carrito" }),
        el("div", { class: "mercado-metric-val tabular-nums", text: formatCOP(active.total_en_carrito) }),
      ]),
      el("div", { class: "expense-right" }, [
        el("div", { class: "field-label", text: "Lista completa" }),
        el("div", { class: "expense-amount tabular-nums", text: formatCOP(active.total_estimado) }),
      ]),
    ]);

    const itemsColumn = el("div", { class: "form-grid" }, [cartBar, itemsCard]);
    const layoutWrap = el("div", { class: "form-grid desktop-split" }, [summaryCard, itemsColumn]);
    this.container.appendChild(layoutWrap);

    if (this.onSyncPrivacy) {
      this.onSyncPrivacy();
    }
  }

  _buildItemRow(listaId, item, idx = 0) {
    const thumb = item.imagen_url
      ? el("img", {
          src: item.imagen_url,
          alt: item.nombre_producto,
          class: "product-thumb-rounded",
          loading: "lazy",
          referrerpolicy: "no-referrer",
        })
      : el("div", { class: "product-thumb-placeholder" }, [svgIcon("shopping-bag")]);

    const cartBtn = el(
      "button",
      {
        type: "button",
        class: `icon-btn ${item.en_carrito ? "btn-emerald" : ""}`,
        "aria-label": item.en_carrito ? "Quitar del carrito" : "Marcar en el carrito",
        onClick: async () => {
          try {
            await this.apiFetch(`/api/v1/mercado/listas/${listaId}/items/${item.id}`, {
              method: "PATCH",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ en_carrito: !item.en_carrito }),
            });
            await this.load();
          } catch (err) {
            this.onToast(err.message || "Error al actualizar estado.");
          }
        },
      },
      [svgIcon("check-circle-2", "icon-sm")]
    );

    const storeTag = STORE_LABELS[item.tienda_seleccionada] || item.tienda_seleccionada;
    const isBestSource = item.tienda_seleccionada && item.tienda_seleccionada !== "manual";
    const row = el("div", { class: `market-item-row stagger-item ${item.en_carrito ? "is-in-cart" : ""}` }, [
      el("div", { class: "market-item-top" }, [
        el("div", { class: "market-item-title-wrap" }, [
          thumb,
          el("div", { class: "expense-meta" }, [
            isBestSource
              ? el("span", { class: "badge-best-price" }, [svgIcon("award", "icon-sm"), el("span", { text: "Mejor Precio" })])
              : null,
            el("div", { class: "expense-merchant", text: item.nombre_producto }),
            el("div", {
              class: "expense-sub",
              text: `${item.presentacion || "Unidad"} · ${storeTag}`,
            }),
          ]),
        ]),
        el("div", { class: "expense-right" }, [
          el("div", { class: "expense-amount num-blue tabular-nums", text: formatCOP(item.subtotal_estimado) }),
          el("div", {
            class: "expense-sub tabular-nums",
            text: `c/u ${formatCOP(item.precio_estimado)}`,
          }),
        ]),
      ]),
      el("div", { class: "market-item-actions" }, [
        el("div", { class: "qty-stepper" }, [
          el(
            "button",
            {
              type: "button",
              class: "stepper-btn",
              "aria-label": "Reducir cantidad",
              onClick: () => this._changeQuantity(listaId, item, -1),
            },
            [el("span", { text: "-" })]
          ),
          el("span", { class: "qty-value tabular-nums", text: String(Number(item.cantidad)) }),
          el(
            "button",
            {
              type: "button",
              class: "stepper-btn",
              "aria-label": "Aumentar cantidad",
              onClick: () => this._changeQuantity(listaId, item, 1),
            },
            [el("span", { text: "+" })]
          ),
        ]),
        el("div", { class: "action-strip" }, [
          el(
            "button",
            {
              type: "button",
              class: "btn btn-ghost btn-sm",
              onClick: () =>
                this.openComparatorSheet({
                  initialQuery: item.nombre_producto,
                  targetListId: listaId,
                  targetItemId: item.id,
                }),
            },
            [svgIcon("search", "icon-sm"), el("span", { text: "Comparar" })]
          ),
          cartBtn,
          el(
            "button",
            {
              type: "button",
              class: "icon-btn",
              "aria-label": "Eliminar producto",
              onClick: async () => {
                try {
                  await this.apiFetch(`/api/v1/mercado/listas/${listaId}/items/${item.id}`, { method: "DELETE" });
                  await this.load();
                } catch (err) {
                  this.onToast(err.message || "Error al eliminar producto.");
                }
              },
            },
            [svgIcon("trash-2", "icon-sm")]
          ),
        ]),
      ]),
    ]);
    row.style.setProperty("--stagger-i", String(Math.min(idx, 8)));
    return row;
  }

  async _changeQuantity(listaId, item, delta) {
    const nextQty = Math.max(1, Number(item.cantidad) + delta);
    if (nextQty === Number(item.cantidad)) {
      return;
    }
    try {
      await this.apiFetch(`/api/v1/mercado/listas/${listaId}/items/${item.id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ cantidad: nextQty }),
      });
      await this.load();
    } catch (err) {
      this.onToast(err.message || "No se pudo cambiar la cantidad.");
    }
  }

  openNewListSheet() {
    const nameIn = el("input", {
      type: "text",
      class: "field-input",
      required: true,
      maxlength: 120,
      placeholder: "Ej. Mercado mensual",
    });
    const budgetIn = el("input", {
      type: "number",
      class: "field-input tabular-nums",
      min: "0",
      step: "1000",
      value: "200000",
    });
    const btn = el("button", { type: "submit", class: "btn btn-primary btn-block" }, [
      svgIcon("check-circle-2", "icon-sm"),
      el("span", { text: "Crear lista" }),
    ]);

    const form = el(
      "form",
      {
        class: "form-grid",
        onSubmit: async (evt) => {
          evt.preventDefault();
          btn.disabled = true;
          try {
            const created = await this.apiFetch("/api/v1/mercado/listas", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({
                nombre: nameIn.value.trim(),
                presupuesto_objetivo: Number(budgetIn.value || 0),
              }),
            });
            this.activeListId = created.id;
            this.sheets.close();
            await this.load();
            this.onToast("Lista creada.", { success: true });
          } catch (err) {
            this.onToast(err.message || "Error al crear la lista.");
          } finally {
            btn.disabled = false;
          }
        },
      },
      [
        el("div", { class: "field-group" }, [el("label", { class: "field-label", text: "Nombre de la lista" }), nameIn]),
        el("div", { class: "field-group" }, [el("label", { class: "field-label", text: "Presupuesto objetivo (COP)" }), budgetIn]),
        btn,
      ]
    );
    this.sheets.open({ title: "Nueva lista de mercado", content: form });
  }

  openManualItemSheet(listaId) {
    const prodIn = el("input", { type: "text", class: "field-input", required: true, maxlength: 160, placeholder: "Ej. Cafe molido 500g" });
    const presIn = el("input", { type: "text", class: "field-input", maxlength: 80, placeholder: "Ej. Bolsa 500 g" });
    const qtyIn = el("input", { type: "number", class: "field-input tabular-nums", min: "0.1", step: "0.1", value: "1" });
    const priceIn = el("input", { type: "number", class: "field-input tabular-nums", min: "0", step: "100", value: "12000" });
    const btn = el("button", { type: "submit", class: "btn btn-primary btn-block" }, [
      svgIcon("plus", "icon-sm"),
      el("span", { text: "Agregar a la lista" }),
    ]);

    const form = el(
      "form",
      {
        class: "form-grid",
        onSubmit: async (evt) => {
          evt.preventDefault();
          btn.disabled = true;
          try {
            await this.apiFetch(`/api/v1/mercado/listas/${listaId}/items`, {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({
                nombre_producto: prodIn.value.trim(),
                presentacion: presIn.value.trim(),
                cantidad: Number(qtyIn.value || 1),
                tienda_seleccionada: "manual",
                precio_estimado: Number(priceIn.value || 0),
              }),
            });
            this.sheets.close();
            await this.load();
            this.onToast("Producto agregado.", { success: true });
          } catch (err) {
            this.onToast(err.message || "Error al agregar producto.");
          } finally {
            btn.disabled = false;
          }
        },
      },
      [
        el("div", { class: "field-group" }, [el("label", { class: "field-label", text: "Producto" }), prodIn]),
        el("div", { class: "field-group" }, [el("label", { class: "field-label", text: "Presentacion" }), presIn]),
        el("div", { class: "field-row-2" }, [
          el("div", { class: "field-group" }, [el("label", { class: "field-label", text: "Cantidad" }), qtyIn]),
          el("div", { class: "field-group" }, [el("label", { class: "field-label", text: "Precio estimado (COP)" }), priceIn]),
        ]),
        btn,
      ]
    );
    this.sheets.open({ title: "Agregar producto manual", content: form });
  }

  openComparatorSheet({ initialQuery = "", targetListId = null, targetItemId = null } = {}) {
    const active = this.getActiveList();
    const listId = targetListId || (active ? active.id : null);

    const searchIn = el("input", {
      type: "search",
      class: "field-input",
      required: true,
      minlength: 2,
      maxlength: 80,
      placeholder: "Ej. leche, arroz, huevos...",
      value: initialQuery,
    });
    const searchBtn = el("button", { type: "submit", class: "btn btn-primary btn-sm" }, [
      svgIcon("search", "icon-sm"),
      el("span", { text: "Buscar" }),
    ]);

    const statusStrip = el("div", { class: "store-status-strip" });
    const resultsBox = el("div", { class: "expense-list" });

    const runSearch = async (queryText) => {
      const q = queryText.trim();
      if (q.length < 2) {
        return;
      }
      clearEl(statusStrip);
      clearEl(resultsBox);
      resultsBox.appendChild(el("div", { class: "skeleton" }));
      resultsBox.appendChild(el("div", { class: "skeleton" }));

      try {
        const params = new URLSearchParams({ q });
        const data = await this.apiFetch(`/api/v1/mercado/comparar?${params.toString()}`);

        clearEl(statusStrip);
        (data.estados_tiendas || []).forEach((st) => {
          const iconName =
            st.estado === "ok"
              ? "check-circle-2"
              : st.estado === "error" || st.estado === "no_configurada"
              ? "alert-triangle"
              : "tag";
          statusStrip.appendChild(
            el("span", { class: "store-chip", title: st.mensaje }, [
              svgIcon(iconName, "icon-sm"),
              el("span", { text: `${st.tienda_etiqueta}: ${st.estado}` }),
            ])
          );
        });

        clearEl(resultsBox);
        const ofertas = data.ofertas || [];
        if (!ofertas.length) {
          resultsBox.appendChild(
            el("div", { class: "state-box" }, [
              el("img", { src: "/static/assets/empty-market.svg", alt: "", class: "empty-illustration", "aria-hidden": "true" }),
              el("p", {
                class: "brand-subtitle",
                text: "Sin ofertas encontradas. Prueba otro termino o agrega el precio manualmente.",
              }),
            ])
          );
          return;
        }

        ofertas.forEach((offer, idx) => {
          const isHistory = offer.fuente === "historial_propio";
          const imgNode = offer.imagen_url
            ? el("img", {
                src: offer.imagen_url,
                alt: offer.nombre,
                class: "product-thumb-rounded",
                loading: "lazy",
                referrerpolicy: "no-referrer",
              })
            : el("div", { class: "product-thumb-placeholder" }, [
                svgIcon(isHistory ? "receipt" : "shopping-bag"),
              ]);

          const chooseBtn = el(
            "button",
            {
              type: "button",
              class: "btn btn-emerald btn-sm",
              onClick: async () => {
                if (!listId) {
                  this.onToast("Crea primero una lista de mercado.");
                  return;
                }
                chooseBtn.disabled = true;
                try {
                  if (targetItemId) {
                    await this.apiFetch(`/api/v1/mercado/listas/${listId}/items/${targetItemId}`, {
                      method: "PATCH",
                      headers: { "Content-Type": "application/json" },
                      body: JSON.stringify({
                        nombre_producto: offer.nombre,
                        presentacion: offer.presentacion,
                        tienda_seleccionada: offer.fuente,
                        precio_estimado: Number(offer.precio),
                        imagen_url: offer.imagen_url,
                      }),
                    });
                  } else {
                    await this.apiFetch(`/api/v1/mercado/listas/${listId}/items`, {
                      method: "POST",
                      headers: { "Content-Type": "application/json" },
                      body: JSON.stringify({
                        nombre_producto: offer.nombre,
                        presentacion: offer.presentacion,
                        cantidad: 1,
                        tienda_seleccionada: offer.fuente,
                        precio_estimado: Number(offer.precio),
                        imagen_url: offer.imagen_url,
                      }),
                    });
                  }
                  this.sheets.close();
                  await this.load();
                  this.onToast("Precio aplicado a tu lista.", { success: true });
                } catch (err) {
                  this.onToast(err.message || "Error al guardar seleccion.");
                } finally {
                  chooseBtn.disabled = false;
                }
              },
            },
            [el("span", { text: "Elegir" })]
          );

          const sourceLabel = isHistory
            ? `Ultimo precio en factura (${offer.tienda_etiqueta})`
            : `Tienda online · ${offer.tienda_etiqueta}`;

          const card = el("div", { class: `offer-card stagger-item ${offer.es_mejor_precio ? "offer-card--best" : ""}` }, [
            el("div", { class: "expense-left" }, [
              imgNode,
              el("div", { class: "expense-meta" }, [
                el("div", { class: "expense-merchant", text: offer.nombre }),
                el("div", { class: "expense-sub" }, [
                  el("span", { text: `${sourceLabel} · ${offer.presentacion}` }),
                  offer.es_mejor_precio
                    ? el("span", { class: "badge-best-price" }, [
                        svgIcon("award", "icon-sm"),
                        el("span", { text: "Mejor Precio" }),
                      ])
                    : null,
                ]),
              ]),
            ]),
            el("div", { class: "expense-right" }, [
              el("div", { class: "expense-amount num-blue tabular-nums", text: formatCOP(offer.precio) }),
              chooseBtn,
            ]),
          ]);
          card.style.setProperty("--stagger-i", String(Math.min(idx, 6)));
          resultsBox.appendChild(card);
        });
        if (this.onSyncPrivacy) {
          this.onSyncPrivacy();
        }
      } catch (err) {
        clearEl(resultsBox);
        resultsBox.appendChild(
          el("div", { class: "state-box" }, [
            svgIcon("alert-triangle", "icon-lg"),
            el("p", { class: "brand-subtitle", text: err.message || "Error al comparar." }),
          ])
        );
      }
    };

    const form = el(
      "form",
      {
        class: "form-grid",
        onSubmit: (evt) => {
          evt.preventDefault();
          runSearch(searchIn.value);
        },
      },
      [
        el("div", { class: "field-row-2" }, [searchIn, searchBtn]),
        statusStrip,
        resultsBox,
      ]
    );

    this.sheets.open({ title: "Comparador de precios (COP)", content: form });
    if (initialQuery.trim().length >= 2) {
      runSearch(initialQuery);
    }
  }
}
