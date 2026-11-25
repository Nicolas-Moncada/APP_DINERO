"""Pruebas Etapa 3: protecciones SSRF, degradacion elegante, cache 6h e IDOR en listas de mercado."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from decimal import Decimal
import gzip
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
import httpx
import pytest

from app.adapters.base import StoreOffer, StoreSearchResult
from app.adapters.exito import ExitoAdapter
from app.config import Settings
from app.core.errors import AppError
from app.main import create_app
from app.schemas.comparador import (
    ListaItemCreate,
    ListaItemResponse,
    ListaMercadoCreate,
    ListaMercadoResponse,
    ListasMercadoResponse,
    OfertaComparadorResponse,
)
from app.services.comparador_service import (
    ComparadorService,
    TTLCache,
    clear_comparator_cache,
    get_comparador_service,
)
from app.services.mercado_service import _hydrate_list, get_mercado_repository
from app.services.ssrf_guard import (
    SafeStoreHttpClient,
    is_public_ip,
    resolve_and_verify_public_ips,
    validate_outbound_url,
    validate_safe_image_url,
)
from tests.conftest import USER_A_EMAIL, USER_A_ID, USER_B_EMAIL, USER_B_ID, make_es256_jwt


STATIC_JS_DIR = Path(__file__).resolve().parent.parent / "app" / "static" / "js"
STATIC_VENDOR_DIR = Path(__file__).resolve().parent.parent / "app" / "static" / "vendor"


class RLSEnforcingInMemoryMercadoRepository:
    """Simula listas_mercado + lista_mercado_items con aislamiento RLS por user_id."""

    def __init__(self) -> None:
        self.lists: list[dict[str, Any]] = []
        self.items: list[dict[str, Any]] = []
        self.history: list[dict[str, Any]] = []

    async def list_shopping_lists(self, *, user_id: UUID, limit: int) -> ListasMercadoResponse:
        user_lists = [l for l in self.lists if l["user_id"] == user_id][:limit]
        hydrated = [
            _hydrate_list(l, [it for it in self.items if it["lista_id"] == l["id"] and it["user_id"] == user_id])
            for l in user_lists
        ]
        return ListasMercadoResponse(items=hydrated, count=len(hydrated))

    async def create_shopping_list(
        self,
        *,
        user_id: UUID,
        payload: ListaMercadoCreate,
    ) -> ListaMercadoResponse:
        row = {
            "id": uuid4(),
            "user_id": user_id,
            "nombre": payload.nombre,
            "presupuesto_objetivo": payload.presupuesto_objetivo,
            "archivada": False,
            "fecha": datetime.now(timezone.utc),
        }
        self.lists.append(row)
        return _hydrate_list(row, [])

    async def get_shopping_list(self, *, user_id: UUID, lista_id: UUID) -> ListaMercadoResponse | None:
        for l in self.lists:
            if l["id"] == lista_id and l["user_id"] == user_id:
                return _hydrate_list(
                    l,
                    [it for it in self.items if it["lista_id"] == lista_id and it["user_id"] == user_id],
                )
        return None

    async def delete_shopping_list(self, *, user_id: UUID, lista_id: UUID) -> bool:
        for idx, l in enumerate(self.lists):
            if l["id"] == lista_id and l["user_id"] == user_id:
                self.lists.pop(idx)
                self.items = [it for it in self.items if it["lista_id"] != lista_id]
                return True
        return False

    async def add_item(
        self,
        *,
        user_id: UUID,
        lista_id: UUID,
        payload: ListaItemCreate,
        safe_image_url: str | None,
    ) -> ListaItemResponse | None:
        if not any(l["id"] == lista_id and l["user_id"] == user_id for l in self.lists):
            return None
        row = {
            "id": uuid4(),
            "user_id": user_id,
            "lista_id": lista_id,
            "nombre_producto": payload.nombre_producto,
            "presentacion": payload.presentacion,
            "cantidad": payload.cantidad,
            "en_carrito": False,
            "tienda_seleccionada": payload.tienda_seleccionada,
            "precio_estimado": payload.precio_estimado,
            "imagen_url": safe_image_url,
            "fecha": datetime.now(timezone.utc),
        }
        self.items.append(row)
        sub = (payload.cantidad * payload.precio_estimado).quantize(Decimal("0.01"))
        return ListaItemResponse.model_validate({**row, "subtotal_estimado": sub})

    async def update_item(
        self,
        *,
        user_id: UUID,
        lista_id: UUID,
        item_id: UUID,
        updates: dict[str, Any],
    ) -> ListaItemResponse | None:
        for it in self.items:
            if it["id"] == item_id and it["lista_id"] == lista_id and it["user_id"] == user_id:
                for k, v in updates.items():
                    it[k] = Decimal(str(v)) if k in {"cantidad", "precio_estimado"} and v is not None else v
                sub = (Decimal(str(it["cantidad"])) * Decimal(str(it["precio_estimado"]))).quantize(Decimal("0.01"))
                return ListaItemResponse.model_validate({**it, "subtotal_estimado": sub})
        return None

    async def delete_item(self, *, user_id: UUID, lista_id: UUID, item_id: UUID) -> bool:
        for idx, it in enumerate(self.items):
            if it["id"] == item_id and it["lista_id"] == lista_id and it["user_id"] == user_id:
                self.items.pop(idx)
                return True
        return False

    async def find_latest_prices(self, *, user_id: UUID, query: str) -> list[OfertaComparadorResponse]:
        q = query.lower().strip()
        return [
            OfertaComparadorResponse(
                fuente="historial_propio",
                tienda_etiqueta=f"Tu historial · {row['comercio']}",
                nombre=row["producto_original"],
                presentacion=row["presentacion"],
                precio=row["precio_unitario"],
                imagen_url=None,
                fecha_referencia=row["fecha"],
                es_mejor_precio=False,
            )
            for row in self.history
            if row["user_id"] == user_id and q in row["producto_normalizado"]
        ]


def test_ssrf_bloquea_ips_privadas_redirecciones_y_esquemas() -> None:
    allowed = {"www.exito.com"}

    # 1. IPs privadas, loopback, metadata cloud e IPv4 mapeado en IPv6 bloqueadas
    for bad_ip in ("127.0.0.1", "10.0.0.5", "172.16.0.1", "192.168.1.10", "169.254.169.254", "::1", "::ffff:127.0.0.1"):
        assert is_public_ip(bad_ip) is False
    assert is_public_ip("8.8.8.8") is True

    # 2. URLs fuera de allowlist, HTTP plano, credenciales o puertos bloqueados
    for bad_url in (
        "http://www.exito.com/api",
        "https://evil.com/api",
        "https://user:pass@www.exito.com/api",
        "https://www.exito.com:8443/api",
        "file:///etc/passwd",
        "https://169.254.169.254/latest/meta-data/",
    ):
        with pytest.raises(AppError) as exc:
            validate_outbound_url(bad_url, allowed_hosts=allowed)
        assert exc.value.status_code == 403

    # 3. Imagenes solo HTTPS de dominios permitidos
    assert validate_safe_image_url("http://exitocol.vtexassets.com/a.jpg", allowed_image_hosts={"exitocol.vtexassets.com"}) is None
    assert validate_safe_image_url("https://evil.com/x.jpg", allowed_image_hosts={"exitocol.vtexassets.com"}) is None
    assert (
        validate_safe_image_url("https://exitocol.vtexassets.com/a.jpg", allowed_image_hosts={"exitocol.vtexassets.com"})
        == "https://exitocol.vtexassets.com/a.jpg"
    )

    # 4. Resolucion DNS apuntando a loopback bloqueada
    async def check_dns_block() -> None:
        with pytest.raises(AppError) as exc_dns:
            await resolve_and_verify_public_ips("localhost", 443)
        assert exc_dns.value.status_code == 403

    asyncio.run(check_dns_block())


def test_safe_http_client_bloquea_redireccion_externa_y_respuesta_gigante() -> None:
    def redirect_to_metadata(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": "https://169.254.169.254/latest/meta-data/"})

    client_redirect = SafeStoreHttpClient(
        allowed_hosts={"www.exito.com"},
        timeout_seconds=3.0,
        max_response_bytes=1024,
        max_concurrency=2,
        user_agent="KoraFin-Test/1.0",
        transport=httpx.MockTransport(redirect_to_metadata),
    )

    with pytest.raises(AppError) as exc_redir:
        asyncio.run(client_redirect.get_bytes("https://www.exito.com/api/search"))
    assert exc_redir.value.status_code == 403

    def oversized_body(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"x" * 2048)

    client_big = SafeStoreHttpClient(
        allowed_hosts={"www.exito.com"},
        timeout_seconds=3.0,
        max_response_bytes=512,
        max_concurrency=2,
        user_agent="KoraFin-Test/1.0",
        transport=httpx.MockTransport(oversized_body),
    )
    with pytest.raises(AppError) as exc_size:
        asyncio.run(client_big.get_bytes("https://www.exito.com/api/search"))
    assert exc_size.value.code == "store_response_too_large"


def test_adaptador_vtex_parsea_json_y_degrada_si_tienda_falla(test_settings: Settings) -> None:
    cfg = test_settings.model_copy(
        update={
            "enable_live_store_adapters": True,
            "store_exito_search_path": "/api/search",
        }
    )

    def fake_vtex(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json=[
                {
                    "productName": "Leche Entera 1L",
                    "items": [
                        {
                            "measurementUnit": "1000 ml",
                            "images": [{"imageUrl": "https://exitocol.vtexassets.com/leche.jpg"}],
                            "sellers": [{"commertialOffer": {"Price": 4900}}],
                        }
                    ],
                }
            ],
        )

    safe_http = SafeStoreHttpClient(
        allowed_hosts={"www.exito.com"},
        timeout_seconds=3.0,
        max_response_bytes=65536,
        max_concurrency=2,
        user_agent="KoraFin-Test/1.0",
        transport=httpx.MockTransport(fake_vtex),
    )

    class FailingAdapter:
        store_key = "jumbo"
        store_label = "Jumbo"

        async def search(self, query: str) -> StoreSearchResult:
            raise RuntimeError("Timeout simulado en Jumbo")

    class HealthyAdapter(ExitoAdapter):
        async def search(self, query: str) -> StoreSearchResult:
            raw = await self._http.get_bytes("https://www.exito.com/api/search", params={"q": query})
            return StoreSearchResult(
                tienda="exito",
                tienda_etiqueta="Exito",
                estado="ok",
                mensaje="OK",
                ofertas=self.parse_products_payload(raw),
            )

    repo = RLSEnforcingInMemoryMercadoRepository()
    repo.history.append(
        {
            "user_id": USER_A_ID,
            "comercio": "Tiendas D1",
            "producto_normalizado": "leche entera 1l",
            "producto_original": "Leche D1",
            "presentacion": "1 L",
            "precio_unitario": Decimal("4300.00"),
            "fecha": datetime.now(timezone.utc),
        }
    )
    repo.history.append(
        {
            "user_id": USER_B_ID,
            "comercio": "Tienda Secreta B",
            "producto_normalizado": "leche entera 1l",
            "producto_original": "Leche B",
            "presentacion": "1 L",
            "precio_unitario": Decimal("1000.00"),
            "fecha": datetime.now(timezone.utc),
        }
    )

    clear_comparator_cache()
    cache = TTLCache(ttl_seconds=3600)
    service = ComparadorService(
        adapters=[HealthyAdapter(settings=cfg, http_client=safe_http), FailingAdapter()],
        history_provider=repo,
        cache=cache,
    )

    user_a = type("U", (), {"user_id": USER_A_ID})()
    res1 = asyncio.run(service.compare(user=user_a, query="leche"))
    assert res1.cache_hit is False
    # Aunque Jumbo fallo, Exito + historial propio de A responden correctamente
    assert len(res1.ofertas) == 2
    assert res1.ofertas[0].fuente == "historial_propio"
    assert res1.ofertas[0].precio == Decimal("4300.00")
    assert res1.ofertas[0].es_mejor_precio is True
    assert any(st.tienda == "jumbo" and st.estado == "error" for st in res1.estados_tiendas)
    # Jamas debe filtrar historial de Usuario B
    assert all("Tienda Secreta B" not in o.tienda_etiqueta for o in res1.ofertas)

    # Segunda consulta usa cache TTL de tiendas pero mantiene historial aislado por usuario
    res2 = asyncio.run(service.compare(user=user_a, query="leche"))
    assert res2.cache_hit is True


def test_mercado_rls_idor_y_bloqueo_url_en_comparar(
    test_settings: Settings,
    mock_jwks_client: Any,
    ec_keypair: tuple[Any, Any],
) -> None:
    private_key, _ = ec_keypair
    repo = RLSEnforcingInMemoryMercadoRepository()
    app = create_app(test_settings)
    app.dependency_overrides[get_mercado_repository] = lambda: repo
    app.dependency_overrides[get_comparador_service] = lambda: ComparadorService(
        adapters=[],
        history_provider=repo,
        cache=TTLCache(3600),
    )

    token_a = make_es256_jwt(private_key, sub=str(USER_A_ID), email=USER_A_EMAIL)
    token_b = make_es256_jwt(private_key, sub=str(USER_B_ID), email=USER_B_EMAIL)

    with TestClient(app) as client:
        # 1. Comparador rechaza URLs o IPs en ?q= (anti-SSRF)
        r_ssrf = client.get(
            "/api/v1/mercado/comparar?q=http://169.254.169.254/latest",
            headers={"Authorization": f"Bearer {token_a}"},
        )
        assert r_ssrf.status_code == 422

        # 2. Usuario A crea lista e item con imagen no permitida (sanitizada a None) y cantidad
        r_list = client.post(
            "/api/v1/mercado/listas",
            headers={"Authorization": f"Bearer {token_a}"},
            json={"nombre": "Mercado Casa", "presupuesto_objetivo": "120000.00"},
        )
        assert r_list.status_code == 201
        lista_a_id = r_list.json()["id"]

        r_item = client.post(
            f"/api/v1/mercado/listas/{lista_a_id}/items",
            headers={"Authorization": f"Bearer {token_a}"},
            json={
                "nombre_producto": "Leche 1L",
                "presentacion": "Bolsa",
                "cantidad": "3",
                "tienda_seleccionada": "exito",
                "precio_estimado": "4500.00",
                "imagen_url": "https://evil.attacker.com/pixel.png",
            },
        )
        assert r_item.status_code == 201
        assert r_item.json()["imagen_url"] is None
        item_a_id = r_item.json()["id"]

        # 3. Marcar en carrito actualiza total_en_carrito en tiempo real
        r_cart = client.patch(
            f"/api/v1/mercado/listas/{lista_a_id}/items/{item_a_id}",
            headers={"Authorization": f"Bearer {token_a}"},
            json={"en_carrito": True},
        )
        assert r_cart.status_code == 200
        get_a = client.get(f"/api/v1/mercado/listas/{lista_a_id}", headers={"Authorization": f"Bearer {token_a}"})
        assert Decimal(get_a.json()["total_en_carrito"]) == Decimal("13500.00")

        # 4. Usuario B recibe 404 al intentar leer, agregar, editar o borrar lista/item de A
        assert client.get(f"/api/v1/mercado/listas/{lista_a_id}", headers={"Authorization": f"Bearer {token_b}"}).status_code == 404
        assert (
            client.post(
                f"/api/v1/mercado/listas/{lista_a_id}/items",
                headers={"Authorization": f"Bearer {token_b}"},
                json={"nombre_producto": "Hack", "cantidad": "1", "precio_estimado": "100"},
            ).status_code
            == 404
        )
        assert (
            client.patch(
                f"/api/v1/mercado/listas/{lista_a_id}/items/{item_a_id}",
                headers={"Authorization": f"Bearer {token_b}"},
                json={"en_carrito": False},
            ).status_code
            == 404
        )
        assert client.delete(f"/api/v1/mercado/listas/{lista_a_id}", headers={"Authorization": f"Bearer {token_b}"}).status_code == 404

    # Presupuesto JS total sigue < 150 KB gzip tras agregar mercado.js
    total_gzip_bytes = sum(
        len(gzip.compress(p.read_bytes()))
        for p in (*STATIC_JS_DIR.glob("*.js"), STATIC_VENDOR_DIR / "supabase.min.js", STATIC_VENDOR_DIR / "purify.min.js")
    )
    assert total_gzip_bytes < 150 * 1024, f"JS gzip excedio 150 KB: {total_gzip_bytes} bytes"
