from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from app.rule_engine.conditions import (
    ForecastPoint,
    ReadingPoint,
    StationCtx,
    effective_threshold,
    eval_condition,
    hazard_threshold,
    primary_leaf,
    rearmed,
    response_priority,
    window_satisfied,
    zone_vuln_weight,
)

NOW = datetime(2026, 12, 18, 14, 0, tzinfo=UTC)
W = 0.25


def ctx(values, forecasts=()):
    rs = [ReadingPoint(NOW - timedelta(minutes=15 * (len(values) - i)), v)
          for i, v in enumerate(values)]
    return StationCtx("H1", "hidro", "level_m",
                      {"threshold_warn": 3.0, "threshold_alert": 5.0, "threshold_crit": 7.0},
                      rs, list(forecasts))


LEAF = {"station_type": "hidro", "metric": "level_m", "op": ">=", "value_ref": "threshold_alert",
        "window": {"n": 3, "min_consecutive": 3}}


def test_umbral_efectivo_es_alias_del_umbral_fisico():
    assert effective_threshold(5.0, 0.0, W) == 5.0
    assert effective_threshold(5.0, 0.8, W) == 5.0
    assert effective_threshold(5.0, None, W) == 5.0
    assert effective_threshold(5.0, 9.0, W) == 5.0
    assert hazard_threshold(5.0, 0.8, W) == hazard_threshold(5.0, 0.0, W)


def test_pico_aislado_no_dispara():
    assert not window_satisfied([3.0, 3.1, 9.0], ">=", 5.0, 3, 3)


def test_requiere_n_lecturas():
    assert not window_satisfied([9.0, 9.0], ">=", 5.0, 3, 3)
    assert window_satisfied([9.0, 9.0, 9.0], ">=", 5.0, 3, 3)


def test_min_consecutive_menor_que_n():
    assert window_satisfied([9.0, 2.0, 9.0, 9.0], ">=", 5.0, 4, 2)
    assert not window_satisfied([9.0, 9.0, 2.0, 9.0], ">=", 5.0, 4, 2)


def test_vulnerabilidad_cambia_prioridad_no_el_umbral_fisico():
    c = ctx([4.2, 4.3, 4.4])
    assert not eval_condition(LEAF, c, 0.8, W, NOW)
    assert response_priority(0.8, W) > response_priority(0.0, W)
    assert eval_condition(LEAF, ctx([5.2, 5.3, 5.4]), 0.8, W, NOW)


def test_peso_por_zona_usa_default_global_si_es_nulo():
    assert zone_vuln_weight(SimpleNamespace(vuln_weight=None), 0.4) == 0.4
    assert zone_vuln_weight(SimpleNamespace(vuln_weight=0.1), 0.4) == 0.1


def test_tipo_y_metrica_deben_coincidir():
    c = ctx([9, 9, 9])
    assert not eval_condition({**LEAF, "station_type": "pluvio"}, c, 0.5, W, NOW)
    assert not eval_condition({**LEAF, "metric": "precip_mm_h"}, c, 0.5, W, NOW)


def test_umbral_nulo_no_dispara():
    c = ctx([9, 9, 9])
    c.thresholds["threshold_alert"] = None
    assert not eval_condition(LEAF, c, 0.5, W, NOW)


def test_alias_level_m_y_stage_m_son_simetricos():
    c = ctx([9, 9, 9])
    c.metric = "stage_m"
    assert eval_condition({**LEAF, "metric": "level_m"}, c, 0.5, W, NOW)


def test_pronostico_acumulado_en_ventana():
    fc = [ForecastPoint(NOW, NOW + timedelta(hours=3), 50.0),
          ForecastPoint(NOW + timedelta(hours=3), NOW + timedelta(hours=6), 40.0),
          ForecastPoint(NOW + timedelta(hours=9), NOW + timedelta(hours=12), 99.0)]
    leaf = {"within_hours": 6, "source": "inamhi", "forecast_precip_mm": {"op": ">=", "value": 80}}
    assert eval_condition(leaf, ctx([1], fc), 0.0, W, NOW)  # 90 mm en 6 h
    assert not eval_condition({**leaf, "within_hours": 2}, ctx([1], fc[:2]), 0.0, W, NOW)  # 50 mm
    assert not eval_condition({**leaf, "source": "otra"}, ctx([1], fc), 0.0, W, NOW)


def test_all_any_not():
    c = ctx([9, 9, 9])
    yes, no = LEAF, {**LEAF, "op": "<"}
    assert eval_condition({"all": [yes, {"not": no}]}, c, 0.5, W, NOW)
    assert eval_condition({"any": [no, yes]}, c, 0.5, W, NOW)
    assert not eval_condition({"all": [yes, no]}, c, 0.5, W, NOW)


def test_histeresis():
    assert not rearmed([4.0, 4.1, 4.2], 4.0)        # sigue alto
    assert not rearmed([3.0, 3.0], 4.0)             # pocas lecturas
    assert rearmed([5.0, 3.5, 3.4, 3.3], 4.0)       # 3 consecutivas < 3.6
    assert not rearmed([3.5, 3.5, 3.7], 4.0)        # 3.7 >= 0.9*4.0
    assert rearmed([3.0, 3.0, 3.0, 5.0, 5.0], 4.0)  # bajó 3 veces seguidas y volvió a subir
    assert not rearmed([3.0, 5.0, 3.0, 5.0, 3.0], 4.0)  # bajadas no consecutivas


def test_primary_leaf():
    assert primary_leaf({"all": [{"within_hours": 6, "forecast_precip_mm": {}}, LEAF]}) == LEAF
    assert primary_leaf({"not": LEAF}) is None
