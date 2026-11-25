"""Manejo centralizado de errores con respuestas genericas y seguras."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.logging import request_id_ctx


logger = logging.getLogger("korafin.errors")


class AppError(Exception):
    """Error controlado de dominio/seguridad sin filtrar detalles internos."""

    def __init__(
        self,
        *,
        status_code: int,
        code: str,
        message: str,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.headers = headers or {}


class RateLimitExceededError(AppError):
    """Error 429 emitido cuando se supera el limite por IP o por usuario."""

    def __init__(self, retry_after_seconds: int) -> None:
        retry = max(1, int(retry_after_seconds))
        super().__init__(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            code="rate_limit_exceeded",
            message="Demasiadas solicitudes. Intenta de nuevo en unos segundos.",
            headers={"Retry-After": str(retry), "X-RateLimit-Remaining": "0"},
        )


def _error_payload(code: str, message: str) -> dict[str, Any]:
    return {
        "error": {
            "code": code,
            "message": message,
            "request_id": request_id_ctx.get("-"),
        }
    }


def register_exception_handlers(app: FastAPI) -> None:
    """Registra manejadores globales que ocultan stack traces y errores de BD."""

    @app.exception_handler(AppError)
    async def handle_app_error(_request: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content=_error_payload(exc.code, exc.message),
            headers=exc.headers,
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
        message = exc.detail if isinstance(exc.detail, str) else "Solicitud no valida"
        if exc.status_code == status.HTTP_401_UNAUTHORIZED:
            code = "unauthorized"
            message = "No autorizado"
        elif exc.status_code == status.HTTP_403_FORBIDDEN:
            code = "forbidden"
            message = "Acceso denegado"
        elif exc.status_code == status.HTTP_404_NOT_FOUND:
            code = "not_found"
            message = "Recurso no encontrado"
        else:
            code = f"http_{exc.status_code}"
        return JSONResponse(
            status_code=exc.status_code,
            content=_error_payload(code, message),
            headers=exc.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(_request: Request, exc: RequestValidationError) -> JSONResponse:
        sanitized_fields = [
            ".".join(str(part) for part in err.get("loc", ()) if part != "body")
            for err in exc.errors()[:10]
        ]
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            content={
                "error": {
                    "code": "validation_error",
                    "message": "Los datos enviados no cumplen el formato esperado.",
                    "fields": [f for f in sanitized_fields if f],
                    "request_id": request_id_ctx.get("-"),
                }
            },
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        logger.error(
            "Error interno no controlado en %s %s: %s",
            request.method,
            request.url.path,
            type(exc).__name__,
            exc_info=exc,
        )
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=_error_payload("internal_error", "Error interno del servidor"),
        )
