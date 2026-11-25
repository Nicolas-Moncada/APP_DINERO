"""Endpoints seguros de ejemplo para gastos (POST / GET / GET por ID)."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Response, status

from app.config import Settings, get_settings
from app.core.rate_limit import limit_by_user_and_ip
from app.core.security import AuthenticatedUser
from app.schemas.gastos import GastoCreate, GastoResponse, GastosListResponse, MetodoPago
from app.services.gastos_service import GastosRepositoryProtocol, GastosService, get_gastos_repository
from app.services.storage_service import StorageServiceProtocol, get_storage_service


router = APIRouter(prefix="/api/v1/gastos", tags=["gastos"])


@router.post(
    "",
    response_model=GastoResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_gasto(
    payload: GastoCreate,
    response: Response,
    user: AuthenticatedUser = Depends(
        limit_by_user_and_ip(scope="gastos_write", user_limit_attr="rate_limit_gastos_write")
    ),
    repo: GastosRepositoryProtocol = Depends(get_gastos_repository),
    idempotency_key: Annotated[
        str | None,
        Header(alias="Idempotency-Key", min_length=8, max_length=128),
    ] = None,
) -> GastoResponse:
    """Registra un gasto para el usuario autenticado (JWT) con soporte de idempotencia."""
    service = GastosService(repo)
    result = await service.create_expense(
        user=user,
        payload=payload,
        idempotency_key=idempotency_key.strip() if idempotency_key else None,
    )
    if result.idempotente:
        response.status_code = status.HTTP_200_OK
    return result


@router.get(
    "",
    response_model=GastosListResponse,
)
async def list_gastos(
    user: AuthenticatedUser = Depends(
        limit_by_user_and_ip(scope="gastos_read", user_limit_attr="rate_limit_default")
    ),
    repo: GastosRepositoryProtocol = Depends(get_gastos_repository),
    settings: Settings = Depends(get_settings),
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0, le=10000)] = 0,
    categoria_id: UUID | None = None,
    metodo_pago: MetodoPago | None = None,
    desde: datetime | None = None,
    hasta: datetime | None = None,
) -> GastosListResponse:
    """Lista gastos del usuario autenticado con paginacion acotada."""
    bounded_limit = min(limit, settings.max_pagination_limit)
    service = GastosService(repo)
    return await service.list_expenses(
        user=user,
        limit=bounded_limit,
        offset=offset,
        categoria_id=categoria_id,
        metodo_pago=metodo_pago,
        desde=desde,
        hasta=hasta,
    )


@router.get(
    "/{gasto_id}",
    response_model=GastoResponse,
)
async def get_gasto(
    gasto_id: UUID,
    user: AuthenticatedUser = Depends(
        limit_by_user_and_ip(scope="gastos_read", user_limit_attr="rate_limit_default")
    ),
    repo: GastosRepositoryProtocol = Depends(get_gastos_repository),
) -> GastoResponse:
    """Obtiene un gasto del usuario autenticado; recursos ajenos responden 404."""
    service = GastosService(repo)
    return await service.get_expense(user=user, gasto_id=gasto_id)


@router.delete(
    "/{gasto_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_gasto(
    gasto_id: UUID,
    user: AuthenticatedUser = Depends(
        limit_by_user_and_ip(scope="gastos_write", user_limit_attr="rate_limit_gastos_write")
    ),
    repo: GastosRepositoryProtocol = Depends(get_gastos_repository),
    storage: StorageServiceProtocol = Depends(get_storage_service),
) -> Response:
    """Elimina un gasto y su comprobante asociado en Storage; recursos ajenos responden 404."""
    service = GastosService(repo)
    await service.delete_expense(user=user, gasto_id=gasto_id, storage=storage)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
