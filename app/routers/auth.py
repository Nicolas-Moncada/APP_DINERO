"""Servicios y dependencias de autenticacion, perfil y consentimiento Habeas Data."""

from __future__ import annotations

from datetime import datetime, timezone
import logging

from fastapi import APIRouter, Depends, Request, status
import httpx
from postgrest import AsyncPostgrestClient
from postgrest.exceptions import APIError

from app.config import Settings, get_settings
from app.core.errors import AppError
from app.core.rate_limit import get_client_ip, limit_by_ip, limit_by_user_and_ip
from app.core.security import AuthenticatedUser, get_current_user, is_token_revoked, revoke_user_tokens
from app.db.supabase_client import get_user_postgrest_client
from app.schemas.auth import (
    AuthProfileResponse,
    CategoriaSummary,
    ConsentRequest,
    PublicAuthConfigResponse,
)
from app.services.auditoria_service import record_security_event


logger = logging.getLogger("korafin.auth")
router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


@router.get(
    "/config",
    response_model=PublicAuthConfigResponse,
    dependencies=[Depends(limit_by_ip(scope="auth_config", limit_attr="rate_limit_default"))],
)
async def get_public_auth_config(
    settings: Settings = Depends(get_settings),
) -> PublicAuthConfigResponse:
    """Devuelve parametros publicos no sensibles para inicializar Google OAuth PKCE."""
    return PublicAuthConfigResponse(
        app_name=settings.app_name,
        demo_mode=settings.is_demo_active,
        supabase_url=settings.supabase_origin,
        supabase_anon_key=settings.supabase_anon_key.get_secret_value(),
        inactivity_timeout_minutes=settings.inactivity_timeout_minutes,
        registration_mode=settings.registration_mode,
    )


async def fetch_user_categories(
    *,
    user: AuthenticatedUser,
    settings: Settings,
    db: AsyncPostgrestClient | None,
) -> list[CategoriaSummary]:
    """Obtiene exclusivamente las categorias propias del usuario autenticado."""
    if user.is_demo and settings.is_demo_active:
        from app.demo.fixtures import get_demo_store

        return list(get_demo_store(settings).categories)

    if db is None:
        return []
    resp = (
        await db.from_("categorias")
        .select("id,nombre,slug,color_hex,icono,presupuesto_mensual")
        .eq("user_id", str(user.user_id))
        .order("orden", desc=False)
        .execute()
    )
    return [CategoriaSummary.model_validate(row) for row in (resp.data or [])]


@router.get(
    "/me",
    response_model=AuthProfileResponse,
)
async def get_my_profile(
    user: AuthenticatedUser = Depends(
        limit_by_user_and_ip(scope="auth_me", user_limit_attr="rate_limit_default")
    ),
    request: Request = None,  # type: ignore[assignment]
    settings: Settings = Depends(get_settings),
) -> AuthProfileResponse:
    """Retorna perfil, preferencias y categorias base del usuario autenticado."""
    if user.is_demo and settings.is_demo_active:
        from app.demo.fixtures import get_demo_store

        return get_demo_store(settings).get_profile()

    db = get_user_postgrest_client(request=request, user=user, settings=settings)
    try:
        await db.rpc("asegurar_perfil_inicial", {}).execute()
        perfil_resp = (
            await db.from_("perfiles")
            .select(
                "nombre_completo,moneda,zona_horaria,presupuesto_mensual,"
                "umbral_alerta_pct,umbral_hormiga_monto,umbral_hormiga_frecuencia,"
                "modo_privado_auto,tema_preferido,consentimiento_habeas_data,tokens_revocados_antes_en"
            )
            .eq("user_id", str(user.user_id))
            .maybe_single()
            .execute()
        )
        cats = await fetch_user_categories(user=user, settings=settings, db=db)
    except APIError as exc:
        logger.warning("Error al obtener perfil para %s", user.user_id)
        raise AppError(
            status_code=status.HTTP_502_BAD_GATEWAY,
            code="profile_unavailable",
            message="No fue posible cargar tu perfil en este momento.",
        ) from exc

    perfil_data = (perfil_resp.data if perfil_resp else None) or {}
    revoked_raw = perfil_data.get("tokens_revocados_antes_en")
    if isinstance(revoked_raw, str) and revoked_raw:
        try:
            revoked_dt = datetime.fromisoformat(revoked_raw.replace("Z", "+00:00"))
            revoked_epoch = int(revoked_dt.timestamp())
            revoke_user_tokens(user.user_id, revoked_epoch)
            if is_token_revoked(user.user_id, user.issued_at):
                raise AppError(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    code="unauthorized",
                    message="No autorizado",
                    headers={"WWW-Authenticate": "Bearer"},
                )
        except ValueError:
            pass
    return AuthProfileResponse(
        user_id=user.user_id,
        email=user.email,
        nombre_completo=perfil_data.get("nombre_completo", ""),
        moneda=perfil_data.get("moneda", "COP"),
        zona_horaria=perfil_data.get("zona_horaria", settings.timezone),
        presupuesto_mensual=perfil_data.get("presupuesto_mensual", 0),
        umbral_alerta_pct=perfil_data.get("umbral_alerta_pct", 80),
        umbral_hormiga_monto=perfil_data.get("umbral_hormiga_monto", 15000),
        umbral_hormiga_frecuencia=perfil_data.get("umbral_hormiga_frecuencia", 3),
        modo_privado_auto=perfil_data.get("modo_privado_auto", True),
        tema_preferido=perfil_data.get("tema_preferido", "auto"),
        consentimiento_habeas_data=bool(perfil_data.get("consentimiento_habeas_data", False)),
        categorias=cats,
        is_demo=False,
    )


@router.post("/consent")
async def accept_habeas_data_consent(
    _payload: ConsentRequest,
    request: Request,
    user: AuthenticatedUser = Depends(
        limit_by_user_and_ip(scope="auth_consent", user_limit_attr="rate_limit_default")
    ),
    settings: Settings = Depends(get_settings),
) -> dict[str, bool]:
    """Registra consentimiento de tratamiento de datos (Ley 1581 de 2012)."""
    if user.is_demo and settings.is_demo_active:
        from app.demo.fixtures import get_demo_store

        get_demo_store(settings).consentimiento_habeas_data = True
        return {"consentimiento_habeas_data": True}

    db = get_user_postgrest_client(request=request, user=user, settings=settings)
    try:
        await (
            db.from_("perfiles")
            .update(
                {
                    "consentimiento_habeas_data": True,
                    "consentimiento_en": datetime.now(timezone.utc).isoformat(),
                }
            )
            .eq("user_id", str(user.user_id))
            .execute()
        )
    except APIError as exc:
        logger.warning("Error al guardar consentimiento para %s", user.user_id)
        raise AppError(
            status_code=status.HTTP_502_BAD_GATEWAY,
            code="consent_update_failed",
            message="No fue posible guardar tu consentimiento.",
        ) from exc

    return {"consentimiento_habeas_data": True}


@router.post("/logout-all")
async def logout_all_sessions(
    request: Request,
    user: AuthenticatedUser = Depends(
        limit_by_user_and_ip(scope="auth_logout_all", user_limit_attr="rate_limit_default")
    ),
    settings: Settings = Depends(get_settings),
) -> dict[str, str]:
    """Cierra sesion globalmente en Supabase Auth, revoca JWT activos y registra auditoria."""
    if user.is_demo and settings.is_demo_active:
        return {"status": "ok"}

    # Revocar inmediatamente en memoria del backend para bloquear JWTs emitidos antes o ahora
    revoke_user_tokens(user.user_id)

    db = get_user_postgrest_client(request=request, user=user, settings=settings)
    try:
        await db.rpc("revocar_sesiones_usuario", {}).execute()
    except APIError as exc:
        logger.warning("No se pudo persistir revocacion en BD para %s", user.user_id)
        raise AppError(
            status_code=status.HTTP_502_BAD_GATEWAY,
            code="logout_global_failed",
            message="No fue posible revocar tus sesiones en la base de datos.",
        ) from exc

    await record_security_event(
        db,
        user_id=user.user_id,
        evento="cierre_sesion_global",
        recurso="auth",
        codigo_resultado=200,
        client_ip=get_client_ip(request, settings),
        settings=settings,
    )

    http_client: httpx.AsyncClient = request.app.state.supabase_http_client
    try:
        logout_resp = await http_client.post(
            f"{settings.supabase_url.rstrip('/')}/auth/v1/logout?scope=global",
            headers={
                "apikey": settings.supabase_anon_key.get_secret_value(),
                "Authorization": f"Bearer {user.access_token}",
            },
        )
        if logout_resp.status_code >= 400:
            raise AppError(
                status_code=status.HTTP_502_BAD_GATEWAY,
                code="logout_global_failed",
                message="No fue posible cerrar las sesiones activas en el proveedor de identidad.",
            )
    except httpx.HTTPError as exc:
        logger.warning("No se pudo invocar logout global en Supabase: %s", type(exc).__name__)
        raise AppError(
            status_code=status.HTTP_502_BAD_GATEWAY,
            code="logout_global_failed",
            message="Error de comunicacion al cerrar sesiones en todos los dispositivos.",
        ) from exc

    return {"status": "ok"}
