"""Logging estructurado en JSON con redaccion de PII, tokens y secretos."""

from __future__ import annotations

from contextvars import ContextVar
from datetime import datetime, timezone
import json
import logging
import re
from typing import Any


request_id_ctx: ContextVar[str] = ContextVar("request_id", default="-")

# Patrones para redactar credenciales, JWTs y datos personales en logs
_JWT_RE = re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b")
_BEARER_RE = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]+")
_APIKEY_RE = re.compile(r"(?i)(apikey|api_key|service_role|jwt_secret|password|secret)\s*[:=]\s*[^\s,;\"']+")
_GOOGLE_KEY_RE = re.compile(r"\bAIza[0-9A-Za-z_-]{20,}\b")
_EMAIL_RE = re.compile(r"\b([A-Za-z0-9._%+-])[A-Za-z0-9._%+-]*@([A-Za-z0-9.-]+\.[A-Za-z]{2,})\b")
_CO_PHONE_RE = re.compile(r"\b3\d{9}\b")


def redact_sensitive_text(text: str) -> str:
    """Elimina tokens JWT, llaves API, correos y telefonos colombianos de cadenas de log."""
    if not text:
        return text
    cleaned = _BEARER_RE.sub("Bearer [REDACTED]", text)
    cleaned = _JWT_RE.sub("[JWT_REDACTED]", cleaned)
    cleaned = _GOOGLE_KEY_RE.sub("[GEMINI_KEY_REDACTED]", cleaned)
    cleaned = _APIKEY_RE.sub(r"\1=[REDACTED]", cleaned)
    cleaned = _EMAIL_RE.sub(r"\1***@\2", cleaned)
    cleaned = _CO_PHONE_RE.sub("3***[PHONE_REDACTED]", cleaned)
    return cleaned


class SensitiveDataFilter(logging.Filter):
    """Filtro que garantiza redaccion antes de emitir cualquier registro de log."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id_ctx.get("-")
        if isinstance(record.msg, str):
            record.msg = redact_sensitive_text(record.msg)
        if record.args:
            if isinstance(record.args, tuple):
                record.args = tuple(
                    redact_sensitive_text(arg) if isinstance(arg, str) else arg
                    for arg in record.args
                )
            elif isinstance(record.args, dict):
                record.args = {
                    k: redact_sensitive_text(v) if isinstance(v, str) else v
                    for k, v in record.args.items()
                }
        return True


class JsonLogFormatter(logging.Formatter):
    """Formateador JSON compacto apto para observabilidad sin exponer PII."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "request_id": getattr(record, "request_id", request_id_ctx.get("-")),
            "message": redact_sensitive_text(record.getMessage()),
        }
        extra_data = getattr(record, "extra_data", None)
        if isinstance(extra_data, dict):
            payload["context"] = {
                k: redact_sensitive_text(v) if isinstance(v, str) else v
                for k, v in extra_data.items()
            }
        if record.exc_info:
            payload["exception_type"] = record.exc_info[0].__name__ if record.exc_info[0] else "Error"
        return json.dumps(payload, ensure_ascii=True)


def configure_logging(log_level: str = "INFO") -> None:
    """Configura el logger raiz de la aplicacion con formato JSON y redaccion."""
    root_logger = logging.getLogger()
    root_logger.handlers.clear()
    handler = logging.StreamHandler()
    handler.setFormatter(JsonLogFormatter())
    handler.addFilter(SensitiveDataFilter())
    root_logger.addHandler(handler)
    root_logger.setLevel(getattr(logging, log_level.upper(), logging.INFO))

    # Reducir verbosidad de librerias HTTP que podrian registrar cabeceras
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
