"""Identificadores CAP únicos: SOAT-EC-YYYYMMDD-NNNN (secuencia diaria, hora de Guayaquil)."""
from datetime import date, datetime
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.orm import Session

LOCAL_TZ = ZoneInfo("America/Guayaquil")
_Q = text("""
INSERT INTO cap_counters (day, n) VALUES (:day, 1)
ON CONFLICT (day) DO UPDATE SET n = cap_counters.n + 1 RETURNING n
""")


def next_cap_identifier(session: Session, now: datetime) -> str:
    day: date = now.astimezone(LOCAL_TZ).date()
    n = session.execute(_Q, {"day": day}).scalar_one()
    return f"SOAT-EC-{day:%Y%m%d}-{n:04d}"
