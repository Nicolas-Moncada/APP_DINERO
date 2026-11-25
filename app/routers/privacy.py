"""Endpoints Habeas Data (Ley 1581/2012): exportar todos los datos y borrar cuenta."""

from __future__ import annotations

from datetime import datetime, timezone
import logging

from fastapi import APIRouter, Depends, Request, status
import httpx
from storage3 import AsyncStorageClient

from app.config import Settings, get_settings
from app.core.errors import AppError
from app.core.rate_limit import get_client_ip, limit_by_user_and_ip
from app.core.security import AuthenticatedUser, require_recent_auth
from app.db.supabase_client import get_user_postgrest_client
from app.schemas.dashboard import EliminarCuentaRequest, ExportacionTotalResponse
from app.services.auditoria_service import record_security_event


logger = logging.getLogger("korafin.privacy")
router = APIRouter(prefix="/api/v1/privacidad", tags=["privacidad"])

USER_EXPORT_TABLES = (
    "perfiles",
    "categorias",
    "gastos",
    "gasto_items",
    "listas_mercado",
    "lista_mercado_items",
    "historial_precios",
    "cuotas_uso",
)


@router.get("/exportar-todo", response_model=ExportacionTotalResponse)
async def export_all_my_data(
    request: Request,
    _rate: AuthenticatedUser = Depends(
        limit_by_user_and_ip(scope="privacy_export", user_limit_attr="rate_limit_compare")
    ),
    user: AuthenticatedUser = Depends(require_recent_auth),
    settings: Settings = Depends(get_settings),
) -> ExportacionTotalResponse:
    """Exporta todos los datos personales del usuario autenticado (exige reauth reciente)."""
    if user.is_demo and settings.is_demo_active:
        from app.demo.fixtures import get_demo_store

        demo = get_demo_store(settings)
        return ExportacionTotalResponse(
            exportado_en=datetime.now(timezone.utc),
            user_id=user.user_id,
            datos=demo.export_all_demo_data(),
        )

    db = get_user_postgrest_client(request=request, user=user, settings=settings)
    await record_security_event(
        db,
        user_id=user.user_id,
        evento="exportacion_datos",
        recurso="privacidad",
        codigo_resultado=200,
        client_ip=get_client_ip(request, settings),
        settings=settings,
    )

    exported: dict[str, list[dict]] = {}
    for table in USER_EXPORT_TABLES:
        resp = (
            await db.from_(table)
            .select("*")
            .eq("user_id", str(user.user_id))
            .limit(5000)
            .execute()
        )
        exported[table] = resp.data or []

    return ExportacionTotalResponse(
        exportado_en=datetime.now(timezone.utc),
        user_id=user.user_id,
        datos=exported,
    )


@router.delete("/cuenta", status_code=status.HTTP_200_OK)
async def delete_my_account(
    payload: EliminarCuentaRequest,
    request: Request,
    _rate: AuthenticatedUser = Depends(
        limit_by_user_and_ip(scope="privacy_delete", user_limit_attr="rate_limit_gastos_write")
    ),
    user: AuthenticatedUser = Depends(require_recent_auth),
    settings: Settings = Depends(get_settings),
) -> dict[str, str]:
    """Elimina cuenta en auth.users (ON DELETE CASCADE) y borra objetos del usuario en Storage."""
    if payload.confirmacion != "ELIMINAR":
        raise AppError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="confirmation_required",
            message="Debes escribir ELIMINAR para confirmar el borrado definitivo.",
        )

    if user.is_demo and settings.is_demo_active:
        return {"status": "deleted", "mode": "demo"}

    if settings.supabase_service_role_key is None or not settings.supabase_service_role_key.get_secret_value().strip():
        raise AppError(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="account_delete_unconfigured",
            message="El borrado automatico requiere configurar service_role en el servidor.",
        )

    db = get_user_postgrest_client(request=request, user=user, settings=settings)
    await record_security_event(
        db,
        user_id=user.user_id,
        evento="eliminacion_cuenta",
        recurso="privacidad",
        codigo_resultado=200,
        client_ip=get_client_ip(request, settings),
        settings=settings,
    )

    service_key = settings.supabase_service_role_key.get_secret_value()
    http_client: httpx.AsyncClient = request.app.state.supabase_http_client

    # 1. Eliminar TODOS los comprobantes privados del usuario en Storage (paginado)
    storage_client = AsyncStorageClient(
        url=f"{settings.supabase_url.rstrip('/')}/storage/v1",
        headers={"apikey": service_key, "Authorization": f"Bearer {service_key}"},
        http_client=http_client,
    )
    try:
        bucket = storage_client.from_("comprobantes")
        offset = 0
        page_size = 100
        while True:
            listed = await bucket.list(
                path=str(user.user_id),
                options={"limit": page_size, "offset": offset},
            )
            if not isinstance(listed, list) or not listed:
                break
            paths = [
                f"{user.user_id}/{entry['name']}"
                for entry in listed
                if isinstance(entry, dict) and entry.get("name")
            ]
            if paths:
                await bucket.remove(paths)
            if len(listed) < page_size:
                break
            offset += page_size
    except Exception as exc:
        logger.error("Error al limpiar Storage en borrado de cuenta %s: %s", user.user_id, type(exc).__name__)
        raise AppError(
            status_code=status.HTTP_502_BAD_GATEWAY,
            code="storage_cleanup_failed",
            message="No fue posible eliminar tus comprobantes almacenados. Intenta de nuevo.",
        ) from exc

    # 2. Eliminar usuario en Supabase Auth Admin (dispara ON DELETE CASCADE en las 9 tablas)
    try:
        admin_resp = await http_client.delete(
            f"{settings.supabase_url.rstrip('/')}/auth/v1/admin/users/{user.user_id}",
            headers={"apikey": service_key, "Authorization": f"Bearer {service_key}"},
        )
        if admin_resp.status_code >= 400:
            raise AppError(
                status_code=status.HTTP_502_BAD_GATEWAY,
                code="account_delete_failed",
                message="No fue posible completar la eliminacion de la cuenta.",
            )
    except httpx.HTTPError as exc:
        logger.warning("Fallo HTTP al eliminar usuario %s: %s", user.user_id, type(exc).__name__)
        raise AppError(
            status_code=status.HTTP_502_BAD_GATEWAY,
            code="account_delete_failed",
            message="No fue posible eliminar la cuenta en este momento.",
        ) from exc

    return {"status": "deleted"}
