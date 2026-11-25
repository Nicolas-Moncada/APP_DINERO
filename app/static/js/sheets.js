/* Gestor de Bottom Sheets arrastrables con fisica/inercia, puntos de anclaje y accesibilidad. */

import { clearEl } from "./dom.js";

export class BottomSheetManager {
  constructor() {
    this.backdrop = document.getElementById("sheet-backdrop");
    this.panel = document.getElementById("sheet-panel");
    this.handle = document.getElementById("sheet-handle");
    this.titleEl = document.getElementById("sheet-title");
    this.bodyEl = document.getElementById("sheet-body");
    this.closeBtn = document.getElementById("btn-sheet-close");
    this._startY = null;
    this._startTime = 0;
    this._deltaY = 0;
    this._lastFocus = null;
    this._onCloseHook = null;

    this._bindEvents();
  }

  _bindEvents() {
    this.closeBtn.addEventListener("click", () => this.close());
    this.backdrop.addEventListener("click", (evt) => {
      if (evt.target === this.backdrop) {
        this.close();
      }
    });
    document.addEventListener("keydown", (evt) => {
      if (evt.key === "Escape" && !this.backdrop.classList.contains("hidden")) {
        this.close();
      }
    });

    this.handle.addEventListener("pointerdown", (evt) => {
      this._startY = evt.clientY;
      this._startTime = performance.now();
      this._deltaY = 0;
      this.panel.style.willChange = "transform";
      this.panel.style.transition = "none";
      this.handle.setPointerCapture(evt.pointerId);
    });

    this.handle.addEventListener("pointermove", (evt) => {
      if (this._startY === null) {
        return;
      }
      const dy = evt.clientY - this._startY;
      this._deltaY = dy;
      const clamped = dy >= 0 ? dy : Math.max(-44, dy * 0.35);
      this.panel.style.transform = `translate3d(0, ${clamped}px, 0)`;
    });

    const finishDrag = () => {
      if (this._startY === null) {
        return;
      }
      const elapsed = Math.max(16, performance.now() - this._startTime);
      const velocity = this._deltaY / elapsed;
      const dy = this._deltaY;
      this._startY = null;
      this._deltaY = 0;
      this.panel.style.transition = "";
      this.panel.style.transform = "";
      this.panel.style.willChange = "auto";

      if (dy > 95 || velocity > 0.55) {
        this.close();
      } else if (dy < -55) {
        this.panel.classList.add("is-expanded");
      } else if (dy > 25) {
        this.panel.classList.remove("is-expanded");
      }
    };

    this.handle.addEventListener("pointerup", finishDrag);
    this.handle.addEventListener("pointercancel", finishDrag);

    this.panel.addEventListener("focusin", (evt) => {
      const target = evt.target;
      if (target && (target.tagName === "INPUT" || target.tagName === "SELECT")) {
        setTimeout(() => {
          target.scrollIntoView({ behavior: "smooth", block: "center" });
        }, 160);
      }
    });
  }

  open({ title, content, onClose = null }) {
    if (typeof this._onCloseHook === "function") {
      this._onCloseHook();
    }
    this._onCloseHook = onClose;
    this._lastFocus = document.activeElement;
    this.titleEl.textContent = title;
    clearEl(this.bodyEl);
    this.bodyEl.appendChild(content);
    this.panel.classList.remove("is-expanded");
    this.backdrop.classList.remove("hidden");
    document.body.classList.add("has-modal-open");
    this.panel.scrollTop = 0;
    this.closeBtn.focus();
  }

  close() {
    if (typeof this._onCloseHook === "function") {
      try {
        this._onCloseHook();
      } catch {
        // Ignorar errores de limpieza secundaria
      }
      this._onCloseHook = null;
    }
    this.backdrop.classList.add("hidden");
    document.body.classList.remove("has-modal-open");
    clearEl(this.bodyEl);
    this.panel.classList.remove("is-expanded");
    this.panel.style.transform = "";
    this.panel.style.willChange = "auto";
    if (this._lastFocus && typeof this._lastFocus.focus === "function") {
      this._lastFocus.focus();
    }
  }
}
