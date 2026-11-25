"""Punto de entrada unico de KoraFin (API FastAPI + archivos estaticos mismo origen)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
import re

from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.config import Settings, get_settings
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging
from app.core.middleware import (
    BodySizeLimitMiddleware,
    RequestContextMiddleware,
    SecurityHeadersMiddleware,
)
from app.core.security import AuthenticatedUser, DEMO_USER_UUID, get_current_user
from app.db.supabase_client import create_shared_http_client
from app.routers.auth import router as auth_router
from app.routers.dashboard import router as dashboard_router
from app.routers.escaner import router as escaner_router
from app.routers.gastos import router as gastos_router
from app.routers.health import router as health_router
from app.routers.mercado import router as mercado_router
from app.routers.privacy import router as privacy_router


STATIC_DIR = Path(__file__).resolve().parent / "static"
_SAFE_DEMO_FILE_RE = re.compile(r"^[0-9a-zA-Z_-]+\.jpg$")


def create_app(custom_settings: Settings | None = None) -> FastAPI:
    """Fabrica de la aplicacion FastAPI con configuracion segura para dev/test/prod."""
    settings = custom_settings or get_settings()
    configure_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(fastapi_app: FastAPI) -> AsyncIterator[None]:
        fastapi_app.state.supabase_http_client = create_shared_http_client(settings)
        try:
            yield
        finally:
            await fastapi_app.state.supabase_http_client.aclose()

    docs_url = None if settings.is_production else "/docs"
    redoc_url = None if settings.is_production else "/redoc"
    openapi_url = None if settings.is_production else "/openapi.json"

    application = FastAPI(
        title=settings.app_name,
        version="0.2.0",
        docs_url=docs_url,
        redoc_url=redoc_url,
        openapi_url=openapi_url,
        lifespan=lifespan,
    )

    if custom_settings is not None:
        application.dependency_overrides[get_settings] = lambda: custom_settings

    application.add_middleware(
        BodySizeLimitMiddleware,
        max_body_bytes=settings.max_body_bytes,
    )
    application.add_middleware(SecurityHeadersMiddleware, settings=settings)
    if settings.cors_origins:
        application.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origins,
            allow_credentials=False,
            allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
            allow_headers=["Authorization", "Content-Type", "Idempotency-Key", "X-Request-ID"],
        )
    application.add_middleware(
        TrustedHostMiddleware,
        allowed_hosts=settings.allowed_hosts,
    )
    application.add_middleware(RequestContextMiddleware)

    register_exception_handlers(application)

    application.include_router(health_router)
    application.include_router(auth_router)
    application.include_router(gastos_router)
    application.include_router(escaner_router)
    application.include_router(mercado_router)
    application.include_router(dashboard_router)
    application.include_router(privacy_router)

    # Endpoint de respaldo visual solo habilitado en desarrollo con DEMO_MODE=true
    if settings.is_demo_active:
        @application.get("/api/v1/escaner/demo-archivo/{filename}", include_in_schema=False)
        async def serve_demo_receipt(
            filename: str,
            user: AuthenticatedUser = Depends(get_current_user),
        ) -> Response:
            if not user.is_demo or not _SAFE_DEMO_FILE_RE.fullmatch(filename):
                raise HTTPException(status_code=404, detail="No encontrado")
            from app.demo.fixtures import get_demo_store

            key = f"{DEMO_USER_UUID}/{filename}"
            data = get_demo_store(settings).files.get(key)
            if not data:
                raise HTTPException(status_code=404, detail="No encontrado")
            return Response(content=data, media_type="image/jpeg")

    if STATIC_DIR.exists():
        application.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @application.get("/manifest.webmanifest", include_in_schema=False)
    async def serve_manifest() -> FileResponse:
        return FileResponse(
            STATIC_DIR / "manifest.webmanifest",
            media_type="application/manifest+json; charset=utf-8",
        )

    @application.get("/sw.js", include_in_schema=False)
    async def serve_service_worker() -> FileResponse:
        return FileResponse(
            STATIC_DIR / "sw.js",
            media_type="application/javascript; charset=utf-8",
            headers={"Cache-Control": "no-cache"},
        )

    # Styleguide visual: solo en desarrollo (no produccion)
    if not settings.is_production:
        @application.get("/styleguide", include_in_schema=False)
        async def serve_styleguide() -> FileResponse:
            """Serve the static style guide HTML for review (dev only)."""
            return FileResponse(STATIC_DIR / "styleguide.html", media_type="text/html; charset=utf-8")

    @application.get("/", include_in_schema=False)
    async def serve_app_shell() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html", media_type="text/html; charset=utf-8")

    return application


app = create_app()
