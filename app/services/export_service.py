"""Generacion segura de reportes Excel (.xlsx) con prevencion contra inyeccion de formulas."""

from __future__ import annotations

from decimal import Decimal
from io import BytesIO
import re
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

from app.schemas.dashboard import DashboardResumenResponse


_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def sanitize_excel_cell(value: Any) -> Any:
    """Neutraliza inyeccion de formulas Excel anteponiendo apostrofo a prefijos peligrosos."""
    if value is None or isinstance(value, (int, float, Decimal)):
        return value
    text = _CONTROL_CHARS_RE.sub("", str(value))
    stripped = text.lstrip(" \t\r\n")
    if text.startswith(_FORMULA_PREFIXES) or stripped.startswith(_FORMULA_PREFIXES):
        return f"'{text}"
    return text


def build_korafin_workbook(
    *,
    summary: DashboardResumenResponse,
    expenses: list[dict[str, Any]],
    category_names: dict[str, str],
) -> bytes:
    """Construye libro .xlsx de 3 hojas: Resumen, Detalle de items y Categorias."""
    wb = Workbook()

    header_fill = PatternFill(start_color="1E1B4B", end_color="1E1B4B", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True)
    cop_fmt = "$#,##0"

    # --- Hoja 1: Resumen ---
    ws_resumen = wb.active
    ws_resumen.title = "Resumen"
    ws_resumen.append(["Indicador", "Valor"])
    for cell in ws_resumen[1]:
        cell.fill = header_fill
        cell.font = header_font

    resumen_rows = [
        ("Mes analizado", sanitize_excel_cell(summary.mes)),
        ("Moneda", "COP"),
        ("Presupuesto mensual", float(summary.presupuesto_mensual)),
        ("Gastado en el mes", float(summary.gastado_mes)),
        ("Disponible real", float(summary.disponible_real)),
        ("Porcentaje usado (%)", summary.porcentaje_usado),
        ("Gasto ultimos 7 dias", float(summary.gasto_semanal)),
        ("Gastos hormiga del mes", float(summary.gastos_hormiga.total_mes)),
        ("Proyeccion anual hormiga", float(summary.gastos_hormiga.proyeccion_anual)),
    ]
    for label, val in resumen_rows:
        ws_resumen.append([sanitize_excel_cell(label), sanitize_excel_cell(val)])
    for row_idx in (4, 5, 6, 8, 9, 10):
        ws_resumen.cell(row=row_idx, column=2).number_format = cop_fmt

    ws_resumen.append([])
    ws_resumen.append(["Metodo de pago", "Total COP", "Movimientos"])
    for cell in ws_resumen[ws_resumen.max_row]:
        cell.fill = header_fill
        cell.font = header_font
    for mp in summary.por_metodo_pago:
        ws_resumen.append([sanitize_excel_cell(mp.etiqueta), float(mp.total), mp.cantidad])
        ws_resumen.cell(row=ws_resumen.max_row, column=2).number_format = cop_fmt

    # --- Hoja 2: Detalle de items ---
    ws_items = wb.create_sheet(title="Detalle de items")
    ws_items.append(
        [
            "Fecha",
            "Comercio",
            "Categoria",
            "Metodo pago",
            "Fuente",
            "Producto",
            "Cantidad",
            "Unidad",
            "Precio unitario COP",
            "Subtotal COP",
        ]
    )
    for cell in ws_items[1]:
        cell.fill = header_fill
        cell.font = header_font

    for exp in expenses:
        cat_name = category_names.get(str(exp.get("categoria_id") or ""), "Sin categoria")
        fecha_str = str(exp.get("fecha") or "")[:19].replace("T", " ")
        comercio = sanitize_excel_cell(exp.get("comercio") or "")
        metodo = sanitize_excel_cell(exp.get("metodo_pago") or "")
        fuente = sanitize_excel_cell(exp.get("fuente") or "")
        items = exp.get("items") or []

        if not items:
            monto = float(Decimal(str(exp.get("monto_total") or 0)))
            ws_items.append(
                [
                    sanitize_excel_cell(fecha_str),
                    comercio,
                    sanitize_excel_cell(cat_name),
                    metodo,
                    fuente,
                    sanitize_excel_cell(exp.get("descripcion") or "Gasto general"),
                    1.0,
                    "und",
                    monto,
                    monto,
                ]
            )
            r = ws_items.max_row
            ws_items.cell(row=r, column=9).number_format = cop_fmt
            ws_items.cell(row=r, column=10).number_format = cop_fmt
        else:
            for it in items:
                it_cat = category_names.get(str(it.get("categoria_id") or ""), cat_name)
                p_unit = float(Decimal(str(it.get("precio_unitario") or 0)))
                sub = float(Decimal(str(it.get("subtotal") or 0)))
                ws_items.append(
                    [
                        sanitize_excel_cell(fecha_str),
                        comercio,
                        sanitize_excel_cell(it_cat),
                        metodo,
                        fuente,
                        sanitize_excel_cell(it.get("nombre_producto") or ""),
                        float(Decimal(str(it.get("cantidad") or 1))),
                        sanitize_excel_cell(it.get("unidad") or "und"),
                        p_unit,
                        sub,
                    ]
                )
                r = ws_items.max_row
                ws_items.cell(row=r, column=9).number_format = cop_fmt
                ws_items.cell(row=r, column=10).number_format = cop_fmt

    # --- Hoja 3: Categorias ---
    ws_cats = wb.create_sheet(title="Categorias")
    ws_cats.append(["Categoria", "Presupuesto mensual COP", "Gastado mes COP", "% usado", "Estado"])
    for cell in ws_cats[1]:
        cell.fill = header_fill
        cell.font = header_font

    for cat in summary.por_categoria:
        ws_cats.append(
            [
                sanitize_excel_cell(cat.nombre),
                float(cat.presupuesto_mensual),
                float(cat.gastado_mes),
                cat.porcentaje_usado,
                sanitize_excel_cell(cat.alerta_estado),
            ]
        )
        r = ws_cats.max_row
        ws_cats.cell(row=r, column=2).number_format = cop_fmt
        ws_cats.cell(row=r, column=3).number_format = cop_fmt

    for sheet in (ws_resumen, ws_items, ws_cats):
        for col in sheet.columns:
            max_len = max((len(str(c.value or "")) for c in col), default=10)
            sheet.column_dimensions[col[0].column_letter].width = min(40, max(12, max_len + 3))

    out = BytesIO()
    wb.save(out)
    return out.getvalue()
