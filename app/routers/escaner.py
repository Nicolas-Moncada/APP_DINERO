"""Endpoints del escaner IA (Modulo C): analizar sin guardar, confirmar y URL firmada."""

from __future__ import annotations

import logging
from typing import Annotated, Any, Protocol
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, Header, Request, Response, UploadFile, status
from postgrest.exceptions import APIError

from app.config import Settings, get_settings
from app.core.errors import AppError
from app.core.rate_limit import get_client_ip, limit_by_user_and_ip
from app.core.security import AuthenticatedUser
from app.db.supabase_client import build_service_role_postgrest_client, get_user_postgrest_client
from app.routers.auth import fetch_user_categories
from app.schemas.escaner import (
    EscanerConfirmarRequest,
    EscanerPreviewResponse,
    SignedReceiptUrlResponse,
    TipoEscaneo,
)
from app.schemas.gastos import GastoResponse
from app.services.auditoria_service import record_security_event
from app.services.file_sanitizer import MAX_IMAGE_BYTES, sanitize_receipt_image
from app.services.gastos_service import (
    GastosRepositoryProtocol,
    GastosService,
    SupabaseGastosRepository,
    get_gastos_repository,
)
from app.services.gemini_scanner import (
    ReceiptScannerProtocol,
    build_safe_preview,
    get_receipt_scanner,
)
from app.services.storage_service import (
    StorageServiceProtocol,
    get_storage_service,
    validate_user_receipt_path,
)


logger = logging.getLogger("korafin.escaner")
router = APIRouter(prefix="/api/v1/escaner", tags=["escaner"])
_PROVIDER_REFUND_CODES = frozenset(
    {"scanner_upstream_error", "scanner_timeout", "scanner_circuit_open"}
)


class QuotaRefunderProtocol(Protocol):
    """Interfaz para reembolsar 1 intento diario solo ante error de proveedor IA."""

    async def refund_scanner_quota(self, *, user: AuthenticatedUser) -> None: ...


class ServiceQuotaRefunder:
    """Reembolsa cuota usando service_role (no accesible por PostgREST de usuarios)."""

    def __init__(self, *, http_client: Any, settings: Settings) -> None:
        self._http_client = http_client
        self._settings = settings

    async def refund_scanner_quota(self, *, user: AuthenticatedUser) -> None:
        if user.is_demo and self._settings.is_demo_active:
            from app.demo.fixtures import get_demo_store

            demo_store = get_demo_store(self._settings)
            demo_store.quota_count = max(0, demo_store.quota_count - 1)
            return
        if self._settings.supabase_service_role_key is None:
            logger.warning("Reembolso de cuota IA omitido: SUPABASE_SERVICE_ROLE_KEY no configurada")
            return
        service_db = build_service_role_postgrest_client(
            settings=self._settings,
            http_client=self._http_client,
        )
        await service_db.rpc(
            "reembolsar_cuota_uso",
            {"p_user_id": str(user.user_id), "p_tipo_recurso": "escaner_ia"},
        ).execute()


def get_quota_refunder(
    request: Request,
    settings: Settings = Depends(get_settings),
) -> QuotaRefunderProtocol:
    """Proveedor inyectable para reembolso de cuota cuando falla Gemini upstream."""
    return ServiceQuotaRefunder(
        http_client=request.app.state.supabase_http_client,
        settings=settings,
    )


async def _read_bounded_upload(upload: UploadFile, max_bytes: int) -> bytes:
    """Lee un UploadFile por bloques abortando si supera el maximo permitido."""
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await upload.read(65536)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise AppError(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                code="file_too_large",
                message="La imagen supera el limite maximo de 8 MB.",
            )
        chunks.append(chunk)
    return b"".join(chunks)


@router.post("/analizar", response_model=EscanerPreviewResponse)
async def analyze_receipt(
    request: Request,
    file: UploadFile = File(...),
    tipo_escaneo: TipoEscaneo = Form("factura"),
    user: AuthenticatedUser = Depends(
        limit_by_user_and_ip(scope="escaner_analizar", user_limit_attr="rate_limit_scan")
    ),
    scanner: ReceiptScannerProtocol = Depends(get_receipt_scanner),
    storage: StorageServiceProtocol = Depends(get_storage_service),
    quota_refunder: QuotaRefunderProtocol = Depends(get_quota_refunder),
    settings: Settings = Depends(get_settings),
) -> EscanerPreviewResponse:
    """Valida imagen, consume cuota, sube a Storage privado y retorna preview sin guardar gasto."""
    raw_bytes = await _read_bounded_upload(file, MAX_IMAGE_BYTES)
    client_ip = get_client_ip(request, settings)

    # 1. Validacion y sanitizacion ANTES de Storage y Gemini
    try:
        sanitized = sanitize_receipt_image(raw_bytes, user_id=user.user_id)
    except AppError as exc:
        if not user.is_demo:
            db = get_user_postgrest_client(request=request, user=user, settings=settings)
            await record_security_event(
                db,
                user_id=user.user_id,
                evento="validacion_archivo_fallida",
                recurso="escaner",
                codigo_resultado=exc.status_code,
                client_ip=client_ip,
                settings=settings,
                detalle_seguro={"reason": exc.code},
            )
        raise

    # 2. Cuota diaria + deteccion de duplicados + categorias permitidas del usuario
    is_duplicate = False
    if user.is_demo and settings.is_demo_active:
        from app.demo.fixtures import get_demo_store

        demo_store = get_demo_store(settings)
        if demo_store.quota_count >= settings.gemini_daily_quota:
            raise AppError(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                code="daily_quota_exceeded",
                message="Alcanzaste tu cuota diaria de escaneos IA.",
            )
        demo_store.quota_count += 1
        user_categories = list(demo_store.categories)
        is_duplicate = any(
            row.get("comprobante_sha256") == sanitized.sha256_hex for row in demo_store.expenses
        )
    else:
        db = get_user_postgrest_client(request=request, user=user, settings=settings)
        try:
            await db.rpc(
                "consumir_cuota_uso",
                {"p_tipo_recurso": "escaner_ia", "p_limite": settings.gemini_daily_quota},
            ).execute()
        except APIError as exc:
            err_code = str(getattr(exc, "code", "") or "")
            err_msg = str(getattr(exc, "message", "") or str(exc)).lower()
            if err_code == "P0001" or "cuota diaria excedida" in err_msg:
                logger.warning("Cuota diaria agotada para usuario %s", user.user_id)
                await record_security_event(
                    db,
                    user_id=user.user_id,
                    evento="limite_excedido",
                    recurso="escaner_ia",
                    codigo_resultado=429,
                    client_ip=client_ip,
                    settings=settings,
                )
                raise AppError(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    code="daily_quota_exceeded",
                    message="Alcanzaste el limite diario de escaneos IA.",
                ) from exc
            logger.warning("Error BD al verificar cuota escaner para %s: %s", user.user_id, err_code)
            raise AppError(
                status_code=status.HTTP_502_BAD_GATEWAY,
                code="database_unavailable",
                message="No fue posible verificar tu cuota diaria en este momento.",
            ) from exc

        user_categories = await fetch_user_categories(user=user, settings=settings, db=db)
        is_duplicate = await SupabaseGastosRepository(db).exists_receipt_sha256(
            user_id=user.user_id,
            sha256_hex=sanitized.sha256_hex,
        )

    # 3. Extraer con Gemini Vision primero (evita huérfanos en Storage y reembolsa en fallo proveedor)
    try:
        raw_extraction = await scanner.extract_raw(
            jpeg_bytes=sanitized.jpeg_bytes,
            tipo_escaneo=tipo_escaneo,
            categories=user_categories,
        )
    except AppError as exc:
        if exc.code in _PROVIDER_REFUND_CODES:
            try:
                await quota_refunder.refund_scanner_quota(user=user)
            except Exception as refund_exc:
                logger.warning(
                    "No fue posible reembolsar cuota IA para %s (%s)",
                    user.user_id,
                    type(refund_exc).__name__,
                )
        raise

    # 4. Subir copia saneada al bucket privado
    stored_path = await storage.upload_receipt(
        user_id=user.user_id,
        object_path=sanitized.object_path,
        jpeg_bytes=sanitized.jpeg_bytes,
    )

    # 5. Validar esquema, allowlist, coherencia y PII
    try:
        preview = build_safe_preview(
            raw=raw_extraction,
            tipo_escaneo=tipo_escaneo,
            user_categories=user_categories,
            comprobante_ruta=stored_path,
            comprobante_sha256=sanitized.sha256_hex,
            es_duplicado=is_duplicate,
            settings=settings,
        )
    except Exception:
        await storage.delete_receipt(user_id=user.user_id, object_path=stored_path)
        raise

    if raw_extraction.advertencia_inyeccion and not user.is_demo:
        db = get_user_postgrest_client(request=request, user=user, settings=settings)
        await record_security_event(
            db,
            user_id=user.user_id,
            evento="revision_ia_requerida",
            recurso="escaner_ia",
            codigo_resultado=200,
            client_ip=client_ip,
            settings=settings,
            detalle_seguro={"flag": "prompt_injection_detected"},
        )

    return preview


@router.post(
    "/confirmar",
    response_model=GastoResponse,
    status_code=status.HTTP_201_CREATED,
)
async def confirm_scanned_expense(
    payload: EscanerConfirmarRequest,
    response: Response,
    user: AuthenticatedUser = Depends(
        limit_by_user_and_ip(scope="escaner_confirmar", user_limit_attr="rate_limit_gastos_write")
    ),
    repo: GastosRepositoryProtocol = Depends(get_gastos_repository),
    settings: Settings = Depends(get_settings),
    idempotency_key: Annotated[
        str | None,
        Header(alias="Idempotency-Key", min_length=8, max_length=128),
    ] = None,
) -> GastoResponse:
    """Guarda el gasto confirmado por el usuario y alimenta historial_precios."""
    # Validar que el usuario solo pueda asociar comprobantes dentro de su propia carpeta
    validate_user_receipt_path(user.user_id, payload.comprobante_ruta)

    service = GastosService(repo)
    result = await service.confirm_scanned_expense(
        user=user,
        payload=payload,
        idempotency_key=idempotency_key.strip() if idempotency_key else None,
        settings=settings,
    )
    if result.idempotente:
        response.status_code = status.HTTP_200_OK
    return result


@router.get("/comprobantes/{gasto_id}/url", response_model=SignedReceiptUrlResponse)
async def get_receipt_signed_url(
    gasto_id: UUID,
    request: Request,
    user: AuthenticatedUser = Depends(
        limit_by_user_and_ip(scope="escaner_signed_url", user_limit_attr="rate_limit_default")
    ),
    storage: StorageServiceProtocol = Depends(get_storage_service),
    settings: Settings = Depends(get_settings),
) -> SignedReceiptUrlResponse:
    """Genera URL firmada efimera (<= 120 s) tras verificar propiedad del gasto."""
    receipt_path: str | None = None
    if user.is_demo and settings.is_demo_active:
        from app.demo.fixtures import get_demo_store

        for row in get_demo_store(settings).expenses:
            if row["id"] == gasto_id:
                receipt_path = row.get("comprobante_ruta")
                break
    else:
        db = get_user_postgrest_client(request=request, user=user, settings=settings)
        receipt_path = await SupabaseGastosRepository(db).get_receipt_path(
            user_id=user.user_id,
            gasto_id=gasto_id,
        )

    if not receipt_path:
        raise AppError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="not_found",
            message="Comprobante no encontrado.",
        )

    signed_url, ttl = await storage.create_signed_url(
        user_id=user.user_id,
        object_path=receipt_path,
        expires_in=settings.signed_url_ttl_seconds,
    )
    return SignedReceiptUrlResponse(signed_url=signed_url, expires_in=ttl)
