"""Persistencia idempotente de lecturas y pronósticos."""
import json
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.db.models import Forecast, Reading
from app.ingestor.inamhi import RawForecast, RawReading
from app.ingestor.quality import classify


@dataclass
class StoreResult:
    received: int = 0
    inserted: int = 0  # las repetidas (mismo station/ts/source) se ignoran
    bad: int = 0
    suspect: int = 0


def store_readings(
    session: Session, station_id: UUID, metric: str, raws: list[RawReading],
    *, source: str, now: datetime,
) -> StoreResult:
    res = StoreResult(received=len(raws))
    rows = []
    for r in raws:
        q = classify(metric, r.value, r.ts, now)
        res.bad += q == "bad"
        res.suspect += q == "suspect"
        rows.append({
            "station_id": station_id, "ts": r.ts, "value": r.value, "unit": r.unit,
            "source": source, "quality": q, "raw": json.loads(json.dumps(r.raw, default=str)),
        })
    if not rows:
        return res
    stmt = (
        insert(Reading).values(rows)
        .on_conflict_do_nothing(index_elements=["station_id", "ts", "source"])
        .returning(Reading.id)
    )
    res.inserted = len(session.execute(stmt).all())
    ok_ts = [r["ts"] for r in rows if r["quality"] == "ok"]
    if ok_ts:
        session.execute(
            text("UPDATE stations SET last_reading_at = GREATEST("
                 "COALESCE(last_reading_at, '-infinity'), :ts) WHERE id = :id"),
            {"ts": max(ok_ts), "id": station_id},
        )
    return res


def store_forecasts(
    session: Session, station_id: UUID, raws: list[RawForecast], *, source: str, now: datetime
) -> int:
    if not raws:
        return 0
    rows = [{
        "station_id": station_id, "source": source, "issued_at": now,
        "valid_from": f.valid_from, "valid_to": f.valid_to, "precip_mm": f.precip_mm,
        "raw": json.loads(json.dumps(f.raw, default=str)),
    } for f in raws]
    stmt = insert(Forecast).values(rows)
    stmt = stmt.on_conflict_do_update(
        index_elements=["source", "station_id", "valid_from"],
        set_={"valid_to": stmt.excluded.valid_to, "precip_mm": stmt.excluded.precip_mm,
              "issued_at": stmt.excluded.issued_at, "raw": stmt.excluded.raw},
    )
    session.execute(stmt)
    return len(rows)
