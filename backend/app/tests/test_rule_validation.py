import copy

import pytest

from app.rule_engine.rules import RuleError, validate_action, validate_condition, validate_rule

COND = {"all": [
    {"station_type": "hidro", "metric": "level_m", "op": ">=", "value_ref": "threshold_alert",
     "window": {"n": 3, "min_consecutive": 3}},
    {"source": "inamhi", "within_hours": 6, "forecast_precip_mm": {"op": ">=", "value": 80}},
]}
ACT = {"event": "Flood", "severity": "severe", "urgency": "Immediate",
       "target_zones": {"mode": "intersect_buffer", "buffer_m": 3000,
                        "filter": {"vulnerability": {"op": ">=", "value": 0.5}}},
       "channels": ["push", "sms", "siren"], "message_template": "flood_es_v1"}


def test_regla_de_la_spec_es_valida():
    validate_rule(COND, ACT)


@pytest.mark.parametrize("mutate", [
    lambda a: a["target_zones"].update(buffer_km=3, buffer_m=None),   # km en lugar de metros
    lambda a: a["target_zones"].update(buffer_m=900_000),
    lambda a: a.update(channels=["cell_broadcast"]),                  # prohibido en modo comunitario
    lambda a: a.update(channels=[]),
    lambda a: a.update(severity="Severe"),                            # capitalizada: error
    lambda a: a.update(event="Earthquake"),
    lambda a: a.update(ttl_hours=500),
])
def test_acciones_invalidas(mutate):
    a = copy.deepcopy(ACT)
    mutate(a)
    with pytest.raises(RuleError):
        validate_action(a)


def test_auto_approve_prohibido():
    with pytest.raises(RuleError, match="auto_approve"):
        validate_rule(COND, ACT, auto_approve=True)


@pytest.mark.parametrize("cond", [
    {}, {"all": []}, {"op": ">=", "value": 1, "value_ref": "threshold_alert"},
    {"op": "=>", "value_ref": "threshold_alert"}, {"op": ">=", "value_ref": "threshold_x"},
    {"op": ">=", "value_ref": "threshold_alert", "window": {"n": 2, "min_consecutive": 3}},
    {"within_hours": 100, "forecast_precip_mm": {"op": ">=", "value": 1}},
])
def test_condiciones_invalidas(cond):
    with pytest.raises(RuleError):
        validate_condition(cond)
