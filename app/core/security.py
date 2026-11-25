"""Validacion estricta de JWT de Supabase (JWKS ES256/RS256 o HS256), revocacion y reautenticacion."""

from __future__ import annotations

import asyncio
from collections import OrderedDict
from dataclasses import dataclass
from functools import lru_cache
import logging
import threading
import time
from typing import Any
from uuid import UUID

from fastapi import Depends, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
import jwt
from jwt import PyJWKClient, PyJWKClientError, PyJWTError

from app.config import Settings, get_settings
from app.core.errors import AppError


logger = logging.getLogger("korafin.security")

DEMO_USER_UUID = UUID("00000000-0000-4000-8000-000000000001")
DEMO_USER_EMAIL = "demo@korafin.local"
_DEMO_LOCAL_MARKER = "demo-local-session"

_bearer_scheme = HTTPBearer(auto_error=False)


class TokenRevocationStore:
    """Almacen acotado en memoria de marcas temporales de revocacion global por user_id."""

    def __init__(self, max_entries: int = 2000) -> None:
        self._max_entries = max_entries
        self._lock = threading.Lock()
        self._revoked_before: OrderedDict[UUID, int] = OrderedDict()

    def revoke_user_tokens(self, user_id: UUID, revoked_before_epoch: int | None = None) -> int:
        ts = int(revoked_before_epoch if revoked_before_epoch is not None else time.time())
        with self._lock:
            existing = self._revoked_before.get(user_id)
            effective = max(existing, ts) if existing is not None else ts
            if user_id in self._revoked_before:
                self._revoked_before.move_to_end(user_id)
            elif len(self._revoked_before) >= self._max_entries:
                self._revoked_before.popitem(last=False)
            self._revoked_before[user_id] = effective
            return effective

    def is_token_revoked(self, user_id: UUID, issued_at: int | None) -> bool:
        with self._lock:
            revoked_before = self._revoked_before.get(user_id)
        if revoked_before is None:
            return False
        if issued_at is None:
            return True
        return issued_at <= revoked_before

    def clear(self) -> None:
        with self._lock:
            self._revoked_before.clear()


_revocation_store = TokenRevocationStore()


def revoke_user_tokens(user_id: UUID, revoked_before_epoch: int | None = None) -> int:
    """Registra revocacion inmediata para tokens emitidos en o antes del timestamp indicado."""
    return _revocation_store.revoke_user_tokens(user_id, revoked_before_epoch)


def is_token_revoked(user_id: UUID, issued_at: int | None) -> bool:
    """Comprueba si el token fue revocado tras un cierre de sesion global."""
    return _revocation_store.is_token_revoked(user_id, issued_at)


def reset_revocation_store() -> None:
    """Limpia marcas de revocacion en memoria (uso en pruebas)."""
    _revocation_store.clear()


@dataclass(frozen=True, slots=True)
class AuthenticatedUser:
    """Identidad autenticada derivada exclusivamente del JWT verificado."""

    user_id: UUID
    email: str | None
    role: str
    access_token: str
    issued_at: int | None
    auth_time: int | None = None
    is_demo: bool = False


@lru_cache(maxsize=4)
def _get_jwk_client(jwks_url: str) -> PyJWKClient:
    """Crea y cachea PyJWKClient con lifespan de 5 minutos para llaves publicas de Supabase."""
    return PyJWKClient(
        jwks_url,
        cache_keys=True,
        max_cached_keys=16,
        cache_jwk_set=True,
        lifespan=300,
        timeout=5.0,
    )


def _unauthorized() -> AppError:
    return AppError(
        status_code=status.HTTP_401_UNAUTHORIZED,
        code="unauthorized",
        message="No autorizado",
        headers={"WWW-Authenticate": "Bearer"},
    )


def _extract_auth_time(payload: dict[str, Any], issued_at: int | None) -> int | None:
    """Obtiene la marca temporal real de autenticacion considerando amr (evita bypass por refresh)."""
    amr = payload.get("amr")
    amr_timestamps: list[int] = []
    if isinstance(amr, list):
        for entry in amr:
            if isinstance(entry, dict):
                ts = entry.get("timestamp")
                if isinstance(ts, (int, float)):
                    amr_timestamps.append(int(ts))
    if amr_timestamps:
        latest_amr = max(amr_timestamps)
        if issued_at is not None:
            return min(issued_at, latest_amr)
        return latest_amr
    return issued_at


async def decode_supabase_jwt(token: str, settings: Settings) -> dict:
    """Verifica firma, algoritmo permitido, iss, aud, exp y claims obligatorios."""
    try:
        header = jwt.get_unverified_header(token)
    except PyJWTError as exc:
        logger.warning("Cabecera JWT malformada: %s", type(exc).__name__)
        raise _unauthorized() from exc

    alg = header.get("alg")
    if not isinstance(alg, str) or alg not in settings.supabase_jwt_algorithms:
        logger.warning("Algoritmo JWT rechazado: %s", str(alg))
        raise _unauthorized()

    # Separar verificacion asimetrica y simetrica evita ataques de confusion de algoritmo
    try:
        if alg in {"ES256", "RS256"}:
            jwk_client = _get_jwk_client(settings.supabase_jwks_url)
            signing_key = await asyncio.to_thread(jwk_client.get_signing_key_from_jwt, token)
            key = signing_key.key
        elif alg == "HS256":
            if settings.supabase_jwt_secret is None:
                logger.error("HS256 configurado sin SUPABASE_JWT_SECRET")
                raise _unauthorized()
            key = settings.supabase_jwt_secret.get_secret_value()
        else:
            raise _unauthorized()

        payload = jwt.decode(
            token,
            key=key,
            algorithms=[alg],
            issuer=settings.supabase_iss,
            audience=settings.supabase_jwt_audience,
            options={
                "verify_signature": True,
                "verify_exp": True,
                "verify_iss": True,
                "verify_aud": True,
                "require": ["sub", "exp", "iss", "aud", "role"],
            },
        )
    except (PyJWTError, PyJWKClientError, ValueError) as exc:
        logger.warning("Fallo de validacion JWT: %s", type(exc).__name__)
        raise _unauthorized() from exc

    return payload


async def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    settings: Settings = Depends(get_settings),
) -> AuthenticatedUser:
    """Dependencia obligatoria que extrae user_id desde el JWT (nunca desde el cliente)."""
    # MODO DEMO: solo activo en development local cuando no llega Bearer token
    if credentials is None and settings.is_demo_active:
        now_ts = int(time.time())
        demo_user = AuthenticatedUser(
            user_id=DEMO_USER_UUID,
            email=DEMO_USER_EMAIL,
            role="authenticated",
            access_token=_DEMO_LOCAL_MARKER,
            issued_at=now_ts,
            auth_time=now_ts,
            is_demo=True,
        )
        request.state.user_id = str(demo_user.user_id)
        return demo_user

    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise _unauthorized()

    token = credentials.credentials.strip()
    if len(token) > 4096:
        raise _unauthorized()

    payload = await decode_supabase_jwt(token, settings)

    if payload.get("role") != "authenticated":
        logger.warning("Token rechazado por rol distinto de authenticated")
        raise _unauthorized()

    try:
        user_id = UUID(str(payload["sub"]))
    except (ValueError, TypeError) as exc:
        logger.warning("Claim sub no es un UUID valido")
        raise _unauthorized() from exc

    iat_raw = payload.get("iat")
    issued_at = int(iat_raw) if isinstance(iat_raw, (int, float)) else None
    if is_token_revoked(user_id, issued_at):
        logger.warning("Token rechazado por revocacion global previa para usuario %s", user_id)
        raise _unauthorized()

    email_raw = payload.get("email")
    email = str(email_raw).strip().lower() if isinstance(email_raw, str) and email_raw.strip() else None

    if settings.registration_mode == "allowlist":
        if not email or email not in settings.allowlist_emails:
            logger.warning("Acceso bloqueado por allowlist para usuario %s", user_id)
            raise _unauthorized()

    auth_time = _extract_auth_time(payload, issued_at)

    user = AuthenticatedUser(
        user_id=user_id,
        email=email,
        role="authenticated",
        access_token=token,
        issued_at=issued_at,
        auth_time=auth_time,
        is_demo=False,
    )
    request.state.user_id = str(user.user_id)
    return user


def require_recent_auth(
    user: AuthenticatedUser = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
) -> AuthenticatedUser:
    """Exige autenticacion reciente (ej. <= 5 min) evaluando auth_time/amr e iat."""
    if user.is_demo:
        return user
    effective_time = user.auth_time if user.auth_time is not None else user.issued_at
    if effective_time is None:
        raise AppError(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="reauth_required",
            message="Debes volver a iniciar sesion para realizar esta accion sensible.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    age_seconds = int(time.time()) - effective_time
    if age_seconds > settings.reauth_max_age_seconds or age_seconds < -60:
        raise AppError(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="reauth_required",
            message="Tu sesion requiere reautenticacion reciente para esta accion.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user
