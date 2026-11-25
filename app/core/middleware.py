"""Middlewares ASGI puros: request-id, cabeceras de seguridad y limite de cuerpo."""

from __future__ import annotations

import logging
import re
import time
import uuid

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.config import Settings
from app.core.logging import request_id_ctx


logger = logging.getLogger("korafin.http")
_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")


def build_csp_header(settings: Settings) -> str:
    """Construye una politica CSP estricta sin scripts ni estilos inline."""
    supabase_origin = settings.supabase_origin
    img_sources = ["'self'", "blob:"]
    connect_sources = ["'self'"]
    if supabase_origin:
        img_sources.append(supabase_origin)
        connect_sources.append(supabase_origin)
    for host in settings.store_allowed_image_hosts:
        clean_host = host.strip().lower()
        if clean_host and " " not in clean_host and "/" not in clean_host:
            img_sources.append(f"https://{clean_host}")

    directives = [
        "default-src 'self'",
        "script-src 'self'",
        "style-src 'self'",
        f"img-src {' '.join(img_sources)}",
        "font-src 'self'",
        f"connect-src {' '.join(connect_sources)}",
        "object-src 'none'",
        "base-uri 'self'",
        "form-action 'self'",
        "frame-ancestors 'none'",
    ]
    if settings.is_production:
        directives.append("upgrade-insecure-requests")
    return "; ".join(directives)


class RequestContextMiddleware:
    """Asigna X-Request-ID unico y registra telemetria HTTP sin PII."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers_dict = {k.lower(): v for k, v in scope.get("headers", [])}
        incoming_id = headers_dict.get(b"x-request-id", b"").decode("latin1").strip()
        req_id = incoming_id if _REQUEST_ID_RE.match(incoming_id) else str(uuid.uuid4())

        token = request_id_ctx.set(req_id)
        scope.setdefault("state", {})["request_id"] = req_id
        started = time.perf_counter()
        status_code = 500

        async def send_wrapper(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message["status"]
                raw_headers = list(message.get("headers", []))
                raw_headers.append((b"x-request-id", req_id.encode("ascii")))
                message["headers"] = raw_headers
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
            logger.info(
                "HTTP %s %s -> %s (%.2f ms)",
                scope.get("method", "-"),
                scope.get("path", "-"),
                status_code,
                elapsed_ms,
            )
            request_id_ctx.reset(token)


class SecurityHeadersMiddleware:
    """Inyecta cabeceras defensivas OWASP en cada respuesta HTTP."""

    def __init__(self, app: ASGIApp, settings: Settings) -> None:
        self.app = app
        self.csp = build_csp_header(settings)
        self.is_production = settings.is_production

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path: str = scope.get("path", "")

        async def send_wrapper(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                security_pairs: list[tuple[bytes, bytes]] = [
                    (b"content-security-policy", self.csp.encode("ascii")),
                    (b"x-content-type-options", b"nosniff"),
                    (b"x-frame-options", b"DENY"),
                    (b"referrer-policy", b"strict-origin-when-cross-origin"),
                    (b"permissions-policy", b"camera=(self), geolocation=(), microphone=()"),
                    (b"cross-origin-opener-policy", b"same-origin"),
                    (b"cross-origin-resource-policy", b"same-origin"),
                ]
                if self.is_production:
                    security_pairs.append(
                        (b"strict-transport-security", b"max-age=31536000; includeSubDomains")
                    )
                if path.startswith("/api/"):
                    security_pairs.append(
                        (b"cache-control", b"no-store, no-cache, must-revalidate, private")
                    )
                    security_pairs.append((b"pragma", b"no-cache"))

                existing_keys = {k.lower() for k, _ in headers}
                for key, val in security_pairs:
                    if key not in existing_keys:
                        headers.append((key, val))
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, send_wrapper)


class BodySizeLimitMiddleware:
    """Rechaza cuerpos demasiado grandes incluso con Transfer-Encoding: chunked."""

    def __init__(self, app: ASGIApp, max_body_bytes: int, upload_max_bytes: int = 8_912_896) -> None:
        self.app = app
        self.max_body_bytes = max_body_bytes
        # Las rutas de subida de comprobantes validaran el limite exacto de 8 MB + multipart overhead
        self.upload_max_bytes = upload_max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        method = scope.get("method", "GET").upper()
        if method in {"GET", "HEAD", "OPTIONS", "DELETE"}:
            await self.app(scope, receive, send)
            return

        path: str = scope.get("path", "")
        limit = self.upload_max_bytes if path == "/api/v1/escaner/analizar" else self.max_body_bytes

        headers_dict = {k.lower(): v for k, v in scope.get("headers", [])}
        content_length_raw = headers_dict.get(b"content-length")
        if content_length_raw is not None:
            try:
                content_length = int(content_length_raw.decode("ascii"))
            except ValueError:
                resp = JSONResponse(
                    status_code=400,
                    content={
                        "error": {
                            "code": "invalid_content_length",
                            "message": "Cabecera Content-Length invalida.",
                            "request_id": request_id_ctx.get("-"),
                        }
                    },
                )
                await resp(scope, receive, send)
                return
            if content_length > limit:
                resp = JSONResponse(
                    status_code=413,
                    content={
                        "error": {
                            "code": "payload_too_large",
                            "message": "El cuerpo de la solicitud excede el tamano maximo permitido.",
                            "request_id": request_id_ctx.get("-"),
                        }
                    },
                )
                await resp(scope, receive, send)
                return

        received_bytes = 0
        response_started = False

        async def tracked_send(message: Message) -> None:
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        async def limited_receive() -> Message:
            nonlocal received_bytes
            message = await receive()
            if message["type"] == "http.request":
                received_bytes += len(message.get("body", b""))
                if received_bytes > limit:
                    raise _BodyTooLargeInternal()
            return message

        try:
            await self.app(scope, limited_receive, tracked_send)
        except _BodyTooLargeInternal:
            if not response_started:
                resp = JSONResponse(
                    status_code=413,
                    content={
                        "error": {
                            "code": "payload_too_large",
                            "message": "El cuerpo de la solicitud excede el tamano maximo permitido.",
                            "request_id": request_id_ctx.get("-"),
                        }
                    },
                )
                await resp(scope, receive, send)


class _BodyTooLargeInternal(BaseException):
    """Excepcion de control ASGI (BaseException para evitar captura como 500 por ExceptionMiddleware)."""
