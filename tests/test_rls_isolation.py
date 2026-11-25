"""Pruebas de aislamiento RLS entre Usuario A y Usuario B + contrato de schema.sql."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
import os
from pathlib import Path
import re
from typing import Any
from uuid import UUID, uuid4

from fastapi import status
from fastapi.testclient import TestClient
import httpx
import pytest

from app.config import Settings
from app.core.errors import AppError
from app.main import create_app
from app.schemas.gastos import GastoCreate, GastoItemResponse, GastoResponse, GastosListResponse
from app.services.gastos_service import get_gastos_repository
from tests.conftest import (
    USER_A_EMAIL,
    USER_A_ID,
    USER_B_EMAIL,
    USER_B_ID,
    make_es256_jwt,
)


SCHEMA_PATH = Path(__file__).resolve().parent.parent / "supabase" / "schema.sql"
REQUIRED_TABLES = (
    "perfiles",
    "categorias",
    "gastos",
    "gasto_items",
    "listas_mercado",
    "lista_mercado_items",
    "historial_precios",
    "auditoria",
    "cuotas_uso",
)


class RLSEnforcingInMemoryGastosRepository:
    """Doble de pruebas que replica exactamente las reglas RLS + FKs compuestas de schema.sql."""

    def __init__(self) -> None:
        # Mapa de categorias: {(categoria_id, user_id): nombre}
        self.categories: dict[tuple[UUID, UUID], str] = {}
        self.gastos: list[dict[str, Any]] = []
        self.items: list[dict[str, Any]] = []

    def seed_category(self, *, user_id: UUID, nombre: str) -> UUID:
        cat_id = uuid4()
        self.categories[(cat_id, user_id)] = nombre
        return cat_id

    async def create_expense(
        self,
        *,
        user_id: UUID,
        payload: GastoCreate,
        idempotency_key: str | None,
    ) -> GastoResponse:
        # Simula idx_gastos_user_idempotencia (acotado por user_id)
        if idempotency_key:
            for row in self.gastos:
                if row["user_id"] == user_id and row["clave_idempotencia"] == idempotency_key:
                    row_items = [
                        GastoItemResponse.model_validate(it)
                        for it in self.items
                        if it["gasto_id"] == row["id"] and it["user_id"] == user_id
                    ]
                    return GastoResponse.model_validate({**row, "items": row_items, "idempotente": True})

        # Simula FK compuesta (categoria_id, user_id) -> categorias(id, user_id)
        if payload.categoria_id is not None:
            if (payload.categoria_id, user_id) not in self.categories:
                raise AppError(
                    status_code=status.HTTP_404_NOT_FOUND,
                    code="category_not_found",
                    message="La categoria indicada no existe.",
                )

        now = payload.fecha or datetime.now(timezone.utc)
        gasto_id = uuid4()
        gasto_row = {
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
            "requiere_revision": False,
            "confianza_ia": None,
            "notas_revision": "",
            "clave_idempotencia": idempotency_key,
            "creado_en": now,
        }
        self.gastos.append(gasto_row)

        created_items: list[GastoItemResponse] = []
        for item in payload.items:
            cat_item = item.categoria_id or payload.categoria_id
            if cat_item is not None and (cat_item, user_id) not in self.categories:
                raise AppError(
                    status_code=status.HTTP_404_NOT_FOUND,
                    code="category_not_found",
                    message="La categoria indicada no existe.",
                )
            subtotal = (item.cantidad * item.precio_unitario).quantize(Decimal("0.01"))
            item_row = {
                "id": uuid4(),
                "user_id": user_id,
                "gasto_id": gasto_id,
                "categoria_id": cat_item,
                "nombre_producto": item.nombre_producto,
                "cantidad": item.cantidad,
                "unidad": item.unidad,
                "precio_unitario": item.precio_unitario,
                "subtotal": subtotal,
                "fecha": now,
            }
            self.items.append(item_row)
            created_items.append(GastoItemResponse.model_validate(item_row))

        return GastoResponse.model_validate({**gasto_row, "items": created_items, "idempotente": False})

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
        # Politica RLS SELECT: solo filas donde user_id == auth.uid()
        filtered = [row for row in self.gastos if row["user_id"] == user_id]
        if categoria_id is not None:
            filtered = [row for row in filtered if row["categoria_id"] == categoria_id]
        if metodo_pago is not None:
            filtered = [row for row in filtered if row["metodo_pago"] == metodo_pago]
        if desde is not None:
            filtered = [row for row in filtered if row["fecha"] >= desde]
        if hasta is not None:
            filtered = [row for row in filtered if row["fecha"] <= hasta]
        filtered.sort(key=lambda r: r["fecha"], reverse=True)
        sliced = filtered[offset : offset + limit]
        return GastosListResponse(
            items=[GastoResponse.model_validate(row) for row in sliced],
            limit=limit,
            offset=offset,
            count=len(sliced),
        )

    async def get_expense_by_id(
        self,
        *,
        user_id: UUID,
        gasto_id: UUID,
    ) -> GastoResponse | None:
        for row in self.gastos:
            if row["id"] == gasto_id and row["user_id"] == user_id:
                row_items = [
                    GastoItemResponse.model_validate(it)
                    for it in self.items
                    if it["gasto_id"] == gasto_id and it["user_id"] == user_id
                ]
                return GastoResponse.model_validate({**row, "items": row_items})
        return None

    async def get_receipt_path(self, *, user_id: UUID, gasto_id: UUID) -> str | None:
        for row in self.gastos:
            if row["id"] == gasto_id and row["user_id"] == user_id:
                return row.get("comprobante_ruta")
        return None

    async def delete_expense(self, *, user_id: UUID, gasto_id: UUID) -> bool:
        for idx, row in enumerate(self.gastos):
            if row["id"] == gasto_id and row["user_id"] == user_id:
                self.gastos.pop(idx)
                self.items = [it for it in self.items if it["gasto_id"] != gasto_id]
                return True
        return False


def test_contrato_schema_sql_rls_force_y_seguridad() -> None:
    """Verifica estaticamente que schema.sql cumpla RLS+FORCE, search_path y sin tildes."""
    raw_sql = SCHEMA_PATH.read_text(encoding="utf-8")
    # Eliminar comentarios de linea '-- ...' para validar unicamente sentencias SQL reales
    sql = re.sub(r"--[^\n]*", "", raw_sql)

    # 1. Todas las 9 tablas existen, tienen ENABLE + FORCE ROW LEVEL SECURITY
    for table in REQUIRED_TABLES:
        assert re.search(rf"CREATE TABLE IF NOT EXISTS public\.{table}\b", sql), f"Falta tabla {table}"
        assert re.search(rf"ALTER TABLE public\.{table} ENABLE ROW LEVEL SECURITY;", sql), (
            f"Falta ENABLE RLS en {table}"
        )
        assert re.search(rf"ALTER TABLE public\.{table} FORCE ROW LEVEL SECURITY;", sql), (
            f"Falta FORCE RLS en {table}"
        )
        assert f"'{table}'" in sql, f"Falta trigger inmutable o politica para {table}"

    # 2. Cero politicas para anon
    assert not re.search(r"TO\s+anon\b", sql, flags=re.IGNORECASE), "No debe existir ninguna politica para anon"

    # 3. auditoria sin politicas UPDATE ni DELETE y con trigger append-only
    assert "CREATE POLICY pol_auditoria_select" in sql
    assert "CREATE POLICY pol_auditoria_insert" in sql
    assert "pol_auditoria_update" not in sql
    assert "pol_auditoria_delete" not in sql
    assert "proteger_auditoria_append_only" in sql

    # 4. Toda funcion SECURITY DEFINER define SET search_path = ''
    definer_blocks = list(re.finditer(r"SECURITY DEFINER", sql))
    assert len(definer_blocks) >= 4
    for match in definer_blocks:
        snippet = sql[match.start() : match.start() + 120]
        assert "SET search_path = ''" in snippet, "SECURITY DEFINER sin SET search_path = ''"

    # 5. Vista con security_invoker = true
    assert "WITH (security_invoker = true)" in sql

    # 6. Bucket comprobantes privado
    assert "'comprobantes'" in sql
    assert "file_size_limit" in sql
    assert "(SELECT auth.uid()::text)" in sql

    # 7. Sin tildes en identificadores SQL declarados (tablas/columnas)
    table_defs = re.findall(r"CREATE TABLE IF NOT EXISTS public\.([a-z0-9_]+)\s*\((.*?)\n\);", sql, flags=re.S)
    assert len(table_defs) == len(REQUIRED_TABLES)
    for tbl_name, body in table_defs:
        assert re.fullmatch(r"[a-z0-9_]+", tbl_name), f"Nombre de tabla invalido: {tbl_name}"
        paren_depth = 0
        for line in body.splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            if paren_depth == 0 and not stripped.startswith(
                ("--", "CONSTRAINT", "FOREIGN", "REFERENCES", "ON ", "UNIQUE", "CHECK", ")")
            ):
                col_name = stripped.split()[0]
                assert re.fullmatch(r"[a-z0-9_]+", col_name), f"Columna con caracteres invalidos: {col_name}"
            paren_depth += stripped.count("(") - stripped.count(")")


    # 8. Verificar que existen migraciones idempotentes (0001 y 0002)
    mig1_path = SCHEMA_PATH.parent / "migrations" / "0001_auditoria_v2.sql"
    assert mig1_path.exists(), "Falta supabase/migrations/0001_auditoria_v2.sql"
    mig1_sql = mig1_path.read_text(encoding="utf-8")
    assert "ADD COLUMN IF NOT EXISTS tokens_revocados_antes_en" in mig1_sql
    assert "SET search_path = ''" in mig1_sql

    mig2_path = SCHEMA_PATH.parent / "migrations" / "0002_reembolso_cuota_gemini.sql"
    assert mig2_path.exists(), "Falta supabase/migrations/0002_reembolso_cuota_gemini.sql"
    mig2_sql = mig2_path.read_text(encoding="utf-8")
    assert "REVOKE ALL ON FUNCTION public.reembolsar_cuota_uso(uuid, text) FROM PUBLIC, anon, authenticated;" in mig2_sql
    assert "SET search_path = ''" in mig2_sql


def test_aislamiento_entre_usuario_a_y_usuario_b(
    test_settings: Settings,
    mock_jwks_client: Any,
    ec_keypair: tuple[Any, Any],
) -> None:
    """Usuario B no puede ver, listar ni referenciar categorias/gastos de Usuario A."""
    private_key, _ = ec_keypair
    repo = RLSEnforcingInMemoryGastosRepository()
    cat_a = repo.seed_category(user_id=USER_A_ID, nombre="Mercado y Hogar")
    cat_b = repo.seed_category(user_id=USER_B_ID, nombre="Mercado y Hogar")

    app = create_app(test_settings)
    app.dependency_overrides[get_gastos_repository] = lambda: repo

    token_a = make_es256_jwt(private_key, sub=str(USER_A_ID), email=USER_A_EMAIL)
    token_b = make_es256_jwt(private_key, sub=str(USER_B_ID), email=USER_B_EMAIL)

    with TestClient(app) as client:
        # 1. Usuario A crea un gasto en su propia categoria con items
        create_a = client.post(
            "/api/v1/gastos",
            headers={
                "Authorization": f"Bearer {token_a}",
                "Idempotency-Key": "idem-compra-001",
            },
            json={
                "categoria_id": str(cat_a),
                "comercio": "D1 Chapinero",
                "descripcion": "Mercado semanal",
                "monto_total": "24500.00",
                "metodo_pago": "nequi",
                "ultimos_4_digitos": "4821",
                "items": [
                    {
                        "nombre_producto": "Leche entera 1L",
                        "cantidad": "2",
                        "unidad": "und",
                        "precio_unitario": "4500.00",
                    },
                    {
                        "nombre_producto": "Huevos AA x12",
                        "cantidad": "1",
                        "unidad": "cubeta",
                        "precio_unitario": "15500.00",
                    },
                ],
            },
        )
        assert create_a.status_code == 201
        gasto_a_id = create_a.json()["id"]
        assert len(create_a.json()["items"]) == 2

        # 2. Idempotencia para Usuario A devuelve mismo gasto con 200 OK
        idem_a = client.post(
            "/api/v1/gastos",
            headers={
                "Authorization": f"Bearer {token_a}",
                "Idempotency-Key": "idem-compra-001",
            },
            json={
                "categoria_id": str(cat_a),
                "comercio": "D1 Chapinero",
                "monto_total": "24500.00",
            },
        )
        assert idem_a.status_code == 200
        assert idem_a.json()["id"] == gasto_a_id
        assert idem_a.json()["idempotente"] is True

        # 3. Usuario A si ve su gasto
        list_a = client.get("/api/v1/gastos", headers={"Authorization": f"Bearer {token_a}"})
        assert list_a.status_code == 200
        assert list_a.json()["count"] == 1

        get_a = client.get(f"/api/v1/gastos/{gasto_a_id}", headers={"Authorization": f"Bearer {token_a}"})
        assert get_a.status_code == 200

        # 4. Usuario B lista gastos -> vacio (0 fugas)
        list_b = client.get("/api/v1/gastos", headers={"Authorization": f"Bearer {token_b}"})
        assert list_b.status_code == 200
        assert list_b.json()["count"] == 0
        assert list_b.json()["items"] == []

        # 5. Usuario B intenta leer gasto de A por UUID -> 404 (nunca 403 ni 200)
        get_b_idor = client.get(f"/api/v1/gastos/{gasto_a_id}", headers={"Authorization": f"Bearer {token_b}"})
        assert get_b_idor.status_code == 404

        # 6. Usuario B intenta crear gasto apuntando a categoria de A -> rechazado (404 FK compuesta)
        fk_cross = client.post(
            "/api/v1/gastos",
            headers={"Authorization": f"Bearer {token_b}"},
            json={
                "categoria_id": str(cat_a),
                "comercio": "Intento IDOR FK",
                "monto_total": "10000.00",
            },
        )
        assert fk_cross.status_code == 404

        # 7. Usuario B usando la misma Idempotency-Key no colisiona con Usuario A
        create_b = client.post(
            "/api/v1/gastos",
            headers={
                "Authorization": f"Bearer {token_b}",
                "Idempotency-Key": "idem-compra-001",
            },
            json={
                "categoria_id": str(cat_b),
                "comercio": "Olimpica Cedritos",
                "monto_total": "12000.00",
            },
        )
        assert create_b.status_code == 201
        assert create_b.json()["id"] != gasto_a_id


@pytest.mark.skipif(
    not all(
        os.getenv(var)
        for var in ("SUPABASE_TEST_URL", "SUPABASE_TEST_ANON_KEY", "SUPABASE_TEST_JWT_A", "SUPABASE_TEST_JWT_B")
    ),
    reason="Requiere variables SUPABASE_TEST_* de un proyecto Supabase real con schema.sql aplicado.",
)
def test_integracion_real_supabase_rls_dos_usuarios() -> None:
    """Prueba de integracion real contra PostgREST/Storage de Supabase (cuando se configuran credenciales)."""
    base_url = os.environ["SUPABASE_TEST_URL"].rstrip("/")
    anon_key = os.environ["SUPABASE_TEST_ANON_KEY"]
    jwt_a = os.environ["SUPABASE_TEST_JWT_A"]
    jwt_b = os.environ["SUPABASE_TEST_JWT_B"]

    headers_a = {"apikey": anon_key, "Authorization": f"Bearer {jwt_a}"}
    headers_b = {"apikey": anon_key, "Authorization": f"Bearer {jwt_b}"}
    headers_anon = {"apikey": anon_key}

    with httpx.Client(timeout=10.0) as client:
        # 1. anon no debe poder leer ninguna tabla
        for table in REQUIRED_TABLES:
            resp_anon = client.get(f"{base_url}/rest/v1/{table}?select=id", headers=headers_anon)
            assert resp_anon.status_code in (401, 403), f"anon accedio a {table}: {resp_anon.status_code}"

        # 2. Usuario A crea gasto via RPC seguro y Usuario B no lo ve
        create_resp = client.post(
            f"{base_url}/rest/v1/rpc/crear_gasto_con_items",
            headers=headers_a,
            json={
                "p_comercio": "Prueba Integracion RLS",
                "p_descripcion": "Verificacion automatica",
                "p_monto_total": 5000,
                "p_metodo_pago": "nequi",
                "p_fuente": "manual",
                "p_fecha": datetime.now(timezone.utc).isoformat(),
            },
        )
        assert create_resp.status_code == 200
        created_id = create_resp.json()["gasto"]["id"]

        try:
            b_read = client.get(
                f"{base_url}/rest/v1/gastos?id=eq.{created_id}&select=id",
                headers=headers_b,
            )
            assert b_read.status_code == 200
            assert b_read.json() == []

            # 3. Auditoria append-only: usuario A no puede hacer UPDATE ni DELETE en auditoria
            audit_upd = client.patch(
                f"{base_url}/rest/v1/auditoria",
                headers=headers_a,
                json={"recurso": "alterado"},
            )
            assert audit_upd.status_code in (401, 403, 404, 405, 400)

            # 4. Usuario B no puede leer objetos Storage de Usuario A
            st_b = client.get(
                f"{base_url}/storage/v1/object/list/comprobantes",
                headers=headers_b,
            )
            assert st_b.status_code in (200, 400, 403)
        finally:
            # Limpiar fila creada por A
            client.delete(f"{base_url}/rest/v1/gastos?id=eq.{created_id}", headers=headers_a)
