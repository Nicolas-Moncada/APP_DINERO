"""Endpoints del Modulo B: listas de mercado y comparador hibrido anti-SSRF."""

from __future__ import annotations

import logging
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response, status
from postgrest.exceptions import APIError

from app.config import Settings, get_settings
from app.core.errors import AppError
from app.core.rate_limit import get_client_ip, limit_by_user_and_ip
from app.core.security import AuthenticatedUser
from app.db.supabase_client import get_user_postgrest_client
from app.schemas.comparador import (
    ComparadorQueryValidator,
    ComparadorResponse,
    ListaItemCreate,
    ListaItemResponse,
    ListaItemUpdate,
    ListaMercadoCreate,
    ListaMercadoResponse,
    ListasMercadoResponse,
)
from app.services.auditoria_service import record_security_event
from app.services.comparador_service import ComparadorService, get_comparador_service
from app.services.mercado_service import (
    MercadoRepositoryProtocol,
    MercadoService,
    get_mercado_repository,
)


logger = logging.getLogger("korafin.mercado.router")
router = APIRouter(prefix="/api/v1/mercado", tags=["mercado"])


@router.get("/comparar", response_model=ComparadorResponse)
async def compare_prices(
    request: Request,
    q: Annotated[str, Query(min_length=2, max_length=80)],
    user: AuthenticatedUser = Depends(
        limit_by_user_and_ip(scope="mercado_comparar", user_limit_attr="rate_limit_compare")
    ),
    comparador: ComparadorService = Depends(get_comparador_service),
    settings: Settings = Depends(get_settings),
) -> ComparadorResponse:
    """Compara precios por texto (NUNCA URL) entre tiendas online y tu historial propio."""
    try:
        validated = ComparadorQueryValidator(q=q)
    except ValueError as exc:
        raise AppError(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code="invalid_search_query",
            message=str(exc),
        ) from exc

    # Cuota diaria por usuario en comparador
    if user.is_demo and settings.is_demo_active:
        from app.demo.fixtures import get_demo_store

        demo = get_demo_store(settings)
        if demo.compare_quota_count >= settings.comparator_daily_quota:
            raise AppError(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                code="daily_quota_exceeded",
                message="Alcanzaste la cuota diaria de comparaciones.",
            )
        demo.compare_quota_count += 1
    else:
        db = get_user_postgrest_client(request=request, user=user, settings=settings)
        try:
            await db.rpc(
                "consumir_cuota_uso",
                {"p_tipo_recurso": "comparador_precios", "p_limite": settings.comparator_daily_quota},
            ).execute()
        except APIError as exc:
            err_code = str(getattr(exc, "code", "") or "")
            err_msg = str(getattr(exc, "message", "") or str(exc)).lower()
            if err_code == "P0001" or "cuota diaria excedida" in err_msg:
                await record_security_event(
                    db,
                    user_id=user.user_id,
                    evento="limite_excedido",
                    recurso="comparador_precios",
                    codigo_resultado=429,
                    client_ip=get_client_ip(request, settings),
                    settings=settings,
                )
                raise AppError(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    code="daily_quota_exceeded",
                    message="Alcanzaste tu cuota diaria de comparaciones.",
                ) from exc
            logger.warning("Error BD al verificar cuota comparador para %s: %s", user.user_id, err_code)
            raise AppError(
                status_code=status.HTTP_502_BAD_GATEWAY,
                code="database_unavailable",
                message="No fue posible verificar tu cuota de comparaciones.",
            ) from exc

    return await comparador.compare(user=user, query=validated.q)


@router.get("/listas", response_model=ListasMercadoResponse)
async def list_shopping_lists(
    user: AuthenticatedUser = Depends(
        limit_by_user_and_ip(scope="mercado_read", user_limit_attr="rate_limit_default")
    ),
    repo: MercadoRepositoryProtocol = Depends(get_mercado_repository),
    settings: Settings = Depends(get_settings),
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> ListasMercadoResponse:
    return await MercadoService(repo, settings).list_lists(user=user, limit=limit)


@router.post("/listas", response_model=ListaMercadoResponse, status_code=status.HTTP_201_CREATED)
async def create_shopping_list(
    payload: ListaMercadoCreate,
    user: AuthenticatedUser = Depends(
        limit_by_user_and_ip(scope="mercado_write", user_limit_attr="rate_limit_gastos_write")
    ),
    repo: MercadoRepositoryProtocol = Depends(get_mercado_repository),
    settings: Settings = Depends(get_settings),
) -> ListaMercadoResponse:
    return await MercadoService(repo, settings).create_list(user=user, payload=payload)


@router.get("/listas/{lista_id}", response_model=ListaMercadoResponse)
async def get_shopping_list(
    lista_id: UUID,
    user: AuthenticatedUser = Depends(
        limit_by_user_and_ip(scope="mercado_read", user_limit_attr="rate_limit_default")
    ),
    repo: MercadoRepositoryProtocol = Depends(get_mercado_repository),
    settings: Settings = Depends(get_settings),
) -> ListaMercadoResponse:
    return await MercadoService(repo, settings).get_list(user=user, lista_id=lista_id)


@router.delete("/listas/{lista_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_shopping_list(
    lista_id: UUID,
    user: AuthenticatedUser = Depends(
        limit_by_user_and_ip(scope="mercado_write", user_limit_attr="rate_limit_gastos_write")
    ),
    repo: MercadoRepositoryProtocol = Depends(get_mercado_repository),
    settings: Settings = Depends(get_settings),
) -> Response:
    await MercadoService(repo, settings).delete_list(user=user, lista_id=lista_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/listas/{lista_id}/items",
    response_model=ListaItemResponse,
    status_code=status.HTTP_201_CREATED,
)
async def add_shopping_item(
    lista_id: UUID,
    payload: ListaItemCreate,
    user: AuthenticatedUser = Depends(
        limit_by_user_and_ip(scope="mercado_write", user_limit_attr="rate_limit_gastos_write")
    ),
    repo: MercadoRepositoryProtocol = Depends(get_mercado_repository),
    settings: Settings = Depends(get_settings),
) -> ListaItemResponse:
    return await MercadoService(repo, settings).add_item(user=user, lista_id=lista_id, payload=payload)


@router.patch("/listas/{lista_id}/items/{item_id}", response_model=ListaItemResponse)
async def update_shopping_item(
    lista_id: UUID,
    item_id: UUID,
    payload: ListaItemUpdate,
    user: AuthenticatedUser = Depends(
        limit_by_user_and_ip(scope="mercado_write", user_limit_attr="rate_limit_gastos_write")
    ),
    repo: MercadoRepositoryProtocol = Depends(get_mercado_repository),
    settings: Settings = Depends(get_settings),
) -> ListaItemResponse:
    return await MercadoService(repo, settings).update_item(
        user=user,
        lista_id=lista_id,
        item_id=item_id,
        payload=payload,
    )


@router.delete("/listas/{lista_id}/items/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_shopping_item(
    lista_id: UUID,
    item_id: UUID,
    user: AuthenticatedUser = Depends(
        limit_by_user_and_ip(scope="mercado_write", user_limit_attr="rate_limit_gastos_write")
    ),
    repo: MercadoRepositoryProtocol = Depends(get_mercado_repository),
    settings: Settings = Depends(get_settings),
) -> Response:
    await MercadoService(repo, settings).delete_item(user=user, lista_id=lista_id, item_id=item_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
