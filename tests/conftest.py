"""Fixtures compartidas para pruebas criptograficas JWT y aislamiento multiusuario."""

from __future__ import annotations

from dataclasses import dataclass
import os
import time
from typing import Any
from uuid import UUID, uuid4

from cryptography.hazmat.primitives.asymmetric import ec
import jwt
import pytest

# Asegurar que la importacion de modulos en pruebas no falle por ausencia de .env local
os.environ.setdefault("APP_ENV", "test")

from app.config import Settings  # noqa: E402
from app.core.rate_limit import get_rate_limiter  # noqa: E402
from app.core.security import reset_revocation_store  # noqa: E402


USER_A_ID = UUID("11111111-1111-4111-8111-111111111111")
USER_B_ID = UUID("22222222-2222-4222-8222-222222222222")
USER_A_EMAIL = "ana.perez@gmail.com"
USER_B_EMAIL = "bruno.diaz@gmail.com"


@dataclass
class FakeSigningKey:
    key: Any


class FakePyJWKClient:
    """Simula PyJWKClient devolviendo la llave publica EC P-256 de prueba."""

    def __init__(self, public_key: Any, expected_kid: str = "test-kid-es256") -> None:
        self.public_key = public_key
        self.expected_kid = expected_kid

    def get_signing_key_from_jwt(self, token: str) -> FakeSigningKey:
        header = jwt.get_unverified_header(token)
        if header.get("kid") != self.expected_kid:
            raise jwt.PyJWKClientError("kid desconocido")
        return FakeSigningKey(key=self.public_key)


@pytest.fixture(scope="session")
def ec_keypair() -> tuple[ec.EllipticCurvePrivateKey, ec.EllipticCurvePublicKey]:
    private_key = ec.generate_private_key(ec.SECP256R1())
    return private_key, private_key.public_key()


@pytest.fixture
def test_settings() -> Settings:
    return Settings(
        app_name="KoraFin",
        app_env="test",
        demo_mode=False,
        timezone="America/Bogota",
        allowed_hosts=["testserver", "127.0.0.1", "localhost"],
        cors_origins=[],
        supabase_url="https://ejemplo-test.supabase.co",
        supabase_anon_key="test-anon-key-placeholder",
        supabase_jwt_algorithms=["ES256"],
        supabase_jwt_audience="authenticated",
        registration_mode="allowlist",
        allowlist_emails=[USER_A_EMAIL, USER_B_EMAIL],
        audit_hash_salt="a" * 64,
        rate_limit_default="60/minute",
        rate_limit_gastos_write="5/minute",
    )


@pytest.fixture(autouse=True)
def reset_rate_limits() -> None:
    get_rate_limiter().reset()
    reset_revocation_store()


@pytest.fixture
def mock_jwks_client(monkeypatch: pytest.MonkeyPatch, ec_keypair: tuple[Any, Any]) -> FakePyJWKClient:
    _, public_key = ec_keypair
    fake_client = FakePyJWKClient(public_key=public_key)
    monkeypatch.setattr("app.core.security._get_jwk_client", lambda _url: fake_client)
    return fake_client


def make_es256_jwt(
    private_key: ec.EllipticCurvePrivateKey,
    *,
    sub: str = str(USER_A_ID),
    email: str = USER_A_EMAIL,
    role: str = "authenticated",
    aud: str = "authenticated",
    iss: str = "https://ejemplo-test.supabase.co/auth/v1",
    exp_offset_seconds: int = 3600,
    iat_offset_seconds: int = 0,
    kid: str = "test-kid-es256",
) -> str:
    now = int(time.time())
    payload: dict[str, Any] = {
        "sub": sub,
        "email": email,
        "role": role,
        "aud": aud,
        "iss": iss,
        "iat": now + iat_offset_seconds,
        "exp": now + exp_offset_seconds,
        "jti": str(uuid4()),
    }
    return jwt.encode(payload, private_key, algorithm="ES256", headers={"kid": kid})
