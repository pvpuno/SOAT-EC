import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

from app.hydrology.channels import (
    ThresholdValue,
    compare_observational_stage,
    compare_predictive_discharge,
    compare_threshold,
)
from app.hydrology.ensemble import assess_ensemble, exceedance_probability
from app.hydrology.predictive import mapping_allows_activation
from app.hydrology.rating_curves import invert_discharge_to_stage
from app.ingestor.geoglows import parse_discharge, parse_forecast_ensembles

FIXTURES = Path(__file__).parent / "fixtures"


def curve(**changes):
    value = {
        "formula_type": "power_offset",
        "coefficient_a": 2,
        "coefficient_b": 2,
        "stage_offset": 1,
        "stage_min_m": 1,
        "stage_max_m": 4,
        "discharge_min_m3s": 8,
        "discharge_max_m3s": 50,
        "valid_from": date(2020, 1, 1),
        "valid_to": date(2030, 1, 1),
        "uncertainty_metadata": {"method": "test"},
    }
    value.update(changes)
    return value


def test_rating_curve_valida_invierte_dentro_del_rango():
    result = invert_discharge_to_stage(curve(), 18, at_date=date(2026, 1, 1))
    assert result.status == "valid"
    assert result.stage_m == pytest.approx(2.0)
    assert result.uncertainty_available is True


def test_rating_curve_ecuacion_inamhi_real():
    real = curve(
        coefficient_a=39.1492,
        coefficient_b=2.01386,
        stage_offset=0.63,
        stage_min_m=0,
        stage_max_m=7.30,
        discharge_min_m3s=None,
        discharge_max_m3s=None,
    )
    expected_stage = 2.0
    discharge = 39.1492 * (expected_stage + 0.63) ** 2.01386
    result = invert_discharge_to_stage(real, discharge, at_date=date(2026, 1, 1))
    assert result.status == "valid"
    assert result.stage_m == pytest.approx(expected_stage, rel=1e-9)


def test_rating_curve_expirada_no_convierte():
    result = invert_discharge_to_stage(
        curve(valid_to=date(2020, 12, 31)), 18, at_date=date(2026, 1, 1)
    )
    assert result.status == "curve_expired"
    assert result.stage_m is None


def test_rating_curve_fuera_de_rango_no_extrapola_ni_usa_extremo():
    result = invert_discharge_to_stage(curve(), 1000, at_date=date(2026, 1, 1))
    assert result.status == "out_of_range"
    assert result.stage_m is None


def test_rating_curve_inexistente():
    result = invert_discharge_to_stage(None, 18, at_date=date(2026, 1, 1))
    assert result.status == "curve_not_found"
    assert result.stage_m is None


def test_ensemble_requiere_41_miembros_validos_y_devuelve_null():
    members = [0] * 40 + [""] * 11 + [9999]
    result = assess_ensemble(members, 50, min_valid_members=41)
    assert result.probability is None
    assert result.valid_count == 40
    assert result.quality == "incomplete_ensemble"
    assert result.deterministic_excluded == 1
    assert exceedance_probability(members, 50, min_valid_members=41) is None


def test_ensemble_nocuenta_el_miembro_deterministico():
    members = [0] * 51 + [9999]
    result = assess_ensemble(members, 50, min_valid_members=41)
    assert result.valid_count == 51
    assert result.exceedance_count == 0
    assert result.probability == 0
    assert result.deterministic_excluded == 1


def test_ensemble_calcula_probabilidad_con_miembros_suficientes():
    members = [0] * 40 + [100] * 11 + [9999]
    result = assess_ensemble(members, 50, min_valid_members=41)
    assert result.probability == pytest.approx(11 / 51)
    assert result.quality == "valid"


def test_faltantes_nunca_se_convierten_en_cero():
    assert parse_discharge("") == {"value": None, "quality": "missing"}
    assert parse_discharge(None)["value"] is None
    assert parse_discharge("no-numero")["quality"] == "invalid"
    assert parse_discharge(0) == {"value": 0.0, "quality": "valid"}
    assert parse_discharge(1, api_error=True)["quality"] == "api_error"
    assert parse_discharge(1, incomplete_ensemble=True)["quality"] == "incomplete_ensemble"
    now = datetime(2026, 1, 1, tzinfo=UTC)
    stale = parse_discharge(1, timestamp=now - timedelta(hours=7), now=now)
    assert stale == {"value": None, "quality": "stale"}


def test_autorizacion_de_mapping_es_estricta():
    mapping = {
        "validation_status": "approved", "activation_allowed": True,
        "confidence": "high", "relation_type": "inside", "travel_time_h": None,
    }
    assert mapping_allows_activation(mapping)
    for change in (
        {"validation_status": "pending"}, {"activation_allowed": False},
        {"confidence": "low"}, {"relation_type": "upstream"},
        {"relation_type": "shared"},
    ):
        assert not mapping_allows_activation({**mapping, **change})
    assert not mapping_allows_activation(mapping, "degraded")


def test_fixture_grabado_de_ensamble_excluye_deterministico():
    payload = json.loads((FIXTURES / "geoglows_ensembles.json").read_text())
    normalized = parse_forecast_ensembles(payload)
    result = assess_ensemble(normalized, 25, time_index=0)
    assert result.valid_count == 51
    assert result.deterministic_excluded == 1
    assert result.probability == 1.0


def test_canales_dual_comparan_solo_la_misma_magnitud():
    assert compare_observational_stage(5.0, 5.0)
    assert compare_predictive_discharge(100.0, 100.0)
    assert not compare_threshold(
        ThresholdValue("stage_m", 5), ThresholdValue("discharge_m3s", 5)
    )
