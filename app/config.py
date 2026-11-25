"""Configuracion centralizada con validacion estricta al arrancar."""

from __future__ import annotations

from functools import lru_cache
import json
from typing import Annotated, Any, Literal
from urllib.parse import urlparse
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


ALLOWED_JWT_ALGORITHMS = frozenset({"ES256", "RS256", "HS256"})
PLACEHOLDER_VALUES = frozenset(
    {
        "",
        "reemplazar-con-anon-key-de-supabase",
        "reemplazar-con-salt-aleatorio-de-64-caracteres-hex",
        "https://tu-proyecto.supabase.co",
    }
)


def _parse_str_list(value: Any) -> list[str]:
    """Convierte listas separadas por coma o JSON en lista limpia de cadenas."""
    if value is None:
        return []
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            return []
        if raw.startswith("["):
            parsed = json.loads(raw)
            if not isinstance(parsed, list):
                raise ValueError("Se esperaba una lista JSON valida")
            return [str(item).strip() for item in parsed if str(item).strip()]
        return [item.strip() for item in raw.split(",") if item.strip()]
    raise ValueError("Formato de lista no valido")


class Settings(BaseSettings):
    """Configuracion inmutable cargada desde variables de entorno."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # --- Aplicacion ---
    app_name: str = Field(default="KoraFin", min_length=1, max_length=60)
    app_env: Literal["development", "test", "production"] = "development"
    demo_mode: bool = False
    timezone: str = "America/Bogota"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    # --- Red y cabeceras HTTP ---
    allowed_hosts: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["127.0.0.1", "localhost"]
    )
    cors_origins: Annotated[list[str], NoDecode] = Field(default_factory=list)
    trust_proxy_headers: bool = False
    trusted_proxy_hops: int = Field(default=1, ge=1, le=5)
    max_body_bytes: int = Field(default=1_048_576, ge=1024, le=10_485_760)
    max_pagination_limit: int = Field(default=100, ge=1, le=200)

    # --- Supabase ---
    supabase_url: str = ""
    supabase_anon_key: SecretStr = SecretStr("")
    supabase_service_role_key: SecretStr | None = None
    supabase_jwt_algorithms: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["ES256", "RS256"]
    )
    supabase_jwt_audience: str = "authenticated"
    supabase_jwt_secret: SecretStr | None = None
    supabase_timeout_seconds: float = Field(default=10.0, ge=1.0, le=30.0)

    # --- Registro y sesion ---
    registration_mode: Literal["open", "allowlist"] = "allowlist"
    allowlist_emails: Annotated[list[str], NoDecode] = Field(default_factory=list)
    inactivity_timeout_minutes: int = Field(default=15, ge=1, le=240)
    reauth_max_age_seconds: int = Field(default=300, ge=60, le=3600)
    audit_hash_salt: SecretStr = SecretStr("")

    # --- Rate limiting ---
    rate_limit_storage_uri: str = "memory://"
    rate_limit_default: str = "60/minute"
    rate_limit_gastos_write: str = "20/minute"
    rate_limit_scan: str = "10/minute"
    rate_limit_compare: str = "15/minute"

    # --- IA Gemini (Etapa 2) ---
    gemini_api_key: SecretStr | None = None
    # VERIFICAR: confirmar en Google AI Studio alias Flash vigente en tu cuenta (gemini-2.5-flash figura deprecado en docs)
    gemini_model: str = "gemini-3.5-flash-lite"
    gemini_daily_quota: int = Field(default=20, ge=1, le=500)
    gemini_timeout_seconds: float = Field(default=20.0, ge=2.0, le=60.0)
    gemini_max_retries: int = Field(default=2, ge=0, le=4)
    gemini_circuit_failure_threshold: int = Field(default=5, ge=2, le=20)
    gemini_circuit_recovery_seconds: int = Field(default=60, ge=10, le=600)
    scanner_tolerance_pct: float = Field(default=0.05, ge=0.0, le=0.5)
    scanner_tolerance_min_cop: int = Field(default=500, ge=0, le=50_000)
    scanner_max_plausible_cop: int = Field(default=20_000_000, ge=100_000, le=500_000_000)
    signed_url_ttl_seconds: int = Field(default=90, ge=15, le=120)

    # --- Comparador de precios (Etapa 3: anti-SSRF y adaptadores) ---
    comparator_daily_quota: int = Field(default=30, ge=1, le=500)
    # VERIFICAR: habilitar true unicamente tras autorizacion y endpoint oficial vigente por tienda
    enable_live_store_adapters: bool = False
    store_exito_base_url: str = "https://www.exito.com"
    store_exito_search_path: str = ""
    store_jumbo_base_url: str = "https://www.jumbocolombia.com"
    store_jumbo_search_path: str = ""
    store_olimpica_base_url: str = "https://www.olimpica.com"
    store_olimpica_search_path: str = ""
    store_allowed_hosts: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: [
            "www.exito.com",
            "www.jumbocolombia.com",
            "www.tiendasjumbo.co",
            "www.olimpica.com",
        ]
    )
    # VERIFICAR: dominios CDN oficiales de imagenes permitidos en CSP e img-src
    store_allowed_image_hosts: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: [
            "exitocol.vtexassets.com",
            "jumbocolombiaio.vtexassets.com",
            "olimpica.vtexassets.com",
        ]
    )
    comparator_cache_ttl_seconds: int = Field(default=21600, ge=60, le=86400)
    comparator_timeout_seconds: float = Field(default=5.0, ge=1.0, le=15.0)
    comparator_max_response_bytes: int = Field(default=524_288, ge=4096, le=2_097_152)
    comparator_max_concurrency: int = Field(default=3, ge=1, le=10)
    comparator_user_agent: str = "KoraFin/1.0 (+https://korafin.local; comparador-precios)"

    @field_validator(
        "allowed_hosts",
        "cors_origins",
        "supabase_jwt_algorithms",
        "store_allowed_hosts",
        "store_allowed_image_hosts",
        mode="before",
    )
    @classmethod
    def validate_string_lists(cls, value: Any) -> list[str]:
        return _parse_str_list(value)

    @field_validator("allowlist_emails", mode="before")
    @classmethod
    def validate_allowlist_emails(cls, value: Any) -> list[str]:
        return [email.lower() for email in _parse_str_list(value)]

    @field_validator("timezone")
    @classmethod
    def validate_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except ZoneInfoNotFoundError as exc:
            raise ValueError(f"Zona horaria invalida: {value}") from exc
        return value

    @field_validator("supabase_jwt_algorithms")
    @classmethod
    def validate_jwt_algorithms(cls, value: list[str]) -> list[str]:
        if not value:
            raise ValueError("SUPABASE_JWT_ALGORITHMS no puede estar vacio")
        invalid = [alg for alg in value if alg not in ALLOWED_JWT_ALGORITHMS]
        if invalid:
            raise ValueError(
                f"Algoritmos JWT no permitidos: {', '.join(invalid)}. "
                f"Permitidos: {', '.join(sorted(ALLOWED_JWT_ALGORITHMS))}"
            )
        return value

    @model_validator(mode="after")
    def validate_security_invariants(self) -> "Settings":
        # Regla critica: MODO DEMO prohibido terminantemente en produccion
        if self.demo_mode and self.app_env == "production":
            raise ValueError("DEMO_MODE no puede activarse cuando APP_ENV=production")

        if self.app_env == "production":
            if "*" in self.allowed_hosts:
                raise ValueError("ALLOWED_HOSTS no puede usar '*' en produccion")
            if "*" in self.cors_origins:
                raise ValueError("CORS_ORIGINS no puede usar '*' en produccion")
            if not self.allowed_hosts:
                raise ValueError("ALLOWED_HOSTS es obligatorio en produccion")

        requires_supabase = self.app_env == "production" or (
            self.app_env == "development" and not self.demo_mode
        )
        if requires_supabase:
            clean_url = self.supabase_url.strip()
            if clean_url in PLACEHOLDER_VALUES:
                raise ValueError("SUPABASE_URL es obligatorio y no puede ser un placeholder")
            parsed = urlparse(clean_url)
            if parsed.scheme not in {"https", "http"} or not parsed.netloc:
                raise ValueError("SUPABASE_URL debe ser una URL valida")
            if self.app_env == "production" and parsed.scheme != "https":
                raise ValueError("SUPABASE_URL debe usar HTTPS en produccion")

            anon_val = self.supabase_anon_key.get_secret_value().strip()
            if anon_val in PLACEHOLDER_VALUES:
                raise ValueError("SUPABASE_ANON_KEY es obligatorio")

            if "HS256" in self.supabase_jwt_algorithms:
                secret_val = (
                    self.supabase_jwt_secret.get_secret_value().strip()
                    if self.supabase_jwt_secret
                    else ""
                )
                if not secret_val or len(secret_val) < 32:
                    raise ValueError(
                        "SUPABASE_JWT_SECRET (>=32 caracteres) es obligatorio cuando se habilita HS256"
                    )

        if self.app_env == "production":
            salt_val = self.audit_hash_salt.get_secret_value().strip()
            if salt_val in PLACEHOLDER_VALUES or len(salt_val) < 32:
                raise ValueError(
                    "AUDIT_HASH_SALT (>=32 caracteres) es obligatorio en produccion"
                )

        return self

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @property
    def is_demo_active(self) -> bool:
        return self.demo_mode and self.app_env == "development"

    @property
    def supabase_origin(self) -> str:
        """Retorna esquema + host de Supabase para CSP (sin ruta ni credenciales)."""
        parsed = urlparse(self.supabase_url.strip())
        if parsed.scheme and parsed.netloc:
            return f"{parsed.scheme}://{parsed.netloc}"
        return ""

    @property
    def supabase_iss(self) -> str:
        return f"{self.supabase_url.rstrip('/')}/auth/v1"

    @property
    def supabase_jwks_url(self) -> str:
        return f"{self.supabase_url.rstrip('/')}/auth/v1/.well-known/jwks.json"

    @property
    def supabase_rest_url(self) -> str:
        return f"{self.supabase_url.rstrip('/')}/rest/v1"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Devuelve configuracion cacheada validada al arranque."""
    return Settings()
