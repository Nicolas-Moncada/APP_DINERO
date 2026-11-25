"""Logica analitica del Dashboard, gastos hormiga, alertas y CRUD de categorias."""

from __future__ import annotations

import calendar
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import logging
import re
from typing import Any, Protocol
import unicodedata
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import Depends, Request, status
from postgrest import AsyncPostgrestClient
from postgrest.exceptions import APIError

from app.config import Settings, get_settings
from app.core.errors import AppError
from app.core.security import AuthenticatedUser, get_current_user
from app.db.supabase_client import build_user_postgrest_client
from app.schemas.dashboard import (
    AlertaPresupuesto,
    CategoriaCreate,
    CategoriaProgresoResponse,
    CategoriaUpdate,
    ConfiguracionUsuarioUpdate,
    DashboardResumenResponse,
    DiaEvolucion,
    GastoHormigaPatron,
    GastosHormigaResumen,
    HeatmapDia,
    MetodoPagoResumen,
)


logger = logging.getLogger("korafin.dashboard")
BOGOTA_TZ = ZoneInfo("America/Bogota")

METODO_LABELS = {
    "nequi": "Nequi",
    "efectivo": "Efectivo",
    "tarjeta": "Tarjeta",
    "otro": "Otro",
}


def _slugify(name: str) -> str:
    norm = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-z0-9]+", "-", norm.lower()).strip("-")
    return slug[:60] or "categoria"


def _month_bounds_bogota(mes: str | None) -> tuple[str, datetime, datetime, int, int]:
    now_bogota = datetime.now(BOGOTA_TZ)
    if mes:
        year, month = map(int, mes.split("-"))
    else:
        year, month = now_bogota.year, now_bogota.month
    days_in_month = calendar.monthrange(year, month)[1]
    start_bogota = datetime(year, month, 1, 0, 0, 0, tzinfo=BOGOTA_TZ)
    if month == 12:
        end_bogota = datetime(year + 1, 1, 1, 0, 0, 0, tzinfo=BOGOTA_TZ)
    else:
        end_bogota = datetime(year, month + 1, 1, 0, 0, 0, tzinfo=BOGOTA_TZ)

    if year == now_bogota.year and month == now_bogota.month:
        days_remaining = max(1, days_in_month - now_bogota.day + 1)
    elif start_bogota > now_bogota:
        days_remaining = days_in_month
    else:
        days_remaining = 0

    return f"{year:04d}-{month:02d}", start_bogota, end_bogota, days_in_month, days_remaining


def _alert_state(spent: Decimal, budget: Decimal, warn_pct: int) -> tuple[int, str]:
    if budget <= 0:
        return 0, "normal"
    pct = int((spent * Decimal("100")) // budget)
    if spent >= budget:
        return pct, "excedido_100"
    if pct >= warn_pct:
        return pct, "aviso_80"
    return pct, "normal"


class DashboardRepositoryProtocol(Protocol):
    async def get_profile_config(self, *, user_id: UUID) -> dict[str, Any]: ...

    async def update_profile_config(
        self,
        *,
        user_id: UUID,
        updates: dict[str, Any],
    ) -> dict[str, Any]: ...

    async def list_categories(self, *, user_id: UUID) -> list[dict[str, Any]]: ...

    async def create_category(
        self,
        *,
        user_id: UUID,
        payload: CategoriaCreate,
    ) -> dict[str, Any]: ...

    async def update_category(
        self,
        *,
        user_id: UUID,
        categoria_id: UUID,
        updates: dict[str, Any],
    ) -> dict[str, Any] | None: ...

    async def delete_category(self, *, user_id: UUID, categoria_id: UUID) -> bool: ...

    async def list_month_expenses_with_items(
        self,
        *,
        user_id: UUID,
        start_utc: datetime,
        end_utc: datetime,
    ) -> list[dict[str, Any]]: ...


class SupabaseDashboardRepository:
    """Acceso PostgREST para dashboard y categorias con JWT de usuario."""

    def __init__(self, db: AsyncPostgrestClient) -> None:
        self._db = db

    async def get_profile_config(self, *, user_id: UUID) -> dict[str, Any]:
        resp = (
            await self._db.from_("perfiles")
            .select(
                "presupuesto_mensual,umbral_alerta_pct,umbral_hormiga_monto,"
                "umbral_hormiga_frecuencia,modo_privado_auto,tema_preferido"
            )
            .eq("user_id", str(user_id))
            .maybe_single()
            .execute()
        )
        return (resp.data if resp else None) or {}

    async def update_profile_config(self, *, user_id: UUID, updates: dict[str, Any]) -> dict[str, Any]:
        resp = (
            await self._db.from_("perfiles")
            .update(updates)
            .eq("user_id", str(user_id))
            .execute()
        )
        return (resp.data or [{}])[0]

    async def list_categories(self, *, user_id: UUID) -> list[dict[str, Any]]:
        resp = (
            await self._db.from_("categorias")
            .select("id,nombre,slug,color_hex,icono,presupuesto_mensual,es_predeterminada,orden")
            .eq("user_id", str(user_id))
            .order("orden", desc=False)
            .execute()
        )
        return resp.data or []

    async def create_category(self, *, user_id: UUID, payload: CategoriaCreate) -> dict[str, Any]:
        base_slug = _slugify(payload.nombre)
        slug = base_slug
        existing = await self.list_categories(user_id=user_id)
        existing_slugs = {c["slug"] for c in existing}
        counter = 2
        while slug in existing_slugs:
            slug = f"{base_slug[:54]}-{counter}"
            counter += 1

        try:
            resp = (
                await self._db.from_("categorias")
                .insert(
                    {
                        "user_id": str(user_id),
                        "nombre": payload.nombre,
                        "slug": slug,
                        "color_hex": payload.color_hex,
                        "icono": payload.icono,
                        "presupuesto_mensual": str(payload.presupuesto_mensual),
                        "es_predeterminada": False,
                        "orden": len(existing) + 1,
                    }
                )
                .execute()
            )
        except APIError as exc:
            raise AppError(
                status_code=status.HTTP_400_BAD_REQUEST,
                code="category_create_failed",
                message="No fue posible crear la categoria.",
            ) from exc
        return (resp.data or [{}])[0]

    async def update_category(
        self,
        *,
        user_id: UUID,
        categoria_id: UUID,
        updates: dict[str, Any],
    ) -> dict[str, Any] | None:
        resp = (
            await self._db.from_("categorias")
            .update(updates)
            .eq("id", str(categoria_id))
            .eq("user_id", str(user_id))
            .execute()
        )
        return (resp.data or [None])[0]

    async def delete_category(self, *, user_id: UUID, categoria_id: UUID) -> bool:
        resp = (
            await self._db.from_("categorias")
            .delete()
            .eq("id", str(categoria_id))
            .eq("user_id", str(user_id))
            .execute()
        )
        return bool(resp.data)

    async def list_month_expenses_with_items(
        self,
        *,
        user_id: UUID,
        start_utc: datetime,
        end_utc: datetime,
    ) -> list[dict[str, Any]]:
        exp_resp = (
            await self._db.from_("gastos")
            .select(
                "id,categoria_id,comercio,descripcion,monto_total,metodo_pago,fuente,fecha"
            )
            .eq("user_id", str(user_id))
            .gte("fecha", start_utc.isoformat())
            .lt("fecha", end_utc.isoformat())
            .order("fecha", desc=True)
            .limit(1000)
            .execute()
        )
        expenses = exp_resp.data or []
        if not expenses:
            return []

        gasto_ids = [row["id"] for row in expenses]
        items_resp = (
            await self._db.from_("gasto_items")
            .select("id,gasto_id,categoria_id,nombre_producto,cantidad,unidad,precio_unitario,subtotal")
            .eq("user_id", str(user_id))
            .in_("gasto_id", gasto_ids)
            .execute()
        )
        items_by_gasto: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for it in items_resp.data or []:
            items_by_gasto[str(it["gasto_id"])].append(it)

        return [{**row, "items": items_by_gasto.get(str(row["id"]), [])} for row in expenses]


def get_dashboard_repository(
    request: Request,
    user: AuthenticatedUser = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
) -> DashboardRepositoryProtocol:
    if user.is_demo and settings.is_demo_active:
        from app.demo.fixtures import get_demo_store

        return get_demo_store(settings)
    db = build_user_postgrest_client(
        settings=settings,
        user_token=user.access_token,
        http_client=request.app.state.supabase_http_client,
    )
    return SupabaseDashboardRepository(db)


class DashboardService:
    """Construye KPIs, graficas, gastos hormiga, alertas y exportaciones en America/Bogota."""

    def __init__(self, repo: DashboardRepositoryProtocol) -> None:
        self._repo = repo

    async def get_summary(
        self,
        *,
        user: AuthenticatedUser,
        mes: str | None = None,
    ) -> tuple[DashboardResumenResponse, list[dict[str, Any]], dict[str, str]]:
        mes_label, start_bogota, end_bogota, days_in_month, days_remaining = _month_bounds_bogota(mes)
        start_utc = start_bogota.astimezone(timezone.utc)
        end_utc = end_bogota.astimezone(timezone.utc)

        profile = await self._repo.get_profile_config(user_id=user.user_id)
        categories = await self._repo.list_categories(user_id=user.user_id)
        expenses = await self._repo.list_month_expenses_with_items(
            user_id=user.user_id,
            start_utc=start_utc,
            end_utc=end_utc,
        )

        presupuesto_global = Decimal(str(profile.get("presupuesto_mensual") or "0")).quantize(Decimal("0.01"))
        warn_pct = int(profile.get("umbral_alerta_pct") or 80)
        hormiga_monto = Decimal(str(profile.get("umbral_hormiga_monto") or "15000")).quantize(Decimal("0.01"))
        hormiga_freq = int(profile.get("umbral_hormiga_frecuencia") or 3)

        now_bogota = datetime.now(BOGOTA_TZ)
        seven_days_ago = now_bogota - timedelta(days=6)
        seven_days_start = seven_days_ago.replace(hour=0, minute=0, second=0, microsecond=0)

        gastado_mes = Decimal("0.00")
        gasto_semanal = Decimal("0.00")
        spent_by_cat: dict[str, Decimal] = defaultdict(lambda: Decimal("0.00"))
        count_by_cat: dict[str, int] = defaultdict(int)
        spent_by_day: dict[int, Decimal] = defaultdict(lambda: Decimal("0.00"))
        spent_by_week_day: dict[str, Decimal] = defaultdict(lambda: Decimal("0.00"))
        spent_by_method: dict[str, Decimal] = defaultdict(lambda: Decimal("0.00"))
        count_by_method: dict[str, int] = defaultdict(int)

        hormiga_count = 0
        hormiga_total = Decimal("0.00")
        hormiga_merchants: dict[str, list[Decimal]] = defaultdict(list)

        for row in expenses:
            amount = Decimal(str(row.get("monto_total") or "0")).quantize(Decimal("0.01"))
            gastado_mes += amount

            raw_fecha = row["fecha"]
            dt = (
                raw_fecha
                if isinstance(raw_fecha, datetime)
                else datetime.fromisoformat(str(raw_fecha).replace("Z", "+00:00"))
            )
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=BOGOTA_TZ)
            dt_bog = dt.astimezone(BOGOTA_TZ)

            spent_by_day[dt_bog.day] += amount
            if dt_bog >= seven_days_start:
                gasto_semanal += amount
                spent_by_week_day[dt_bog.strftime("%Y-%m-%d")] += amount

            cat_key = str(row.get("categoria_id") or "")
            if cat_key:
                spent_by_cat[cat_key] += amount
                count_by_cat[cat_key] += 1

            method = str(row.get("metodo_pago") or "otro")
            spent_by_method[method] += amount
            count_by_method[method] += 1

            if amount > 0 and amount <= hormiga_monto:
                hormiga_count += 1
                hormiga_total += amount
                merchant_key = str(row.get("comercio") or "Otro").strip()
                hormiga_merchants[merchant_key].append(amount)

        disponible_real = (presupuesto_global - gastado_mes).quantize(Decimal("0.01"))
        pct_global, estado_global = _alert_state(gastado_mes, presupuesto_global, warn_pct)

        if presupuesto_global <= 0:
            mensaje_ctx = "Configura tu presupuesto mensual para activar alertas inteligentes."
        elif disponible_real < 0:
            mensaje_ctx = f"Excediste tu presupuesto en ${abs(disponible_real):,.0f}".replace(",", ".")
        elif days_remaining <= 0:
            mensaje_ctx = f"Cerraste el mes con ${disponible_real:,.0f} disponibles".replace(",", ".")
        else:
            mensaje_ctx = (
                f"Te quedan ${disponible_real:,.0f} para {days_remaining} dias"
            ).replace(",", ".")

        # Categorias con progreso y alertas
        cat_progress: list[CategoriaProgresoResponse] = []
        category_names: dict[str, str] = {}
        alertas: list[AlertaPresupuesto] = []

        if estado_global == "excedido_100":
            alertas.append(
                AlertaPresupuesto(
                    nivel="excedido",
                    alcance="Presupuesto general",
                    porcentaje=pct_global,
                    mensaje=f"Superaste el 100% de tu presupuesto mensual ({pct_global}%).",
                )
            )
        elif estado_global == "aviso_80":
            alertas.append(
                AlertaPresupuesto(
                    nivel="aviso",
                    alcance="Presupuesto general",
                    porcentaje=pct_global,
                    mensaje=f"Llevas el {pct_global}% de tu presupuesto mensual.",
                )
            )

        for cat in categories:
            cid = str(cat["id"])
            category_names[cid] = cat["nombre"]
            c_budget = Decimal(str(cat.get("presupuesto_mensual") or "0")).quantize(Decimal("0.01"))
            c_spent = spent_by_cat[cid].quantize(Decimal("0.01"))
            c_pct, c_state = _alert_state(c_spent, c_budget, warn_pct)

            if c_state == "excedido_100":
                alertas.append(
                    AlertaPresupuesto(
                        nivel="excedido",
                        alcance=cat["nombre"],
                        porcentaje=c_pct,
                        mensaje=f"{cat['nombre']} alcanzo {c_pct}% del presupuesto.",
                    )
                )
            elif c_state == "aviso_80":
                alertas.append(
                    AlertaPresupuesto(
                        nivel="aviso",
                        alcance=cat["nombre"],
                        porcentaje=c_pct,
                        mensaje=f"{cat['nombre']} esta al {c_pct}% de su limite.",
                    )
                )

            cat_progress.append(
                CategoriaProgresoResponse(
                    id=cat["id"],
                    nombre=cat["nombre"],
                    slug=cat["slug"],
                    color_hex=cat["color_hex"],
                    icono=cat["icono"],
                    presupuesto_mensual=c_budget,
                    gastado_mes=c_spent,
                    porcentaje_usado=c_pct,
                    cantidad_gastos=count_by_cat[cid],
                    alerta_estado=c_state,  # type: ignore[arg-type]
                    es_predeterminada=bool(cat.get("es_predeterminada", False)),
                )
            )

        # Evolucion diaria + mapa de calor
        evolucion_diaria: list[DiaEvolucion] = []
        heatmap: list[HeatmapDia] = []
        max_day_val = max(spent_by_day.values(), default=Decimal("0"))

        for d in range(1, days_in_month + 1):
            day_dt = start_bogota.replace(day=d)
            day_total = spent_by_day[d].quantize(Decimal("0.01"))
            evolucion_diaria.append(
                DiaEvolucion(fecha=day_dt.strftime("%Y-%m-%d"), dia_num=d, total=day_total)
            )
            if day_total <= 0 or max_day_val <= 0:
                nivel = 0
            else:
                ratio = float(day_total / max_day_val)
                nivel = 1 if ratio <= 0.25 else 2 if ratio <= 0.55 else 3 if ratio <= 0.8 else 4
            heatmap.append(
                HeatmapDia(
                    fecha=day_dt.strftime("%Y-%m-%d"),
                    dia_num=d,
                    dia_semana=day_dt.weekday(),
                    total=day_total,
                    nivel=nivel,
                )
            )

        sparkline_semanal = [
            spent_by_week_day[(seven_days_start + timedelta(days=offset)).strftime("%Y-%m-%d")].quantize(Decimal("0.01"))
            for offset in range(7)
        ]
        sparkline_mensual = [d.total for d in evolucion_diaria[-10:]]

        por_metodo = [
            MetodoPagoResumen(
                metodo_pago=m,  # type: ignore[arg-type]
                etiqueta=METODO_LABELS[m],
                total=spent_by_method[m].quantize(Decimal("0.01")),
                cantidad=count_by_method[m],
            )
            for m in ("nequi", "efectivo", "tarjeta", "otro")
        ]

        patrones = [
            GastoHormigaPatron(
                comercio=comercio,
                cantidad=len(vals),
                total_mes=sum(vals, Decimal("0.00")).quantize(Decimal("0.01")),
            )
            for comercio, vals in hormiga_merchants.items()
            if len(vals) >= hormiga_freq
        ]
        patrones.sort(key=lambda p: p.total_mes, reverse=True)

        hormiga_summary = GastosHormigaResumen(
            umbral_monto=hormiga_monto,
            umbral_frecuencia=hormiga_freq,
            cantidad_compras=hormiga_count,
            total_mes=hormiga_total.quantize(Decimal("0.01")),
            proyeccion_anual=(hormiga_total * Decimal("12")).quantize(Decimal("0.01")),
            patrones_frecuentes=patrones[:5],
        )

        summary = DashboardResumenResponse(
            mes=mes_label,
            presupuesto_mensual=presupuesto_global,
            gastado_mes=gastado_mes.quantize(Decimal("0.01")),
            disponible_real=disponible_real,
            gasto_semanal=gasto_semanal.quantize(Decimal("0.01")),
            porcentaje_usado=pct_global,
            umbral_alerta_pct=warn_pct,
            alerta_estado=estado_global,  # type: ignore[arg-type]
            dias_restantes_mes=days_remaining,
            mensaje_contextual=mensaje_ctx,
            sparkline_mensual=sparkline_mensual,
            sparkline_semanal=sparkline_semanal,
            por_categoria=cat_progress,
            evolucion_diaria=evolucion_diaria,
            por_metodo_pago=por_metodo,
            mapa_calor=heatmap,
            gastos_hormiga=hormiga_summary,
            alertas=alertas,
        )
        return summary, expenses, category_names

    async def list_categories(self, *, user: AuthenticatedUser) -> list[CategoriaProgresoResponse]:
        summary, _, _ = await self.get_summary(user=user)
        return summary.por_categoria

    async def create_category(
        self,
        *,
        user: AuthenticatedUser,
        payload: CategoriaCreate,
    ) -> CategoriaProgresoResponse:
        row = await self._repo.create_category(user_id=user.user_id, payload=payload)
        return CategoriaProgresoResponse.model_validate(row)

    async def update_category(
        self,
        *,
        user: AuthenticatedUser,
        categoria_id: UUID,
        payload: CategoriaUpdate,
    ) -> CategoriaProgresoResponse:
        updates = payload.model_dump(exclude_unset=True)
        if "presupuesto_mensual" in updates and updates["presupuesto_mensual"] is not None:
            updates["presupuesto_mensual"] = str(updates["presupuesto_mensual"])
        if not updates:
            raise AppError(
                status_code=status.HTTP_400_BAD_REQUEST,
                code="empty_update",
                message="Debes enviar al menos un campo por actualizar.",
            )
        row = await self._repo.update_category(
            user_id=user.user_id,
            categoria_id=categoria_id,
            updates=updates,
        )
        if not row:
            raise AppError(status_code=status.HTTP_404_NOT_FOUND, code="not_found", message="Categoria no encontrada")
        return CategoriaProgresoResponse.model_validate(row)

    async def delete_category(self, *, user: AuthenticatedUser, categoria_id: UUID) -> None:
        deleted = await self._repo.delete_category(user_id=user.user_id, categoria_id=categoria_id)
        if not deleted:
            raise AppError(status_code=status.HTTP_404_NOT_FOUND, code="not_found", message="Categoria no encontrada")

    async def update_config(
        self,
        *,
        user: AuthenticatedUser,
        payload: ConfiguracionUsuarioUpdate,
    ) -> dict[str, Any]:
        updates = payload.model_dump(exclude_unset=True)
        for key in ("presupuesto_mensual", "umbral_hormiga_monto"):
            if key in updates and updates[key] is not None:
                updates[key] = str(updates[key])
        if not updates:
            raise AppError(
                status_code=status.HTTP_400_BAD_REQUEST,
                code="empty_update",
                message="Sin cambios para guardar.",
            )
        return await self._repo.update_profile_config(user_id=user.user_id, updates=updates)
