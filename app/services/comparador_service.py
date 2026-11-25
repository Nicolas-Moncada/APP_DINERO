"""Comparador hibrido de precios: adaptadores online con cache TTL 6h + historial propio."""

from __future__ import annotations

import asyncio
from datetime import datetime
from decimal import Decimal
import re
import time
from typing import Protocol
from uuid import UUID

from fastapi import Depends, Request

from app.adapters.base import StoreAdapterProtocol, StoreSearchResult
from app.adapters.exito import ExitoAdapter
from app.adapters.jumbo import JumboAdapter
from app.adapters.olimpica import OlimpicaAdapter
from app.config import Settings, get_settings
from app.core.security import AuthenticatedUser, get_current_user
from app.db.supabase_client import build_user_postgrest_client
from app.schemas.comparador import (
    ComparadorResponse,
    EstadoTiendaComparador,
    OfertaComparadorResponse,
)
from app.services.ssrf_guard import SafeStoreHttpClient


class PriceHistoryProviderProtocol(Protocol):
    """Interfaz para consultar el ultimo precio pagado por el usuario en su historial."""

    async def find_latest_prices(
        self,
        *,
        user_id: UUID,
        query: str,
    ) -> list[OfertaComparadorResponse]: ...


class SupabasePriceHistoryProvider:
    """Consulta historial_precios bajo el JWT del usuario (RLS + filtro explicito user_id)."""

    def __init__(self, db) -> None:
        self._db = db

    async def find_latest_prices(
        self,
        *,
        user_id: UUID,
        query: str,
    ) -> list[OfertaComparadorResponse]:
        # Limpiar comodines LIKE (% y _) antes de buscar en PostgreSQL
        safe_term = re.sub(r"[^0-9A-Za-zÀ-ÿ\s-]", " ", query.lower()).strip()
        safe_term = " ".join(safe_term.split())
        if len(safe_term) < 2:
            return []

        resp = (
            await self._db.from_("historial_precios")
            .select("comercio,producto_original,presentacion,precio_unitario,fecha")
            .eq("user_id", str(user_id))
            .ilike("producto_normalizado", f"%{safe_term}%")
            .order("fecha", desc=True)
            .limit(30)
            .execute()
        )
        rows = resp.data or []
        latest_by_merchant: dict[str, OfertaComparadorResponse] = {}
        for row in rows:
            comercio = str(row.get("comercio") or "").strip()
            merchant_key = comercio.lower()
            if not merchant_key or merchant_key in latest_by_merchant:
                continue
            precio = Decimal(str(row.get("precio_unitario") or "0")).quantize(Decimal("0.01"))
            if precio <= 0:
                continue
            latest_by_merchant[merchant_key] = OfertaComparadorResponse(
                fuente="historial_propio",
                tienda_etiqueta=f"Tu historial · {comercio}",
                nombre=str(row.get("producto_original") or query),
                presentacion=str(row.get("presentacion") or "Unidad"),
                precio=precio,
                imagen_url=None,
                fecha_referencia=datetime.fromisoformat(str(row["fecha"]).replace("Z", "+00:00"))
                if row.get("fecha")
                else None,
                es_mejor_precio=False,
            )
        return list(latest_by_merchant.values())


class TTLCache:
    """Cache en memoria acotado con TTL (ej. 6 horas) para resultados publicos de tiendas."""

    def __init__(self, ttl_seconds: int, max_entries: int = 256) -> None:
        self._ttl = ttl_seconds
        self._max_entries = max_entries
        self._store: dict[str, tuple[float, list[StoreSearchResult]]] = {}

    def get(self, key: str) -> list[StoreSearchResult] | None:
        entry = self._store.get(key)
        if entry is None:
            return None
        expires_at, value = entry
        if time.monotonic() >= expires_at:
            self._store.pop(key, None)
            return None
        return value

    def set(self, key: str, value: list[StoreSearchResult]) -> None:
        if len(self._store) >= self._max_entries:
            oldest_key = next(iter(self._store))
            self._store.pop(oldest_key, None)
        self._store[key] = (time.monotonic() + self._ttl, value)

    def clear(self) -> None:
        self._store.clear()


_store_cache_by_ttl: dict[int, TTLCache] = {}


def get_store_cache(ttl_seconds: int) -> TTLCache:
    if ttl_seconds not in _store_cache_by_ttl:
        _store_cache_by_ttl[ttl_seconds] = TTLCache(ttl_seconds=ttl_seconds)
    return _store_cache_by_ttl[ttl_seconds]


def clear_comparator_cache() -> None:
    """Limpia cache del comparador (uso en pruebas)."""
    for cache in _store_cache_by_ttl.values():
        cache.clear()


class ComparadorService:
    """Orquesta tiendas online (con degradacion elegante) + historial propio de precios."""

    def __init__(
        self,
        *,
        adapters: list[StoreAdapterProtocol],
        history_provider: PriceHistoryProviderProtocol,
        cache: TTLCache,
    ) -> None:
        self._adapters = adapters
        self._history = history_provider
        self._cache = cache

    async def compare(self, *, user: AuthenticatedUser, query: str) -> ComparadorResponse:
        norm_key = " ".join(query.lower().split())
        cached_results = self._cache.get(norm_key)
        cache_hit = cached_results is not None

        if cached_results is None:
            raw_results = await asyncio.gather(
                *(adapter.search(query) for adapter in self._adapters),
                return_exceptions=True,
            )
            store_results: list[StoreSearchResult] = []
            for adapter, result in zip(self._adapters, raw_results, strict=True):
                if isinstance(result, Exception):
                    store_results.append(
                        StoreSearchResult(
                            tienda=adapter.store_key,
                            tienda_etiqueta=adapter.store_label,
                            estado="error",
                            mensaje="No disponible temporalmente; continuando con otras tiendas.",
                            ofertas=[],
                        )
                    )
                else:
                    store_results.append(result)
            # Solo cachear si alguna tienda respondio ok/sin_resultados (no cachear estado no_configurada)
            if any(r.estado in {"ok", "sin_resultados"} for r in store_results):
                self._cache.set(norm_key, store_results)
        else:
            store_results = cached_results

        # El historial propio SIEMPRE se consulta por user_id (nunca se comparte en cache global!)
        history_offers = await self._history.find_latest_prices(user_id=user.user_id, query=query)

        offers: list[OfertaComparadorResponse] = []
        statuses: list[EstadoTiendaComparador] = []

        for sr in store_results:
            statuses.append(
                EstadoTiendaComparador(
                    tienda=sr.tienda,
                    tienda_etiqueta=sr.tienda_etiqueta,
                    estado=sr.estado,
                    mensaje=sr.mensaje,
                )
            )
            for off in sr.ofertas:
                offers.append(
                    OfertaComparadorResponse(
                        fuente=off.tienda,
                        tienda_etiqueta=off.tienda_etiqueta,
                        nombre=off.nombre,
                        presentacion=off.presentacion,
                        precio=off.precio,
                        imagen_url=off.imagen_url,
                        fecha_referencia=None,
                        es_mejor_precio=False,
                    )
                )

        statuses.append(
            EstadoTiendaComparador(
                tienda="historial_propio",
                tienda_etiqueta="Tu historial (D1, Ara y recibos)",
                estado="ok" if history_offers else "sin_resultados",
                mensaje=(
                    f"{len(history_offers)} precio(s) previo(s) encontrado(s)."
                    if history_offers
                    else "Aun no hay compras previas tuyas para este producto."
                ),
            )
        )
        offers.extend(history_offers)

        # Ordenar de menor a mayor precio y marcar el mejor precio
        offers.sort(key=lambda o: o.precio)
        if offers:
            best_price = offers[0].precio
            offers = [
                o.model_copy(update={"es_mejor_precio": o.precio == best_price})
                for o in offers
            ]

        return ComparadorResponse(
            query=query,
            cache_hit=cache_hit,
            ofertas=offers,
            estados_tiendas=statuses,
        )


def get_comparador_service(
    request: Request,
    user: AuthenticatedUser = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
) -> ComparadorService:
    """Fabrica el comparador hibrido (usa fixtures demo solo con APP_ENV=development + DEMO_MODE=true)."""
    if user.is_demo and settings.is_demo_active:
        from app.demo.fixtures import get_demo_store

        demo = get_demo_store(settings)
        return ComparadorService(
            adapters=demo.get_demo_store_adapters(),
            history_provider=demo,
            cache=get_store_cache(settings.comparator_cache_ttl_seconds),
        )

    http_client = SafeStoreHttpClient(
        allowed_hosts=set(settings.store_allowed_hosts),
        timeout_seconds=settings.comparator_timeout_seconds,
        max_response_bytes=settings.comparator_max_response_bytes,
        max_concurrency=settings.comparator_max_concurrency,
        user_agent=settings.comparator_user_agent,
    )
    adapters: list[StoreAdapterProtocol] = [
        ExitoAdapter(settings=settings, http_client=http_client),
        JumboAdapter(settings=settings, http_client=http_client),
        OlimpicaAdapter(settings=settings, http_client=http_client),
    ]
    db = build_user_postgrest_client(
        settings=settings,
        user_token=user.access_token,
        http_client=request.app.state.supabase_http_client,
    )
    return ComparadorService(
        adapters=adapters,
        history_provider=SupabasePriceHistoryProvider(db),
        cache=get_store_cache(settings.comparator_cache_ttl_seconds),
    )
