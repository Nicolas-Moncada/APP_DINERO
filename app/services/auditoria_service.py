"""Servicio append-only para registrar eventos de seguridad sin PII."""

from __future__ import annotations

import hashlib
import logging
from typing import Any, Literal
from uuid import UUID

from postgrest import AsyncPostgrestClient
from postgrest.exceptions import APIError

from app.config import Settings
from app.core.logging import request_id_ctx


logger = logging.getLogger("korafin.audit")

AuditEventType = Literal[
    "login_exitoso",
    "login_rechazado",
    "cierre_sesion_global",
    "exportacion_datos",
    "eliminacion_cuenta",
    "fallo_autorizacion",
    "limite_excedido",
    "validacion_archivo_fallida",
    "revision_ia_requerida",
]


def hash_client_ip(client_ip: str, settings: Settings) -> str:
    """Genera hash SHA-256 con salt para registrar IPs sin almacenar PII directa."""
    salt = settings.audit_hash_salt.get_secret_value()
    digest = hashlib.sha256(f"{salt}:{client_ip}".encode("utf-8")).hexdigest()
    return digest


async def record_security_event(
    db: AsyncPostgrestClient,
    *,
    user_id: UUID,
    evento: AuditEventType,
    recurso: str,
    codigo_resultado: int,
    client_ip: str,
    settings: Settings,
    detalle_seguro: dict[str, Any] | None = None,
) -> None:
    """Inserta un evento en la tabla append-only auditoria usando el JWT del usuario."""
    payload = {
        "user_id": str(user_id),
        "evento": evento,
        "recurso": recurso[:80],
        "codigo_resultado": max(100, min(599, int(codigo_resultado))),
        "request_id": request_id_ctx.get("-")[:64],
        "ip_hash": hash_client_ip(client_ip, settings),
        "detalle_seguro": detalle_seguro or {},
    }
    try:
        await db.from_("auditoria").insert(payload).execute()
    except (APIError, Exception) as exc:
        # El fallo de auditoria secundaria no debe filtrar excepciones ni romper la respuesta
        logger.warning("No fue posible persistir evento de auditoria %s: %s", evento, type(exc).__name__)
