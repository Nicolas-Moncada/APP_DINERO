"""Repositorio y servicio de gastos con defensa en profundidad sobre RLS y Modo Demo."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
import logging
from typing import Any, Protocol
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import Depends, Request, status
from postgrest import AsyncPostgrestClient
from postgrest.exceptions import APIError

from app.config import Settings, get_settings
from app.core.errors import AppError
from app.core.security import AuthenticatedUser, get_current_user
from app.db.supabase_client import build_user_postgrest_client
from app.schemas.escaner import EscanerConfirmarRequest
from app.schemas.gastos import GastoCreate, GastoResponse, GastosListResponse


logger = logging.getLogger("korafin.gastos")
BOGOTA_TZ = ZoneInfo("America/Bogota")


class GastosRepositoryProtocol(Protocol):
    """Interfaz desacoplada para operaciones de gastos (facilita pruebas de aislamiento RLS)."""

    async def create_expense(
        self,
        *,
        user_id: UUID,
        payload: GastoCreate,
        idempotency_key: str | None,
    ) -> GastoResponse: ...

    async def list_expenses(
        self,
        *,
        user_id: UUID,
        limit: int,
        offset: int,
        categoria_id: UUID | None = None,
        metodo_pago: str | None = None,
        desde: datetime | None = None,
        hasta: datetime | None = None,
    ) -> GastosListResponse: ...

    async def get_expense_by_id(
        self,
        *,
        user_id: UUID,
        gasto_id: UUID,
    ) -> GastoResponse | None: ...

    async def delete_expense(
        self,
        *,
        user_id: UUID,
        gasto_id: UUID,
    ) -> bool: ...


class SupabaseGastosRepository:
    """Implementacion PostgREST ejecutada con el JWT del usuario autenticado (RLS activo)."""

    def __init__(self, db: AsyncPostgrestClient) -> None:
        self._db = db

    async def create_expense(
        self,
        *,
        user_id: UUID,
        payload: GastoCreate,
        idempotency_key: str | None,
        comprobante_ruta: str | None = None,
        comprobante_sha256: str | None = None,
        requiere_revision: bool = False,
        confianza_ia: Decimal | None = None,
        notas_revision: str = "",
        alimentar_historial: bool = False,
    ) -> GastoResponse:
        fecha_efectiva = payload.fecha or datetime.now(BOGOTA_TZ)
        items_json = [
            {
                "nombre_producto": item.nombre_producto,
                "cantidad": str(item.cantidad),
                "unidad": item.unidad,
                "precio_unitario": str(item.precio_unitario),
                "categoria_id": str(item.categoria_id) if item.categoria_id else None,
            }
            for item in payload.items
        ]

        rpc_params: dict[str, Any] = {
            "p_comercio": payload.comercio,
            "p_descripcion": payload.descripcion,
            "p_monto_total": str(payload.monto_total),
            "p_metodo_pago": payload.metodo_pago,
            "p_fuente": payload.fuente,
            "p_fecha": fecha_efectiva.isoformat(),
            "p_categoria_id": str(payload.categoria_id) if payload.categoria_id else None,
            "p_ultimos_4_digitos": payload.ultimos_4_digitos,
            "p_clave_idempotencia": idempotency_key,
            "p_items": items_json,
            "p_comprobante_ruta": comprobante_ruta,
            "p_comprobante_sha256": comprobante_sha256,
            "p_requiere_revision": requiere_revision,
            "p_confianza_ia": str(confianza_ia) if confianza_ia is not None else None,
            "p_notas_revision": notas_revision,
            "p_alimentar_historial": alimentar_historial,
        }

        try:
            response = await self._db.rpc("crear_gasto_con_items", rpc_params).execute()
        except APIError as exc:
            err_code = getattr(exc, "code", None)
            logger.warning("Error PostgREST al crear gasto para %s: code=%s", user_id, err_code)
            if err_code == "23503":
                raise AppError(
                    status_code=status.HTTP_404_NOT_FOUND,
                    code="category_not_found",
                    message="La categoria indicada no existe.",
                ) from exc
            raise AppError(
                status_code=status.HTTP_400_BAD_REQUEST,
                code="expense_create_failed",
                message="No fue posible registrar el gasto.",
            ) from exc

        data = response.data
        if not isinstance(data, dict) or "gasto" not in data:
            raise AppError(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                code="internal_error",
                message="Error al procesar la respuesta del gasto.",
            )

        gasto_dict = dict(data["gasto"])
        gasto_dict["tiene_comprobante"] = bool(gasto_dict.pop("comprobante_ruta", None))
        gasto_dict["items"] = data.get("items") or []
        gasto_dict["idempotente"] = bool(data.get("idempotente", False))
        return GastoResponse.model_validate(gasto_dict)

    async def list_expenses(
        self,
        *,
        user_id: UUID,
        limit: int,
        offset: int,
        categoria_id: UUID | None = None,
        metodo_pago: str | None = None,
        desde: datetime | None = None,
        hasta: datetime | None = None,
    ) -> GastosListResponse:
        query = (
            self._db.from_("gastos")
            .select(
                "id,categoria_id,comercio,descripcion,monto_total,metodo_pago,fuente,"
                "fecha,ultimos_4_digitos,comprobante_ruta,requiere_revision,confianza_ia,notas_revision,creado_en"
            )
            .eq("user_id", str(user_id))
        )
        if categoria_id is not None:
            query = query.eq("categoria_id", str(categoria_id))
        if metodo_pago is not None:
            query = query.eq("metodo_pago", metodo_pago)
        if desde is not None:
            query = query.gte("fecha", desde.isoformat())
        if hasta is not None:
            query = query.lte("fecha", hasta.isoformat())

        try:
            response = await query.order("fecha", desc=True).range(offset, offset + limit - 1).execute()
        except APIError as exc:
            logger.warning("Error PostgREST al listar gastos para %s", user_id)
            raise AppError(
                status_code=status.HTTP_502_BAD_GATEWAY,
                code="database_unavailable",
                message="No fue posible consultar los gastos en este momento.",
            ) from exc

        rows = []
        for raw_row in response.data or []:
            clean_row = dict(raw_row)
            clean_row["tiene_comprobante"] = bool(clean_row.pop("comprobante_ruta", None))
            rows.append(GastoResponse.model_validate(clean_row))

        return GastosListResponse(items=rows, limit=limit, offset=offset, count=len(rows))

    async def get_expense_by_id(
        self,
        *,
        user_id: UUID,
        gasto_id: UUID,
    ) -> GastoResponse | None:
        try:
            gasto_resp = (
                await self._db.from_("gastos")
                .select(
                    "id,categoria_id,comercio,descripcion,monto_total,metodo_pago,fuente,"
                    "fecha,ultimos_4_digitos,comprobante_ruta,requiere_revision,confianza_ia,notas_revision,creado_en"
                )
                .eq("id", str(gasto_id))
                .eq("user_id", str(user_id))
                .maybe_single()
                .execute()
            )
        except APIError as exc:
            if getattr(exc, "code", None) == "PGRST116":
                return None
            logger.warning("Error PostgREST al consultar gasto %s para %s", gasto_id, user_id)
            raise AppError(
                status_code=status.HTTP_502_BAD_GATEWAY,
                code="database_unavailable",
                message="No fue posible consultar el gasto.",
            ) from exc

        if gasto_resp is None or not gasto_resp.data:
            return None

        items_resp = (
            await self._db.from_("gasto_items")
            .select("id,gasto_id,categoria_id,nombre_producto,cantidad,unidad,precio_unitario,subtotal,fecha")
            .eq("gasto_id", str(gasto_id))
            .eq("user_id", str(user_id))
            .order("creado_en", desc=False)
            .execute()
        )
        gasto_dict = dict(gasto_resp.data)
        gasto_dict["tiene_comprobante"] = bool(gasto_dict.pop("comprobante_ruta", None))
        gasto_dict["items"] = items_resp.data or []
        return GastoResponse.model_validate(gasto_dict)

    async def get_receipt_path(self, *, user_id: UUID, gasto_id: UUID) -> str | None:
        try:
            resp = (
                await self._db.from_("gastos")
                .select("comprobante_ruta")
                .eq("id", str(gasto_id))
                .eq("user_id", str(user_id))
                .maybe_single()
                .execute()
            )
        except APIError as exc:
            if getattr(exc, "code", None) == "PGRST116":
                return None
            raise AppError(
                status_code=status.HTTP_502_BAD_GATEWAY,
                code="database_unavailable",
                message="No fue posible verificar el comprobante.",
            ) from exc
        if resp is None or not resp.data:
            return None
        return resp.data.get("comprobante_ruta")

    async def delete_expense(self, *, user_id: UUID, gasto_id: UUID) -> bool:
        try:
            resp = (
                await self._db.from_("gastos")
                .delete()
                .eq("id", str(gasto_id))
                .eq("user_id", str(user_id))
                .execute()
            )
            return bool(resp.data)
        except APIError as exc:
            logger.warning("Error PostgREST al eliminar gasto %s para %s", gasto_id, user_id)
            raise AppError(
                status_code=status.HTTP_502_BAD_GATEWAY,
                code="database_unavailable",
                message="No fue posible eliminar el gasto.",
            ) from exc

    async def exists_receipt_sha256(self, *, user_id: UUID, sha256_hex: str) -> bool:
        try:
            resp = (
                await self._db.from_("gastos")
                .select("id")
                .eq("user_id", str(user_id))
                .eq("comprobante_sha256", sha256_hex)
                .limit(1)
                .execute()
            )
            return bool(resp.data)
        except APIError:
            return False


def get_gastos_repository(
    request: Request,
    user: AuthenticatedUser = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
) -> GastosRepositoryProtocol:
    """Proveedor inyectable del repositorio de gastos (usa fixture local solo en DEMO_MODE dev)."""
    if user.is_demo and settings.is_demo_active:
        from app.demo.fixtures import get_demo_store

        return get_demo_store(settings)
    db = build_user_postgrest_client(
        settings=settings,
        user_token=user.access_token,
        http_client=request.app.state.supabase_http_client,
    )
    return SupabaseGastosRepository(db)


class GastosService:
    """Orquesta casos de uso de gastos asegurando propiedad por user_id del JWT."""

    def __init__(self, repo: GastosRepositoryProtocol) -> None:
        self._repo = repo

    async def create_expense(
        self,
        *,
        user: AuthenticatedUser,
        payload: GastoCreate,
        idempotency_key: str | None,
    ) -> GastoResponse:
        return await self._repo.create_expense(
            user_id=user.user_id,
            payload=payload,
            idempotency_key=idempotency_key,
        )

    async def confirm_scanned_expense(
        self,
        *,
        user: AuthenticatedUser,
        payload: EscanerConfirmarRequest,
        idempotency_key: str | None,
        settings: Settings,
    ) -> GastoResponse:
        from app.schemas.gastos import GastoItemCreate

        gasto_create = GastoCreate.model_construct(
            categoria_id=payload.categoria_id,
            comercio=payload.comercio,
            descripcion=payload.descripcion,
            monto_total=payload.monto_total,
            metodo_pago=payload.metodo_pago,
            fuente=payload.fuente,
            fecha=payload.fecha,
            ultimos_4_digitos=payload.ultimos_4_digitos,
            items=[
                GastoItemCreate(
                    nombre_producto=it.nombre_producto,
                    cantidad=it.cantidad,
                    unidad=it.unidad,
                    precio_unitario=it.precio_unitario,
                    categoria_id=it.categoria_id,
                )
                for it in payload.items
            ],
        )

        if user.is_demo and settings.is_demo_active:
            from app.demo.fixtures import get_demo_store

            return await get_demo_store(settings).create_expense(
                user_id=user.user_id,
                payload=gasto_create,
                idempotency_key=idempotency_key,
                extra_fields={
                    "comprobante_ruta": payload.comprobante_ruta,
                    "comprobante_sha256": payload.comprobante_sha256,
                    "requiere_revision": payload.requiere_revision,
                    "confianza_ia": payload.confianza_ia,
                    "notas_revision": payload.notas_revision,
                },
            )

        if isinstance(self._repo, SupabaseGastosRepository):
            return await self._repo.create_expense(
                user_id=user.user_id,
                payload=gasto_create,
                idempotency_key=idempotency_key,
                comprobante_ruta=payload.comprobante_ruta,
                comprobante_sha256=payload.comprobante_sha256,
                requiere_revision=payload.requiere_revision,
                confianza_ia=payload.confianza_ia,
                notas_revision=payload.notas_revision,
                alimentar_historial=True,
            )

        return await self._repo.create_expense(
            user_id=user.user_id,
            payload=gasto_create,
            idempotency_key=idempotency_key,
        )

    async def list_expenses(
        self,
        *,
        user: AuthenticatedUser,
        limit: int,
        offset: int,
        categoria_id: UUID | None = None,
        metodo_pago: str | None = None,
        desde: datetime | None = None,
        hasta: datetime | None = None,
    ) -> GastosListResponse:
        return await self._repo.list_expenses(
            user_id=user.user_id,
            limit=limit,
            offset=offset,
            categoria_id=categoria_id,
            metodo_pago=metodo_pago,
            desde=desde,
            hasta=hasta,
        )

    async def get_expense(
        self,
        *,
        user: AuthenticatedUser,
        gasto_id: UUID,
    ) -> GastoResponse:
        gasto = await self._repo.get_expense_by_id(
            user_id=user.user_id,
            gasto_id=gasto_id,
        )
        if gasto is None:
            raise AppError(
                status_code=status.HTTP_404_NOT_FOUND,
                code="not_found",
                message="Gasto no encontrado",
            )
        return gasto

    async def delete_expense(
        self,
        *,
        user: AuthenticatedUser,
        gasto_id: UUID,
        storage: Any = None,
    ) -> None:
        receipt_path: str | None = None
        get_path_fn = getattr(self._repo, "get_receipt_path", None)
        if callable(get_path_fn):
            receipt_path = await get_path_fn(user_id=user.user_id, gasto_id=gasto_id)

        deleted = await self._repo.delete_expense(user_id=user.user_id, gasto_id=gasto_id)
        if not deleted:
            raise AppError(
                status_code=status.HTTP_404_NOT_FOUND,
                code="not_found",
                message="Gasto no encontrado",
            )
        if receipt_path and storage is not None:
            del_fn = getattr(storage, "delete_receipt", None)
            if callable(del_fn):
                await del_fn(user_id=user.user_id, object_path=receipt_path)
