/* Utilidades seguras de DOM (prohibido innerHTML con datos dinamicos), tintado y formato COP. */

const COP_FORMATTER = new Intl.NumberFormat("es-CO", {
  style: "currency",
  currency: "COP",
  maximumFractionDigits: 0,
});

const DATE_CO_FORMATTER = new Intl.DateTimeFormat("es-CO", {
  timeZone: "America/Bogota",
  day: "2-digit",
  month: "short",
  hour: "2-digit",
  minute: "2-digit",
});

export function formatCOP(value) {
  const num = Number(value);
  if (!Number.isFinite(num)) {
    return "$ 0";
  }
  return COP_FORMATTER.format(num);
}

export function formatDateCO(isoString) {
  try {
    const dt = new Date(isoString);
    if (Number.isNaN(dt.getTime())) {
      return "Fecha por verificar";
    }
    return DATE_CO_FORMATTER.format(dt);
  } catch {
    return "Fecha por verificar";
  }
}

export function clearEl(node) {
  while (node.firstChild) {
    node.removeChild(node.firstChild);
  }
}

export function el(tag, attrs = {}, children = []) {
  const node = document.createElement(tag);
  for (const [key, val] of Object.entries(attrs || {})) {
    if (val === null || val === undefined || val === false) {
      continue;
    }
    if (key === "class") {
      node.className = String(val);
    } else if (key === "text") {
      node.textContent = String(val);
    } else if (key.startsWith("on") && typeof val === "function") {
      node.addEventListener(key.slice(2).toLowerCase(), val);
    } else if (key === "dataset" && typeof val === "object") {
      for (const [dk, dv] of Object.entries(val)) {
        node.dataset[dk] = String(dv);
      }
    } else if (key === "value" && ("value" in node)) {
      node.value = String(val);
    } else if (val === true) {
      node.setAttribute(key, "");
    } else {
      node.setAttribute(key, String(val));
    }
  }

  const list = Array.isArray(children) ? children : [children];
  for (const child of list) {
    if (child === null || child === undefined || child === false) {
      continue;
    }
    if (typeof child === "string" || typeof child === "number") {
      node.appendChild(document.createTextNode(String(child)));
    } else {
      node.appendChild(child);
    }
  }
  return node;
}

export function svgIcon(name, extraClass = "") {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("class", `icon ${extraClass}`.trim());
  svg.setAttribute("aria-hidden", "true");
  const use = document.createElementNS("http://www.w3.org/2000/svg", "use");
  const safeName = String(name).replace(/[^a-z0-9-]/gi, "");
  use.setAttribute("href", `/static/vendor/lucide-sprite.svg#icon-${safeName}`);
  svg.appendChild(use);
  return svg;
}

export function applyCategoryTint(node, hexColor = "#3B82F6") {
  const safeHex = /^#[0-9A-Fa-f]{6}$/.test(String(hexColor || "").trim())
    ? String(hexColor).trim()
    : "#3B82F6";
  const r = parseInt(safeHex.slice(1, 3), 16);
  const g = parseInt(safeHex.slice(3, 5), 16);
  const b = parseInt(safeHex.slice(5, 7), 16);
  node.style.backgroundColor = `rgba(${r}, ${g}, ${b}, 0.15)`;
  node.style.borderColor = `rgba(${r}, ${g}, ${b}, 0.34)`;
  node.style.color = safeHex;
}

export function createPaymentBadge(metodo, ultimos4 = null) {
  const method = String(metodo || "otro").toLowerCase();
  const iconName =
    method === "nequi"
      ? "smartphone"
      : method === "efectivo"
      ? "banknote"
      : method === "tarjeta"
      ? "credit-card"
      : "receipt";
  const label = ultimos4 ? `${method.toUpperCase()} ···${ultimos4}` : method.toUpperCase();
  return el(
    "span",
    { class: `pay-badge ${method === "nequi" ? "pay-badge--nequi" : ""}` },
    [svgIcon(iconName, "icon-sm"), el("span", { text: label })]
  );
}

export function generateIdempotencyKey() {
  if (globalThis.crypto && typeof globalThis.crypto.randomUUID === "function") {
    return globalThis.crypto.randomUUID();
  }
  return `kora-${Date.now()}-${Math.random().toString(16).slice(2, 12)}`;
}
