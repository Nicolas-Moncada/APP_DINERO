"""Pruebas de autenticacion JWT, cabeceras OWASP, rate limit y redaccion de logs."""

from __future__ import annotations

import logging
import time
from typing import Any

from fastapi.testclient import TestClient
import jwt

from app.config import Settings
from app.core.logging import SensitiveDataFilter, redact_sensitive_text
from app.main import create_app
from app.services.gastos_service import get_gastos_repository
from tests.conftest import USER_A_EMAIL, USER_A_ID, make_es256_jwt
from tests.test_rls_isolation import RLSEnforcingInMemoryGastosRepository


def _build_client(settings: Settings) -> TestClient:
    app = create_app(settings)
    repo = RLSEnforcingInMemoryGastosRepository()
    app.dependency_overrides[get_gastos_repository] = lambda: repo
    return TestClient(app)


def test_healthz_minimo_y_cabeceras_seguridad(test_settings: Settings) -> None:
    with _build_client(test_settings) as client:
        resp = client.get("/healthz")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}
    assert "x-request-id" in resp.headers
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert resp.headers["x-frame-options"] == "DENY"
    assert resp.headers["referrer-policy"] == "strict-origin-when-cross-origin"
    assert resp.headers["cross-origin-opener-policy"] == "same-origin"
    assert resp.headers["cross-origin-resource-policy"] == "same-origin"
    csp = resp.headers["content-security-policy"]
    assert "script-src 'self'" in csp
    assert "'unsafe-inline'" not in csp
    assert "object-src 'none'" in csp
    assert "frame-ancestors 'none'" in csp


def test_docs_desactivados_en_produccion() -> None:
    prod_settings = Settings(
        app_env="production",
        demo_mode=False,
        allowed_hosts=["testserver", "korafin.onrender.com"],
        supabase_url="https://proyecto-prod.supabase.co",
        supabase_anon_key="anon-key-prod",
        audit_hash_salt="d" * 64,
    )
    app = create_app(prod_settings)
    with TestClient(app) as client:
        assert client.get("/docs").status_code == 404
        assert client.get("/openapi.json").status_code == 404
        assert client.get("/styleguide").status_code == 404
        health = client.get("/healthz")
        assert health.status_code == 200
        assert "strict-transport-security" in health.headers


def test_jwt_rechazos_genericos_401(
    test_settings: Settings,
    mock_jwks_client: Any,
    ec_keypair: tuple[Any, Any],
) -> None:
    private_key, _ = ec_keypair
    with _build_client(test_settings) as client:
        # 1. Sin token
        r_no_auth = client.get("/api/v1/gastos")
        assert r_no_auth.status_code == 401
        assert r_no_auth.json()["error"]["code"] == "unauthorized"

        # 2. Token expirado
        expired = make_es256_jwt(private_key, exp_offset_seconds=-120)
        r_exp = client.get("/api/v1/gastos", headers={"Authorization": f"Bearer {expired}"})
        assert r_exp.status_code == 401

        # 3. Token manipulado (payload alterado tras firma)
        valid = make_es256_jwt(private_key)
        parts = valid.split(".")
        tampered = f"{parts[0]}.{parts[1][:-2]}aa.{parts[2]}"
        r_tamper = client.get("/api/v1/gastos", headers={"Authorization": f"Bearer {tampered}"})
        assert r_tamper.status_code == 401

        # 4. Token alg=none
        none_token = jwt.encode(
            {
                "sub": str(USER_A_ID),
                "email": USER_A_EMAIL,
                "role": "authenticated",
                "aud": "authenticated",
                "iss": test_settings.supabase_iss,
                "exp": int(time.time()) + 300,
            },
            key=None,
            algorithm="none",
        )
        r_none = client.get("/api/v1/gastos", headers={"Authorization": f"Bearer {none_token}"})
        assert r_none.status_code == 401

        # 5. Token con rol anon o service_role rechazado
        anon_role = make_es256_jwt(private_key, role="anon")
        r_anon = client.get("/api/v1/gastos", headers={"Authorization": f"Bearer {anon_role}"})
        assert r_anon.status_code == 401

        # 6. Token con correo fuera de allowlist
        outsider = make_es256_jwt(private_key, email="intruso@evil.com")
        r_allow = client.get("/api/v1/gastos", headers={"Authorization": f"Bearer {outsider}"})
        assert r_allow.status_code == 401


def test_rechaza_user_id_en_body_y_limita_cuerpo(
    test_settings: Settings,
    mock_jwks_client: Any,
    ec_keypair: tuple[Any, Any],
) -> None:
    private_key, _ = ec_keypair
    token = make_es256_jwt(private_key)
    with _build_client(test_settings) as client:
        # extra='forbid' debe rechazar intento de inyectar user_id
        r_extra = client.post(
            "/api/v1/gastos",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "user_id": "99999999-9999-4999-8999-999999999999",
                "comercio": "Tienda Prueba",
                "monto_total": "15000.00",
            },
        )
        assert r_extra.status_code == 422

        # Body > max_body_bytes rechazado con 413
        oversized_desc = "x" * (test_settings.max_body_bytes + 100)
        r_big = client.post(
            "/api/v1/gastos",
            headers={"Authorization": f"Bearer {token}"},
            json={"comercio": "Tienda", "descripcion": oversized_desc, "monto_total": "1000.00"},
        )
        assert r_big.status_code == 413


def test_rate_limit_en_creacion_gastos(
    test_settings: Settings,
    mock_jwks_client: Any,
    ec_keypair: tuple[Any, Any],
) -> None:
    private_key, _ = ec_keypair
    token = make_es256_jwt(private_key)
    with _build_client(test_settings) as client:
        for i in range(5):
            r = client.post(
                "/api/v1/gastos",
                headers={"Authorization": f"Bearer {token}"},
                json={"comercio": f"Cafe {i}", "monto_total": "5000.00"},
            )
            assert r.status_code == 201

        r_blocked = client.post(
            "/api/v1/gastos",
            headers={"Authorization": f"Bearer {token}"},
            json={"comercio": "Cafe 6", "monto_total": "5000.00"},
        )
        assert r_blocked.status_code == 429
        assert "retry-after" in r_blocked.headers


def test_redaccion_pii_y_tokens_en_logs() -> None:
    raw = (
        "Authorization: Bearer eyJhbGciOiJFUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3OCJ9.firmaValida123 "
        "email=ana.perez@gmail.com tel=3001234567 AIzaSyDummyGoogleKey1234567890123"
    )
    redacted = redact_sensitive_text(raw)
    assert "eyJhbGci" not in redacted
    assert "ana.perez@gmail.com" not in redacted
    assert "3001234567" not in redacted
    assert "AIzaSyDummy" not in redacted

    record = logging.LogRecord("test", logging.INFO, __file__, 1, raw, (), None)
    SensitiveDataFilter().filter(record)
    assert "eyJhbGci" not in record.msg


def test_estaticos_etapa1_mismo_origen_y_reautenticacion(
    test_settings: Settings,
    mock_jwks_client: Any,
    ec_keypair: tuple[Any, Any],
) -> None:
    from fastapi import Depends
    from app.core.security import AuthenticatedUser, require_recent_auth

    app = create_app(test_settings)
    repo = RLSEnforcingInMemoryGastosRepository()
    app.dependency_overrides[get_gastos_repository] = lambda: repo

    @app.get("/api/v1/test-reauth")
    async def sensitive_probe(user: AuthenticatedUser = Depends(require_recent_auth)) -> dict[str, str]:
        return {"user_id": str(user.user_id)}

    private_key, _ = ec_keypair
    stale_token = make_es256_jwt(private_key, iat_offset_seconds=-900)
    fresh_token = make_es256_jwt(private_key, iat_offset_seconds=-10)

    with TestClient(app) as client:
        assert client.get("/").status_code == 200
        assert client.get("/static/css/tokens.css").status_code == 200
        assert client.get("/static/css/glass.css").status_code == 200
        assert client.get("/static/assets/grain.svg").status_code == 200

        r_stale = client.get("/api/v1/test-reauth", headers={"Authorization": f"Bearer {stale_token}"})
        assert r_stale.status_code == 401
        assert r_stale.json()["error"]["code"] == "reauth_required"

        r_fresh = client.get("/api/v1/test-reauth", headers={"Authorization": f"Bearer {fresh_token}"})
        assert r_fresh.status_code == 200

