"""Canal predictivo GEOGLOWS: evaluación y auditoría, sin activación por defecto."""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db.models import (
    Alert,
    AlertZone,
    ForecastEvaluation,
    Zone,
    ZoneReachMapping,
    ZoneThreshold,
)
from app.hydrology.ensemble import EnsembleAssessment, assess_ensemble
from app.ingestor.geoglows import GeoglowsClient, _parse_dt
from app.ingestor.inamhi import InamhiError
from app.moderation import required_approvals
from app.rule_engine.conditions import response_priority, zone_vuln_weight

log = logging.getLogger(__name__)


@dataclass
class PredictiveChannelResult:
    evaluations: list[ForecastEvaluation] = field(default_factory=list)
    alerts: list[Alert] = field(default_factory=list)


def _get(obj: Any, name: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _as_date(value: Any) -> date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return _parse_dt(value).date()


def mapping_allows_activation(
    mapping: Any,
    data_quality: str = "valid",
    *,
    require_mapping_approved: bool = True,
    allow_low_confidence_trigger: bool = False,
) -> bool:
    """Aplica la autorización hidrológica y de calidad antes de cualquier disparo."""
    if require_mapping_approved and _get(mapping, "validation_status") != "approved":
        return False
    if not _get(mapping, "activation_allowed", False):
        return False
    confidence = _get(mapping, "confidence")
    if confidence not in {"high", "medium"} and not (
        allow_low_confidence_trigger and confidence == "low"
    ):
        return False
    if _get(mapping, "relation_type") != "inside" and _get(mapping, "travel_time_h") is None:
        return False
    return data_quality == "valid"


def horizon_category(lead_time_h: float, settings: Settings) -> str:
    if lead_time_h < 0:
        return "past"
    if lead_time_h <= settings.operational_horizon_h:
        return "operational"
    if lead_time_h <= settings.medium_horizon_h:
        return "medium"
    if lead_time_h <= settings.long_horizon_h:
        return "long"
    return "outside"


def _forecast_times(payload: dict[str, Any]) -> list[datetime]:
    dates = payload.get("datetime") or []
    return [_parse_dt(value) for value in dates]


def _issue_time(payload: dict[str, Any], times: list[datetime], now: datetime) -> datetime:
    metadata = payload.get("metadata") or {}
    value = metadata.get("gen_date") or metadata.get("start_date")
    if value:
        try:
            return _parse_dt(value)
        except (TypeError, ValueError):
            pass
    return times[0] if times else now


def _forecast_run_id(payload: dict[str, Any], river_id: str) -> str:
    metadata = payload.get("metadata") or {}
    return str(metadata.get("gen_date") or metadata.get("start_date") or river_id)


def evaluate_zone_forecast(
    session: Session,
    *,
    zone: Zone,
    mapping: ZoneReachMapping,
    threshold: ZoneThreshold,
    payload: dict[str, Any],
    forecast_run_id: str,
    now: datetime,
    settings: Settings,
) -> tuple[ForecastEvaluation, Alert | None]:
    """Evalúa un tramo--zona--umbral y persiste la decisión, incluso sin alerta.

    Con el flag apagado, una llamada directa sí evalúa y audita con
    ``decision='feature_flag_disabled'``; no es un no-op. El entry point
    ``run_predictive_channel`` sí es un no-op cuando el flag está apagado.
    """
    if threshold.metric != "discharge_m3s":
        raise ValueError("el canal predictivo solo evalúa umbrales discharge_m3s")
    try:
        times = _forecast_times(payload)
    except (TypeError, ValueError):
        times = []
    issue = _issue_time(payload, times, now)
    assessments: list[EnsembleAssessment] = [
        assess_ensemble(
            payload, threshold.threshold_value, settings.ensemble_min_valid_members, time_index=i
        )
        for i in range(len(times))
    ]
    crossing_index = next(
        (i for i, assessment in enumerate(assessments) if assessment.exceedance_count > 0), None
    )
    selected_index = crossing_index if crossing_index is not None else (
        len(assessments) - 1 if assessments else None
    )
    selected = assessments[selected_index] if selected_index is not None else None
    predicted_event = (
        times[selected_index]
        if selected_index is not None and selected and selected.exceedance_count > 0
        else None
    )
    travel = _get(mapping, "travel_time_h")
    predicted_arrival = None
    if predicted_event is not None:
        if mapping.relation_type == "inside":
            predicted_arrival = predicted_event
        elif travel is not None:
            predicted_arrival = predicted_event + timedelta(hours=float(travel))
    lead_time = (
        (predicted_arrival - issue).total_seconds() / 3600 if predicted_arrival is not None else None
    )
    horizon = horizon_category(lead_time, settings) if lead_time is not None else "unknown"
    payload_quality = payload.get("quality")
    if payload_quality == "api_error" or not assessments:
        quality = "api_error" if payload_quality == "api_error" else "incomplete_ensemble"
    elif payload_quality == "incomplete_ensemble":
        quality = "incomplete_ensemble"
    elif selected is not None:
        quality = selected.quality
    else:
        quality = "incomplete_ensemble"
    probability = selected.probability if selected is not None else None
    if quality in {"api_error", "incomplete_ensemble"}:
        probability = None
    authorized = mapping_allows_activation(
        mapping,
        quality,
        require_mapping_approved=settings.require_mapping_approved,
        allow_low_confidence_trigger=settings.allow_low_confidence_trigger,
    )
    valid_from = _as_date(threshold.valid_from)
    valid_to = _as_date(threshold.valid_to)
    threshold_valid = threshold.validation_status == "approved" and (
        valid_from is None or valid_from <= now.date()
    ) and (valid_to is None or valid_to >= now.date())
    if not settings.enable_geoglows_predictive_channel:
        decision, reason = "feature_flag_disabled", "canal predictivo GEOGLOWS deshabilitado"
    elif quality == "api_error":
        decision, reason = "api_error", "error al consultar o interpretar GEOGLOWS"
    elif quality == "incomplete_ensemble":
        decision, reason = "incomplete_ensemble", "ensamble con miembros insuficientes"
    elif quality != "valid":
        decision, reason = "degraded_data", "calidad de pronóstico no válida para activación"
    elif not authorized:
        decision, reason = "mapping_not_authorized", "correspondencia no autorizada"
    elif not threshold_valid:
        decision, reason = "threshold_not_validated", "umbral no validado o fuera de vigencia"
    elif predicted_event is None or predicted_arrival is None:
        decision, reason = "no_exceedance", "no hay cruce con llegada calculable"
    elif probability is None or probability < settings.ensemble_exceedance_probability_min:
        decision, reason = "below_probability_threshold", "probabilidad de excedencia insuficiente"
    elif horizon == "medium":
        decision, reason = "review_required", "horizonte medio requiere revisión"
    elif horizon in {"long", "outside"}:
        decision, reason = "perspective", "horizonte de perspectiva sin disparo"
    elif horizon != "operational":
        decision, reason = "outside_operational_horizon", "fuera del horizonte operacional"
    else:
        decision, reason = "pending_moderation", "pronóstico elegible para propuesta moderada"

    evaluation = ForecastEvaluation(
        forecast_run_id=forecast_run_id,
        zone_id=zone.id,
        river_id=str(mapping.river_id),
        threshold_id=threshold.threshold_id,
        forecast_issue_time=issue,
        predicted_event_time=predicted_event,
        predicted_arrival_time=predicted_arrival,
        ensemble_valid_count=selected.valid_count if selected else 0,
        ensemble_exceedance_count=selected.exceedance_count if selected else 0,
        exceedance_probability=probability,
        mapping_confidence=mapping.confidence,
        data_quality=quality,
        lead_time_hours=lead_time,
        decision=decision,
        decision_reason=reason,
        created_at=now,
    )
    session.add(evaluation)
    session.flush()
    alert = None
    if decision == "pending_moderation":
        alert = _create_pending_predictive_alert(
            session, zone=zone, mapping=mapping, threshold=threshold,
            evaluation=evaluation, now=now, settings=settings,
        )
    return evaluation, alert


def _create_pending_predictive_alert(
    session: Session,
    *,
    zone: Zone,
    mapping: ZoneReachMapping,
    threshold: ZoneThreshold,
    evaluation: ForecastEvaluation,
    now: datetime,
    settings: Settings,
) -> Alert:
    from app.cap.generator import generate_for_alert
    from app.cap.identifiers import next_cap_identifier

    severity = {
        "watch": "minor", "warning": "moderate", "alert": "severe",
        "critical": "extreme", "extreme": "extreme",
    }[threshold.threshold_category]
    probability = float(evaluation.exceedance_probability or 0)
    arrival = evaluation.predicted_arrival_time
    alert = Alert(
        cap_identifier=next_cap_identifier(session, now), origin="community_rule",
        source_ref=f"geoglows:{mapping.river_id}:{evaluation.forecast_run_id}",
        rule_id=None, status="pending", created_at=now, severity=severity,
        urgency="Expected", certainty="Possible", event="Flood", response_type="Prepare",
        response_priority=response_priority(
            zone.vulnerability, zone_vuln_weight(zone, settings.vuln_weight)
        ),
        approvals_required=required_approvals(severity, "Prepare", settings),
        headline=f"[NO OFICIAL] Posible crecida pronosticada en {zone.name}",
        description=(
            f"Señal predictiva GEOGLOWS no oficial: P(excedencia)={probability:.2f}. "
            f"Llegada estimada: {arrival.isoformat() if arrival else 'no disponible'}. "
            f"{settings.disclaimer}"
        ),
        instruction="Manténgase informado por canales oficiales. En una emergencia llame al 911.",
        expires_at=now + timedelta(hours=12),
        evidence={
            "channel": "predictive", "river_id": str(mapping.river_id),
            "forecast_run_id": evaluation.forecast_run_id,
            "predicted_event_time": (
                evaluation.predicted_event_time.isoformat()
                if evaluation.predicted_event_time else None
            ),
            "predicted_arrival_time": arrival.isoformat() if arrival else None,
            "exceedance_probability": probability,
            "data_quality": evaluation.data_quality,
        },
    )
    session.add(alert)
    session.flush()
    session.add(AlertZone(alert_id=alert.id, zone_id=zone.id))
    session.flush()
    alert.cap_xml = generate_for_alert(session, alert, now, settings)
    return alert


def run_predictive_channel(
    session: Session,
    client: GeoglowsClient,
    now: datetime | None = None,
    settings: Settings | None = None,
) -> PredictiveChannelResult:
    """No opera ni consulta GEOGLOWS cuando el feature flag está deshabilitado."""
    now = now or datetime.now(UTC)
    settings = settings or get_settings()
    result = PredictiveChannelResult()
    if not settings.enable_geoglows_predictive_channel:
        return result
    mappings = session.scalars(select(ZoneReachMapping)).all()
    payloads: dict[str, dict[str, Any]] = {}
    for mapping in mappings:
        zone = session.get(Zone, mapping.zone_id)
        if zone is None:
            continue
        river_id = str(mapping.river_id)
        if river_id not in payloads:
            try:
                payloads[river_id] = client.forecast_ensembles(int(river_id))
            except (InamhiError, OSError, ValueError, TypeError, KeyError) as exc:
                log.warning("GEOGLOWS falló para tramo %s (%s)", river_id, type(exc).__name__)
                payloads[river_id] = {
                    "datetime": [], "metadata": {}, "quality": "api_error"
                }
        payload = payloads[river_id]
        thresholds = session.scalars(
            select(ZoneThreshold).where(
                ZoneThreshold.zone_id == zone.id, ZoneThreshold.metric == "discharge_m3s"
            )
        ).all()
        for threshold in thresholds:
            evaluation, alert = evaluate_zone_forecast(
                session, zone=zone, mapping=mapping, threshold=threshold,
                payload=payload, forecast_run_id=_forecast_run_id(payload, river_id),
                now=now, settings=settings,
            )
            result.evaluations.append(evaluation)
            if alert is not None:
                result.alerts.append(alert)
    session.commit()
    return result
