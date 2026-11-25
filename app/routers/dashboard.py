"""Endpoints del Modulo D: dashboard analitico, CRUD categorias y exportacion Excel."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response, status

from app.config import Settings, get_settings
from app.core.errors import AppError
from app.core.rate_limit import get_client_ip, limit_by_user_and_ip
from app.core.security import AuthenticatedUser
from app.db.supabase_client import get_user_postgrest_client
from app.schemas.dashboard import (
    CategoriaCreate,
    CategoriaProgresoResponse,
    CategoriaUpdate,
    ConfiguracionUsuarioUpdate,
    DashboardResumenResponse,
    validate_month_param,
)
from app.services.auditoria_service import record_security_event
from app.services.dashboard_service import (
    DashboardRepositoryProtocol,
    DashboardService,
    get_dashboard_repository,
)
from app.services.export_service import build_korafin_workbook


router = APIRouter(prefix="/api/v1/dashboard", tags=["dashboard"])


@router.get("/resumen", response_model=DashboardResumenResponse)
async def get_dashboard_summary(
    mes: Annotated[str | None, Query(min_length=7, max_length=7)] = None,
    user: AuthenticatedUser = Depends(
        limit_by_user_and_ip(scope="dashboard_resumen", user_limit_attr="rate_limit_default")
    ),
    repo: DashboardRepositoryProtocol = Depends(get_dashboard_repository),
) -> DashboardResumenResponse:
    try:
        clean_mes = validate_month_param(mes)
    except ValueError as exc:
        raise AppError(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code="invalid_month",
            message=str(exc),
        ) from exc

    summary, _, _ = await DashboardService(repo).get_summary(user=user, mes=clean_mes)
    return summary


@router.patch("/configuracion")
async def update_dashboard_settings(
    payload: ConfiguracionUsuarioUpdate,
    user: AuthenticatedUser = Depends(
        limit_by_user_and_ip(scope="dashboard_config", user_limit_attr="rate_limit_gastos_write")
    ),
    repo: DashboardRepositoryProtocol = Depends(get_dashboard_repository),
) -> dict:
    return await DashboardService(repo).update_config(user=user, payload=payload)


@router.get("/categorias", response_model=list[CategoriaProgresoResponse])
async def list_dashboard_categories(
    user: AuthenticatedUser = Depends(
        limit_by_user_and_ip(scope="categorias_read", user_limit_attr="rate_limit_default")
    ),
    repo: DashboardRepositoryProtocol = Depends(get_dashboard_repository),
) -> list[CategoriaProgresoResponse]:
    return await DashboardService(repo).list_categories(user=user)


@router.post(
    "/categorias",
    response_model=CategoriaProgresoResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_dashboard_category(
    payload: CategoriaCreate,
    user: AuthenticatedUser = Depends(
        limit_by_user_and_ip(scope="categorias_write", user_limit_attr="rate_limit_gastos_write")
    ),
    repo: DashboardRepositoryProtocol = Depends(get_dashboard_repository),
) -> CategoriaProgresoResponse:
    return await DashboardService(repo).create_category(user=user, payload=payload)


@router.patch("/categorias/{categoria_id}", response_model=CategoriaProgresoResponse)
async def update_dashboard_category(
    categoria_id: UUID,
    payload: CategoriaUpdate,
    user: AuthenticatedUser = Depends(
        limit_by_user_and_ip(scope="categorias_write", user_limit_attr="rate_limit_gastos_write")
    ),
    repo: DashboardRepositoryProtocol = Depends(get_dashboard_repository),
) -> CategoriaProgresoResponse:
    return await DashboardService(repo).update_category(
        user=user,
        categoria_id=categoria_id,
        payload=payload,
    )


@router.delete("/categorias/{categoria_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_dashboard_category(
    categoria_id: UUID,
    user: AuthenticatedUser = Depends(
        limit_by_user_and_ip(scope="categorias_write", user_limit_attr="rate_limit_gastos_write")
    ),
    repo: DashboardRepositoryProtocol = Depends(get_dashboard_repository),
) -> Response:
    await DashboardService(repo).delete_category(user=user, categoria_id=categoria_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/exportar-excel")
async def export_dashboard_excel(
    request: Request,
    mes: Annotated[str | None, Query(min_length=7, max_length=7)] = None,
    user: AuthenticatedUser = Depends(
        limit_by_user_and_ip(scope="dashboard_excel", user_limit_attr="rate_limit_compare")
    ),
    repo: DashboardRepositoryProtocol = Depends(get_dashboard_repository),
    settings: Settings = Depends(get_settings),
) -> Response:
    try:
        clean_mes = validate_month_param(mes)
    except ValueError as exc:
        raise AppError(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code="invalid_month",
            message=str(exc),
        ) from exc

    summary, expenses, cat_names = await DashboardService(repo).get_summary(user=user, mes=clean_mes)
    if not user.is_demo:
        db = get_user_postgrest_client(request=request, user=user, settings=settings)
        await record_security_event(
            db,
            user_id=user.user_id,
            evento="exportacion_datos",
            recurso="dashboard_excel",
            codigo_resultado=200,
            client_ip=get_client_ip(request, settings),
            settings=settings,
            detalle_seguro={"mes": summary.mes},
        )
    xlsx_bytes = build_korafin_workbook(
        summary=summary,
        expenses=expenses,
        category_names=cat_names,
    )
    filename = f"korafin-reporte-{summary.mes}.xlsx"
    return Response(
        content=xlsx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )
