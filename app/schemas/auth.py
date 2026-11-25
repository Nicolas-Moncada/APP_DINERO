"""Esquemas Pydantic v2 para autenticacion, perfil y consentimiento Habeas Data."""

from __future__ import annotations

from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class PublicAuthConfigResponse(BaseModel):
    """Configuracion publica segura para inicializar Supabase JS PKCE en el cliente."""

    model_config = ConfigDict(extra="forbid")

    app_name: str
    demo_mode: bool
    supabase_url: str
    supabase_anon_key: str
    inactivity_timeout_minutes: int
    registration_mode: Literal["open", "allowlist"]


class CategoriaSummary(BaseModel):
    """Resumen de categoria perteneciente exclusivamente al usuario autenticado."""

    model_config = ConfigDict(extra="ignore")

    id: UUID
    nombre: str
    slug: str
    color_hex: str
    icono: str
    presupuesto_mensual: Decimal = Decimal("0.00")


class AuthProfileResponse(BaseModel):
    """Perfil y categorias iniciales del usuario autenticado."""

    model_config = ConfigDict(extra="forbid")

    user_id: UUID
    email: str | None = None
    nombre_completo: str
    moneda: str = "COP"
    zona_horaria: str = "America/Bogota"
    presupuesto_mensual: Decimal = Decimal("0.00")
    umbral_alerta_pct: int = 80
    umbral_hormiga_monto: Decimal = Decimal("15000.00")
    umbral_hormiga_frecuencia: int = 3
    modo_privado_auto: bool = True
    tema_preferido: Literal["claro", "oscuro", "auto"] = "auto"
    consentimiento_habeas_data: bool = False
    categorias: list[CategoriaSummary]
    is_demo: bool = False


class ConsentRequest(BaseModel):
    """Registro explicito de consentimiento conforme a la Ley 1581 de 2012."""

    model_config = ConfigDict(extra="forbid")

    accepted: Literal[True]
