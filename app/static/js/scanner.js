/* Modulo C: Escaner IA con linea laser animada, esqueletos shimmer, compresion <=1600px y preview editable. */

import { clearEl, el, formatCOP, generateIdempotencyKey, svgIcon } from "./dom.js";

export async function compressImageForUpload(file, { maxDimension = 1600, quality = 0.8 } = {}) {
  const bitmap = await createImageBitmap(file);
  try {
    let { width, height } = bitmap;
    if (width > maxDimension || height > maxDimension) {
      const ratio = Math.min(maxDimension / width, maxDimension / height);
      width = Math.max(1, Math.round(width * ratio));
      height = Math.max(1, Math.round(height * ratio));
    }
    const canvas = document.createElement("canvas");
    canvas.width = width;
    canvas.height = height;
    const ctx = canvas.getContext("2d");
    ctx.fillStyle = "#FFFFFF";
    ctx.fillRect(0, 0, width, height);
    ctx.drawImage(bitmap, 0, 0, width, height);

    const blob = await new Promise((resolve, reject) => {
      canvas.toBlob(
        (b) => (b ? resolve(b) : reject(new Error("No se pudo comprimir la imagen."))),
        "image/jpeg",
        quality
      );
    });
    return blob;
  } finally {
    bitmap.close();
  }
}

export function openScannerFlow({
  tipoEscaneo,
  categories,
  sheets,
  apiFetch,
  onSaved,
  onToast,
}) {
  const isNequi = tipoEscaneo === "nequi";
  const title = isNequi ? "Subir comprobante Nequi" : "Escanear factura fisica";
  let localBlobUrl = null;

  const revokePreviewUrl = () => {
    if (localBlobUrl) {
      URL.revokeObjectURL(localBlobUrl);
      localBlobUrl = null;
    }
  };

  const fileInputCamera = el("input", {
    type: "file",
    accept: "image/jpeg,image/png,image/webp",
    capture: isNequi ? null : "environment",
    class: "hidden",
  });
  const fileInputGallery = el("input", {
    type: "file",
    accept: "image/jpeg,image/png,image/webp",
    class: "hidden",
  });

  const stepContainer = el("div", { class: "form-grid" });

  function renderCaptureGuide() {
    revokePreviewUrl();
    clearEl(stepContainer);
    const guide = el("div", { class: "scanner-frame-guide" }, [
      svgIcon(isNequi ? "smartphone" : "scan-line", "icon-lg"),
      el("strong", {
        text: isNequi
          ? "Selecciona el pantallazo de Nequi"
          : "Encuadra bien la tirilla con buena luz",
      }),
      el("p", {
        class: "brand-subtitle",
        text: "Se comprime localmente (max. 1600 px) eliminando metadatos GPS antes de subir.",
      }),
    ]);

    const actions = el("div", { class: "field-row-2" }, [
      el(
        "button",
        {
          type: "button",
          class: "btn btn-primary",
          onClick: () => fileInputCamera.click(),
        },
        [svgIcon("camera", "icon-sm"), el("span", { text: isNequi ? "Elegir archivo" : "Tomar foto" })]
      ),
      el(
        "button",
        {
          type: "button",
          class: "btn btn-ghost",
          onClick: () => fileInputGallery.click(),
        },
        [svgIcon("upload", "icon-sm"), el("span", { text: "Galeria" })]
      ),
    ]);

    stepContainer.appendChild(guide);
    stepContainer.appendChild(actions);
    stepContainer.appendChild(fileInputCamera);
    stepContainer.appendChild(fileInputGallery);
  }

  function renderProgress(activeIndex, previewUrl = null) {
    clearEl(stepContainer);
    if (previewUrl) {
      stepContainer.appendChild(
        el("div", { class: "scanner-laser-stage" }, [
          el("div", { class: "scanner-laser-line", "aria-hidden": "true" }),
          el("img", {
            src: previewUrl,
            alt: "Comprobante en lectura IA",
            class: "floating-receipt-img",
          }),
        ])
      );
    }

    const labels = [
      "Comprimiendo imagen en tu dispositivo...",
      "Escaneando comercio, montos e items con IA...",
      "Clasificando y validando coherencia en COP...",
    ];
    const list = el("div", { class: "scanner-steps" });
    labels.forEach((label, idx) => {
      list.appendChild(
        el("div", { class: `scanner-step ${idx === activeIndex ? "is-active" : ""}` }, [
          svgIcon(idx < activeIndex ? "check-circle-2" : "scan-line", "icon-sm"),
          el("span", { text: label }),
        ])
      );
    });

    stepContainer.appendChild(list);
    stepContainer.appendChild(el("div", { class: "skeleton skeleton--field" }));
    stepContainer.appendChild(el("div", { class: "skeleton skeleton--field" }));
  }

  async function processFile(file) {
    if (!file) {
      return;
    }
    try {
      renderProgress(0, null);
      const compressedBlob = await compressImageForUpload(file, {
        maxDimension: 1600,
        quality: 0.8,
      });
      revokePreviewUrl();
      localBlobUrl = URL.createObjectURL(compressedBlob);

      renderProgress(1, localBlobUrl);
      const formData = new FormData();
      formData.append("file", compressedBlob, "comprobante.jpg");
      formData.append("tipo_escaneo", tipoEscaneo);

      const preview = await apiFetch("/api/v1/escaner/analizar", {
        method: "POST",
        body: formData,
      });

      renderProgress(2, localBlobUrl);
      setTimeout(() => renderEditablePreview(preview), 140);
    } catch (err) {
      renderCaptureGuide();
      onToast(err.message || "No fue posible analizar la imagen.");
    }
  }

  function renderEditablePreview(preview) {
    clearEl(stepContainer);
    const reviewSet = new Set(preview.campos_revisar || []);

    if (localBlobUrl) {
      stepContainer.appendChild(
        el("div", { class: "scanner-preview-hero" }, [
          el("img", {
            src: localBlobUrl,
            alt: "Vista previa del comprobante",
            class: "floating-receipt-img",
          }),
        ])
      );
    }

    const confidencePct = Math.round(Number(preview.confianza_ia || 0) * 100);
    const bannerClass = preview.requiere_revision ? "status-banner status-banner--warning" : "status-banner status-banner--info";
    stepContainer.appendChild(
      el("div", { class: bannerClass }, [
        el("div", { class: "status-banner-lead" }, [
          svgIcon(preview.requiere_revision ? "alert-triangle" : "check-circle-2", "icon-sm"),
          el("span", {
            text: preview.requiere_revision
              ? `Requiere revision (${confidencePct}%): ${preview.notas_revision || "verifica los campos resaltados."}`
              : `Lectura lista (${confidencePct}%). Confirma antes de guardar.`,
          }),
        ]),
      ])
    );

    if (preview.es_duplicado) {
      stepContainer.appendChild(
        el("div", { class: "status-banner status-banner--danger" }, [
          el("div", { class: "status-banner-lead" }, [
            svgIcon("alert-triangle", "icon-sm"),
            el("span", { text: "Posible comprobante duplicado (mismo SHA-256 ya registrado)." }),
          ]),
        ])
      );
    }

    const comercioInput = el("input", {
      type: "text",
      class: "field-input",
      required: true,
      maxlength: 160,
      value: preview.comercio,
    });
    const fechaValue = (preview.fecha || "").slice(0, 16);
    const fechaInput = el("input", {
      type: "datetime-local",
      class: "field-input",
      required: true,
      value: fechaValue,
    });
    const totalInput = el("input", {
      type: "number",
      class: "field-input tabular-nums",
      min: "0",
      step: "1",
      required: true,
      value: String(Math.round(Number(preview.monto_total || 0))),
    });
    const metodoSelect = el("select", { class: "field-select" }, [
      el("option", { value: "nequi", text: "Nequi", selected: preview.metodo_pago === "nequi" }),
      el("option", { value: "efectivo", text: "Efectivo", selected: preview.metodo_pago === "efectivo" }),
      el("option", { value: "tarjeta", text: "Tarjeta", selected: preview.metodo_pago === "tarjeta" }),
      el("option", { value: "otro", text: "Otro", selected: preview.metodo_pago === "otro" }),
    ]);
    const last4Input = el("input", {
      type: "text",
      class: "field-input tabular-nums",
      maxlength: 4,
      pattern: "[0-9]{4}",
      placeholder: "Ej. 4821",
      value: preview.ultimos_4_digitos || "",
    });
    const catSelect = el("select", { class: "field-select" }, [
      el("option", { value: "", text: "Sin categoria", selected: !preview.categoria_id }),
      ...categories.map((cat) =>
        el("option", {
          value: cat.id,
          text: cat.nombre,
          selected: preview.categoria_id === cat.id,
        })
      ),
    ]);

    const itemsState = (preview.items || []).map((it) => ({
      nombre_producto: it.nombre_producto,
      cantidad: Number(it.cantidad || 1),
      unidad: it.unidad || "und",
      precio_unitario: Number(it.precio_unitario || 0),
    }));
    const itemsBox = el("div", { class: "form-grid" });
    const sumHint = el("span", { class: "field-label tabular-nums" });

    function recalcSumHint() {
      const sum = itemsState.reduce((acc, it) => acc + it.cantidad * it.precio_unitario, 0);
      sumHint.textContent = itemsState.length
        ? `Suma items: ${formatCOP(sum)}`
        : "Sin items detallados (puedes agregarlos abajo)";
    }

    function renderItemsEditor() {
      clearEl(itemsBox);
      itemsState.forEach((it, idx) => {
        const nameIn = el("input", {
          type: "text",
          class: "field-input",
          value: it.nombre_producto,
          maxlength: 160,
          onInput: (e) => {
            it.nombre_producto = e.target.value;
          },
        });
        const qtyIn = el("input", {
          type: "number",
          class: "field-input tabular-nums",
          min: "0.01",
          step: "0.01",
          value: String(it.cantidad),
          onInput: (e) => {
            it.cantidad = Number(e.target.value) || 1;
            recalcSumHint();
          },
        });
        const priceIn = el("input", {
          type: "number",
          class: "field-input tabular-nums",
          min: "0",
          step: "1",
          value: String(Math.round(it.precio_unitario)),
          onInput: (e) => {
            it.precio_unitario = Number(e.target.value) || 0;
            recalcSumHint();
          },
        });
        const delBtn = el(
          "button",
          {
            type: "button",
            class: "icon-btn",
            "aria-label": "Quitar item",
            onClick: () => {
              itemsState.splice(idx, 1);
              renderItemsEditor();
              recalcSumHint();
            },
          },
          [svgIcon("trash-2", "icon-sm")]
        );
        itemsBox.appendChild(
          el("div", { class: "preview-item-card" }, [
            nameIn,
            el("div", { class: "preview-item-row" }, [qtyIn, priceIn, delBtn]),
          ])
        );
      });
      recalcSumHint();
    }

    renderItemsEditor();

    const addItemBtn = el(
      "button",
      {
        type: "button",
        class: "btn btn-ghost btn-sm",
        onClick: () => {
          itemsState.push({ nombre_producto: "Nuevo producto", cantidad: 1, unidad: "und", precio_unitario: 0 });
          renderItemsEditor();
        },
      },
      [svgIcon("plus", "icon-sm"), el("span", { text: "Agregar item" })]
    );

    const submitBtn = el(
      "button",
      { type: "submit", class: "btn btn-primary btn-block" },
      [svgIcon("check-circle-2", "icon-sm"), el("span", { text: "Confirmar y guardar gasto" })]
    );

    const form = el(
      "form",
      {
        class: "form-grid",
        onSubmit: async (evt) => {
          evt.preventDefault();
          submitBtn.disabled = true;
          try {
            const payload = {
              categoria_id: catSelect.value || null,
              comercio: comercioInput.value.trim(),
              descripcion: isNequi ? "Pantallazo Nequi verificado" : "Factura escaneada",
              monto_total: Number(totalInput.value),
              metodo_pago: metodoSelect.value,
              fuente: preview.fuente,
              fecha: fechaInput.value.length === 16 ? `${fechaInput.value}:00-05:00` : new Date(fechaInput.value).toISOString(),
              ultimos_4_digitos: last4Input.value.trim() || null,
              comprobante_ruta: preview.comprobante_ruta,
              comprobante_sha256: preview.comprobante_sha256,
              requiere_revision: preview.requiere_revision,
              confianza_ia: Number(preview.confianza_ia),
              notas_revision: preview.notas_revision || "",
              items: itemsState
                .filter((it) => it.nombre_producto.trim())
                .map((it) => ({
                  nombre_producto: it.nombre_producto.trim(),
                  cantidad: it.cantidad,
                  unidad: it.unidad || "und",
                  precio_unitario: it.precio_unitario,
                  categoria_id: catSelect.value || null,
                })),
            };
            const saved = await apiFetch("/api/v1/escaner/confirmar", {
              method: "POST",
              headers: {
                "Content-Type": "application/json",
                "Idempotency-Key": generateIdempotencyKey(),
              },
              body: JSON.stringify(payload),
            });
            sheets.close();
            onSaved(saved);
            onToast("Comprobante guardado correctamente.", { success: true });
          } catch (err) {
            onToast(err.message || "Error al confirmar el gasto.");
          } finally {
            submitBtn.disabled = false;
          }
        },
      },
      [
        el("div", { class: `field-group ${reviewSet.has("comercio") ? "field-needs-review" : ""}` }, [
          el("label", { class: "field-label", text: "Comercio o destinatario" }),
          comercioInput,
        ]),
        el("div", { class: "field-row-2" }, [
          el("div", { class: `field-group ${reviewSet.has("monto_total") ? "field-needs-review" : ""}` }, [
            el("label", { class: "field-label", text: "Total (COP)" }),
            totalInput,
          ]),
          el("div", { class: `field-group ${reviewSet.has("fecha") ? "field-needs-review" : ""}` }, [
            el("label", { class: "field-label", text: "Fecha y hora" }),
            fechaInput,
          ]),
        ]),
        el("div", { class: "field-row-2" }, [
          el("div", { class: "field-group" }, [
            el("label", { class: "field-label", text: "Metodo de pago" }),
            metodoSelect,
          ]),
          el("div", { class: `field-group ${reviewSet.has("ultimos_4_digitos") ? "field-needs-review" : ""}` }, [
            el("label", { class: "field-label", text: "Ultimos 4 digitos (Nequi/Tarjeta)" }),
            last4Input,
          ]),
        ]),
        el("div", { class: `field-group ${reviewSet.has("categoria_id") ? "field-needs-review" : ""}` }, [
          el("label", { class: "field-label", text: "Categoria" }),
          catSelect,
        ]),
        el("div", { class: "section-header" }, [sumHint, addItemBtn]),
        itemsBox,
        submitBtn,
      ]
    );

    stepContainer.appendChild(form);
  }

  fileInputCamera.addEventListener("change", () => processFile(fileInputCamera.files[0]));
  fileInputGallery.addEventListener("change", () => processFile(fileInputGallery.files[0]));

  renderCaptureGuide();
  sheets.open({ title, content: stepContainer, onClose: revokePreviewUrl });
}
