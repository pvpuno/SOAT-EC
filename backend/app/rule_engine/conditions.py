"""Evaluación PURA de condiciones (sin base de datos): fácil de probar y de razonar.

Umbral efectivo = umbral_base x (1 - peso x vulnerabilidad_de_la_zona). Se calcula por zona.
Los umbrales literales ('value') no se ponderan. Vulnerabilidad nula cuenta como 0.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from app.rule_engine.rules import OPS

HYSTERESIS_FACTOR = 0.9
HYSTERESIS_READINGS = 3


@dataclass(frozen=True)
class ReadingPoint:
    ts: datetime
    value: float


@dataclass(frozen=True)
class ForecastPoint:
    valid_from: datetime
    valid_to: datetime
    precip_mm: float
    source: str = "inamhi"


@dataclass
class StationCtx:
    code: str
    type: str
    metric: str
    thresholds: dict[str, float | None]
    readings: list[ReadingPoint]  # solo calidad 'ok', de más antigua a más reciente
    forecasts: list[ForecastPoint] = field(default_factory=list)


def effective_threshold(base: float, vulnerability: float | None, weight: float) -> float:
    v = min(max(vulnerability or 0.0, 0.0), 1.0)
    return base * (1 - weight * v)


def trailing_run(values: list[float], op: str, threshold: float) -> int:
    run = 0
    for v in reversed(values):
        if not OPS[op](v, threshold):
            break
        run += 1
    return run


def window_satisfied(
    values: list[float], op: str, threshold: float, n: int, min_consecutive: int
) -> bool:
    """Exige >= n lecturas y que las últimas `min_consecutive` cumplan (evita picos aislados)."""
    if len(values) < n:
        return False
    return trailing_run(values[-n:], op, threshold) >= min_consecutive


def _forecast_leaf(leaf: dict, st: StationCtx, now: datetime) -> bool:
    spec = leaf["forecast_precip_mm"]
    end = now + timedelta(hours=leaf["within_hours"])
    src = leaf.get("source")
    total = sum(
        p.precip_mm for p in st.forecasts
        if p.valid_to > now and p.valid_from <= end and (src is None or p.source == src)
    )
    return OPS[spec["op"]](total, spec["value"])


def _station_leaf(leaf: dict, st: StationCtx, vuln: float | None, weight: float) -> bool:
    if leaf.get("station_type", st.type) != st.type or leaf.get("metric", st.metric) != st.metric:
        return False
    if "value_ref" in leaf:
        base = st.thresholds.get(leaf["value_ref"])
        if base is None:
            return False
        threshold = effective_threshold(base, vuln, weight)
    else:
        threshold = float(leaf["value"])
    win = leaf.get("window", {"n": 1, "min_consecutive": 1})
    return window_satisfied(
        [r.value for r in st.readings], leaf["op"], threshold, win["n"], win["min_consecutive"]
    )


def eval_condition(
    cond: dict, st: StationCtx, vuln: float | None, weight: float, now: datetime
) -> bool:
    if "all" in cond:
        return all(eval_condition(c, st, vuln, weight, now) for c in cond["all"])
    if "any" in cond:
        return any(eval_condition(c, st, vuln, weight, now) for c in cond["any"])
    if "not" in cond:
        return not eval_condition(cond["not"], st, vuln, weight, now)
    if "forecast_precip_mm" in cond:
        return _forecast_leaf(cond, st, now)
    return _station_leaf(cond, st, vuln, weight)


def primary_leaf(cond: dict) -> dict | None:
    """Primera condición de estación con umbral de referencia (base de la histéresis)."""
    for key in ("all", "any"):
        if key in cond:
            for sub in cond[key]:
                found = primary_leaf(sub)
                if found:
                    return found
            return None
    if "not" in cond or "forecast_precip_mm" in cond:
        return None
    return cond if "value_ref" in cond else None


def rearmed(values_since_alert: list[float], effective: float) -> bool:
    """Histéresis: tras una alerta, el nivel debe haber bajado de 0.9 x umbral durante 3
    lecturas consecutivas (en cualquier momento desde la última alerta) antes de re-alertar."""
    limit = HYSTERESIS_FACTOR * effective
    run = 0
    for v in values_since_alert:
        run = run + 1 if v < limit else 0
        if run >= HYSTERESIS_READINGS:
            return True
    return False
