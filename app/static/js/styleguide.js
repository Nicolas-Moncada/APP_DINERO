/* Interacciones del Style Guide estatico en Modo Oscuro Exclusivo. */

document.addEventListener("DOMContentLoaded", () => {
  document.documentElement.dataset.theme = "dark";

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
