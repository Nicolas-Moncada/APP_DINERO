/* Modulo de autenticacion Supabase Auth (Google PKCE), timeout de inactividad y limpieza privada. */

export class AuthController {
  constructor({ onSessionExpired, onToast }) {
    this.config = null;
    this.supabase = null;
    this.accessToken = null;
    this.inactivityTimer = null;
    this.onSessionExpired = onSessionExpired;
    this.onToast = onToast;
    this._activityBound = false;
  }

  async init(publicConfig) {
    this.config = publicConfig;
    if (publicConfig.demo_mode) {
      return { authenticated: true, demo: true };
    }

    if (!publicConfig.supabase_url || !publicConfig.supabase_anon_key || !globalThis.supabase) {
      throw new Error("Configuracion de autenticacion incompleta en el cliente.");
    }

    this.supabase = globalThis.supabase.createClient(
      publicConfig.supabase_url,
      publicConfig.supabase_anon_key,
      {
        auth: {
          flowType: "pkce",
          autoRefreshToken: true,
          persistSession: true,
          detectSessionInUrl: true,
        },
      }
    );

    const { data, error } = await this.supabase.auth.getSession();
    if (error) {
      throw error;
    }

    this.supabase.auth.onAuthStateChange((_event, session) => {
      this.accessToken = session ? session.access_token : null;
      if (!session && !this.config.demo_mode) {
        this.stopInactivityWatch();
      }
    });

    if (data && data.session) {
      this.accessToken = data.session.access_token;
      this.startInactivityWatch();
      return { authenticated: true, demo: false };
    }
    return { authenticated: false, demo: false };
  }

  async signInWithGoogle(onDemoEnter) {
    if (this.config && this.config.demo_mode) {
      if (typeof onDemoEnter === "function") {
        await onDemoEnter();
      }
      return;
    }
    if (!this.supabase) {
      throw new Error("Cliente Supabase no inicializado.");
    }
    const { error } = await this.supabase.auth.signInWithOAuth({
      provider: "google",
      options: {
        redirectTo: globalThis.location.origin,
        queryParams: {
          access_type: "offline",
          prompt: "select_account",
        },
      },
    });
    if (error) {
      throw error;
    }
  }

  getAuthHeaders() {
    if (this.config && this.config.demo_mode) {
      return {};
    }
    if (!this.accessToken) {
      return {};
    }
    return { Authorization: `Bearer ${this.accessToken}` };
  }

  startInactivityWatch() {
    if (!this.config || this.config.demo_mode) {
      return;
    }
    const timeoutMs = (this.config.inactivity_timeout_minutes || 15) * 60 * 1000;
    const resetTimer = () => {
      if (this.inactivityTimer) {
        clearTimeout(this.inactivityTimer);
      }
      this.inactivityTimer = setTimeout(() => {
        this.signOutLocal("Sesion cerrada por inactividad para proteger tus finanzas.");
      }, timeoutMs);
    };

    if (!this._activityBound) {
      this._activityBound = true;
      for (const evt of ["pointerdown", "keydown", "scroll", "touchstart"]) {
        globalThis.addEventListener(evt, resetTimer, { passive: true });
      }
      document.addEventListener("visibilitychange", () => {
        if (!document.hidden) {
          resetTimer();
        }
      });
    }
    resetTimer();
  }

  stopInactivityWatch() {
    if (this.inactivityTimer) {
      clearTimeout(this.inactivityTimer);
      this.inactivityTimer = null;
    }
  }

  async clearServiceWorkerPrivateState() {
    if ("serviceWorker" in navigator && navigator.serviceWorker.controller) {
      navigator.serviceWorker.controller.postMessage({ type: "CLEAR_PRIVATE_STATE" });
    }
    try {
      for (const k of Object.keys(localStorage)) {
        if (k.startsWith("sb-") && k.endsWith("-auth-token")) {
          localStorage.removeItem(k);
        }
      }
    } catch {
      // Ignorar restricciones de storage
    }
  }

  async signOutLocal(reason = "") {
    this.stopInactivityWatch();
    this.accessToken = null;
    if (this.supabase) {
      try {
        await this.supabase.auth.signOut({ scope: "local" });
      } catch {
        // Ignorar fallos de red al limpiar sesion local
      }
    }
    await this.clearServiceWorkerPrivateState();
    if (reason && this.onToast) {
      this.onToast(reason);
    }
    if (this.onSessionExpired) {
      this.onSessionExpired();
    }
  }

  async signOutAllDevices(apiFetch) {
    try {
      await apiFetch("/api/v1/auth/logout-all", { method: "POST" });
    } catch {
      // Continuar limpieza local
    }
    if (this.supabase) {
      try {
        await this.supabase.auth.signOut({ scope: "global" });
      } catch {
        // Ignorar si ya fue revocada en el servidor
      }
    }
    await this.signOutLocal("Sesion cerrada en todos los dispositivos.");
  }
}
