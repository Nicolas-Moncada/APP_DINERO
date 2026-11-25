"""Endpoint de salud /healthz sin informacion sensible."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.core.rate_limit import limit_by_ip


router = APIRouter(tags=["salud"])


@router.get(
    "/healthz",
    dependencies=[Depends(limit_by_ip(scope="healthz", limit_attr="rate_limit_default"))],
)
async def health_check() -> dict[str, str]:
    """Verifica disponibilidad del proceso sin exponer versiones ni detalles internos."""
    return {"status": "ok"}
