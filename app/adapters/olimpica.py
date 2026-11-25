"""Adaptador para Supertiendas Olimpica (dominio fijo + endpoint configurable VERIFICAR)."""

from __future__ import annotations

from app.adapters.base import BaseVtexStoreAdapter
from app.config import Settings
from app.services.ssrf_guard import SafeStoreHttpClient


class OlimpicaAdapter(BaseVtexStoreAdapter):
    store_key = "olimpica"
    store_label = "Olimpica"

    def __init__(self, *, settings: Settings, http_client: SafeStoreHttpClient) -> None:
        super().__init__(
            settings=settings,
            base_url=settings.store_olimpica_base_url,
            search_path=settings.store_olimpica_search_path,
            http_client=http_client,
        )
