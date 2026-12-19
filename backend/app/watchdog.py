"""Watchdog de estaciones obsoletas (SPEC §7.5).

Una estación se considera obsoleta si no reportó en más de `stale_after_min` (3 × periodo nominal)
o nunca reportó. Cada estación obsoleta se reporta en `audit_log` a lo sumo una vez por 24 h
(avisar a operadores por push/SMS queda para los canales de la Fase C). Las lecturas stale ya no
disparan reglas: el evaluador las ignora desde `load_station`.
"""
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db.models import AuditLog, Station


def report_stale_stations(session: Session, now: datetime,
                          settings: Settings | None = None) -> list[str]:
    """Reporta estaciones obsoletas nuevas en `audit_log`; devuelve sus códigos."""
    settings = settings or get_settings()
    since = now - timedelta(minutes=settings.stale_after_min)
    stale = session.scalars(
        select(Station).where((Station.last_reading_at.is_(None))
                              | (Station.last_reading_at < since))).all()
    recent = set(session.scalars(
        select(AuditLog.entity_id).where(AuditLog.action == "station_stale",
                                         AuditLog.ts > now - timedelta(hours=24))))
    reported: list[str] = []
    for st in stale:
        if st.code in recent:
            continue
        session.add(AuditLog(actor="system:watchdog", role="system", action="station_stale",
                             entity="station", entity_id=st.code, ts=now,
                             after={"last_reading_at": st.last_reading_at.isoformat()
                                    if st.last_reading_at else None}))
        reported.append(st.code)
    if reported:
        session.commit()
    return reported
