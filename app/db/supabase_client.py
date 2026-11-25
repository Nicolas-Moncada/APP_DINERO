"""Fabrica de clientes PostgREST usando el JWT del usuario autenticado (RLS activo)."""

from __future__ import annotations

from fastapi import Depends, Request
import httpx
from postgrest import AsyncPostgrestClient

from app.config import Settings, get_settings
from app.core.security import AuthenticatedUser, get_current_user


def create_shared_http_client(settings: Settings) -> httpx.AsyncClient:
    """Cliente HTTP compartido sin cabeceras de autenticacion para evitar fuga entre usuarios."""
    return httpx.AsyncClient(
        timeout=httpx.Timeout(settings.supabase_timeout_seconds, connect=5.0),
        limits=httpx.Limits(max_keepalive_connections=20, max_connections=50),
        follow_redirects=False,
        http2=True,
    )


def build_user_postgrest_client(
    *,
    settings: Settings,
    user_token: str,
    http_client: httpx.AsyncClient,
) -> AsyncPostgrestClient:
    """Instancia PostgREST por solicitud portando el Bearer JWT del usuario para forzar RLS."""
    client = AsyncPostgrestClient(
        base_url=settings.supabase_rest_url,
        schema="public",
        headers={
            "apikey": settings.supabase_anon_key.get_secret_value(),
            "Authorization": f"Bearer {user_token}",
            "Accept": "application/json",
            "Content-Type": "application/json",
        },
        http_client=http_client,
        retry_enabled=False,
    )
    # La sesion HTTP compartida se cierra unicamente en el shutdown de la app
    client._owns_session = False  # noqa: SLF001
    return client


def build_service_role_postgrest_client(
    *,
    settings: Settings,
    http_client: httpx.AsyncClient,
) -> AsyncPostgrestClient:
    """Cliente privilegiado service_role: usar SOLO en tareas puntuales documentadas (ej. borrar cuenta)."""
    if settings.supabase_service_role_key is None:
        raise RuntimeError("SUPABASE_SERVICE_ROLE_KEY no configurada en el servidor")
    service_key = settings.supabase_service_role_key.get_secret_value()
    client = AsyncPostgrestClient(
        base_url=settings.supabase_rest_url,
        schema="public",
        headers={
            "apikey": service_key,
            "Authorization": f"Bearer {service_key}",
            "Accept": "application/json",
            "Content-Type": "application/json",
        },
        http_client=http_client,
        retry_enabled=False,
    )
    client._owns_session = False  # noqa: SLF001
    return client


def get_user_postgrest_client(
    request: Request,
    user: AuthenticatedUser = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
) -> AsyncPostgrestClient:
    """Dependencia FastAPI que entrega el cliente BD con identidad JWT del usuario."""
    http_client: httpx.AsyncClient = request.app.state.supabase_http_client
    return build_user_postgrest_client(
        settings=settings,
        user_token=user.access_token,
        http_client=http_client,
    )
