"""Genera capturas WebP optimizadas para README.md usando MODO DEMO y datos ficticios.

Uso:
    python scripts/generate_readme_screenshots.py
"""

from __future__ import annotations

import io
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

from PIL import Image, ImageDraw
from playwright.sync_api import sync_playwright


ROOT_DIR = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT_DIR / "docs" / "screenshots"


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
    raise TimeoutError(f"El servidor no respondio en {url}")


def _launch_browser(pw):
    for attempt in (
        lambda: pw.chromium.launch(headless=True),
        lambda: pw.chromium.launch(channel="chrome", headless=True),
        lambda: pw.chromium.launch(channel="msedge", headless=True),
    ):
        try:
            return attempt()
        except Exception:
            continue
    raise RuntimeError("No se encontro Chromium/Chrome/Edge para Playwright.")


def _save_webp_optimized(png_bytes: bytes, dest: Path, max_bytes: int = 240_000) -> int:
    img = Image.open(io.BytesIO(png_bytes)).convert("RGB")
    for quality in (86, 78, 70, 62):
        buf = io.BytesIO()
        img.save(buf, format="WEBP", quality=quality, method=6)
        data = buf.getvalue()
        if len(data) <= max_bytes:
            dest.write_bytes(data)
            return len(data)
    dest.write_bytes(data)
    return len(data)


def _capture_flows(browser, base_url: str) -> list[tuple[str, int]]:
    saved: list[tuple[str, int]] = []
    viewport = {"width": 390, "height": 844}

    def new_ctx(theme: str):
        ctx = browser.new_context(
            viewport=viewport,
            device_scale_factor=2,
            is_mobile=True,
            has_touch=True,
            color_scheme=theme,
        )
        ctx.add_init_script(f"localStorage.setItem('korafin_theme', '{theme}');")
        return ctx

    # --- MODO OSCURO (principal: 8 pantallas) ---
    ctx_dark = new_ctx("dark")
    try:
        page = ctx_dark.new_page()
        page.goto(base_url, wait_until="networkidle")
        page.wait_for_selector("#view-authenticated:not(.hidden)", timeout=10000)
        page.wait_for_selector(".expense-row", timeout=10000)
        page.wait_for_timeout(450)
        saved.append(("inicio.webp", _save_webp_optimized(page.screenshot(full_page=False), OUT_DIR / "inicio.webp")))

        # FAB radial
        page.click("#btn-fab")
        page.wait_for_selector("#fab-radial.is-open", timeout=5000)
        page.wait_for_timeout(280)
        saved.append(("fab-radial.webp", _save_webp_optimized(page.screenshot(full_page=False), OUT_DIR / "fab-radial.webp")))

        # Escaner preview con factura sintetica
        page.click('[data-action="scan-factura"]')
        page.wait_for_selector("#sheet-backdrop:not(.hidden)", timeout=5000)
        with tempfile.TemporaryDirectory() as tmpdir:
            demo_img = Path(tmpdir) / "factura_demo.jpg"
            img = Image.new("RGB", (600, 760), (245, 247, 250))
            draw = ImageDraw.Draw(img)
            draw.rectangle([20, 20, 580, 740], outline=(31, 91, 255), width=4)
            draw.text((44, 64), "SUPERMERCADO ARA BOGOTA (DEMO)", fill=(15, 23, 42))
            draw.text((44, 140), "Arroz 1kg x2         $ 9.800", fill=(15, 23, 42))
            draw.text((44, 196), "Leche Entera 1L      $ 4.500", fill=(15, 23, 42))
            draw.text((44, 260), "TOTAL COP            $32.400", fill=(15, 23, 42))
            img.save(demo_img, format="JPEG", quality=88)

            page.set_input_files('#sheet-body input[type="file"]', str(demo_img))
            page.wait_for_selector('#sheet-body button[type="submit"]', timeout=10000)
            page.wait_for_timeout(350)
            saved.append(("escaner-preview.webp", _save_webp_optimized(page.screenshot(full_page=False), OUT_DIR / "escaner-preview.webp")))
        page.click("#btn-sheet-close")
        page.wait_for_timeout(250)

        # Mercado + comparador
        page.click('.dock-tab[data-tab="mercado"]')
        page.wait_for_selector(".market-item-row", timeout=8000)
        page.wait_for_timeout(400)
        saved.append(("mercado.webp", _save_webp_optimized(page.screenshot(full_page=False), OUT_DIR / "mercado.webp")))

        # Categorias con graficas (desplazando hasta #chart-categories para activar IntersectionObserver)
        page.click('.dock-tab[data-tab="categorias"]')
        page.wait_for_selector("#chart-categories", timeout=8000)
        page.locator("#chart-categories").scroll_into_view_if_needed()
        page.wait_for_timeout(850)
        saved.append(("categorias-graficas.webp", _save_webp_optimized(page.screenshot(full_page=False), OUT_DIR / "categorias-graficas.webp")))

        # Cuenta y Habeas Data
        page.click('.dock-tab[data-tab="cuenta"]')
        page.wait_for_selector('#tab-cuenta:not(.hidden)', timeout=5000)
        page.wait_for_timeout(350)
        saved.append(("cuenta.webp", _save_webp_optimized(page.screenshot(full_page=False), OUT_DIR / "cuenta.webp")))

        # Bienvenida (cerrando toast si aparece para toma limpia del onboarding)
        page.click("#btn-logout-local")
        page.wait_for_selector("#view-auth:not(.hidden)", timeout=5000)
        page.wait_for_timeout(250)
        toast_close = page.locator(".toast-pill button")
        if toast_close.count() > 0:
            toast_close.first.click()
            page.wait_for_timeout(250)
        saved.append(("bienvenida.webp", _save_webp_optimized(page.screenshot(full_page=False), OUT_DIR / "bienvenida.webp")))
    finally:
        ctx_dark.close()

    # --- MODO CLARO (3 pantallas clave) ---
    ctx_light = new_ctx("light")
    try:
        page = ctx_light.new_page()
        page.goto(base_url, wait_until="networkidle")
        page.wait_for_selector("#view-authenticated:not(.hidden)", timeout=10000)
        page.wait_for_selector(".expense-row", timeout=10000)
        page.wait_for_timeout(450)
        saved.append(("inicio-claro.webp", _save_webp_optimized(page.screenshot(full_page=False), OUT_DIR / "inicio-claro.webp")))

        page.click("#btn-fab")
        page.wait_for_selector("#fab-radial.is-open", timeout=5000)
        page.click('[data-action="scan-factura"]')
        page.wait_for_selector("#sheet-backdrop:not(.hidden)", timeout=5000)
        with tempfile.TemporaryDirectory() as tmpdir:
            demo_img = Path(tmpdir) / "factura_demo_light.jpg"
            img = Image.new("RGB", (600, 760), (245, 247, 250))
            draw = ImageDraw.Draw(img)
            draw.rectangle([20, 20, 580, 740], outline=(31, 91, 255), width=4)
            draw.text((44, 64), "SUPERMERCADO ARA BOGOTA (DEMO)", fill=(15, 23, 42))
            draw.text((44, 260), "TOTAL COP            $32.400", fill=(15, 23, 42))
            img.save(demo_img, format="JPEG", quality=88)

            page.set_input_files('#sheet-body input[type="file"]', str(demo_img))
            page.wait_for_selector('#sheet-body button[type="submit"]', timeout=10000)
            page.wait_for_timeout(350)
            saved.append(("escaner-preview-claro.webp", _save_webp_optimized(page.screenshot(full_page=False), OUT_DIR / "escaner-preview-claro.webp")))
        page.click("#btn-sheet-close")
        page.wait_for_timeout(250)

        page.click('.dock-tab[data-tab="mercado"]')
        page.wait_for_selector(".market-item-row", timeout=8000)
        page.wait_for_timeout(400)
        saved.append(("mercado-claro.webp", _save_webp_optimized(page.screenshot(full_page=False), OUT_DIR / "mercado-claro.webp")))
    finally:
        ctx_light.close()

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
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port), "--log-level", "warning"],
        cwd=str(ROOT_DIR),
        env=env,
    )
    try:
        _wait_for_server(f"{base_url}/healthz")
        with sync_playwright() as pw:
            browser = _launch_browser(pw)
            try:
                saved = _capture_flows(browser, base_url)
            finally:
                browser.close()
        total = sum(sz for _, sz in saved)
        for name, sz in saved:
            print(f"{name}: {sz/1024:.1f} KB")
        print(f"TOTAL_SCREENSHOTS: {len(saved)} files, {total/1024:.1f} KB ({total/(1024*1024):.2f} MB)")
        return 0
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


if __name__ == "__main__":
    raise SystemExit(main())
