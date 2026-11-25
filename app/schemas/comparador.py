"""Esquemas Pydantic v2 estrictos para listas de mercado y comparador de precios."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
import re
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


TiendaSeleccionada = Literal["exito", "jumbo", "olimpica", "historial_propio", "manual"]
FuenteOferta = Literal["exito", "jumbo", "olimpica", "historial_propio"]

_SAFE_QUERY_RE = re.compile(r"(?i)(https?://|://|file:|data:|@|\b\d{1,3}(?:\.\d{1,3}){3}\b)")


class ListaMercadoCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    nombre: str = Field(min_length=1, max_length=120)
    presupuesto_objetivo: Decimal = Field(
        default=Decimal("0"),
        ge=Decimal("0"),
        le=Decimal("999999999999.99"),
        max_digits=14,
        decimal_places=2,
    )


class ListaItemCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    nombre_producto: str = Field(min_length=1, max_length=160)
    presentacion: str = Field(default="", max_length=80)
    cantidad: Decimal = Field(
        default=Decimal("1"),
        gt=Decimal("0"),
        le=Decimal("1000"),
        max_digits=10,
        decimal_places=3,
    )
    tienda_seleccionada: TiendaSeleccionada = "manual"
    precio_estimado: Decimal = Field(
        default=Decimal("0"),
        ge=Decimal("0"),
        le=Decimal("50000000"),
        max_digits=14,
        decimal_places=2,
    )
    imagen_url: str | None = Field(default=None, max_length=500)


class ListaItemUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    nombre_producto: str | None = Field(default=None, min_length=1, max_length=160)
    presentacion: str | None = Field(default=None, max_length=80)
    cantidad: Decimal | None = Field(
        default=None,
        gt=Decimal("0"),
        le=Decimal("1000"),
        max_digits=10,
        decimal_places=3,
    )
    en_carrito: bool | None = None
    tienda_seleccionada: TiendaSeleccionada | None = None
    precio_estimado: Decimal | None = Field(
        default=None,
        ge=Decimal("0"),
        le=Decimal("50000000"),
        max_digits=14,
        decimal_places=2,
    )
    imagen_url: str | None = Field(default=None, max_length=500)


class ListaItemResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: UUID
    lista_id: UUID
    nombre_producto: str
    presentacion: str = ""
    cantidad: Decimal
    en_carrito: bool = False
    tienda_seleccionada: TiendaSeleccionada = "manual"
    precio_estimado: Decimal = Decimal("0.00")
    subtotal_estimado: Decimal = Decimal("0.00")
    imagen_url: str | None = None
    fecha: datetime


class ListaMercadoResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: UUID
    nombre: str
    presupuesto_objetivo: Decimal = Decimal("0.00")
    archivada: bool = False
    fecha: datetime
    total_estimado: Decimal = Decimal("0.00")
    total_en_carrito: Decimal = Decimal("0.00")
    total_items: int = 0
    items_en_carrito: int = 0
    items: list[ListaItemResponse] = Field(default_factory=list)


class ListasMercadoResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[ListaMercadoResponse]
    count: int


class OfertaComparadorResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fuente: FuenteOferta
    tienda_etiqueta: str
    nombre: str
    presentacion: str
    precio: Decimal
    imagen_url: str | None = None
    fecha_referencia: datetime | None = None
    es_mejor_precio: bool = False


class EstadoTiendaComparador(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tienda: Literal["exito", "jumbo", "olimpica", "historial_propio"]
    tienda_etiqueta: str
    estado: Literal["ok", "no_configurada", "error", "sin_resultados"]
    mensaje: str


class ComparadorResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str
    cache_hit: bool = False
    ofertas: list[OfertaComparadorResponse]
    estados_tiendas: list[EstadoTiendaComparador]


def sanitize_search_query(raw_query: str) -> str:
    """Valida que la consulta sea texto de producto y nunca una URL o IP (anti-SSRF)."""
    clean = " ".join(raw_query.strip().split())
    if len(clean) < 2 or len(clean) > 80:
        raise ValueError("La busqueda debe tener entre 2 y 80 caracteres.")
    if _SAFE_QUERY_RE.search(clean):
        raise ValueError("Solo se permite texto de busqueda de producto, nunca URLs ni IPs.")
    return clean


class ComparadorQueryValidator(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    q: str = Field(min_length=2, max_length=80)

    @field_validator("q")
    @classmethod
    def check_no_url(cls, value: str) -> str:
        return sanitize_search_query(value)
