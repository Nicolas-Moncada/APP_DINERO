"""Pruebas de invariantes de configuracion, MODO DEMO y empaquetado Docker."""

from __future__ import annotations

from pathlib import Path

from pydantic import ValidationError
import pytest

from app.config import Settings


ROOT_DIR = Path(__file__).resolve().parent.parent


def test_demo_mode_prohibido_en_produccion() -> None:
    """La app debe negarse a arrancar si DEMO_MODE=true cuando APP_ENV=production."""
    with pytest.raises(ValidationError, match="DEMO_MODE"):
        Settings(
            app_env="production",
            demo_mode=True,
            allowed_hosts=["korafin.onrender.com"],
            supabase_url="https://proyecto.supabase.co",
            supabase_anon_key="anon-key-real",
            audit_hash_salt="b" * 64,
        )


def test_demo_mode_permitido_en_desarrollo_local() -> None:
    cfg = Settings(
        app_env="development",
        demo_mode=True,
        allowed_hosts=["127.0.0.1", "localhost"],
    )
    assert cfg.is_demo_active is True
    assert cfg.is_production is False


def test_produccion_exige_https_y_rechaza_comodines() -> None:
    with pytest.raises(ValidationError, match="HTTPS"):
        Settings(
            app_env="production",
            demo_mode=False,
            allowed_hosts=["korafin.onrender.com"],
            supabase_url="http://proyecto.supabase.co",
            supabase_anon_key="anon-key-real",
            audit_hash_salt="c" * 64,
        )

    with pytest.raises(ValidationError, match="ALLOWED_HOSTS"):
        Settings(
            app_env="production",
            demo_mode=False,
            allowed_hosts=["*"],
            supabase_url="https://proyecto.supabase.co",
            supabase_anon_key="anon-key-real",
            audit_hash_salt="c" * 64,
        )


def test_rechaza_algoritmo_jwt_none() -> None:
    with pytest.raises(ValidationError, match="Algoritmos JWT"):
        Settings(
            app_env="test",
            supabase_jwt_algorithms=["none"],
        )


def test_dockerignore_excluye_demo_tests_y_secretos() -> None:
    dockerignore = (ROOT_DIR / ".dockerignore").read_text(encoding="utf-8")
    lines = {line.strip() for line in dockerignore.splitlines() if line.strip() and not line.startswith("#")}
    for required_entry in (".env", "tests", "app/demo", "scripts", "docs"):
        assert required_entry in lines, f"Falta {required_entry} en .dockerignore"


def test_falla_al_arrancar_si_falta_supabase_en_modo_no_demo() -> None:
    with pytest.raises(ValidationError, match="SUPABASE_URL"):
        Settings(app_env="development", demo_mode=False, supabase_url="")

