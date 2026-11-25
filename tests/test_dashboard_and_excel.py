"""Pruebas Etapa 4: inyeccion de formulas Excel, alertas 80/100%, hormiga, CRUD categorias y Habeas Data."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
import gzip
from io import BytesIO
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app.config import Settings
from app.main import create_app
from app.schemas.dashboard import CategoriaCreate
from app.services.dashboard_service import _slugify, get_dashboard_repository
from app.services.export_service import sanitize_excel_cell
from tests.conftest import USER_A_EMAIL, USER_A_ID, USER_B_EMAIL, USER_B_ID, make_es256_jwt


STATIC_JS_DIR = Path(__file__).resolve().parent.parent / "app" / "static" / "js"
STATIC_VENDOR_DIR = Path(__file__).resolve().parent.parent / "app" / "static" / "vendor"


class RLSEnforcingInMemoryDashboardRepository:
    """Doble de pruebas RLS para Dashboard, Categorias y exportacion Excel."""

    def __init__(self) -> None:
        self.profiles: dict[UUID, dict[str, Any]] = {}
        self.categories: list[dict[str, Any]] = []
        self.expenses: list[dict[str, Any]] = []

    async def get_profile_config(self, *, user_id: UUID) -> dict[str, Any]:
        return dict(
            self.profiles.get(
                user_id,
                {
                    "presupuesto_mensual": Decimal("100000.00"),
                    "umbral_alerta_pct": 80,
                    "umbral_hormiga_monto": Decimal("15000.00"),
                    "umbral_hormiga_frecuencia": 3,
                },
            )
        )

    async def update_profile_config(self, *, user_id: UUID, updates: dict[str, Any]) -> dict[str, Any]:
        cfg = await self.get_profile_config(user_id=user_id)
        cfg.update(updates)
        self.profiles[user_id] = cfg
        return cfg

    async def list_categories(self, *, user_id: UUID) -> list[dict[str, Any]]:
        return [c for c in self.categories if c["user_id"] == user_id]

    async def create_category(self, *, user_id: UUID, payload: CategoriaCreate) -> dict[str, Any]:
        row = {
            "id": uuid4(),
            "user_id": user_id,
            "nombre": payload.nombre,
            "slug": _slugify(payload.nombre),
            "color_hex": payload.color_hex,
            "icono": payload.icono,
            "presupuesto_mensual": payload.presupuesto_mensual,
            "es_predeterminada": False,
            "orden": len(self.categories) + 1,
        }
        self.categories.append(row)
        return row

    async def update_category(
        self,
        *,
        user_id: UUID,
        categoria_id: UUID,
        updates: dict[str, Any],
    ) -> dict[str, Any] | None:
        for c in self.categories:
            if c["id"] == categoria_id and c["user_id"] == user_id:
                for k, v in updates.items():
                    c[k] = Decimal(str(v)) if k == "presupuesto_mensual" and v is not None else v
                return c
        return None

    async def delete_category(self, *, user_id: UUID, categoria_id: UUID) -> bool:
        for idx, c in enumerate(self.categories):
            if c["id"] == categoria_id and c["user_id"] == user_id:
                self.categories.pop(idx)
                return True
        return False

    async def list_month_expenses_with_items(
        self,
        *,
        user_id: UUID,
        start_utc: datetime,
        end_utc: datetime,
    ) -> list[dict[str, Any]]:
        return [
            e
            for e in self.expenses
            if e["user_id"] == user_id and start_utc <= e["fecha"] < end_utc
        ]


def test_sanitizacion_inyeccion_formulas_excel() -> None:
    """Neutraliza prefijos =, +, -, @, tab y retorno (incluyendo espacios previos)."""
    payloads = [
        "=SUM(A1:A10)",
        "+cmd|'/C calc'!A0",
        "-1+1",
        "@SUM(1+1)*cmd|' /C calc'!A0",
        "\t=IMPORTXML()",
        "  =HYPERLINK(\"http://evil\",\"click\")",
    ]
    for p in payloads:
        sanitized = sanitize_excel_cell(p)
        assert isinstance(sanitized, str)
        assert sanitized.startswith("'"), f"No neutralizo formula: {p!r}"

    assert sanitize_excel_cell("Supermercado D1") == "Supermercado D1"
    assert sanitize_excel_cell(15000) == 15000


def test_dashboard_alertas_hormiga_excel_y_aislamiento_rls(
    test_settings: Settings,
    mock_jwks_client: Any,
    ec_keypair: tuple[Any, Any],
) -> None:
    private_key, _ = ec_keypair
    repo = RLSEnforcingInMemoryDashboardRepository()
    now = datetime.now(timezone.utc)

    cat_a = {
        "id": uuid4(),
        "user_id": USER_A_ID,
        "nombre": "=HYPERLINK(\"http://evil\",\"Mercado\")",
        "slug": "mercado",
        "color_hex": "#10B981",
        "icono": "shopping-cart",
        "presupuesto_mensual": Decimal("50000.00"),
        "es_predeterminada": True,
        "orden": 1,
    }
    cat_b = {
        "id": uuid4(),
        "user_id": USER_B_ID,
        "nombre": "Secreto Usuario B",
        "slug": "secreto-b",
        "color_hex": "#6366F1",
        "icono": "tag",
        "presupuesto_mensual": Decimal("500000.00"),
        "es_predeterminada": True,
        "orden": 1,
    }
    repo.categories.extend([cat_a, cat_b])

    # Usuario A: 85% usado (alerta 80%) + 3 gastos hormiga en "Cafe Barrio"
    repo.expenses.extend(
        [
            {
                "id": uuid4(),
                "user_id": USER_A_ID,
                "categoria_id": cat_a["id"],
                "comercio": "+1+1 Comercio Malicioso",
                "descripcion": "@SUM(1,2)",
                "monto_total": Decimal("55000.00"),
                "metodo_pago": "nequi",
                "fuente": "manual",
                "fecha": now,
                "items": [
                    {
                        "id": uuid4(),
                        "categoria_id": cat_a["id"],
                        "nombre_producto": "=cmd|' /C calc'!A0",
                        "cantidad": Decimal("1"),
                        "unidad": "und",
                        "precio_unitario": Decimal("55000.00"),
                        "subtotal": Decimal("55000.00"),
                    }
                ],
            },
            *[
                {
                    "id": uuid4(),
                    "user_id": USER_A_ID,
                    "categoria_id": cat_a["id"],
                    "comercio": "Cafe Barrio",
                    "descripcion": "Tinto",
                    "monto_total": Decimal("10000.00"),
                    "metodo_pago": "efectivo",
                    "fuente": "manual",
                    "fecha": now,
                    "items": [],
                }
                for _ in range(3)
            ],
            # Usuario B: gasto privado que NUNCA debe aparecer a Usuario A
            {
                "id": uuid4(),
                "user_id": USER_B_ID,
                "categoria_id": cat_b["id"],
                "comercio": "Comercio Confidencial B",
                "descripcion": "Privado",
                "monto_total": Decimal("250000.00"),
                "metodo_pago": "tarjeta",
                "fuente": "manual",
                "fecha": now,
                "items": [],
            },
        ]
    )

    app = create_app(test_settings)
    app.dependency_overrides[get_dashboard_repository] = lambda: repo
    token_a = make_es256_jwt(private_key, sub=str(USER_A_ID), email=USER_A_EMAIL)
    token_b = make_es256_jwt(private_key, sub=str(USER_B_ID), email=USER_B_EMAIL)

    with TestClient(app) as client:
        # 1. Resumen analitico de A: alerta >= 80%, hormiga 3x = $30.000 ($360.000 anual)
        r_res = client.get("/api/v1/dashboard/resumen", headers={"Authorization": f"Bearer {token_a}"})
        assert r_res.status_code == 200
        body = r_res.json()
        assert Decimal(body["gastado_mes"]) == Decimal("85000.00")
        assert body["alerta_estado"] == "aviso_80"
        assert body["gastos_hormiga"]["cantidad_compras"] == 3
        assert Decimal(body["gastos_hormiga"]["total_mes"]) == Decimal("30000.00")
        assert Decimal(body["gastos_hormiga"]["proyeccion_anual"]) == Decimal("360000.00")
        assert body["gastos_hormiga"]["patrones_frecuentes"][0]["comercio"] == "Cafe Barrio"

        # 2. Exportacion Excel de A: 3 hojas, formulas neutralizadas y cero datos de B
        r_xlsx = client.get("/api/v1/dashboard/exportar-excel", headers={"Authorization": f"Bearer {token_a}"})
        assert r_xlsx.status_code == 200
        wb = load_workbook(BytesIO(r_xlsx.content), data_only=False)
        assert wb.sheetnames == ["Resumen", "Detalle de items", "Categorias"]
        items_text = "\n".join(str(cell.value or "") for row in wb["Detalle de items"].iter_rows() for cell in row)
        assert "Comercio Confidencial B" not in items_text
        assert "'+1+1 Comercio Malicioso" in items_text
        assert "'=cmd|" in items_text
        assert "'=HYPERLINK" in items_text

        # 3. IDOR en categorias: B no puede editar ni eliminar categoria de A (404)
        assert (
            client.patch(
                f"/api/v1/dashboard/categorias/{cat_a['id']}",
                headers={"Authorization": f"Bearer {token_b}"},
                json={"nombre": "Hackeada"},
            ).status_code
            == 404
        )
        assert (
            client.delete(
                f"/api/v1/dashboard/categorias/{cat_a['id']}",
                headers={"Authorization": f"Bearer {token_b}"},
            ).status_code
            == 404
        )

        # 4. Usuario A crea una nueva categoria
        r_cat = client.post(
            "/api/v1/dashboard/categorias",
            headers={"Authorization": f"Bearer {token_a}"},
            json={"nombre": "Salud", "color_hex": "#EC4899", "icono": "sparkles", "presupuesto_mensual": "100000"},
        )
        assert r_cat.status_code == 201


def test_habeas_data_exige_reautenticacion_reciente(
    mock_jwks_client: Any,
    ec_keypair: tuple[Any, Any],
) -> None:
    private_key, _ = ec_keypair
    demo_settings = Settings(
        app_env="development",
        demo_mode=True,
        allowed_hosts=["testserver", "127.0.0.1", "localhost"],
    )
    app = create_app(demo_settings)

    # En modo no-demo validamos require_recent_auth estricto
    strict_settings = Settings(
        app_env="test",
        demo_mode=False,
        allowed_hosts=["testserver", "127.0.0.1", "localhost"],
        supabase_url="https://ejemplo-test.supabase.co",
        supabase_anon_key="test-anon",
        supabase_jwt_algorithms=["ES256"],
        registration_mode="allowlist",
        allowlist_emails=[USER_A_EMAIL],
        audit_hash_salt="e" * 64,
        reauth_max_age_seconds=300,
    )
    strict_app = create_app(strict_settings)
    stale_jwt = make_es256_jwt(private_key, iat_offset_seconds=-900)
    fresh_jwt = make_es256_jwt(private_key, iat_offset_seconds=-15)

    with TestClient(strict_app) as client:
        r_stale_exp = client.get("/api/v1/privacidad/exportar-todo", headers={"Authorization": f"Bearer {stale_jwt}"})
        assert r_stale_exp.status_code == 401
        assert r_stale_exp.json()["error"]["code"] == "reauth_required"

        r_stale_del = client.request(
            "DELETE",
            "/api/v1/privacidad/cuenta",
            headers={"Authorization": f"Bearer {stale_jwt}"},
            json={"confirmacion": "ELIMINAR"},
        )
        assert r_stale_del.status_code == 401

        # Confirmacion invalida con JWT fresco -> 422
        r_bad_confirm = client.request(
            "DELETE",
            "/api/v1/privacidad/cuenta",
            headers={"Authorization": f"Bearer {fresh_jwt}"},
            json={"confirmacion": "borrar"},
        )
        assert r_bad_confirm.status_code == 422

    # Demo exporta JSON limpio
    with TestClient(app) as demo_client:
        r_demo_exp = demo_client.get("/api/v1/privacidad/exportar-todo")
        assert r_demo_exp.status_code == 200
        assert "Ley 1581" in r_demo_exp.json()["ley_aplicable"]

    # Presupuesto JS inicial (sin Chart.js lazy-loaded) < 150 KB gzip
    total_gzip_bytes = sum(
        len(gzip.compress(p.read_bytes()))
        for p in (*STATIC_JS_DIR.glob("*.js"), STATIC_VENDOR_DIR / "supabase.min.js", STATIC_VENDOR_DIR / "purify.min.js")
    )
    assert total_gzip_bytes < 150 * 1024, f"JS inicial gzip excedio 150 KB: {total_gzip_bytes} bytes"
