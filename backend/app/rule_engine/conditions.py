"""Evaluación PURA de condiciones observacionales (sin base de datos).

El umbral físico no depende de la vulnerabilidad. La vulnerabilidad se usa
separadamente para calcular la prioridad de respuesta de cada zona.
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
    readings: list[ReadingPoint]
    forecasts: list[ForecastPoint] = field(default_factory=list)

    @property
    def threshold_metric(self) -> str:
        return "stage_m" if self.metric == "level_m" else self.metric


def clamp_vulnerability(vulnerability: float | None) -> float:
    return min(max(float(vulnerability or 0.0), 0.0), 1.0)


def zone_vuln_weight(zone: object, default: float) -> float:
    """Usa el peso de la zona o el default global cuando el campo es NULL."""
    value = getattr(zone, "vuln_weight", None)
    return float(default if value is None else value)


def hazard_threshold(base: float, vulnerability: float | None = None, weight: float = 0.25) -> float:
    """Umbral hidráulico físico; la vulnerabilidad no lo modifica."""
    return float(base)


def response_priority(
    vulnerability: float | None, weight: float = 0.25, base: float = 1.0
) -> float:
    """Prioridad operativa creciente con la vulnerabilidad, sin alterar H o Q."""
    return float(base) * (1 + float(weight) * clamp_vulnerability(vulnerability))


def effective_threshold(base: float, vulnerability: float | None, weight: float) -> float:
    """Alias compatible: ya no representa una ponderación de vulnerabilidad."""
    return hazard_threshold(base, vulnerability, weight)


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
    if leaf.get("station_type", st.type) != st.type:
        return False
    required_metric = leaf.get("metric", st.metric)
    required_channel = "stage_m" if required_metric == "level_m" else required_metric
    if required_channel != st.threshold_metric:
        return False
    if "value_ref" in leaf:
        base = st.thresholds.get(leaf["value_ref"])
        if base is None:
            return False
        threshold = hazard_threshold(base, vuln, weight)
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
    """Histéresis sobre el umbral físico, nunca sobre una prioridad ponderada."""
    limit = HYSTERESIS_FACTOR * effective
    run = 0
    for v in values_since_alert:
        run = run + 1 if v < limit else 0
        if run >= HYSTERESIS_READINGS:
            return True
    return False
