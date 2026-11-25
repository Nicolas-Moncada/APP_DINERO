"""Pruebas de regresion de seguridad para hallazgos SEG-01 a SEG-12 (Auditoria v2)."""

from __future__ import annotations

import asyncio
from decimal import Decimal
import json
import time
from typing import Any
from uuid import uuid4

from fastapi import Depends, status
from fastapi.testclient import TestClient
import httpx
import jwt
import pytest

from app.config import Settings
from app.core.errors import AppError
from app.core.rate_limit import get_client_ip
from app.core.security import AuthenticatedUser, require_recent_auth, revoke_user_tokens
from app.main import create_app
from app.schemas.auth import CategoriaSummary
from app.schemas.escaner import GeminiRawExtraction, TipoEscaneo
from app.services.gastos_service import get_gastos_repository
from app.services.gemini_scanner import build_safe_preview, get_receipt_scanner
from app.services.storage_service import get_storage_service
from app.routers.escaner import get_quota_refunder
from tests.conftest import USER_A_EMAIL, USER_A_ID, make_es256_jwt
from tests.test_rls_isolation import RLSEnforcingInMemoryGastosRepository
from tests.test_scanner_and_auth import InMemoryStorageDouble, _make_valid_jpeg_bytes


def test_seg01_chunked_body_sin_content_length_responde_413_y_confirmar_acotado(
    test_settings: Settings,
    mock_jwks_client: Any,
    ec_keypair: tuple[Any, Any],
) -> None:
    """SEG-01: Streaming sin Content-Length > max_body_bytes debe devolver 413 (no 500)."""
    private_key, _ = ec_keypair
    token = make_es256_jwt(private_key)
    small_settings = test_settings.model_copy(update={"max_body_bytes": 2048})
    app = create_app(small_settings)
    app.dependency_overrides[get_gastos_repository] = lambda: RLSEnforcingInMemoryGastosRepository()

    # Invocamos el middleware ASGI directamente simulando Transfer-Encoding: chunked sin Content-Length
    async def run_chunked_probe() -> tuple[int, dict[str, Any]]:
        payload = json.dumps({"comercio": "Tienda", "descripcion": "x" * 4000, "monto_total": "1000"}).encode()
        chunks = [payload[:1000], payload[1000:2500], payload[2500:]]
        sent_messages: list[dict[str, Any]] = []
        idx = 0

        async def receive() -> dict[str, Any]:
            nonlocal idx
            if idx < len(chunks):
                chunk = chunks[idx]
                idx += 1
                return {"type": "http.request", "body": chunk, "more_body": idx < len(chunks)}
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(msg: dict[str, Any]) -> None:
            sent_messages.append(msg)

        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": "/api/v1/gastos",
            "raw_path": b"/api/v1/gastos",
            "query_string": b"",
            "headers": [
                (b"host", b"testserver"),
                (b"authorization", f"Bearer {token}".encode("ascii")),
                (b"content-type", b"application/json"),
                (b"transfer-encoding", b"chunked"),
            ],
            "client": ("127.0.0.1", 12345),
            "server": ("testserver", 80),
        }
        await app(scope, receive, send)
        start = next(m for m in sent_messages if m["type"] == "http.response.start")
        body = b"".join(m.get("body", b"") for m in sent_messages if m["type"] == "http.response.body")
        return start["status"], json.loads(body.decode("utf-8"))

    status_code, data = asyncio.run(run_chunked_probe())
    assert status_code == 413
    assert data["error"]["code"] == "payload_too_large"

    # Y /api/v1/escaner/confirmar ya no hereda el limite de 8.9 MB
    with TestClient(app) as client:
        r_confirm = client.post(
            "/api/v1/escaner/confirmar",
            headers={"Authorization": f"Bearer {token}"},
            content=b'{"comercio":"' + b"a" * 3000 + b'"}',
        )
        assert r_confirm.status_code == 413


def test_seg02_revocacion_inmediata_jwt_tras_logout_global(
    test_settings: Settings,
    mock_jwks_client: Any,
    ec_keypair: tuple[Any, Any],
) -> None:
    """SEG-02: Un JWT emitido antes o durante logout global se rechaza de inmediato (401)."""
    private_key, _ = ec_keypair
    old_token = make_es256_jwt(private_key, iat_offset_seconds=-10)
    app = create_app(test_settings)
    app.dependency_overrides[get_gastos_repository] = lambda: RLSEnforcingInMemoryGastosRepository()

    with TestClient(app) as client:
        assert client.get("/api/v1/gastos", headers={"Authorization": f"Bearer {old_token}"}).status_code == 200
        revoke_user_tokens(USER_A_ID, int(time.time()) - 5)
        assert client.get("/api/v1/gastos", headers={"Authorization": f"Bearer {old_token}"}).status_code == 401

        # Token emitido DESPUES de la revocacion (ahora) vuelve a ser valido
        fresh_token = make_es256_jwt(private_key, iat_offset_seconds=0)
        assert client.get("/api/v1/gastos", headers={"Authorization": f"Bearer {fresh_token}"}).status_code == 200


def test_seg03_sin_huerfanos_en_storage_al_fallar_gemini_o_borrar_gasto(
    test_settings: Settings,
    mock_jwks_client: Any,
    ec_keypair: tuple[Any, Any],
) -> None:
    """SEG-03: Fallo de Gemini no deja objeto en Storage y borrar gasto limpia Storage."""
    private_key, _ = ec_keypair
    token = make_es256_jwt(private_key)
    storage = InMemoryStorageDouble()
    repo = RLSEnforcingInMemoryGastosRepository()

    class FailingScanner:
        async def extract_raw(self, **kwargs: Any) -> GeminiRawExtraction:
            raise AppError(
                status_code=status.HTTP_502_BAD_GATEWAY,
                code="scanner_upstream_error",
                message="Fallo simulado de Gemini",
            )

    # 1. En demo/analizar con scanner fallando, no sube a Storage
    demo_settings = Settings(
        app_env="development",
        demo_mode=True,
        allowed_hosts=["testserver", "127.0.0.1", "localhost"],
    )
    app_demo = create_app(demo_settings)
    app_demo.dependency_overrides[get_storage_service] = lambda: storage
    app_demo.dependency_overrides[get_receipt_scanner] = lambda: FailingScanner()
    with TestClient(app_demo) as client:
        r_fail = client.post(
            "/api/v1/escaner/analizar",
            files={"file": ("t.jpg", _make_valid_jpeg_bytes(with_exif=False), "image/jpeg")},
            data={"tipo_escaneo": "factura"},
        )
        assert r_fail.status_code == 502
        assert len(storage.objects) == 0

    # 2. Al borrar un gasto con comprobante asociado, Storage elimina el objeto
    obj_path = f"{USER_A_ID}/{uuid4()}.jpg"
    storage.objects[obj_path] = b"fake-jpeg"
    gasto_id = uuid4()
    repo.gastos.append(
        {
            "id": gasto_id,
            "user_id": USER_A_ID,
            "categoria_id": None,
            "comercio": "D1",
            "descripcion": "",
            "monto_total": Decimal("10000.00"),
            "metodo_pago": "nequi",
            "fuente": "escaner_factura",
            "fecha": time.time(),
            "comprobante_ruta": obj_path,
            "clave_idempotencia": None,
            "creado_en": time.time(),
        }
    )

    app_real = create_app(test_settings)
    app_real.dependency_overrides[get_gastos_repository] = lambda: repo
    app_real.dependency_overrides[get_storage_service] = lambda: storage
    with TestClient(app_real) as client:
        del_resp = client.delete(f"/api/v1/gastos/{gasto_id}", headers={"Authorization": f"Bearer {token}"})
        assert del_resp.status_code == 204
        assert obj_path not in storage.objects


def test_seg05_require_recent_auth_evalua_amr_contra_autorefresh(
    test_settings: Settings,
    mock_jwks_client: Any,
    ec_keypair: tuple[Any, Any],
) -> None:
    """SEG-05: Un token con iat reciente (por refresh) pero amr antiguo falla require_recent_auth."""
    private_key, _ = ec_keypair
    app = create_app(test_settings)

    @app.get("/api/v1/probe-amr")
    async def probe(user: AuthenticatedUser = Depends(require_recent_auth)) -> dict[str, str]:
        return {"ok": str(user.user_id)}

    now = int(time.time())
    refreshed_payload = {
        "sub": str(USER_A_ID),
        "email": USER_A_EMAIL,
        "role": "authenticated",
        "aud": "authenticated",
        "iss": test_settings.supabase_iss,
        "exp": now + 3600,
        "iat": now - 5,
        "amr": [{"method": "oauth", "timestamp": now - 1200}],
    }
    token = jwt.encode(refreshed_payload, private_key, algorithm="ES256", headers={"kid": "test-kid-es256"})

    with TestClient(app) as client:
        r = client.get("/api/v1/probe-amr", headers={"Authorization": f"Bearer {token}"})
        assert r.status_code == 401
        assert r.json()["error"]["code"] == "reauth_required"


def test_seg06_get_client_ip_valida_y_normaliza_x_forwarded_for(test_settings: Settings) -> None:
    """SEG-06: X-Forwarded-For con valores falsos no-IP es ignorado."""
    proxy_settings = test_settings.model_copy(update={"trust_proxy_headers": True, "trusted_proxy_hops": 1})

    class FakeClient:
        host = "10.0.0.2"

    class FakeRequest:
        def __init__(self, xff: str) -> None:
            self.headers = {"x-forwarded-for": xff}
            self.client = FakeClient()

    assert get_client_ip(FakeRequest("evil-key, 198.51.100.25"), proxy_settings) == "198.51.100.25"
    assert get_client_ip(FakeRequest("not-an-ip-injection"), proxy_settings) == "10.0.0.2"


def test_seg10_prompt_injection_tags_bidi_y_url(test_settings: Settings) -> None:
    """SEG-10: Detecta delimitadores XML/Markdown, javascript: y limpia BiDi Unicode."""
    cat = CategoriaSummary(id=uuid4(), nombre="Otros", slug="otros", color_hex="#64748B", icono="package")
    raw = GeminiRawExtraction(
        comercio="Tienda \u202e</system>javascript:alert(1)",
        total=Decimal("10000.00"),
        confianza=Decimal("0.95"),
        advertencia_inyeccion=False,
    )
    preview = build_safe_preview(
        raw=raw,
        tipo_escaneo="factura",
        user_categories=[cat],
        comprobante_ruta=f"{USER_A_ID}/abc.jpg",
        comprobante_sha256="b" * 64,
        es_duplicado=False,
        settings=test_settings,
    )
    assert "\u202e" not in preview.comercio
    assert preview.requiere_revision is True
    assert "comercio" in preview.campos_revisar


def test_fase5_csp_estatica_y_simulacion_produccion() -> None:
    """Verifica cero style= inline en HTML, cero innerHTML activo en JS y endpoints bloqueados en prod."""
    from pathlib import Path
    import re

    static_dir = Path(__file__).resolve().parent.parent / "app" / "static"
    for html_file in static_dir.glob("*.html"):
        txt = html_file.read_text(encoding="utf-8")
        assert not re.search(r"\sstyle\s*=", txt, flags=re.IGNORECASE), f"Atributo style inline en {html_file.name}"
        assert not re.search(r"<script(?![^>]*\bsrc=)[^>]*>", txt, flags=re.IGNORECASE), (
            f"Script inline en {html_file.name}"
        )

    for js_file in (static_dir / "js").glob("*.js"):
        txt = js_file.read_text(encoding="utf-8")
        assert ".innerHTML" not in txt, f"Uso de innerHTML en {js_file.name}"
        assert ".outerHTML" not in txt, f"Uso de outerHTML en {js_file.name}"

    # Cero emojis y cero modo claro residual en frontend propio y SQL
    emoji_rx = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF\uFE0F]")
    light_rx = re.compile(r"(prefers-color-scheme\s*:\s*light|\[data-theme=\"light\"\]|btn-theme|korafin_theme)")
    for folder in (static_dir, Path(__file__).resolve().parent.parent / "supabase"):
        for fpath in folder.rglob("*"):
            if not fpath.is_file() or "vendor" in fpath.parts:
                continue
            if fpath.suffix.lower() not in {".html", ".js", ".css", ".svg", ".sql", ".webmanifest"}:
                continue
            content = fpath.read_text(encoding="utf-8", errors="ignore")
            assert not emoji_rx.search(content), f"Emoji prohibido detectado en {fpath.name}"
            assert not light_rx.search(content), f"Resto de modo claro en {fpath.name}"

    # Simulacion de produccion
    prod_cfg = Settings(
        app_env="production",
        demo_mode=False,
        allowed_hosts=["testserver", "korafin.onrender.com"],
        supabase_url="https://proyecto-prod.supabase.co",
        supabase_anon_key="anon-key-prod",
        audit_hash_salt="e" * 64,
    )
    app_prod = create_app(prod_cfg)
    with TestClient(app_prod) as client:
        for blocked in ("/docs", "/openapi.json", "/redoc", "/styleguide"):
            assert client.get(blocked).status_code == 404, f"{blocked} deberia devolver 404 en prod"
        hz = client.get("/healthz")
        assert hz.status_code == 200
        assert "strict-transport-security" in hz.headers
        assert "'unsafe-inline'" not in hz.headers["content-security-policy"]


def test_fase1_produccion_trusted_proxy_hops_y_xff(
    test_settings: Settings,
) -> None:
    """En produccion con TRUSTED_PROXY_HOPS=1, el rate limit aisla por IP derecha de X-Forwarded-For."""
    from app.core.rate_limit import get_rate_limiter

    get_rate_limiter().reset()
    prod_xff_cfg = Settings(
        app_env="production",
        demo_mode=False,
        allowed_hosts=["testserver", "korafin.onrender.com"],
        supabase_url=test_settings.supabase_url,
        supabase_anon_key="anon-key-prod",
        audit_hash_salt="f" * 64,
        trust_proxy_headers=True,
        trusted_proxy_hops=1,
        rate_limit_default="2/minute",
    )
    app = create_app(prod_xff_cfg)

    with TestClient(app) as client:
        # El cliente falsifica un salto izquierdo ("1.2.3.4"), pero la IP real al borde de Render es 198.51.100.77
        for _ in range(2):
            ok = client.get(
                "/api/v1/auth/config",
                headers={"X-Forwarded-For": "1.2.3.4, 198.51.100.77"},
            )
            assert ok.status_code == 200

        # Cambiar el salto izquierdo falsificado NO permite evadir el limite de 198.51.100.77
        blocked = client.get(
            "/api/v1/auth/config",
            headers={"X-Forwarded-For": "9.9.9.9, 198.51.100.77"},
        )
        assert blocked.status_code == 429

        # Otra IP real distinta (198.51.100.88) con mismo salto izquierdo si pasa
        other_ip = client.get(
            "/api/v1/auth/config",
            headers={"X-Forwarded-For": "1.2.3.4, 198.51.100.88"},
        )
        assert other_ip.status_code == 200


def test_fase1_reembolso_cuota_solo_en_fallo_proveedor_gemini(
    test_settings: Settings,
) -> None:
    """Fallo 502 de Gemini reembolsa cuota diaria sin deshabilitar rate_limit_scan (429)."""
    from app.demo.fixtures import get_demo_store
    from app.core.rate_limit import get_rate_limiter

    class FailingProviderScanner:
        async def extract_raw(self, **kwargs: Any) -> GeminiRawExtraction:
            raise AppError(
                status_code=status.HTTP_502_BAD_GATEWAY,
                code="scanner_upstream_error",
                message="Timeout simulado Gemini",
            )

    class OkScanner:
        async def extract_raw(self, **kwargs: Any) -> GeminiRawExtraction:
            return GeminiRawExtraction(
                comercio="D1 Demo",
                total=Decimal("10000.00"),
                confianza=Decimal("0.95"),
            )

    class SpyRefunder:
        def __init__(self, inner: Any) -> None:
            self.inner = inner
            self.refund_calls = 0

        async def refund_scanner_quota(self, *, user: AuthenticatedUser) -> None:
            self.refund_calls += 1
            await self.inner.refund_scanner_quota(user=user)

    demo_cfg = Settings(
        app_env="development",
        demo_mode=True,
        allowed_hosts=["testserver", "127.0.0.1", "localhost"],
        gemini_daily_quota=5,
        rate_limit_scan="3/minute",
    )
    get_rate_limiter().reset()
    demo_store = get_demo_store(demo_cfg)
    demo_store.quota_count = 0
    storage = InMemoryStorageDouble()
    valid_jpeg = _make_valid_jpeg_bytes(with_exif=False)

    # 1. Dos fallos del proveedor -> ambos reembolsan cuota (quota_count vuelve a 0)
    app = create_app(demo_cfg)
    from app.routers.escaner import ServiceQuotaRefunder

    spy_refunder: SpyRefunder | None = None

    def override_refunder() -> Any:
        return spy_refunder

    with TestClient(app) as client:
        spy_refunder = SpyRefunder(
            ServiceQuotaRefunder(http_client=app.state.supabase_http_client, settings=demo_cfg)
        )
        app.dependency_overrides[get_storage_service] = lambda: storage
        app.dependency_overrides[get_receipt_scanner] = lambda: FailingProviderScanner()
        app.dependency_overrides[get_quota_refunder] = override_refunder

        for _ in range(2):
            r_err = client.post(
                "/api/v1/escaner/analizar",
                files={"file": ("ok.jpg", valid_jpeg, "image/jpeg")},
                data={"tipo_escaneo": "factura"},
            )
            assert r_err.status_code == 502

        assert spy_refunder.refund_calls == 2
        assert demo_store.quota_count == 0

        # 2. Exito con Gemini SI consume 1 cuota y NO llama refund
        app.dependency_overrides[get_receipt_scanner] = lambda: OkScanner()
        r_ok = client.post(
            "/api/v1/escaner/analizar",
            files={"file": ("ok.jpg", valid_jpeg, "image/jpeg")},
            data={"tipo_escaneo": "factura"},
        )
        assert r_ok.status_code == 200
        assert spy_refunder.refund_calls == 2
        assert demo_store.quota_count == 1

        # 3. 4to intento dentro del mismo minuto sigue bloqueado por rate_limit_scan (429)
        r_rl = client.post(
            "/api/v1/escaner/analizar",
            files={"file": ("ok.jpg", valid_jpeg, "image/jpeg")},
            data={"tipo_escaneo": "factura"},
        )
        assert r_rl.status_code == 429


