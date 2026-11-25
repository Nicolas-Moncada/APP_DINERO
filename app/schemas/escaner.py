"""Esquemas estrictos para escaneo IA (Gemini Vision), previsualizacion y confirmacion."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.gastos import FuenteGasto, MetodoPago


BOGOTA_TZ = ZoneInfo("America/Bogota")
TipoEscaneo = Literal["factura", "nequi"]


class GeminiExtractedItem(BaseModel):
    """Esquema estricto de item devuelto por Gemini (extra='forbid')."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    nombre_producto: str = Field(min_length=1, max_length=160)
    cantidad: Decimal = Field(default=Decimal("1"), gt=Decimal("0"), le=Decimal("1000"))
    unidad: str = Field(default="und", min_length=1, max_length=24)
    precio_unitario: Decimal = Field(ge=Decimal("0"), le=Decimal("50000000"))


class GeminiRawExtraction(BaseModel):
    """Esquema JSON estricto que Gemini debe respetar via response_schema."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    comercio: str = Field(min_length=1, max_length=160)
    fecha_iso: str | None = Field(default=None, max_length=40)
    metodo_pago: MetodoPago = "otro"
    ultimos_4_digitos: str | None = Field(default=None, max_length=20)
    total: Decimal = Field(ge=Decimal("0"), le=Decimal("50000000"))
    categoria_sugerida_id: str | None = Field(default=None, max_length=64)
    confianza: Decimal = Field(ge=Decimal("0"), le=Decimal("1"))
    items: list[GeminiExtractedItem] = Field(default_factory=list, max_length=150)
    advertencia_inyeccion: bool = False


class EscanerItemPreview(BaseModel):
    """Item normalizado para edicion en la hoja de previsualizacion."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    nombre_producto: str = Field(min_length=1, max_length=160)
    cantidad: Decimal = Field(default=Decimal("1"), gt=Decimal("0"), le=Decimal("1000"), max_digits=10, decimal_places=3)
    unidad: str = Field(default="und", min_length=1, max_length=24)
    precio_unitario: Decimal = Field(ge=Decimal("0"), le=Decimal("50000000"), max_digits=14, decimal_places=2)
    categoria_id: UUID | None = None


class EscanerPreviewResponse(BaseModel):
    """Previsualizacion editable devuelta al usuario antes de guardar en BD."""

    model_config = ConfigDict(extra="forbid")

    comercio: str
    fecha: datetime
    metodo_pago: MetodoPago
    fuente: FuenteGasto
    ultimos_4_digitos: str | None = None
    monto_total: Decimal
    categoria_id: UUID | None = None
    items: list[EscanerItemPreview]
    confianza_ia: Decimal
    requiere_revision: bool
    notas_revision: str = ""
    campos_revisar: list[str] = Field(default_factory=list)
    es_duplicado: bool = False
    comprobante_ruta: str
    comprobante_sha256: str


class EscanerConfirmarRequest(BaseModel):
    """Confirmacion explicita del usuario tras revisar la previsualizacion."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    categoria_id: UUID | None = None
    comercio: str = Field(min_length=1, max_length=160)
    descripcion: str = Field(default="", max_length=500)
    monto_total: Decimal = Field(ge=Decimal("0"), le=Decimal("50000000"), max_digits=14, decimal_places=2)
    metodo_pago: MetodoPago
    fuente: Literal["escaner_factura", "pantallazo_nequi"]
    fecha: datetime
    ultimos_4_digitos: str | None = Field(default=None, pattern=r"^[0-9]{4}$")
    comprobante_ruta: str = Field(min_length=10, max_length=255, pattern=r"^[0-9a-f-]+/[0-9a-f-]+\.jpg$")
    comprobante_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    requiere_revision: bool = False
    confianza_ia: Decimal | None = Field(default=None, ge=Decimal("0"), le=Decimal("1"))
    notas_revision: str = Field(default="", max_length=300)
    items: list[EscanerItemPreview] = Field(default_factory=list, max_length=200)

    @field_validator("fecha")
    @classmethod
    def ensure_bogota_tz(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=BOGOTA_TZ)
        return value.astimezone(BOGOTA_TZ)

    @model_validator(mode="after")
    def validate_safe_items_total(self) -> "EscanerConfirmarRequest":
        if self.items:
            items_sum = sum(
                (it.cantidad * it.precio_unitario).quantize(Decimal("0.01"))
                for it in self.items
            )
            # En confirmacion manual el usuario pudo ajustar propina o redondeo,
            # pero se rechaza si la discrepancia es irreal (> $50.000 COP y > 35%)
            diff = abs(items_sum - self.monto_total)
            if diff > Decimal("50000.00") and self.monto_total > 0 and (diff / self.monto_total) > Decimal("0.35"):
                raise ValueError("La diferencia entre el total y la suma de los items es excesiva.")
        return self


class SignedReceiptUrlResponse(BaseModel):
    """URL firmada temporal (<= 120 s) generada bajo demanda."""

    model_config = ConfigDict(extra="forbid")

    signed_url: str
    expires_in: int
