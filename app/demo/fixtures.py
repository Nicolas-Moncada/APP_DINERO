"""Datos ficticios locales para MODO DEMO (exclusivo APP_ENV=development + DEMO_MODE=true)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from functools import lru_cache
from io import BytesIO
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from fastapi import status
from PIL import Image, ImageDraw

from app.adapters.base import StoreOffer, StoreSearchResult
from app.config import Settings, get_settings
from app.core.errors import AppError
from app.core.security import DEMO_USER_EMAIL, DEMO_USER_UUID
from app.schemas.auth import AuthProfileResponse, CategoriaSummary
from app.schemas.comparador import (
    ListaItemCreate,
    ListaItemResponse,
    ListaMercadoCreate,
    ListaMercadoResponse,
    ListasMercadoResponse,
    OfertaComparadorResponse,
)
from app.schemas.dashboard import CategoriaCreate
from app.schemas.escaner import GeminiExtractedItem, GeminiRawExtraction, TipoEscaneo
from app.schemas.gastos import GastoCreate, GastoItemResponse, GastoResponse, GastosListResponse
from app.services.dashboard_service import _slugify
from app.services.mercado_service import _hydrate_list


BOGOTA_TZ = ZoneInfo("America/Bogota")


def _assert_demo_allowed(settings: Settings | None = None) -> None:
    cfg = settings or get_settings()
    if not cfg.is_demo_active:
        raise RuntimeError("Los fixtures demo solo pueden usarse con APP_ENV=development y DEMO_MODE=true")


def _build_demo_receipt_jpeg() -> bytes:
    """Genera un comprobante sintetico JPEG en memoria para previsualizacion en modo demo."""
    img = Image.new("RGB", (640, 820), (248, 250, 252))
    draw = ImageDraw.Draw(img)
    draw.rectangle([32, 32, 608, 788], outline=(99, 102, 241), width=4)
    draw.rectangle([32, 32, 608, 128], fill=(15, 23, 42))
    draw.text((56, 68), "TIENDAS D1 - CHAPINERO (DEMO)", fill=(248, 250, 252))
    lines = [
        "Leche Entera x2            $ 9.000",
        "Huevos AA x12              $15.500",
        "Pan Tajado Artesanal       $ 7.200",
        "Cafe Molido 250g           $12.800",
        "----------------------------------",
        "TOTAL COP                  $44.500",
        "Pago: Nequi ***4821",
    ]
    y = 180
    for line in lines:
        draw.text((56, y), line, fill=(15, 23, 42))
        y += 56
    buf = BytesIO()
    img.save(buf, format="JPEG", quality=85)
    return buf.getvalue()


class DemoLocalStore:
    """Almacen en memoria para probar flujos moviles y capturas Playwright sin Supabase."""

    def __init__(self, settings: Settings | None = None) -> None:
        _assert_demo_allowed(settings)
        now = datetime.now(BOGOTA_TZ)
        self.categories: list[CategoriaSummary] = [
            CategoriaSummary(
                id=UUID("10000000-0000-4000-8000-000000000001"),
                nombre="Mercado y Hogar",
                slug="mercado-y-hogar",
                color_hex="#10B981",
                icono="shopping-cart",
                presupuesto_mensual=Decimal("650000.00"),
            ),
            CategoriaSummary(
                id=UUID("10000000-0000-4000-8000-000000000002"),
                nombre="Comida y Golosinas",
                slug="comida-y-golosinas",
                color_hex="#F59E0B",
                icono="utensils",
                presupuesto_mensual=Decimal("320000.00"),
            ),
            CategoriaSummary(
                id=UUID("10000000-0000-4000-8000-000000000003"),
                nombre="Videojuegos y Entretenimiento",
                slug="videojuegos-y-entretenimiento",
                color_hex="#6366F1",
                icono="gamepad-2",
                presupuesto_mensual=Decimal("180000.00"),
            ),
            CategoriaSummary(
                id=UUID("10000000-0000-4000-8000-000000000004"),
                nombre="Universidad y Transporte",
                slug="universidad-y-transporte",
                color_hex="#06B6D4",
                icono="graduation-cap",
                presupuesto_mensual=Decimal("260000.00"),
            ),
            CategoriaSummary(
                id=UUID("10000000-0000-4000-8000-000000000005"),
                nombre="Mascotas",
                slug="mascotas",
                color_hex="#EC4899",
                icono="paw-print",
                presupuesto_mensual=Decimal("140000.00"),
            ),
            CategoriaSummary(
                id=UUID("10000000-0000-4000-8000-000000000006"),
                nombre="Otros",
                slug="otros",
                color_hex="#64748B",
                icono="package",
                presupuesto_mensual=Decimal("150000.00"),
            ),
        ]
        demo_receipt_bytes = _build_demo_receipt_jpeg()
        demo_path = f"{DEMO_USER_UUID}/demo-d1-recibo.jpg"
        self.files: dict[str, bytes] = {demo_path: demo_receipt_bytes}
        self.consentimiento_habeas_data = True
        self.quota_count = 0
        self.compare_quota_count = 0
        self.profile_config: dict = {
            "presupuesto_mensual": Decimal("450000.00"),
            "umbral_alerta_pct": 80,
            "umbral_hormiga_monto": Decimal("15000.00"),
            "umbral_hormiga_frecuencia": 3,
            "modo_privado_auto": True,
            "tema_preferido": "auto",
        }
        demo_list_id = UUID("30000000-0000-4000-8000-000000000001")
        self.shopping_lists: list[dict] = [
            {
                "id": demo_list_id,
                "user_id": DEMO_USER_UUID,
                "nombre": "Mercado quincenal",
                "presupuesto_objetivo": Decimal("180000.00"),
                "archivada": False,
                "fecha": now,
            }
        ]
        self.shopping_items: list[dict] = [
            {
                "id": UUID("31000000-0000-4000-8000-000000000001"),
                "user_id": DEMO_USER_UUID,
                "lista_id": demo_list_id,
                "nombre_producto": "Leche entera 1L",
                "presentacion": "Bolsa x 1000 ml",
                "cantidad": Decimal("4"),
                "en_carrito": True,
                "tienda_seleccionada": "historial_propio",
                "precio_estimado": Decimal("4500.00"),
                "imagen_url": None,
                "fecha": now,
            },
            {
                "id": UUID("31000000-0000-4000-8000-000000000002"),
                "user_id": DEMO_USER_UUID,
                "lista_id": demo_list_id,
                "nombre_producto": "Arroz blanco 1kg",
                "presentacion": "Paquete 1000 g",
                "cantidad": Decimal("3"),
                "en_carrito": False,
                "tienda_seleccionada": "exito",
                "precio_estimado": Decimal("4850.00"),
                "imagen_url": None,
                "fecha": now,
            },
            {
                "id": UUID("31000000-0000-4000-8000-000000000003"),
                "user_id": DEMO_USER_UUID,
                "lista_id": demo_list_id,
                "nombre_producto": "Huevos AA x12",
                "presentacion": "Cubeta 12 und",
                "cantidad": Decimal("2"),
                "en_carrito": False,
                "tienda_seleccionada": "olimpica",
                "precio_estimado": Decimal("14900.00"),
                "imagen_url": None,
                "fecha": now,
            },
        ]
        self.price_history: list[dict] = [
            {
                "comercio": "Tiendas D1 Chapinero",
                "producto_normalizado": "leche entera 1l",
                "producto_original": "Leche entera 1L",
                "presentacion": "Bolsa 1L",
                "precio_unitario": Decimal("4500.00"),
                "fecha": now - timedelta(hours=3),
            },
            {
                "comercio": "Tiendas D1 Chapinero",
                "producto_normalizado": "huevos aa x12",
                "producto_original": "Huevos AA x12",
                "presentacion": "Cubeta x12",
                "precio_unitario": Decimal("15500.00"),
                "fecha": now - timedelta(hours=3),
            },
            {
                "comercio": "Supermercado Ara",
                "producto_normalizado": "arroz blanco 1kg",
                "producto_original": "Arroz blanco 1kg",
                "presentacion": "1000 g",
                "precio_unitario": Decimal("4700.00"),
                "fecha": now - timedelta(days=4),
            },
        ]
        self.expenses: list[dict] = [
            {
                "id": UUID("20000000-0000-4000-8000-000000000001"),
                "user_id": DEMO_USER_UUID,
                "categoria_id": self.categories[0].id,
                "comercio": "Tiendas D1 Chapinero",
                "descripcion": "Mercado semanal",
                "monto_total": Decimal("44500.00"),
                "metodo_pago": "nequi",
                "fuente": "escaner_factura",
                "fecha": now - timedelta(hours=3),
                "ultimos_4_digitos": "4821",
                "comprobante_ruta": demo_path,
                "comprobante_sha256": "a" * 64,
                "requiere_revision": False,
                "confianza_ia": Decimal("0.940"),
                "notas_revision": "",
                "clave_idempotencia": None,
                "creado_en": now - timedelta(hours=3),
                "items": [
                    {
                        "id": uuid4(),
                        "gasto_id": UUID("20000000-0000-4000-8000-000000000001"),
                        "categoria_id": self.categories[0].id,
                        "nombre_producto": "Leche entera 1L",
                        "cantidad": Decimal("2"),
                        "unidad": "und",
                        "precio_unitario": Decimal("4500.00"),
                        "subtotal": Decimal("9000.00"),
                        "fecha": now - timedelta(hours=3),
                    },
                    {
                        "id": uuid4(),
                        "gasto_id": UUID("20000000-0000-4000-8000-000000000001"),
                        "categoria_id": self.categories[0].id,
                        "nombre_producto": "Huevos AA x12",
                        "cantidad": Decimal("1"),
                        "unidad": "cubeta",
                        "precio_unitario": Decimal("15500.00"),
                        "subtotal": Decimal("15500.00"),
                        "fecha": now - timedelta(hours=3),
                    },
                ],
            },
            {
                "id": UUID("20000000-0000-4000-8000-000000000002"),
                "user_id": DEMO_USER_UUID,
                "categoria_id": self.categories[1].id,
                "comercio": "Juan Valdez Cafe",
                "descripcion": "Tinto y almojabana",
                "monto_total": Decimal("12400.00"),
                "metodo_pago": "efectivo",
                "fuente": "manual",
                "fecha": now - timedelta(days=1),
                "ultimos_4_digitos": None,
                "comprobante_ruta": None,
                "comprobante_sha256": None,
                "requiere_revision": False,
                "confianza_ia": None,
                "notas_revision": "",
                "clave_idempotencia": None,
                "creado_en": now - timedelta(days=1),
                "items": [],
            },
            {
                "id": UUID("20000000-0000-4000-8000-000000000003"),
                "user_id": DEMO_USER_UUID,
                "categoria_id": self.categories[3].id,
                "comercio": "Nequi · Recarga TuLlave",
                "descripcion": "Transporte semanal",
                "monto_total": Decimal("35000.00"),
                "metodo_pago": "nequi",
                "fuente": "pantallazo_nequi",
                "fecha": now - timedelta(days=2),
                "ultimos_4_digitos": "7714",
                "comprobante_ruta": None,
                "comprobante_sha256": None,
                "requiere_revision": False,
                "confianza_ia": Decimal("0.910"),
                "notas_revision": "",
                "clave_idempotencia": None,
                "creado_en": now - timedelta(days=2),
                "items": [],
            },
            {
                "id": UUID("20000000-0000-4000-8000-000000000004"),
                "user_id": DEMO_USER_UUID,
                "categoria_id": self.categories[1].id,
                "comercio": "Juan Valdez Cafe",
                "descripcion": "Cafe americano",
                "monto_total": Decimal("8900.00"),
                "metodo_pago": "nequi",
                "fuente": "manual",
                "fecha": now - timedelta(days=3),
                "ultimos_4_digitos": "4821",
                "comprobante_ruta": None,
                "comprobante_sha256": None,
                "requiere_revision": False,
                "confianza_ia": None,
                "notas_revision": "",
                "clave_idempotencia": None,
                "creado_en": now - timedelta(days=3),
                "items": [],
            },
            {
                "id": UUID("20000000-0000-4000-8000-000000000005"),
                "user_id": DEMO_USER_UUID,
                "categoria_id": self.categories[1].id,
                "comercio": "Juan Valdez Cafe",
                "descripcion": "Capuccino tarde",
                "monto_total": Decimal("11500.00"),
                "metodo_pago": "efectivo",
                "fuente": "manual",
                "fecha": now - timedelta(days=4),
                "ultimos_4_digitos": None,
                "comprobante_ruta": None,
                "comprobante_sha256": None,
                "requiere_revision": False,
                "confianza_ia": None,
                "notas_revision": "",
                "clave_idempotencia": None,
                "creado_en": now - timedelta(days=4),
                "items": [],
            },
            {
                "id": UUID("20000000-0000-4000-8000-000000000006"),
                "user_id": DEMO_USER_UUID,
                "categoria_id": self.categories[2].id,
                "comercio": "Cine Colombia / Steam",
                "descripcion": "Fin de semana",
                "monto_total": Decimal("158000.00"),
                "metodo_pago": "tarjeta",
                "fuente": "manual",
                "fecha": now - timedelta(days=5),
                "ultimos_4_digitos": "9012",
                "comprobante_ruta": None,
                "comprobante_sha256": None,
                "requiere_revision": False,
                "confianza_ia": None,
                "notas_revision": "",
                "clave_idempotencia": None,
                "creado_en": now - timedelta(days=5),
                "items": [],
            },
            {
                "id": UUID("20000000-0000-4000-8000-000000000007"),
                "user_id": DEMO_USER_UUID,
                "categoria_id": self.categories[0].id,
                "comercio": "Supermercado Ara",
                "descripcion": "Reposicion hogar",
                "monto_total": Decimal("120000.00"),
                "metodo_pago": "nequi",
                "fuente": "manual",
                "fecha": now - timedelta(days=6),
                "ultimos_4_digitos": "4821",
                "comprobante_ruta": None,
                "comprobante_sha256": None,
                "requiere_revision": False,
                "confianza_ia": None,
                "notas_revision": "",
                "clave_idempotencia": None,
                "creado_en": now - timedelta(days=6),
                "items": [],
            },
        ]

    def get_profile(self) -> AuthProfileResponse:
        return AuthProfileResponse(
            user_id=DEMO_USER_UUID,
            email=DEMO_USER_EMAIL,
            nombre_completo="Camila Demo (Colombia)",
            moneda="COP",
            zona_horaria="America/Bogota",
            presupuesto_mensual=self.profile_config["presupuesto_mensual"],
            umbral_alerta_pct=self.profile_config["umbral_alerta_pct"],
            umbral_hormiga_monto=self.profile_config["umbral_hormiga_monto"],
            umbral_hormiga_frecuencia=self.profile_config["umbral_hormiga_frecuencia"],
            modo_privado_auto=self.profile_config["modo_privado_auto"],
            tema_preferido=self.profile_config["tema_preferido"],
            consentimiento_habeas_data=self.consentimiento_habeas_data,
            categorias=self.categories,
            is_demo=True,
        )

    async def upload_receipt(self, *, user_id: UUID, object_path: str, jpeg_bytes: bytes) -> str:
        self.files[object_path] = jpeg_bytes
        return object_path

    async def create_signed_url(
        self,
        *,
        user_id: UUID,
        object_path: str,
        expires_in: int = 90,
    ) -> tuple[str, int]:
        if object_path not in self.files:
            raise AppError(status_code=status.HTTP_404_NOT_FOUND, code="not_found", message="No encontrado")
        filename = object_path.split("/")[-1]
        return f"/api/v1/escaner/demo-archivo/{filename}", min(120, expires_in)

    async def delete_receipt(self, *, user_id: UUID, object_path: str) -> None:
        self.files.pop(object_path, None)

    async def extract_raw(
        self,
        *,
        jpeg_bytes: bytes,
        tipo_escaneo: TipoEscaneo,
        categories: list[CategoriaSummary],
    ) -> GeminiRawExtraction:
        now = datetime.now(BOGOTA_TZ).isoformat()
        if tipo_escaneo == "nequi":
            return GeminiRawExtraction(
                comercio="Nequi · Transferencia Laura M.",
                fecha_iso=now,
                metodo_pago="nequi",
                ultimos_4_digitos="3185554821",
                total=Decimal("28000.00"),
                categoria_sugerida_id=str(self.categories[1].id),
                confianza=Decimal("0.88"),
                items=[],
                advertencia_inyeccion=False,
            )
        return GeminiRawExtraction(
            comercio="Supermercado Ara Teusaquillo",
            fecha_iso=now,
            metodo_pago="tarjeta",
            ultimos_4_digitos="9012",
            total=Decimal("32400.00"),
            categoria_sugerida_id=str(self.categories[0].id),
            confianza=Decimal("0.68"),
            items=[
                GeminiExtractedItem(
                    nombre_producto="Arroz blanco 1kg",
                    cantidad=Decimal("2"),
                    unidad="und",
                    precio_unitario=Decimal("4900.00"),
                ),
                GeminiExtractedItem(
                    nombre_producto="Aceite vegetal 900ml",
                    cantidad=Decimal("1"),
                    unidad="und",
                    precio_unitario=Decimal("11800.00"),
                ),
                GeminiExtractedItem(
                    nombre_producto="Pollo campesino",
                    cantidad=Decimal("1"),
                    unidad="und",
                    precio_unitario=Decimal("10800.00"),
                ),
            ],
            advertencia_inyeccion=False,
        )

    async def create_expense(
        self,
        *,
        user_id: UUID,
        payload: GastoCreate,
        idempotency_key: str | None,
        extra_fields: dict | None = None,
    ) -> GastoResponse:
        if idempotency_key:
            for row in self.expenses:
                if row["clave_idempotencia"] == idempotency_key:
                    return GastoResponse.model_validate(
                        {
                            **row,
                            "tiene_comprobante": bool(row.get("comprobante_ruta")),
                            "idempotente": True,
                        }
                    )
        now = payload.fecha or datetime.now(BOGOTA_TZ)
        gasto_id = uuid4()
        items_out = []
        for it in payload.items:
            sub = (it.cantidad * it.precio_unitario).quantize(Decimal("0.01"))
            items_out.append(
                {
                    "id": uuid4(),
                    "gasto_id": gasto_id,
                    "categoria_id": it.categoria_id or payload.categoria_id,
                    "nombre_producto": it.nombre_producto,
                    "cantidad": it.cantidad,
                    "unidad": it.unidad,
                    "precio_unitario": it.precio_unitario,
                    "subtotal": sub,
                    "fecha": now,
                }
            )
        extra = extra_fields or {}
        row = {
            "id": gasto_id,
            "user_id": user_id,
            "categoria_id": payload.categoria_id,
            "comercio": payload.comercio,
            "descripcion": payload.descripcion,
            "monto_total": payload.monto_total,
            "metodo_pago": payload.metodo_pago,
            "fuente": payload.fuente,
            "fecha": now,
            "ultimos_4_digitos": payload.ultimos_4_digitos,
            "comprobante_ruta": extra.get("comprobante_ruta"),
            "comprobante_sha256": extra.get("comprobante_sha256"),
            "requiere_revision": bool(extra.get("requiere_revision", False)),
            "confianza_ia": extra.get("confianza_ia"),
            "notas_revision": extra.get("notas_revision", ""),
            "clave_idempotencia": idempotency_key,
            "creado_en": now,
            "items": items_out,
        }
        self.expenses.insert(0, row)
        return GastoResponse.model_validate(
            {
                **row,
                "tiene_comprobante": bool(row.get("comprobante_ruta")),
                "items": [GastoItemResponse.model_validate(i) for i in items_out],
                "idempotente": False,
            }
        )

    async def list_expenses(
        self,
        *,
        user_id: UUID,
        limit: int,
        offset: int,
        categoria_id: UUID | None = None,
        metodo_pago: str | None = None,
        desde: datetime | None = None,
        hasta: datetime | None = None,
    ) -> GastosListResponse:
        rows = list(self.expenses)
        if categoria_id is not None:
            rows = [r for r in rows if r["categoria_id"] == categoria_id]
        if metodo_pago is not None:
            rows = [r for r in rows if r["metodo_pago"] == metodo_pago]
        if desde is not None:
            rows = [r for r in rows if r["fecha"] >= desde]
        if hasta is not None:
            rows = [r for r in rows if r["fecha"] <= hasta]
        rows.sort(key=lambda r: r["fecha"], reverse=True)
        sliced = rows[offset : offset + limit]
        return GastosListResponse(
            items=[
                GastoResponse.model_validate(
                    {**r, "tiene_comprobante": bool(r.get("comprobante_ruta"))}
                )
                for r in sliced
            ],
            limit=limit,
            offset=offset,
            count=len(sliced),
        )

    async def get_expense_by_id(self, *, user_id: UUID, gasto_id: UUID) -> GastoResponse | None:
        for r in self.expenses:
            if r["id"] == gasto_id:
                return GastoResponse.model_validate(
                    {**r, "tiene_comprobante": bool(r.get("comprobante_ruta"))}
                )
        return None

    async def get_receipt_path(self, *, user_id: UUID, gasto_id: UUID) -> str | None:
        for r in self.expenses:
            if r["id"] == gasto_id:
                return r.get("comprobante_ruta")
        return None

    async def delete_expense(self, *, user_id: UUID, gasto_id: UUID) -> bool:
        for idx, r in enumerate(self.expenses):
            if r["id"] == gasto_id:
                self.expenses.pop(idx)
                return True
        return False

    # --- Modulo B Demo: Listas de mercado + comparador hibrido ---
    async def list_shopping_lists(self, *, user_id: UUID, limit: int) -> ListasMercadoResponse:
        lists = [l for l in self.shopping_lists if not l["archivada"]][:limit]
        hydrated = [
            _hydrate_list(l, [it for it in self.shopping_items if it["lista_id"] == l["id"]])
            for l in lists
        ]
        return ListasMercadoResponse(items=hydrated, count=len(hydrated))

    async def create_shopping_list(
        self,
        *,
        user_id: UUID,
        payload: ListaMercadoCreate,
    ) -> ListaMercadoResponse:
        new_row = {
            "id": uuid4(),
            "user_id": user_id,
            "nombre": payload.nombre,
            "presupuesto_objetivo": payload.presupuesto_objetivo,
            "archivada": False,
            "fecha": datetime.now(BOGOTA_TZ),
        }
        self.shopping_lists.insert(0, new_row)
        return _hydrate_list(new_row, [])

    async def get_shopping_list(self, *, user_id: UUID, lista_id: UUID) -> ListaMercadoResponse | None:
        for l in self.shopping_lists:
            if l["id"] == lista_id:
                return _hydrate_list(l, [it for it in self.shopping_items if it["lista_id"] == lista_id])
        return None

    async def delete_shopping_list(self, *, user_id: UUID, lista_id: UUID) -> bool:
        for idx, l in enumerate(self.shopping_lists):
            if l["id"] == lista_id:
                self.shopping_lists.pop(idx)
                self.shopping_items = [it for it in self.shopping_items if it["lista_id"] != lista_id]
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
        if not any(l["id"] == lista_id for l in self.shopping_lists):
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
            "fecha": datetime.now(BOGOTA_TZ),
        }
        self.shopping_items.append(row)
        sub = (payload.cantidad * payload.precio_estimado).quantize(Decimal("0.01"))
        return ListaItemResponse.model_validate({**row, "subtotal_estimado": sub})

    async def update_item(
        self,
        *,
        user_id: UUID,
        lista_id: UUID,
        item_id: UUID,
        updates: dict,
    ) -> ListaItemResponse | None:
        for it in self.shopping_items:
            if it["id"] == item_id and it["lista_id"] == lista_id:
                for k, v in updates.items():
                    if k in {"cantidad", "precio_estimado"} and v is not None:
                        it[k] = Decimal(str(v))
                    else:
                        it[k] = v
                sub = (it["cantidad"] * it["precio_estimado"]).quantize(Decimal("0.01"))
                return ListaItemResponse.model_validate({**it, "subtotal_estimado": sub})
        return None

    async def delete_item(self, *, user_id: UUID, lista_id: UUID, item_id: UUID) -> bool:
        for idx, it in enumerate(self.shopping_items):
            if it["id"] == item_id and it["lista_id"] == lista_id:
                self.shopping_items.pop(idx)
                return True
        return False

    async def find_latest_prices(self, *, user_id: UUID, query: str) -> list[OfertaComparadorResponse]:
        q = query.lower().strip()
        out: list[OfertaComparadorResponse] = []
        for row in self.price_history:
            if q in row["producto_normalizado"]:
                out.append(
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
                )
        return out

    def get_demo_store_adapters(self) -> list:
        return [
            _DemoStoreAdapter("exito", "Exito"),
            _DemoStoreAdapter("jumbo", "Jumbo"),
            _DemoStoreAdapter("olimpica", "Olimpica"),
        ]

    # --- Modulo D Demo: Dashboard, Categorias y Habeas Data ---
    async def get_profile_config(self, *, user_id: UUID) -> dict:
        return dict(self.profile_config)

    async def update_profile_config(self, *, user_id: UUID, updates: dict) -> dict:
        for k, v in updates.items():
            if k in {"presupuesto_mensual", "umbral_hormiga_monto"} and v is not None:
                self.profile_config[k] = Decimal(str(v))
            else:
                self.profile_config[k] = v
        return dict(self.profile_config)

    async def list_categories(self, *, user_id: UUID) -> list[dict]:
        return [
            {
                "id": cat.id,
                "nombre": cat.nombre,
                "slug": cat.slug,
                "color_hex": cat.color_hex,
                "icono": cat.icono,
                "presupuesto_mensual": cat.presupuesto_mensual,
                "es_predeterminada": True,
                "orden": idx + 1,
            }
            for idx, cat in enumerate(self.categories)
        ]

    async def create_category(self, *, user_id: UUID, payload: CategoriaCreate) -> dict:
        cat_id = uuid4()
        slug = _slugify(payload.nombre)
        new_cat = CategoriaSummary(
            id=cat_id,
            nombre=payload.nombre,
            slug=slug,
            color_hex=payload.color_hex,
            icono=payload.icono,
            presupuesto_mensual=payload.presupuesto_mensual,
        )
        self.categories.append(new_cat)
        return {
            "id": new_cat.id,
            "nombre": new_cat.nombre,
            "slug": new_cat.slug,
            "color_hex": new_cat.color_hex,
            "icono": new_cat.icono,
            "presupuesto_mensual": new_cat.presupuesto_mensual,
            "es_predeterminada": False,
            "orden": len(self.categories),
        }

    async def update_category(self, *, user_id: UUID, categoria_id: UUID, updates: dict) -> dict | None:
        for idx, cat in enumerate(self.categories):
            if cat.id == categoria_id:
                merged = cat.model_dump()
                for k, v in updates.items():
                    if k == "presupuesto_mensual" and v is not None:
                        merged[k] = Decimal(str(v))
                    elif k in merged and v is not None:
                        merged[k] = v
                self.categories[idx] = CategoriaSummary.model_validate(merged)
                return {**merged, "es_predeterminada": True, "orden": idx + 1}
        return None

    async def delete_category(self, *, user_id: UUID, categoria_id: UUID) -> bool:
        for idx, cat in enumerate(self.categories):
            if cat.id == categoria_id:
                self.categories.pop(idx)
                return True
        return False

    async def list_month_expenses_with_items(
        self,
        *,
        user_id: UUID,
        start_utc: datetime,
        end_utc: datetime,
    ) -> list[dict]:
        out = []
        for row in self.expenses:
            dt = row["fecha"]
            dt_utc = dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=BOGOTA_TZ).astimezone(timezone.utc)
            if start_utc <= dt_utc < end_utc:
                out.append(row)
        return out

    def export_all_demo_data(self) -> dict[str, list[dict]]:
        return {
            "perfiles": [self.get_profile().model_dump(mode="json", exclude={"categorias"})],
            "categorias": [c.model_dump(mode="json") for c in self.categories],
            "gastos": [{k: str(v) if isinstance(v, (Decimal, UUID, datetime)) else v for k, v in e.items() if k != "items"} for e in self.expenses],
            "listas_mercado": [{k: str(v) if isinstance(v, (Decimal, UUID, datetime)) else v for k, v in l.items()} for l in self.shopping_lists],
        }


class _DemoStoreAdapter:
    def __init__(self, store_key: str, store_label: str) -> None:
        self.store_key = store_key
        self.store_label = store_label

    async def search(self, query: str) -> StoreSearchResult:
        q = query.lower().strip()
        catalog = {
            "exito": [
                ("Leche entera Alqueria", "Bolsa 1100 ml", Decimal("5200.00")),
                ("Arroz Diana Blanco", "Paquete 1000 g", Decimal("4850.00")),
                ("Huevos Rojos AA", "Cubeta x12", Decimal("15800.00")),
            ],
            "jumbo": [
                ("Leche entera Colanta", "Bolsa 1000 ml", Decimal("4950.00")),
                ("Arroz Roa Fortiplus", "Paquete 1000 g", Decimal("5100.00")),
                ("Huevos AA Seleccion", "Cubeta x12", Decimal("16200.00")),
            ],
            "olimpica": [
                ("Leche Olimpica Entera", "Bolsa 1000 ml", Decimal("4650.00")),
                ("Arroz Olimpica Premium", "Paquete 1000 g", Decimal("4900.00")),
                ("Huevos AA Olimpica", "Cubeta x12", Decimal("14900.00")),
            ],
        }
        matches = [
            StoreOffer(
                tienda=self.store_key,  # type: ignore[arg-type]
                tienda_etiqueta=self.store_label,
                nombre=name,
                presentacion=pres,
                precio=price,
                imagen_url=None,
            )
            for name, pres, price in catalog.get(self.store_key, [])
            if any(tok in name.lower() for tok in q.split())
        ]
        if not matches:
            return StoreSearchResult(
                tienda=self.store_key,  # type: ignore[arg-type]
                tienda_etiqueta=self.store_label,
                estado="sin_resultados",
                mensaje="Sin resultados demo para esa busqueda.",
                ofertas=[],
            )
        return StoreSearchResult(
            tienda=self.store_key,  # type: ignore[arg-type]
            tienda_etiqueta=self.store_label,
            estado="ok",
            mensaje="Catalogo demo local.",
            ofertas=matches,
        )


_demo_store_instance: DemoLocalStore | None = None


def get_demo_store(settings: Settings | None = None) -> DemoLocalStore:
    global _demo_store_instance
    _assert_demo_allowed(settings)
    if _demo_store_instance is None:
        _demo_store_instance = DemoLocalStore(settings=settings)
    return _demo_store_instance
