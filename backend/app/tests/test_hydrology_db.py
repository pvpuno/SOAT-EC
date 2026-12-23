from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.cap.generator import validate_cap_xml
from app.config import Settings
from app.db.hydrology_seed import load_hydrology_seed
from app.db.models import (
    Alert,
    ForecastEvaluation,
    RatingCurve,
    Zone,
    ZoneForecastCoverage,
    ZoneReachMapping,
    ZoneThreshold,
)
from app.hydrology.predictive import evaluate_zone_forecast, run_predictive_channel

pytestmark = pytest.mark.db
NOW = datetime(2026, 12, 18, 14, 0, tzinfo=UTC)
MAPPED_ZONES = {
    "GYE-NOBOL-01", "ESM-ATACA-01", "ESM-MUISN-01", "ESM-BORBO-01", "ESM-SLORE-01"
}
NO_GEOGLOWS_ZONES = {"ESM-ESMER-01", "ESM-RVERD-01", "ESM-QUINI-01", "MAN-PORTO-01"}


def test_semilla_solo_cinco_correspondencias_pendientes_y_cobertura_completa(s):
    mappings = s.scalars(select(ZoneReachMapping)).all()
    assert len(mappings) == 5
    zones = {s.get(Zone, mapping.zone_id).code for mapping in mappings}
    assert zones == MAPPED_ZONES
    assert all(mapping.validation_status == "pending" for mapping in mappings)
    assert all(mapping.confidence == "low" for mapping in mappings)
    assert all(mapping.source_network_version is None for mapping in mappings)
    assert all(mapping.activation_allowed is False for mapping in mappings)
    assert all(mapping.travel_time_h is None for mapping in mappings)

    coverage = s.scalars(select(ZoneForecastCoverage)).all()
    assert len(coverage) == 9
    by_zone = {s.get(Zone, row.zone_id).code: row for row in coverage}
    assert {code for code, row in by_zone.items() if row.coverage_status == "no_geoglows"} == NO_GEOGLOWS_ZONES
    assert all(
        row.reason == "sin correspondencia tramo-zona validada"
        for code, row in by_zone.items() if code in NO_GEOGLOWS_ZONES
    )
    assert all(by_zone[code].coverage_status == "provisional" for code in MAPPED_ZONES)
    assert s.scalars(select(RatingCurve)).all() == []
    assert s.scalars(select(ZoneThreshold)).all() == []
    assert s.scalars(select(ForecastEvaluation)).all() == []
    assert load_hydrology_seed(s) == {"mappings": 0, "coverage": 0}


def forecast_payload(now=NOW):
    payload = {
        "datetime": [(now + timedelta(hours=1)).isoformat()],
        "metadata": {"gen_date": now.isoformat(), "river_id": 670057657},
    }
    for index in range(1, 52):
        payload[f"ensemble_{index:02d}"] = [100.0]
    payload["ensemble_52"] = [1000.0]
    return payload


def approved_threshold(s, zone_code="ESM-ATACA-01"):
    zone = s.scalar(select(Zone).where(Zone.code == zone_code))
    mapping = s.scalar(
        select(ZoneReachMapping).where(ZoneReachMapping.zone_id == zone.id)
    )
    mapping.validation_status = "approved"
    mapping.activation_allowed = True
    mapping.confidence = "high"
    threshold = ZoneThreshold(
        zone_id=zone.id,
        metric="discharge_m3s",
        threshold_category="alert",
        threshold_value=10,
        unit="m3/s",
        valid_from=NOW.date() - timedelta(days=1),
        valid_to=NOW.date() + timedelta(days=1),
        validation_status="approved",
    )
    s.add(threshold)
    s.commit()
    return zone, mapping, threshold


def test_flag_apagado_no_consulta_geoglows_ni_genera_alertas(s):
    class NoCallClient:
        def forecast_ensembles(self, river_id):
            raise AssertionError("el canal deshabilitado no debe consultar GEOGLOWS")

    result = run_predictive_channel(
        s, NoCallClient(), NOW, Settings(enable_geoglows_predictive_channel=False)
    )
    assert result.evaluations == [] and result.alerts == []


def test_flag_apagado_aun_con_sobreumbral_no_crea_alerta_y_audita(s):
    zone, mapping, threshold = approved_threshold(s)
    evaluation, alert = evaluate_zone_forecast(
        s,
        zone=zone,
        mapping=mapping,
        threshold=threshold,
        payload=forecast_payload(),
        forecast_run_id="run-prueba",
        now=NOW,
        settings=Settings(enable_geoglows_predictive_channel=False),
    )
    assert alert is None
    assert evaluation.decision == "feature_flag_disabled"
    assert evaluation.exceedance_probability == 1
    assert s.scalars(select(Alert)).all() == []
    assert s.get(ForecastEvaluation, evaluation.evaluation_id).decision == "feature_flag_disabled"


def test_flag_activo_crea_solo_propuesta_pendiente_y_audita_llegada(s):
    zone, mapping, threshold = approved_threshold(s)
    zone.vulnerability = 0.8
    zone.vuln_weight = 0.5
    s.flush()
    evaluation, alert = evaluate_zone_forecast(
        s,
        zone=zone,
        mapping=mapping,
        threshold=threshold,
        payload=forecast_payload(),
        forecast_run_id="run-prueba-activo",
        now=NOW,
        settings=Settings(enable_geoglows_predictive_channel=True),
    )
    assert evaluation.decision == "pending_moderation"
    assert evaluation.predicted_event_time == NOW + timedelta(hours=1)
    assert evaluation.predicted_arrival_time == evaluation.predicted_event_time
    assert evaluation.lead_time_hours == 1
    assert alert is not None and alert.status == "pending"
    assert alert.approvals_required == 2
    assert float(alert.response_priority) == pytest.approx(1.4)
    validate_cap_xml(alert.cap_xml)
    assert s.get(ForecastEvaluation, evaluation.evaluation_id).decision == "pending_moderation"
