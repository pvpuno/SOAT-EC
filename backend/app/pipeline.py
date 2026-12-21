"""Un ciclo completo: sondear fuentes -> evaluar reglas con datos nuevos."""
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db.models import Alert, ForecastEvaluation
from app.db.partitions import ensure_monthly_partitions
from app.ingestor.inamhi import InamhiClient
from app.ingestor.scheduler import PollSummary, poll_all
from app.rule_engine.evaluator import run_rules_for_station
from app.watchdog import report_stale_stations


@dataclass
class CycleSummary:
    poll: PollSummary
    alerts: list[Alert] = field(default_factory=list)
    forecast_evaluations: list[ForecastEvaluation] = field(default_factory=list)


def run_cycle(
    session: Session,
    client: InamhiClient,
    now: datetime | None = None,
    settings: Settings | None = None,
    geoglows_client=None,
) -> CycleSummary:
    now = now or datetime.now(UTC)
    settings = settings or get_settings()
    poll = poll_all(session, client, now)
    out = CycleSummary(poll)
    for code in poll.touched:
        out.alerts += run_rules_for_station(session, code, now, settings)
    if geoglows_client is not None and settings.enable_geoglows_predictive_channel:
        from app.hydrology.predictive import run_predictive_channel

        predictive = run_predictive_channel(session, geoglows_client, now, settings)
        out.alerts += predictive.alerts
        out.forecast_evaluations += predictive.evaluations
    report_stale_stations(session, now, settings)
    if settings.partition_management:
        ensure_monthly_partitions(session, now)
    return out
