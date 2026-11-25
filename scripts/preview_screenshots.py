"""Genera capturas moviles automaticas en modo claro y oscuro usando Playwright.

Uso:
    python scripts/preview_screenshots.py

Guarda los PNG resultantes en docs/previews/ (incluido en .gitignore).
Solo ejecuta con APP_ENV=development y DEMO_MODE=true sobre 127.0.0.1.
"""

from __future__ import annotations

import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import urllib.request

import tempfile
from playwright.sync_api import Page, sync_playwright


ROOT_DIR = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT_DIR / "docs" / "previews"


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait_for_server(url: str, timeout_s: float = 20.0) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=1.5) as resp:
                if resp.status == 200:
                    return
        except Exception:
            time.sleep(0.25)
    raise TimeoutError(f"El servidor local no respondio en {url}")


def _launch_browser(playwright):
    # Intentar Chromium incluido de Playwright; si falta, usar Chrome o Edge local en Windows
    for attempt in (
        lambda: playwright.chromium.launch(headless=True),
        lambda: playwright.chromium.launch(channel="chrome", headless=True),
        lambda: playwright.chromium.launch(channel="msedge", headless=True),
    ):
        try:
            return attempt()
        except Exception:
            continue
    raise RuntimeError("No se encontro navegador Chromium/Chrome/Edge para Playwright.")


def _capture_device_theme(
    browser,
    *,
    base_url: str,
    device_name: str,
    viewport: dict[str, int],
    scale: int,
    theme: str,
) -> list[Path]:
    saved: list[Path] = []
    context = browser.new_context(
        viewport=viewport,
        device_scale_factor=scale,
        is_mobile=True,
        has_touch=True,
        color_scheme="dark" if theme == "dark" else "light",
    )
    context.add_init_script(f"localStorage.setItem('korafin_theme', '{theme}');")
    page: Page = context.new_page()

    # Captura del style guide antes de cualquier interacción
    page.goto(f"{base_url}/styleguide", wait_until="networkidle")
    p_style = OUT_DIR / f"{device_name}_{theme}_00_styleguide.png"
    page.screenshot(path=str(p_style), full_page=False)
    saved.append(p_style)

    try:
        # 1. Pantalla principal autenticada (Modo Demo local)
        page.goto(base_url, wait_until="networkidle")
        page.wait_for_selector("#view-authenticated:not(.hidden)")
        page.wait_for_selector(".expense-row")
        p_home = OUT_DIR / f"{device_name}_{theme}_01_inicio.png"
        page.screenshot(path=str(p_home), full_page=False)
        saved.append(p_home)

        # 2. Menu radial del FAB
        page.click("#btn-fab")
        page.wait_for_selector("#fab-radial.is-open")
        p_fab = OUT_DIR / f"{device_name}_{theme}_02_fab_radial.png"
        page.screenshot(path=str(p_fab), full_page=False)
        saved.append(p_fab)

        # 3. Guia del escaner IA
        page.click('[data-action="scan-factura"]')
        page.wait_for_selector("#sheet-backdrop:not(.hidden)")
        p_scan = OUT_DIR / f"{device_name}_{theme}_03_escaner_guia.png"
        page.screenshot(path=str(p_scan), full_page=False)
        saved.append(p_scan)

        # 4. Previsualizacion editable tras analizar comprobante sintetico
        with tempfile.TemporaryDirectory() as tmpdir:
            demo_img = Path(tmpdir) / "preview_receipt.jpg"
            from PIL import Image, ImageDraw

            img = Image.new("RGB", (600, 760), (245, 247, 250))
            draw = ImageDraw.Draw(img)
            draw.rectangle([20, 20, 580, 740], outline=(99, 102, 241), width=4)
            draw.text((40, 60), "SUPERMERCADO ARA BOGOTA", fill=(15, 23, 42))
            draw.text((40, 140), "Arroz 1kg x2    $9.800", fill=(15, 23, 42))
            draw.text((40, 200), "TOTAL          $32.400", fill=(15, 23, 42))
            img.save(demo_img, format="JPEG")

            page.set_input_files('#sheet-body input[type="file"]', str(demo_img))
            page.wait_for_selector('#sheet-body button[type="submit"]', timeout=10000)
            p_preview = OUT_DIR / f"{device_name}_{theme}_04_escaner_preview.png"
            page.screenshot(path=str(p_preview), full_page=False)
            saved.append(p_preview)
        page.click("#btn-sheet-close")

        # 5. Lista de mercado y comparador hibrido (Modulo B)
        page.click('[data-tab="mercado"]')
        page.wait_for_selector(".market-item-row", timeout=8000)
        page.wait_for_timeout(400)
        p_mercado = OUT_DIR / f"{device_name}_{theme}_05_mercado_lista.png"
        page.screenshot(path=str(p_mercado), full_page=False)
        saved.append(p_mercado)

        page.click('#tab-mercado button:has-text("Comparar precio")')
        page.wait_for_selector("#sheet-backdrop:not(.hidden)")
        page.fill('#sheet-body input[type="search"]', "leche")
        page.click('#sheet-body button[type="submit"]')
        page.wait_for_selector(".offer-card--best", timeout=8000)
        p_comp = OUT_DIR / f"{device_name}_{theme}_06_comparador_precios.png"
        page.screenshot(path=str(p_comp), full_page=False)
        saved.append(p_comp)
        page.click("#btn-sheet-close")

        # 6. Dashboard analitico, Chart.js, mapa de calor y categorias + modo privado
        page.click('[data-tab="categorias"]')
        page.wait_for_selector("#chart-categories", timeout=8000)
        page.wait_for_timeout(450)
        p_cats_charts = OUT_DIR / f"{device_name}_{theme}_07_dashboard_graficas.png"
        page.screenshot(path=str(p_cats_charts), full_page=False)
        saved.append(p_cats_charts)

        page.click("#btn-privacy")
        p_cats_priv = OUT_DIR / f"{device_name}_{theme}_08_categorias_privado.png"
        page.screenshot(path=str(p_cats_priv), full_page=False)
        saved.append(p_cats_priv)

        # 7. Pantalla de bienvenida / Google OAuth PKCE (cerrando sesion demo local)
        page.click('[data-tab="cuenta"]')
        page.wait_for_timeout(350)
        page.click("#btn-logout-local")
        page.wait_for_selector("#view-auth:not(.hidden)")
        p_auth = OUT_DIR / f"{device_name}_{theme}_09_bienvenida.png"
        page.screenshot(path=str(p_auth), full_page=False)
        saved.append(p_auth)
    finally:
        context.close()

    return saved


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    port = _find_free_port()
    base_url = f"http://127.0.0.1:{port}"

    env = os.environ.copy()
    env["APP_ENV"] = "development"
    env["DEMO_MODE"] = "true"
    env["ALLOWED_HOSTS"] = "127.0.0.1,localhost"

    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--log-level",
            "warning",
        ],
        cwd=str(ROOT_DIR),
        env=env,
    )

    try:
        _wait_for_server(f"{base_url}/healthz")
        devices = [
            ("iphone14", {"width": 390, "height": 844}, 3),
            ("pixel7", {"width": 412, "height": 915}, 2),
        ]
        all_files: list[Path] = []
        with sync_playwright() as pw:
            browser = _launch_browser(pw)
            try:
                for dev_name, vp, scale in devices:
                    for theme in ("light", "dark"):
                        all_files.extend(
                            _capture_device_theme(
                                browser,
                                base_url=base_url,
                                device_name=dev_name,
                                viewport=vp,
                                scale=scale,
                                theme=theme,
                            )
                        )
            finally:
                browser.close()

        for file_path in all_files:
            print(f"Captura guardada: {file_path.relative_to(ROOT_DIR)}")
        return 0
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


if __name__ == "__main__":
    raise SystemExit(main())
