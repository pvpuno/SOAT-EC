"""Probabilidad de excedencia de los miembros probabilísticos GEOGLOWS."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class EnsembleAssessment:
    probability: float | None
    valid_count: int
    exceedance_count: int
    quality: str
    deterministic_excluded: int = 0


def _deterministic_key(key: str) -> bool:
    normalized = key.lower()
    return (
        normalized in {"high_res", "deterministic", "ensemble_52"}
        or "high_res" in normalized
        or "deterministic" in normalized
    )


def _number(value: Any) -> float | None:
    if isinstance(value, dict):
        if value.get("quality") not in (None, "valid"):
            return None
        value = value.get("value")
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, str) and value.strip().upper() in {"", "NA", "NULL"}:
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def _at_index(value: Any, index: int) -> Any:
    return value[index] if isinstance(value, (list, tuple)) and index < len(value) else value


def _members_at_time(forecastensembles: Any, time_index: int) -> tuple[list[Any], int, str | None]:
    if isinstance(forecastensembles, dict):
        quality = forecastensembles.get("quality")
        if quality == "api_error" or forecastensembles.get("error"):
            return [], 0, "api_error"
        if quality == "incomplete_ensemble":
            return [], 0, "incomplete_ensemble"
        if "members" in forecastensembles:
            members = forecastensembles["members"]
            if isinstance(members, dict):
                values, excluded = [], 0
                for key, value in members.items():
                    if _deterministic_key(key):
                        excluded += 1
                        continue
                    values.append(_at_index(value, time_index))
                return values, excluded, None
            if isinstance(members, list):
                forecastensembles = members
        else:
            values, excluded = [], 0
            qualities = forecastensembles.get("qualities") or {}
            for key, column in forecastensembles.items():
                if not re.fullmatch(r"ensemble_\d+", key) and key not in {"high_res", "deterministic"}:
                    continue
                if _deterministic_key(key):
                    excluded += 1
                    continue
                value = _at_index(column, time_index)
                member_quality = qualities.get(key)
                if isinstance(member_quality, list):
                    value = {
                        "value": value,
                        "quality": member_quality[time_index]
                        if time_index < len(member_quality) else "missing",
                    }
                values.append(value)
            if "datetime" in forecastensembles and not isinstance(forecastensembles["datetime"], list):
                return [], excluded, "api_error"
            if values:
                return values, excluded, None

    if not isinstance(forecastensembles, (list, tuple)):
        return [], 0, "api_error"
    values, excluded = [], 0
    for index, item in enumerate(forecastensembles):
        if isinstance(item, dict):
            identity = str(item.get("member") or item.get("name") or item.get("key") or "")
            if (
                item.get("deterministic") or item.get("high_res") or item.get("is_deterministic")
                or _deterministic_key(identity)
            ):
                excluded += 1
                continue
            if item.get("quality") == "api_error" or item.get("error"):
                return [], excluded, "api_error"
            values.append({
                "value": _at_index(item.get("value", item.get("discharge")), time_index),
                "quality": item.get("quality", "valid"),
            })
        elif isinstance(item, (list, tuple)):
            values.append(_at_index(item, time_index))
        else:
            if index == 51:
                excluded += 1
                continue
            values.append(item)
    return values, excluded, None


def assess_ensemble(
    forecastensembles: Any,
    threshold_m3s: Any,
    min_valid_members: int = 41,
    *,
    time_index: int = 0,
) -> EnsembleAssessment:
    """Calcula P(Q > umbral), sin convertir faltantes en caudal cero.

    Con menos de `min_valid_members` valores finitos (41 de 51 por defecto),
    devuelve probabilidad NULL y calidad `incomplete_ensemble`. Con miembros
    suficientes pero algunos faltantes, calcula la proporción y marca `degraded`.
    """
    if min_valid_members < 0:
        raise ValueError("min_valid_members no puede ser negativo")
    threshold = _number(threshold_m3s)
    if threshold is None:
        return EnsembleAssessment(None, 0, 0, "api_error")
    raw_values, excluded, error = _members_at_time(forecastensembles, time_index)
    if error:
        return EnsembleAssessment(None, 0, 0, error, excluded)
    valid = [value for raw in raw_values if (value := _number(raw)) is not None]
    valid_count = len(valid)
    exceedances = sum(value > threshold for value in valid)
    if valid_count == 0 or valid_count < min_valid_members:
        return EnsembleAssessment(
            None, valid_count, exceedances, "incomplete_ensemble", excluded
        )
    quality = "valid" if valid_count == len(raw_values) else "degraded"
    return EnsembleAssessment(exceedances / valid_count, valid_count, exceedances, quality, excluded)


def exceedance_probability(
    forecastensembles: Any,
    threshold_m3s: Any,
    min_valid_members: int = 41,
    *,
    time_index: int = 0,
) -> float | None:
    """Devuelve NULL si hay menos del 80% de miembros válidos (41 de 51)."""
    return assess_ensemble(
        forecastensembles, threshold_m3s, min_valid_members, time_index=time_index
    ).probability
