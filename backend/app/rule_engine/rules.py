"""Validación de reglas (condition/action). Se ejecuta al crear o editar una regla."""
import operator
from typing import Any

from app.cap.severity_map import DB_TO_CAP

OPS = {">=": operator.ge, ">": operator.gt, "<=": operator.le, "<": operator.lt,
       "==": operator.eq}
THRESHOLD_REFS = {"threshold_warn", "threshold_alert", "threshold_crit"}
EVENTS = {"Flood", "FlashFlood", "Landslide", "Tsunami", "Storm", "Other"}
URGENCIES = {"Immediate", "Expected", "Future", "Past", "Unknown"}
RESPONSE_TYPES = {"Shelter", "Evacuate", "Prepare", "Execute", "Avoid", "Monitor", "Assess",
                  "AllClear", "None"}
CERTAINTIES = {"Observed", "Likely", "Possible", "Unlikely", "Unknown"}
# Cell Broadcast queda fuera en modo comunitario (docs/MODO_COMUNITARIO.md)
CHANNELS = {"push", "telegram", "sms", "siren"}
MAX_BUFFER_M = 50_000
MAX_DEPTH = 5


class RuleError(ValueError):
    pass


def _check_cmp(spec: Any, where: str) -> None:
    if not isinstance(spec, dict) or spec.get("op") not in OPS:
        raise RuleError(f"{where}: 'op' debe ser uno de {sorted(OPS)}")
    if not isinstance(spec.get("value"), (int, float)):
        raise RuleError(f"{where}: 'value' numérico requerido")


def validate_condition(cond: Any, depth: int = 0) -> None:
    if depth > MAX_DEPTH:
        raise RuleError("condición demasiado anidada")
    if not isinstance(cond, dict) or not cond:
        raise RuleError("la condición debe ser un objeto no vacío")
    for key in ("all", "any"):
        if key in cond:
            items = cond[key]
            if not isinstance(items, list) or not items:
                raise RuleError(f"'{key}' requiere una lista no vacía")
            for sub in items:
                validate_condition(sub, depth + 1)
            return
    if "not" in cond:
        validate_condition(cond["not"], depth + 1)
        return
    if "forecast_precip_mm" in cond:
        _check_cmp(cond["forecast_precip_mm"], "forecast_precip_mm")
        hours = cond.get("within_hours")
        if not isinstance(hours, (int, float)) or not 0 < hours <= 72:
            raise RuleError("'within_hours' debe estar entre 0 y 72")
        return
    if cond.get("op") not in OPS:
        raise RuleError(f"'op' debe ser uno de {sorted(OPS)}")
    has_ref, has_val = "value_ref" in cond, "value" in cond
    if has_ref == has_val:
        raise RuleError("usa exactamente uno: 'value_ref' o 'value'")
    if has_ref and cond["value_ref"] not in THRESHOLD_REFS:
        raise RuleError(f"'value_ref' debe ser uno de {sorted(THRESHOLD_REFS)}")
    if has_val and not isinstance(cond["value"], (int, float)):
        raise RuleError("'value' debe ser numérico")
    win = cond.get("window")
    if win is not None:
        n, m = win.get("n"), win.get("min_consecutive")
        if not (isinstance(n, int) and isinstance(m, int) and 1 <= m <= n <= 50):
            raise RuleError("'window' requiere enteros 1 <= min_consecutive <= n <= 50")


def validate_action(action: Any) -> None:
    if not isinstance(action, dict):
        raise RuleError("la acción debe ser un objeto")
    if action.get("event") not in EVENTS:
        raise RuleError(f"'event' debe ser uno de {sorted(EVENTS)}")
    if action.get("severity") not in DB_TO_CAP:
        raise RuleError(f"'severity' debe ser uno de {sorted(DB_TO_CAP)}")
    if action.get("urgency") not in URGENCIES:
        raise RuleError(f"'urgency' debe ser uno de {sorted(URGENCIES)}")
    if action.get("certainty", "Likely") not in CERTAINTIES:
        raise RuleError(f"'certainty' debe ser uno de {sorted(CERTAINTIES)}")
    if action.get("response_type", "Prepare") not in RESPONSE_TYPES:
        raise RuleError(f"'response_type' debe ser uno de {sorted(RESPONSE_TYPES)}")
    channels = action.get("channels")
    if not isinstance(channels, list) or not channels:
        raise RuleError("'channels' requiere una lista no vacía")
    bad = set(channels) - CHANNELS
    if bad:
        raise RuleError(f"canales no permitidos en modo comunitario: {sorted(bad)}")
    tz = action.get("target_zones")
    if not isinstance(tz, dict) or tz.get("mode") != "intersect_buffer":
        raise RuleError("'target_zones.mode' debe ser 'intersect_buffer'")
    buf = tz.get("buffer_m")
    if not isinstance(buf, (int, float)) or not 0 < buf <= MAX_BUFFER_M:
        raise RuleError(f"'buffer_m' debe estar entre 0 y {MAX_BUFFER_M} (metros, no km)")
    vf = tz.get("filter", {}).get("vulnerability")
    if vf is not None:
        _check_cmp(vf, "filter.vulnerability")
    ttl = action.get("ttl_hours", 12)
    if not isinstance(ttl, (int, float)) or not 0 < ttl <= 72:
        raise RuleError("'ttl_hours' debe estar entre 0 y 72")


def validate_rule(condition: Any, action: Any, auto_approve: bool = False) -> None:
    if auto_approve:
        raise RuleError("auto_approve no está permitido en reglas comunitarias")
    validate_condition(condition)
    validate_action(action)
