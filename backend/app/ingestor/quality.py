"""Control de calidad de lecturas. Una lectura `bad` se guarda pero nunca dispara reglas."""
import math
from datetime import datetime, timedelta

# Rangos físicamente plausibles por métrica (ajustables por la comunidad)
RANGES: dict[str, tuple[float, float]] = {
    "level_m": (0.0, 40.0),
    "precip_mm_h": (0.0, 300.0),
}
FUTURE_TOLERANCE = timedelta(minutes=5)
MAX_AGE = timedelta(days=7)


def classify(metric: str, value: float, ts: datetime, now: datetime) -> str:
    """Devuelve 'ok', 'suspect' o 'bad'."""
    if not math.isfinite(value):
        return "bad"
    lo, hi = RANGES.get(metric, (-math.inf, math.inf))
    if not lo <= value <= hi:
        return "bad"
    if ts > now + FUTURE_TOLERANCE or ts < now - MAX_AGE:
        return "suspect"
    return "ok"
