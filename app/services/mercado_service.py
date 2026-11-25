"""Repositorio y servicio de listas de mercado bajo RLS y filtro explicito por user_id."""

from __future__ import annotations

from decimal import Decimal
import logging
from typing import Any, Protocol
from uuid import UUID

from fastapi import Depends, Request, status
from postgrest import AsyncPostgrestClient
from postgrest.exceptions import APIError

from app.config import Settings, get_settings
from app.core.errors import AppError
from app.core.security import AuthenticatedUser, get_current_user
from app.db.supabase_client import build_user_postgrest_client
from app.schemas.comparador import (
    ListaItemCreate,
    ListaItemResponse,
    ListaItemUpdate,
    ListaMercadoCreate,
    ListaMercadoResponse,
    ListasMercadoResponse,
)
from app.services.ssrf_guard import validate_safe_image_url


logger = logging.getLogger("korafin.mercado")


def _hydrate_list(list_row: dict[str, Any], item_rows: list[dict[str, Any]]) -> ListaMercadoResponse:
    items_out: list[ListaItemResponse] = []
    total_est = Decimal("0.00")
    total_cart = Decimal("0.00")
    cart_count = 0

    for item in item_rows:
        qty = Decimal(str(item.get("cantidad") or "1"))
        price = Decimal(str(item.get("precio_estimado") or "0")).quantize(Decimal("0.01"))
        subtotal = (qty * price).quantize(Decimal("0.01"))
        total_est += subtotal
        if item.get("en_carrito"):
            total_cart += subtotal
            cart_count += 1
        items_out.append(
            ListaItemResponse.model_validate(
                {**item, "subtotal_estimado": subtotal}
            )
        )

    return ListaMercadoResponse.model_validate(
        {
            **list_row,
            "total_estimado": total_est.quantize(Decimal("0.01")),
            "total_en_carrito": total_cart.quantize(Decimal("0.01")),
            "total_items": len(items_out),
            "items_en_carrito": cart_count,
            "items": items_out,
        }
    )


class MercadoRepositoryProtocol(Protocol):
    async def list_shopping_lists(self, *, user_id: UUID, limit: int) -> ListasMercadoResponse: ...

    async def create_shopping_list(
        self,
        *,
        user_id: UUID,
        payload: ListaMercadoCreate,
    ) -> ListaMercadoResponse: ...

    async def get_shopping_list(self, *, user_id: UUID, lista_id: UUID) -> ListaMercadoResponse | None: ...

    async def delete_shopping_list(self, *, user_id: UUID, lista_id: UUID) -> bool: ...

    async def add_item(
        self,
        *,
        user_id: UUID,
        lista_id: UUID,
        payload: ListaItemCreate,
        safe_image_url: str | None,
    ) -> ListaItemResponse | None: ...

    async def update_item(
        self,
        *,
        user_id: UUID,
        lista_id: UUID,
        item_id: UUID,
        updates: dict[str, Any],
    ) -> ListaItemResponse | None: ...

    async def delete_item(self, *, user_id: UUID, lista_id: UUID, item_id: UUID) -> bool: ...


class SupabaseMercadoRepository:
    """Acceso PostgREST para listas_mercado y lista_mercado_items con JWT de usuario."""

    def __init__(self, db: AsyncPostgrestClient) -> None:
        self._db = db

    async def list_shopping_lists(self, *, user_id: UUID, limit: int) -> ListasMercadoResponse:
        try:
            lists_resp = (
                await self._db.from_("listas_mercado")
                .select("id,nombre,presupuesto_objetivo,archivada,fecha")
                .eq("user_id", str(user_id))
                .eq("archivada", False)
                .order("fecha", desc=True)
                .limit(limit)
                .execute()
            )
            lists_data = lists_resp.data or []
            if not lists_data:
                return ListasMercadoResponse(items=[], count=0)

            list_ids = [row["id"] for row in lists_data]
            items_resp = (
                await self._db.from_("lista_mercado_items")
                .select(
                    "id,lista_id,nombre_producto,presentacion,cantidad,en_carrito,"
                    "tienda_seleccionada,precio_estimado,imagen_url,fecha"
                )
                .eq("user_id", str(user_id))
                .in_("lista_id", list_ids)
                .order("creado_en", desc=False)
                .execute()
            )
        except APIError as exc:
            logger.warning("Error PostgREST al listar listas_mercado para %s", user_id)
            raise AppError(
                status_code=status.HTTP_502_BAD_GATEWAY,
                code="database_unavailable",
                message="No fue posible consultar tus listas de mercado.",
            ) from exc

        items_by_list: dict[str, list[dict[str, Any]]] = {}
        for item in items_resp.data or []:
            items_by_list.setdefault(str(item["lista_id"]), []).append(item)

        hydrated = [
            _hydrate_list(row, items_by_list.get(str(row["id"]), []))
            for row in lists_data
        ]
        return ListasMercadoResponse(items=hydrated, count=len(hydrated))

    async def create_shopping_list(
        self,
        *,
        user_id: UUID,
        payload: ListaMercadoCreate,
    ) -> ListaMercadoResponse:
        try:
            resp = (
                await self._db.from_("listas_mercado")
                .insert(
                    {
                        "user_id": str(user_id),
                        "nombre": payload.nombre,
                        "presupuesto_objetivo": str(payload.presupuesto_objetivo),
                    }
                )
                .execute()
            )
        except APIError as exc:
            raise AppError(
                status_code=status.HTTP_400_BAD_REQUEST,
                code="list_create_failed",
                message="No fue posible crear la lista de mercado.",
            ) from exc
        row = (resp.data or [None])[0]
        if not row:
            raise AppError(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                code="internal_error",
                message="Error al crear la lista.",
            )
        return _hydrate_list(row, [])

    async def get_shopping_list(self, *, user_id: UUID, lista_id: UUID) -> ListaMercadoResponse | None:
        try:
            resp = (
                await self._db.from_("listas_mercado")
                .select("id,nombre,presupuesto_objetivo,archivada,fecha")
                .eq("id", str(lista_id))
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
                message="No fue posible consultar la lista.",
            ) from exc
        if resp is None or not resp.data:
            return None

        items_resp = (
            await self._db.from_("lista_mercado_items")
            .select(
                "id,lista_id,nombre_producto,presentacion,cantidad,en_carrito,"
                "tienda_seleccionada,precio_estimado,imagen_url,fecha"
            )
            .eq("lista_id", str(lista_id))
            .eq("user_id", str(user_id))
            .order("creado_en", desc=False)
            .execute()
        )
        return _hydrate_list(resp.data, items_resp.data or [])

    async def delete_shopping_list(self, *, user_id: UUID, lista_id: UUID) -> bool:
        resp = (
            await self._db.from_("listas_mercado")
            .delete()
            .eq("id", str(lista_id))
            .eq("user_id", str(user_id))
            .execute()
        )
        return bool(resp.data)

    async def add_item(
        self,
        *,
        user_id: UUID,
        lista_id: UUID,
        payload: ListaItemCreate,
        safe_image_url: str | None,
    ) -> ListaItemResponse | None:
        # Verificar propiedad de la lista antes de insertar (ademas de FK compuesta)
        owner = await self.get_shopping_list(user_id=user_id, lista_id=lista_id)
        if owner is None:
            return None

        try:
            resp = (
                await self._db.from_("lista_mercado_items")
                .insert(
                    {
                        "user_id": str(user_id),
                        "lista_id": str(lista_id),
                        "nombre_producto": payload.nombre_producto,
                        "presentacion": payload.presentacion,
                        "cantidad": str(payload.cantidad),
                        "tienda_seleccionada": payload.tienda_seleccionada,
                        "precio_estimado": str(payload.precio_estimado),
                        "imagen_url": safe_image_url,
                    }
                )
                .execute()
            )
        except APIError as exc:
            if getattr(exc, "code", None) == "23503":
                return None
            raise AppError(
                status_code=status.HTTP_400_BAD_REQUEST,
                code="item_create_failed",
                message="No fue posible agregar el producto.",
            ) from exc

        row = (resp.data or [None])[0]
        if not row:
            return None
        qty = Decimal(str(row.get("cantidad") or "1"))
        price = Decimal(str(row.get("precio_estimado") or "0")).quantize(Decimal("0.01"))
        return ListaItemResponse.model_validate({**row, "subtotal_estimado": (qty * price).quantize(Decimal("0.01"))})

    async def update_item(
        self,
        *,
        user_id: UUID,
        lista_id: UUID,
        item_id: UUID,
        updates: dict[str, Any],
    ) -> ListaItemResponse | None:
        resp = (
            await self._db.from_("lista_mercado_items")
            .update(updates)
            .eq("id", str(item_id))
            .eq("lista_id", str(lista_id))
            .eq("user_id", str(user_id))
            .execute()
        )
        row = (resp.data or [None])[0]
        if not row:
            return None
        qty = Decimal(str(row.get("cantidad") or "1"))
        price = Decimal(str(row.get("precio_estimado") or "0")).quantize(Decimal("0.01"))
        return ListaItemResponse.model_validate({**row, "subtotal_estimado": (qty * price).quantize(Decimal("0.01"))})

    async def delete_item(self, *, user_id: UUID, lista_id: UUID, item_id: UUID) -> bool:
        resp = (
            await self._db.from_("lista_mercado_items")
            .delete()
            .eq("id", str(item_id))
            .eq("lista_id", str(lista_id))
            .eq("user_id", str(user_id))
            .execute()
        )
        return bool(resp.data)


def get_mercado_repository(
    request: Request,
    user: AuthenticatedUser = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
) -> MercadoRepositoryProtocol:
    if user.is_demo and settings.is_demo_active:
        from app.demo.fixtures import get_demo_store

        return get_demo_store(settings)
    db = build_user_postgrest_client(
        settings=settings,
        user_token=user.access_token,
        http_client=request.app.state.supabase_http_client,
    )
    return SupabaseMercadoRepository(db)


class MercadoService:
    """Casos de uso de listas de mercado con validacion estricta de URLs de imagen."""

    def __init__(self, repo: MercadoRepositoryProtocol, settings: Settings) -> None:
        self._repo = repo
        self._allowed_image_hosts = {h.lower() for h in settings.store_allowed_image_hosts}

    async def list_lists(self, *, user: AuthenticatedUser, limit: int) -> ListasMercadoResponse:
        return await self._repo.list_shopping_lists(user_id=user.user_id, limit=limit)

    async def create_list(
        self,
        *,
        user: AuthenticatedUser,
        payload: ListaMercadoCreate,
    ) -> ListaMercadoResponse:
        return await self._repo.create_shopping_list(user_id=user.user_id, payload=payload)

    async def get_list(self, *, user: AuthenticatedUser, lista_id: UUID) -> ListaMercadoResponse:
        found = await self._repo.get_shopping_list(user_id=user.user_id, lista_id=lista_id)
        if found is None:
            raise AppError(status_code=status.HTTP_404_NOT_FOUND, code="not_found", message="Lista no encontrada")
        return found

    async def delete_list(self, *, user: AuthenticatedUser, lista_id: UUID) -> None:
        deleted = await self._repo.delete_shopping_list(user_id=user.user_id, lista_id=lista_id)
        if not deleted:
            raise AppError(status_code=status.HTTP_404_NOT_FOUND, code="not_found", message="Lista no encontrada")

    async def add_item(
        self,
        *,
        user: AuthenticatedUser,
        lista_id: UUID,
        payload: ListaItemCreate,
    ) -> ListaItemResponse:
        safe_img = validate_safe_image_url(
            payload.imagen_url,
            allowed_image_hosts=self._allowed_image_hosts,
        )
        created = await self._repo.add_item(
            user_id=user.user_id,
            lista_id=lista_id,
            payload=payload,
            safe_image_url=safe_img,
        )
        if created is None:
            raise AppError(status_code=status.HTTP_404_NOT_FOUND, code="not_found", message="Lista no encontrada")
        return created

    async def update_item(
        self,
        *,
        user: AuthenticatedUser,
        lista_id: UUID,
        item_id: UUID,
        payload: ListaItemUpdate,
    ) -> ListaItemResponse:
        updates = payload.model_dump(exclude_unset=True)
        if "cantidad" in updates and updates["cantidad"] is not None:
            updates["cantidad"] = str(updates["cantidad"])
        if "precio_estimado" in updates and updates["precio_estimado"] is not None:
            updates["precio_estimado"] = str(updates["precio_estimado"])
        if "imagen_url" in updates:
            updates["imagen_url"] = validate_safe_image_url(
                updates["imagen_url"],
                allowed_image_hosts=self._allowed_image_hosts,
            )
        if not updates:
            raise AppError(
                status_code=status.HTTP_400_BAD_REQUEST,
                code="empty_update",
                message="Debes enviar al menos un campo por actualizar.",
            )
        updated = await self._repo.update_item(
            user_id=user.user_id,
            lista_id=lista_id,
            item_id=item_id,
            updates=updates,
        )
        if updated is None:
            raise AppError(status_code=status.HTTP_404_NOT_FOUND, code="not_found", message="Producto no encontrado")
        return updated

    async def delete_item(self, *, user: AuthenticatedUser, lista_id: UUID, item_id: UUID) -> None:
        deleted = await self._repo.delete_item(user_id=user.user_id, lista_id=lista_id, item_id=item_id)
        if not deleted:
            raise AppError(status_code=status.HTTP_404_NOT_FOUND, code="not_found", message="Producto no encontrado")
