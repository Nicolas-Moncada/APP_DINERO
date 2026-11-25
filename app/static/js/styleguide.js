/* Interacciones ligeras del Style Guide estatico (sin scripts inline ni eval). */

document.addEventListener("DOMContentLoaded", () => {
  const themeBtn = document.getElementById("sg-toggle-theme");
  const themeLabel = document.getElementById("sg-theme-label");
  const root = document.documentElement;

  const syncThemeLabel = () => {
    const current = root.dataset.theme === "light" ? "light" : "dark";
    themeLabel.textContent = current === "light" ? "Modo Claro (#E9EEF7)" : "Modo Oscuro (#141A26)";
  };

  root.dataset.theme = root.dataset.theme || "dark";
  syncThemeLabel();

  themeBtn.addEventListener("click", () => {
    root.dataset.theme = root.dataset.theme === "light" ? "dark" : "light";
    syncThemeLabel();
  });

  // Tabs segmentadas interactivas
  document.querySelectorAll(".sg-segmented .sg-seg-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      btn.parentElement.querySelectorAll(".sg-seg-btn").forEach((b) => {
        b.classList.remove("is-active");
        b.setAttribute("aria-selected", "false");
      });
      btn.classList.add("is-active");
      btn.setAttribute("aria-selected", "true");
    });
  });

  // Mosaicos de categoria interactivos
  document.querySelectorAll(".sg-cat-tile").forEach((tile) => {
    tile.addEventListener("click", () => {
      tile.parentElement.querySelectorAll(".sg-cat-tile").forEach((t) => t.classList.remove("is-active"));
      tile.classList.add("is-active");
    });
  });

  // Stepper demo
  const qtyEl = document.getElementById("sg-stepper-qty");
  let qty = 2;
  document.getElementById("sg-step-minus").addEventListener("click", () => {
    qty = Math.max(1, qty - 1);
    qtyEl.textContent = String(qty);
  });
  document.getElementById("sg-step-plus").addEventListener("click", () => {
    qty = Math.min(20, qty + 1);
    qtyEl.textContent = String(qty);
  });
});
