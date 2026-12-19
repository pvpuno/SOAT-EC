from datetime import UTC, datetime, timedelta

import httpx
import pytest
import respx

from app.ingestor.inamhi import (
    HttpInamhiClient,
    InamhiError,
    InamhiFormatError,
    MockInamhiClient,
    parse_forecast,
    parse_readings,
)
from app.ingestor.quality import classify

BASE = "https://inamhi.test/api"
NOW = datetime(2026, 12, 18, 14, 0, tzinfo=UTC)


def client(**kw):
    return HttpInamhiClient(BASE, sleep=lambda s: None, **kw)


def test_parse_asume_hora_de_guayaquil_si_no_hay_zona():
    (r,) = parse_readings("H1", {"readings": [{"ts": "2026-12-18T09:00:00", "value": "3.4"}]})
    assert r.ts == datetime(2026, 12, 18, 14, 0, tzinfo=UTC) and r.value == 3.4


def test_parse_omite_elementos_malformados():
    out = parse_readings("H1", {"readings": [{"ts": "x", "value": 1}, {"value": 1},
                                             {"ts": "2026-12-18T09:00:00-05:00", "value": 2}]})
    assert [r.value for r in out] == [2.0]


def test_parse_formato_invalido():
    with pytest.raises(InamhiFormatError):
        parse_readings("H1", {"oops": []})
    with pytest.raises(InamhiFormatError):
        parse_forecast("H1", [])


def test_parse_pronostico_descarta_rangos_invalidos():
    out = parse_forecast("H1", {"forecast": [
        {"valid_from": "2026-12-18T10:00:00-05:00", "valid_to": "2026-12-18T09:00:00-05:00",
         "precip_mm": 5},
        {"valid_from": "2026-12-18T10:00:00-05:00", "valid_to": "2026-12-18T13:00:00-05:00",
         "precip_mm": 5},
    ]})
    assert len(out) == 1


@respx.mock
def test_reintenta_ante_5xx_y_se_recupera():
    route = respx.get(f"{BASE}/stations/H1/readings").mock(side_effect=[
        httpx.Response(503), httpx.Response(500),
        httpx.Response(200, json={"readings": [{"ts": "2026-12-18T09:00:00-05:00", "value": 1}]}),
    ])
    assert len(client().fetch_readings("H1", None)) == 1
    assert route.call_count == 3


@respx.mock
def test_falla_tras_agotar_reintentos():
    respx.get(f"{BASE}/stations/H1/readings").mock(return_value=httpx.Response(500))
    with pytest.raises(InamhiError):
        client(retries=2).fetch_readings("H1", None)


@respx.mock
def test_4xx_no_se_reintenta():
    route = respx.get(f"{BASE}/stations/H1/forecast").mock(return_value=httpx.Response(404))
    with pytest.raises(InamhiFormatError):
        client().fetch_forecast("H1")
    assert route.call_count == 1


@respx.mock
def test_envia_since_y_user_agent():
    route = respx.get(f"{BASE}/stations/H1/readings").mock(
        return_value=httpx.Response(200, json={"readings": []}))
    client(user_agent="SOAT-EC-test").fetch_readings("H1", NOW)
    req = route.calls.last.request
    assert "since=" in str(req.url) and req.headers["user-agent"] == "SOAT-EC-test"


@pytest.mark.parametrize("metric,value,ts,expected", [
    ("level_m", 3.0, NOW, "ok"),
    ("level_m", -1.0, NOW, "bad"),
    ("level_m", 99.0, NOW, "bad"),
    ("level_m", float("nan"), NOW, "bad"),
    ("level_m", 3.0, NOW + timedelta(hours=2), "suspect"),
    ("level_m", 3.0, NOW - timedelta(days=30), "suspect"),
    ("otra", 123456.0, NOW, "ok"),
])
def test_calidad(metric, value, ts, expected):
    assert classify(metric, value, ts, NOW) == expected


def test_mock_filtra_por_since():
    m = MockInamhiClient()
    m.readings["H1"] = parse_readings("H1", {"readings": [
        {"ts": "2026-12-18T08:00:00-05:00", "value": 1}, {"ts": "2026-12-18T09:00:00-05:00", "value": 2}]})
    assert [r.value for r in m.fetch_readings("H1", datetime(2026, 12, 18, 13, 30, tzinfo=UTC))] == [2.0]
