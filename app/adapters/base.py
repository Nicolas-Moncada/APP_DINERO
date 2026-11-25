"""Interfaz comun y adaptador base VTEX endurecido contra SSRF y datos no confiables."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import json
import logging
from typing import Any, Literal, Protocol
from urllib.parse import urljoin

from app.config import Settings
from app.services.ssrf_guard import SafeStoreHttpClient, validate_safe_image_url


logger = logging.getLogger("korafin.adapters")
TiendaKey = Literal["exito", "jumbo", "olimpica"]


@dataclass(frozen=True, slots=True)
class StoreOffer:
    """Oferta normalizada devuelta por una tienda online."""

    tienda: TiendaKey
    tienda_etiqueta: str
    nombre: str
    presentacion: str
    precio: Decimal
    imagen_url: str | None


@dataclass(frozen=True, slots=True)
class StoreSearchResult:
    """Resultado por tienda incluyendo estado degradado si falla o requiere verificacion."""

    tienda: TiendaKey
    tienda_etiqueta: str
    estado: Literal["ok", "no_configurada", "error", "sin_resultados"]
    mensaje: str
    ofertas: list[StoreOffer]


class StoreAdapterProtocol(Protocol):
    """Contrato comun para cada tienda online del comparador."""

    store_key: TiendaKey
    store_label: str

    async def search(self, query: str) -> StoreSearchResult: ...


def _safe_decimal(raw: Any) -> Decimal | None:
    try:
        val = Decimal(str(raw)).quantize(Decimal("0.01"))
        if val <= Decimal("0") or val > Decimal("50000000"):
            return None
        return val
    except (InvalidOperation, ValueError, TypeError):
        return None


def _clean_text(raw: Any, max_len: int) -> str:
    return " ".join(str(raw or "").split())[:max_len]


class BaseVtexStoreAdapter:
    """Adaptador base para cadenas VTEX con allowlist de dominio y parser defensivo."""

    store_key: TiendaKey
    store_label: str

    def __init__(
        self,
        *,
        settings: Settings,
        base_url: str,
        search_path: str,
        http_client: SafeStoreHttpClient,
    ) -> None:
        self._settings = settings
        self._base_url = base_url.strip().rstrip("/")
        self._search_path = search_path.strip()
        self._http = http_client
        self._allowed_image_hosts = {h.lower() for h in settings.store_allowed_image_hosts}

    def parse_products_payload(self, raw_bytes: bytes, *, limit: int = 5) -> list[StoreOffer]:
        """Parsea JSON de catalogo/busqueda tratando todo campo externo como no confiable."""
        try:
            payload = json.loads(raw_bytes.decode("utf-8", errors="strict"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return []

        raw_products: list[dict[str, Any]] = []
        if isinstance(payload, list):
            raw_products = [p for p in payload if isinstance(p, dict)]
        elif isinstance(payload, dict):
            candidates = payload.get("products") or payload.get("items") or []
            if isinstance(candidates, list):
                raw_products = [p for p in candidates if isinstance(p, dict)]

        offers: list[StoreOffer] = []
        for prod in raw_products[:limit]:
            nombre = _clean_text(prod.get("productName") or prod.get("name"), 160)
            if not nombre:
                continue

            presentacion = _clean_text(
                prod.get("measurementUnit") or prod.get("presentation") or "",
                80,
            )
            price_val: Decimal | None = _safe_decimal(prod.get("price"))
            image_candidate: str | None = prod.get("imageUrl") if isinstance(prod.get("imageUrl"), str) else None

            # Soportar estructura tipica VTEX items[0].sellers[0].commertialOffer
            items = prod.get("items")
            if isinstance(items, list) and items and isinstance(items[0], dict):
                first_item = items[0]
                if not presentacion:
                    presentacion = _clean_text(
                        first_item.get("measurementUnit") or first_item.get("name") or "",
                        80,
                    )
                images = first_item.get("images")
                if not image_candidate and isinstance(images, list) and images and isinstance(images[0], dict):
                    image_candidate = images[0].get("imageUrl")
                sellers = first_item.get("sellers")
                if price_val is None and isinstance(sellers, list) and sellers and isinstance(sellers[0], dict):
                    offer = sellers[0].get("commertialOffer")
                    if isinstance(offer, dict):
                        price_val = _safe_decimal(offer.get("Price") or offer.get("ListPrice"))

            if price_val is None:
                continue

            safe_img = validate_safe_image_url(
                image_candidate,
                allowed_image_hosts=self._allowed_image_hosts,
            )
            offers.append(
                StoreOffer(
                    tienda=self.store_key,
                    tienda_etiqueta=self.store_label,
                    nombre=nombre,
                    presentacion=presentacion or "Unidad",
                    precio=price_val,
                    imagen_url=safe_img,
                )
            )
        return offers

    async def search(self, query: str) -> StoreSearchResult:
        if not self._settings.enable_live_store_adapters or not self._search_path:
            return StoreSearchResult(
                tienda=self.store_key,
                tienda_etiqueta=self.store_label,
                estado="no_configurada",
                mensaje="VERIFICAR: requiere autorizacion y endpoint oficial configurado en entorno.",
                ofertas=[],
            )

        endpoint = urljoin(f"{self._base_url}/", self._search_path.lstrip("/"))
        try:
            raw_bytes = await self._http.get_bytes(endpoint, params={"q": query})
            offers = self.parse_products_payload(raw_bytes)
            if not offers:
                return StoreSearchResult(
                    tienda=self.store_key,
                    tienda_etiqueta=self.store_label,
                    estado="sin_resultados",
                    mensaje="Sin coincidencias disponibles.",
                    ofertas=[],
                )
            return StoreSearchResult(
                tienda=self.store_key,
                tienda_etiqueta=self.store_label,
                estado="ok",
                mensaje="Precios actualizados.",
                ofertas=offers,
            )
        except Exception as exc:
            logger.warning("Fallo controlado en tienda %s: %s", self.store_key, type(exc).__name__)
            return StoreSearchResult(
                tienda=self.store_key,
                tienda_etiqueta=self.store_label,
                estado="error",
                mensaje="Tienda no disponible temporalmente; comparando con las demas fuentes.",
                ofertas=[],
            )
