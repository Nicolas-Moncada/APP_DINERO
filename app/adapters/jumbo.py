"""Adaptador para Tiendas Jumbo Colombia (dominio fijo + endpoint configurable VERIFICAR)."""

from __future__ import annotations

from app.adapters.base import BaseVtexStoreAdapter
from app.config import Settings
from app.services.ssrf_guard import SafeStoreHttpClient


class JumboAdapter(BaseVtexStoreAdapter):
    store_key = "jumbo"
    store_label = "Jumbo"

    def __init__(self, *, settings: Settings, http_client: SafeStoreHttpClient) -> None:
        super().__init__(
            settings=settings,
            base_url=settings.store_jumbo_base_url,
            search_path=settings.store_jumbo_search_path,
            http_client=http_client,
        )
