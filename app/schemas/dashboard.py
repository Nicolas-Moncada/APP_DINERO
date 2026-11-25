"""Esquemas Pydantic v2 estrictos para Dashboard, Categorias, Configuracion y Privacidad."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
import re
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


ALLOWED_CATEGORY_ICONS = frozenset(
    {
        "shopping-cart",
        "shopping-bag",
        "utensils",
        "coffee",
        "gamepad-2",
        "graduation-cap",
        "bus",
        "paw-print",
        "zap",
        "package",
        "tag",
        "home",
        "receipt",
        "smartphone",
        "arrow-up-right",
        "scan-line",
        "file-spreadsheet",
        "sparkles",
    }
)

_HEX_COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")
_MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


def validate_month_param(mes: str | None) -> str | None:
    if mes is None:
        return None
    clean = mes.strip()
    if not _MONTH_RE.fullmatch(clean):
        raise ValueError("El parametro mes debe tener formato YYYY-MM.")
    return clean


class CategoriaCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    nombre: str = Field(min_length=1, max_length=60)
    color_hex: str = Field(default="#6366F1", pattern=r"^#[0-9A-Fa-f]{6}$")
    icono: str = Field(default="tag", min_length=1, max_length=40)
    presupuesto_mensual: Decimal = Field(
        default=Decimal("0"),
        ge=Decimal("0"),
        le=Decimal("999999999999.99"),
        max_digits=14,
        decimal_places=2,
    )

    @field_validator("icono")
    @classmethod
    def check_allowed_icon(cls, value: str) -> str:
        clean = value.strip().lower()
        if clean not in ALLOWED_CATEGORY_ICONS:
            raise ValueError("Icono no permitido.")
        return clean


class CategoriaUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    nombre: str | None = Field(default=None, min_length=1, max_length=60)
    color_hex: str | None = Field(default=None, pattern=r"^#[0-9A-Fa-f]{6}$")
    icono: str | None = Field(default=None, min_length=1, max_length=40)
    presupuesto_mensual: Decimal | None = Field(
        default=None,
        ge=Decimal("0"),
        le=Decimal("999999999999.99"),
        max_digits=14,
        decimal_places=2,
    )
    orden: int | None = Field(default=None, ge=0, le=1000)

    @field_validator("icono")
    @classmethod
    def check_allowed_icon(cls, value: str | None) -> str | None:
        if value is None:
            return None
        clean = value.strip().lower()
        if clean not in ALLOWED_CATEGORY_ICONS:
            raise ValueError("Icono no permitido.")
        return clean


class ConfiguracionUsuarioUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    presupuesto_mensual: Decimal | None = Field(
        default=None,
        ge=Decimal("0"),
        le=Decimal("999999999999.99"),
        max_digits=14,
        decimal_places=2,
    )
    umbral_alerta_pct: int | None = Field(default=None, ge=1, le=100)
    umbral_hormiga_monto: Decimal | None = Field(
        default=None,
        ge=Decimal("0"),
        le=Decimal("1000000"),
        max_digits=14,
        decimal_places=2,
    )
    umbral_hormiga_frecuencia: int | None = Field(default=None, ge=1, le=100)
    modo_privado_auto: bool | None = None
    tema_preferido: Literal["claro", "oscuro", "auto"] | None = None


class CategoriaProgresoResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: UUID
    nombre: str
    slug: str
    color_hex: str
    icono: str
    presupuesto_mensual: Decimal = Decimal("0.00")
    gastado_mes: Decimal = Decimal("0.00")
    porcentaje_usado: int = 0
    cantidad_gastos: int = 0
    alerta_estado: Literal["normal", "aviso_80", "excedido_100"] = "normal"
    es_predeterminada: bool = False


class DiaEvolucion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fecha: str
    dia_num: int
    total: Decimal


class MetodoPagoResumen(BaseModel):
    model_config = ConfigDict(extra="forbid")

    metodo_pago: Literal["nequi", "efectivo", "tarjeta", "otro"]
    etiqueta: str
    total: Decimal
    cantidad: int


class HeatmapDia(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fecha: str
    dia_num: int
    dia_semana: int
    total: Decimal
    nivel: int = Field(ge=0, le=4)


class GastoHormigaPatron(BaseModel):
    model_config = ConfigDict(extra="forbid")

    comercio: str
    cantidad: int
    total_mes: Decimal


class GastosHormigaResumen(BaseModel):
    model_config = ConfigDict(extra="forbid")

    umbral_monto: Decimal
    umbral_frecuencia: int
    cantidad_compras: int
    total_mes: Decimal
    proyeccion_anual: Decimal
    patrones_frecuentes: list[GastoHormigaPatron]


class AlertaPresupuesto(BaseModel):
    model_config = ConfigDict(extra="forbid")

    nivel: Literal["aviso", "excedido"]
    alcance: str
    porcentaje: int
    mensaje: str


class DashboardResumenResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mes: str
    presupuesto_mensual: Decimal
    gastado_mes: Decimal
    disponible_real: Decimal
    gasto_semanal: Decimal
    porcentaje_usado: int
    umbral_alerta_pct: int
    alerta_estado: Literal["normal", "aviso_80", "excedido_100"]
    dias_restantes_mes: int
    mensaje_contextual: str
    sparkline_mensual: list[Decimal]
    sparkline_semanal: list[Decimal]
    por_categoria: list[CategoriaProgresoResponse]
    evolucion_diaria: list[DiaEvolucion]
    por_metodo_pago: list[MetodoPagoResumen]
    mapa_calor: list[HeatmapDia]
    gastos_hormiga: GastosHormigaResumen
    alertas: list[AlertaPresupuesto]


class EliminarCuentaRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    confirmacion: Literal["ELIMINAR"]


class ExportacionTotalResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    exportado_en: datetime
    ley_aplicable: str = "Ley 1581 de 2012 (Habeas Data)"
    user_id: UUID
    datos: dict[str, list[dict]]
