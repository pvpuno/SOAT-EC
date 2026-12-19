"""Deduplicación: no repetir alertas vigentes ni dentro del periodo de enfriamiento."""
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session

LIVE = ("pending", "approved", "sending", "sent", "partial")

_BLOCKED = text("""
SELECT DISTINCT az.zone_id
FROM alerts a JOIN alert_zones az ON az.alert_id = a.id
WHERE a.rule_id = :rule_id
  AND az.zone_id = ANY(CAST(:zones AS uuid[]))
  AND (
        (a.status = ANY(CAST(:live AS text[])) AND (a.expires_at IS NULL OR a.expires_at > :now))
        OR a.created_at > :cooldown_since   -- incluye rechazadas: no insistir tras un 'no'
      )
""")

_LAST = text("""
SELECT max(a.created_at)
FROM alerts a JOIN alert_zones az ON az.alert_id = a.id
WHERE a.rule_id = :rule_id AND az.zone_id = :zone_id
""")


def blocked_zone_ids(
    session: Session, rule_id: UUID, zone_ids: list[UUID], cooldown_min: int, now: datetime
) -> set[UUID]:
    if not zone_ids:
        return set()
    rows = session.execute(_BLOCKED, {
        "rule_id": rule_id, "zones": [str(z) for z in zone_ids], "live": list(LIVE),
        "now": now, "cooldown_since": now - timedelta(minutes=cooldown_min),
    })
    return {r.zone_id for r in rows}


def last_alert_at(session: Session, rule_id: UUID, zone_id: UUID) -> datetime | None:
    return session.execute(_LAST, {"rule_id": rule_id, "zone_id": zone_id}).scalar()
