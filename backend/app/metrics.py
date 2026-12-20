"""Métricas operativas agregadas en formato Prometheus (text 0.0.4).

Se calculan desde la base de datos en cada scrape (gauges del estado actual), sin PII: solo
conteos de estaciones, estaciones obsoletas (SPEC §7.5) y alertas por estado. No se agrega una
librería: el formato de exposición es directo y estas métricas son las únicas que se publican.
"""
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import Alert, Station

CONTENT_TYPE = "text/plain; version=0.0.4; charset=utf-8"


def _escape(label: str) -> str:
    return label.replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')


def render_metrics(session: Session, now: datetime, settings: Settings) -> str:
    since = now - timedelta(minutes=settings.stale_after_min)
    stations_total = session.scalar(select(func.count(Station.id))) or 0
    stale_total = session.scalar(
        select(func.count(Station.id)).where((Station.last_reading_at.is_(None))
                                             | (Station.last_reading_at < since))) or 0
    by_status = session.execute(
        select(Alert.status, func.count(Alert.id)).group_by(Alert.status)).all()
    lines = [
        "# HELP stations_total Estaciones registradas.",
        "# TYPE stations_total gauge",
        f"stations_total {stations_total}",
        "# HELP stations_stale_total Estaciones sin lectura reciente (SPEC §7.5).",
        "# TYPE stations_stale_total gauge",
        f"stations_stale_total {stale_total}",
        "# HELP alerts_by_status Alertas actuales por estado.",
        "# TYPE alerts_by_status gauge",
    ]
    lines += [f'alerts_by_status{{status="{_escape(st)}"}} {n}' for st, n in sorted(by_status)]
    return "\n".join(lines) + "\n"
