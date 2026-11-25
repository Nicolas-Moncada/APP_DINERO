"""Servicio de Storage privado ('comprobantes') con URLs firmadas <= 120 s."""

from __future__ import annotations

import logging
import re
from typing import Protocol
from uuid import UUID

from fastapi import Depends, Request, status
import httpx
from storage3 import AsyncStorageClient

from app.config import Settings, get_settings
from app.core.errors import AppError
from app.core.security import AuthenticatedUser, get_current_user


logger = logging.getLogger("korafin.storage")
_OBJECT_PATH_RE = re.compile(r"^[0-9a-f-]+/[0-9a-f-]+\.jpg$")


class StorageServiceProtocol(Protocol):
    """Interfaz para subir comprobantes y generar URLs firmadas efimeras."""

    async def upload_receipt(self, *, user_id: UUID, object_path: str, jpeg_bytes: bytes) -> str: ...

    async def create_signed_url(
        self,
        *,
        user_id: UUID,
        object_path: str,
        expires_in: int = 90,
    ) -> tuple[str, int]: ...

    async def delete_receipt(self, *, user_id: UUID, object_path: str) -> None: ...


def validate_user_receipt_path(user_id: UUID, object_path: str) -> str:
    """Verifica estrictamente que la ruta pertenezca a la carpeta del usuario autenticado."""
    clean = object_path.strip()
    if not _OBJECT_PATH_RE.fullmatch(clean):
        raise AppError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="invalid_receipt_path",
            message="Ruta de comprobante no valida.",
        )
    if not clean.startswith(f"{user_id}/"):
        raise AppError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="not_found",
            message="Comprobante no encontrado.",
        )
    return clean


class SupabaseStorageService:
    """Cliente Storage autenticado con el JWT del usuario (RLS en storage.objects)."""

    BUCKET_NAME = "comprobantes"

    def __init__(self, *, client: AsyncStorageClient, max_ttl: int = 120) -> None:
        self._client = client
        self._max_ttl = min(120, max(15, max_ttl))

    async def upload_receipt(self, *, user_id: UUID, object_path: str, jpeg_bytes: bytes) -> str:
        safe_path = validate_user_receipt_path(user_id, object_path)
        try:
            await self._client.from_(self.BUCKET_NAME).upload(
                path=safe_path,
                file=jpeg_bytes,
                file_options={"content-type": "image/jpeg", "upsert": "false"},
            )
        except Exception as exc:
            logger.warning("Fallo al subir comprobante a Storage para %s: %s", user_id, type(exc).__name__)
            raise AppError(
                status_code=status.HTTP_502_BAD_GATEWAY,
                code="storage_upload_failed",
                message="No fue posible almacenar el comprobante de forma segura.",
            ) from exc
        return safe_path

    async def create_signed_url(
        self,
        *,
        user_id: UUID,
        object_path: str,
        expires_in: int = 90,
    ) -> tuple[str, int]:
        safe_path = validate_user_receipt_path(user_id, object_path)
        bounded_ttl = min(self._max_ttl, max(15, int(expires_in)))
        try:
            resp = await self._client.from_(self.BUCKET_NAME).create_signed_url(
                path=safe_path,
                expires_in=bounded_ttl,
            )
        except Exception as exc:
            logger.warning("Fallo al firmar URL de comprobante para %s: %s", user_id, type(exc).__name__)
            raise AppError(
                status_code=status.HTTP_502_BAD_GATEWAY,
                code="signed_url_failed",
                message="No fue posible generar el enlace temporal del comprobante.",
            ) from exc

        signed_url = None
        if isinstance(resp, dict):
            signed_url = resp.get("signedURL") or resp.get("signedUrl") or resp.get("signed_url")
        if not isinstance(signed_url, str) or not signed_url.startswith("https://"):
            raise AppError(
                status_code=status.HTTP_502_BAD_GATEWAY,
                code="signed_url_failed",
                message="No fue posible generar un enlace temporal seguro.",
            )
        return signed_url, bounded_ttl

    async def delete_receipt(self, *, user_id: UUID, object_path: str) -> None:
        safe_path = validate_user_receipt_path(user_id, object_path)
        try:
            await self._client.from_(self.BUCKET_NAME).remove([safe_path])
        except Exception as exc:
            logger.warning("No se pudo eliminar comprobante %s: %s", safe_path, type(exc).__name__)


def get_storage_service(
    request: Request,
    user: AuthenticatedUser = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
) -> StorageServiceProtocol:
    """Fabrica el servicio de Storage (usa fixture local solo en DEMO_MODE dev)."""
    if user.is_demo and settings.is_demo_active:
        from app.demo.fixtures import get_demo_store

        return get_demo_store(settings)

    http_client: httpx.AsyncClient = request.app.state.supabase_http_client
    storage_url = f"{settings.supabase_url.rstrip('/')}/storage/v1"
    storage_client = AsyncStorageClient(
        url=storage_url,
        headers={
            "apikey": settings.supabase_anon_key.get_secret_value(),
            "Authorization": f"Bearer {user.access_token}",
        },
        http_client=http_client,
    )
    return SupabaseStorageService(client=storage_client, max_ttl=settings.signed_url_ttl_seconds)
