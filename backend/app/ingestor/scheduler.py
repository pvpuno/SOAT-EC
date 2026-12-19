"""Ciclo de sondeo. Un fallo en una estación no detiene al resto."""
import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Station
from app.ingestor.inamhi import InamhiClient, InamhiError
from app.ingestor.store import store_forecasts, store_readings

log = logging.getLogger(__name__)
INITIAL_LOOKBACK = timedelta(hours=6)


@dataclass
class PollSummary:
    stations: int = 0
    readings_inserted: int = 0
    forecasts: int = 0
    failed: list[str] = field(default_factory=list)
    touched: list[str] = field(default_factory=list)  # estaciones con lecturas nuevas


def poll_all(session: Session, client: InamhiClient, now: datetime) -> PollSummary:
    out = PollSummary()
    stations = session.scalars(select(Station).where(Station.source == "inamhi")).all()
    for st in stations:
        out.stations += 1
        try:
            since = st.last_reading_at or now - INITIAL_LOOKBACK
            res = store_readings(
                session, st.id, st.metric, client.fetch_readings(st.code, since),
                source="inamhi", now=now,
            )
            out.forecasts += store_forecasts(
                session, st.id, client.fetch_forecast(st.code), source="inamhi", now=now
            )
            session.commit()
            out.readings_inserted += res.inserted
            if res.inserted:
                out.touched.append(st.code)
        except InamhiError as exc:
            session.rollback()
            out.failed.append(st.code)
            log.error("INAMHI %s: %s", st.code, exc)
    return out
