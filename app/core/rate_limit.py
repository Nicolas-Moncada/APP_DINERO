"""Rate limiter por IP y por usuario autenticado basado en ventana movil."""

from __future__ import annotations

from collections.abc import Callable
from functools import lru_cache
import ipaddress
import time

from fastapi import Depends, Request
from limits import RateLimitItem, parse as parse_limit
from limits.storage import storage_from_string
from limits.strategies import MovingWindowRateLimiter

from app.config import Settings, get_settings
from app.core.errors import RateLimitExceededError
from app.core.security import AuthenticatedUser, get_current_user


def _parse_valid_ip(raw: str) -> str | None:
    candidate = raw.strip()
    if not candidate or len(candidate) > 45:
        return None
    try:
        return str(ipaddress.ip_address(candidate))
    except ValueError:
        return None


def get_client_ip(request: Request, settings: Settings) -> str:
    """Obtiene y normaliza la IP del cliente sin confiar en valores no-IP en X-Forwarded-For."""
    if settings.trust_proxy_headers:
        forwarded_for = request.headers.get("x-forwarded-for", "")
        if forwarded_for:
            valid_ips = [ip for part in forwarded_for.split(",") if (ip := _parse_valid_ip(part)) is not None]
            if valid_ips:
                # Contar saltos desde la derecha segun configuracion del proxy confiable
                idx = max(0, len(valid_ips) - settings.trusted_proxy_hops)
                return valid_ips[idx]
    if request.client and request.client.host:
        return _parse_valid_ip(request.client.host) or request.client.host
    return "unknown"


class RateLimitService:
    """Gestiona limites por IP y por usuario verificado usando MovingWindowRateLimiter."""

    def __init__(self, storage_uri: str) -> None:
        self._storage = storage_from_string(storage_uri)
        self._limiter = MovingWindowRateLimiter(self._storage)
        self._parsed_cache: dict[str, RateLimitItem] = {}

    def _get_item(self, limit_str: str) -> RateLimitItem:
        if limit_str not in self._parsed_cache:
            self._parsed_cache[limit_str] = parse_limit(limit_str)
        return self._parsed_cache[limit_str]

    def check(self, limit_str: str, *identifiers: str) -> None:
        item = self._get_item(limit_str)
        if not self._limiter.hit(item, *identifiers):
            stats = self._limiter.get_window_stats(item, *identifiers)
            retry_after = max(1, int(stats.reset_time - time.time()))
            raise RateLimitExceededError(retry_after_seconds=retry_after)

    def reset(self) -> None:
        """Limpia contadores en memoria (uso exclusivo en pruebas automatizadas)."""
        self._storage.reset()


@lru_cache(maxsize=1)
def get_rate_limiter() -> RateLimitService:
    settings = get_settings()
    return RateLimitService(settings.rate_limit_storage_uri)


def limit_by_ip(scope: str, limit_attr: str = "rate_limit_default") -> Callable[..., None]:
    """Dependencia FastAPI que limita solicitudes por direccion IP."""

    def _dependency(
        request: Request,
        settings: Settings = Depends(get_settings),
        limiter: RateLimitService = Depends(get_rate_limiter),
    ) -> None:
        ip = get_client_ip(request, settings)
        limit_str = getattr(settings, limit_attr)
        limiter.check(limit_str, "ip", scope, ip)

    return _dependency


def limit_by_user_and_ip(
    scope: str,
    user_limit_attr: str,
    ip_limit_attr: str = "rate_limit_default",
) -> Callable[..., AuthenticatedUser]:
    """Dependencia FastAPI que exige JWT valido y limita tanto por user_id como por IP."""

    def _dependency(
        request: Request,
        user: AuthenticatedUser = Depends(get_current_user),
        settings: Settings = Depends(get_settings),
        limiter: RateLimitService = Depends(get_rate_limiter),
    ) -> AuthenticatedUser:
        ip = get_client_ip(request, settings)
        limiter.check(getattr(settings, ip_limit_attr), "ip", scope, ip)
        limiter.check(getattr(settings, user_limit_attr), "user", scope, str(user.user_id))
        return user

    return _dependency
