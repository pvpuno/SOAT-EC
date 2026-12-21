"""Comparaciones tipadas para los canales observacional y predictivo."""
from __future__ import annotations

from dataclasses import dataclass

from app.rule_engine.rules import OPS

OBSERVATIONAL = "observational"
PREDICTIVE = "predictive"
METRIC_CHANNELS = {
    "level_m": OBSERVATIONAL,
    "stage_m": OBSERVATIONAL,
    "discharge_m3s": PREDICTIVE,
}


@dataclass(frozen=True)
class ThresholdValue:
    metric: str
    value: float


def channel_for_metric(metric: str) -> str:
    return METRIC_CHANNELS.get(metric, "unknown")


def compare_threshold(
    reading: ThresholdValue, threshold: ThresholdValue, op: str = ">="
) -> bool:
    """Solo compara magnitudes del mismo canal y de la misma unidad física."""
    if reading.metric != threshold.metric:
        return False
    if channel_for_metric(reading.metric) == "unknown":
        return False
    return OPS[op](reading.value, threshold.value)


def compare_observational_stage(
    stage_m: float, hazard_threshold_m: float, op: str = ">="
) -> bool:
    return compare_threshold(
        ThresholdValue("stage_m", stage_m), ThresholdValue("stage_m", hazard_threshold_m), op
    )


def compare_predictive_discharge(
    discharge_m3s: float, hazard_threshold_m3s: float, op: str = ">="
) -> bool:
    return compare_threshold(
        ThresholdValue("discharge_m3s", discharge_m3s),
        ThresholdValue("discharge_m3s", hazard_threshold_m3s),
        op,
    )
