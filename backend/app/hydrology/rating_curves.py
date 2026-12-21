"""Inversión estrictamente acotada de curvas nivel--caudal.

No se carga ninguna curva inicial: las curvas INAMHI requieren validación de
vigencia, rango, datum y correspondencia estación--tramo antes de usarse.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any


@dataclass(frozen=True)
class ConversionResult:
    stage_m: float | None
    status: str
    method_used: str | None
    uncertainty_available: bool


def _get(curve: Any, name: str, default: Any = None) -> Any:
    if isinstance(curve, dict):
        return curve.get(name, default)
    return getattr(curve, name, default)


def _number(value: Any) -> float | None:
    if value is None:
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def _as_date(value: Any) -> date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return datetime.fromisoformat(str(value)).date()
    except ValueError:
        return None


def _formula(curve: Any) -> str:
    raw = str(_get(curve, "formula_type", "power_offset")).lower().replace(" ", "")
    if "linear" in raw:
        return "linear"
    if "h0" in raw or "minus" in raw or "h-" in raw:
        return "power_h0"
    return "power_offset"


def _coefficients(curve: Any, formula: str) -> tuple[float, float, float] | None:
    a = _number(_get(curve, "coefficient_a"))
    b = _number(_get(curve, "coefficient_b"))
    offset = _number(_get(curve, "stage_offset")) or 0.0
    if a is None or b is None or a == 0 or b == 0:
        return None
    if formula != "linear" and (a <= 0 or b <= 0):
        return None
    return a, b, offset


def _forward_stage_to_discharge(
    stage: float, coefficients: tuple[float, float, float], formula: str
) -> float | None:
    a, b, offset = coefficients
    if formula == "linear":
        value = a * (stage + offset) + b
    else:
        base = stage + offset if formula == "power_offset" else stage - offset
        if base < 0:
            return None
        try:
            value = a * base**b
        except (ValueError, OverflowError, ZeroDivisionError):
            return None
    return value if math.isfinite(value) else None


def invert_discharge_to_stage(
    curve: Any, q_m3s: Any, *, at_date: date | datetime | None = None
) -> ConversionResult:
    """Convierte Q a H sin extrapolar ni sustituir por un extremo.

    `power_offset` representa Q=a(H+c)^b; `power_h0`, Q=a(H-h0)^b;
    `linear` representa Q=a(H+c)+b. Se exige un rango inferior y superior,
    ya sea en caudal o derivable del rango de nivel.
    """
    if curve is None or not curve:
        return ConversionResult(None, "curve_not_found", None, False)
    today = _as_date(at_date) or date.today()
    valid_to = _as_date(_get(curve, "valid_to"))
    valid_from = _as_date(_get(curve, "valid_from"))
    metadata = _get(curve, "uncertainty_metadata") or {}
    uncertainty = bool(metadata) or bool(_get(curve, "uncertainty_available", False))
    method = "rating_curve_inverse"
    if valid_to is not None and valid_to < today:
        return ConversionResult(None, "curve_expired", method, uncertainty)
    if valid_from is not None and valid_from > today:
        return ConversionResult(None, "curve_not_found", method, uncertainty)

    q = _number(q_m3s)
    formula = _formula(curve)
    coefficients = _coefficients(curve, formula)
    if q is None:
        return ConversionResult(None, "out_of_range", method, uncertainty)
    if q < 0 or coefficients is None:
        return ConversionResult(None, "out_of_range", method, uncertainty)

    q_min = _number(_get(curve, "discharge_min_m3s"))
    q_max = _number(_get(curve, "discharge_max_m3s"))
    h_min = _number(_get(curve, "stage_min_m"))
    h_max = _number(_get(curve, "stage_max_m"))
    if q_min is None and h_min is not None:
        q_min = _forward_stage_to_discharge(h_min, coefficients, formula)
    if q_max is None and h_max is not None:
        q_max = _forward_stage_to_discharge(h_max, coefficients, formula)
    if q_min is None or q_max is None or q_min > q_max:
        return ConversionResult(None, "out_of_range", method, uncertainty)
    if q < q_min or q > q_max:
        return ConversionResult(None, "out_of_range", method, uncertainty)

    a, b, offset = coefficients
    try:
        if formula == "linear":
            stage = (q - b) / a - offset
        else:
            base = q / a
            if base < 0:
                return ConversionResult(None, "out_of_range", method, uncertainty)
            stage = base ** (1 / b) + (offset if formula == "power_h0" else -offset)
    except (ValueError, OverflowError, ZeroDivisionError):
        return ConversionResult(None, "out_of_range", method, uncertainty)
    if not math.isfinite(stage):
        return ConversionResult(None, "out_of_range", method, uncertainty)
    if (h_min is not None and stage < h_min) or (h_max is not None and stage > h_max):
        return ConversionResult(None, "out_of_range", method, uncertainty)
    return ConversionResult(stage, "valid", method, uncertainty)
