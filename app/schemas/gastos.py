"""Esquemas Pydantic v2 para gastos e items con validacion estricta (extra='forbid')."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


BOGOTA_TZ = ZoneInfo("America/Bogota")

MetodoPago = Literal["nequi", "efectivo", "tarjeta", "otro"]
FuenteGasto = Literal["manual", "escaner_factura", "pantallazo_nequi"]


class GastoItemCreate(BaseModel):
    """Item individual de un gasto; nunca acepta user_id ni subtotal forjado."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    nombre_producto: str = Field(min_length=1, max_length=160)
    cantidad: Decimal = Field(default=Decimal("1"), gt=Decimal("0"), le=Decimal("10000"), max_digits=10, decimal_places=3)
    unidad: str = Field(default="und", min_length=1, max_length=24)
    precio_unitario: Decimal = Field(ge=Decimal("0"), le=Decimal("1000000000"), max_digits=14, decimal_places=2)
    categoria_id: UUID | None = None


class GastoCreate(BaseModel):
    """Creacion segura de gasto: rechaza campos extra (ej. user_id) via extra='forbid'."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    categoria_id: UUID | None = None
    comercio: str = Field(min_length=1, max_length=160)
    descripcion: str = Field(default="", max_length=500)
    monto_total: Decimal = Field(ge=Decimal("0"), le=Decimal("999999999999.99"), max_digits=14, decimal_places=2)
    metodo_pago: MetodoPago = "nequi"
    fuente: FuenteGasto = "manual"
    fecha: datetime | None = None
    ultimos_4_digitos: str | None = Field(default=None, pattern=r"^[0-9]{4}$")
    items: list[GastoItemCreate] = Field(default_factory=list, max_length=200)

    @field_validator("fecha")
    @classmethod
    def ensure_bogota_timezone(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=BOGOTA_TZ)
        return value.astimezone(BOGOTA_TZ)

    @model_validator(mode="after")
    def validate_items_total_coherence(self) -> "GastoCreate":
        if not self.items:
            return self
        items_sum = sum(
            (item.cantidad * item.precio_unitario).quantize(Decimal("0.01"))
            for item in self.items
        )
        # Tolerancia de $1 COP por redondeos al registrar items manuales
        if abs(items_sum - self.monto_total) > Decimal("1.00"):
            raise ValueError(
                "La suma de los items no coincide con monto_total (tolerancia maxima 1.00 COP)."
            )
        return self


class GastoItemResponse(BaseModel):
    """Representacion segura de salida para un item de gasto."""

    model_config = ConfigDict(extra="ignore")

    id: UUID
    gasto_id: UUID
    categoria_id: UUID | None = None
    nombre_producto: str
    cantidad: Decimal
    unidad: str
    precio_unitario: Decimal
    subtotal: Decimal
    fecha: datetime


class GastoResponse(BaseModel):
    """Representacion de salida de un gasto (sin exponer rutas internas ni metadatos sensibles)."""

    model_config = ConfigDict(extra="ignore")

    id: UUID
    categoria_id: UUID | None = None
    comercio: str
    descripcion: str
    monto_total: Decimal
    metodo_pago: MetodoPago
    fuente: FuenteGasto
    fecha: datetime
    ultimos_4_digitos: str | None = None
    requiere_revision: bool = False
    confianza_ia: Decimal | None = None
    notas_revision: str = ""
    tiene_comprobante: bool = False
    creado_en: datetime | None = None
    items: list[GastoItemResponse] = Field(default_factory=list)
    idempotente: bool = False


class GastosListResponse(BaseModel):
    """Respuesta paginada de gastos del usuario autenticado."""

    model_config = ConfigDict(extra="forbid")

    items: list[GastoResponse]
    limit: int
    offset: int
    count: int
