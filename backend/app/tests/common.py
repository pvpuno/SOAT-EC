"""Constantes y ayudantes compartidos por los tests con base de datos."""
from datetime import UTC, datetime, timedelta
from pathlib import Path

from app.ingestor.inamhi import MockInamhiClient, RawForecast, RawReading
from app.moderation import approve_alert
from app.pipeline import run_cycle

ROOT = Path(__file__).parents[2]
NOW = datetime(2026, 12, 18, 14, 0, tzinfo=UTC)
LEAF = {"station_type": "hidro", "metric": "level_m", "op": ">=", "value_ref": "threshold_alert",
        "window": {"n": 3, "min_consecutive": 3}}
ACTION = {"event": "Flood", "severity": "severe", "urgency": "Immediate",
          "target_zones": {"mode": "intersect_buffer", "buffer_m": 3000,
                           "filter": {"vulnerability": {"op": ">=", "value": 0.5}}},
          "channels": ["push"], "message_template": "flood_es_v1", "ttl_hours": 12}


def readings(values, end=NOW, code="H1"):
    n = len(values)
    return [RawReading(code, end - timedelta(minutes=15 * (n - 1 - i)), v, "m")
            for i, v in enumerate(values)]


def cycle(s, values, now=NOW, forecasts: list[RawForecast] | tuple = ()):
    c = MockInamhiClient()
    c.readings["H1"] = readings(values, now)
    c.forecasts["H1"] = list(forecasts)
    return run_cycle(s, c, now)


def approve_quorum(s, alert, now=NOW, names=("mod-a", "mod-b", "mod-c")):
    """Aprueba con tantas personas distintas como exija la alerta."""
    for n in names[: alert.approvals_required]:
        approve_alert(s, alert.id, n, now)
