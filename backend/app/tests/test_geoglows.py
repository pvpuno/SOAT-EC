"""Tests del conector GEOGLOWS con fixtures grabados (sin red)."""
import json
from pathlib import Path

import geoglows.data as gg
import pytest
from shapely.geometry import Point, shape

from app.ingestor.geoglows import (
    HttpGeoglowsClient,
    MockGeoglowsClient,
    associate_zone_to_forecast,
    parse_forecast_stats,
    points_in_horizon,
)
from app.ingestor.inamhi import InamhiFormatError
from app.tests.common import ROOT

FIX = Path(__file__).parent / "fixtures"


def load(name: str):
    return json.loads((FIX / name).read_text(encoding="utf-8"))


def load_zones() -> list[dict]:
    return json.loads((ROOT / "data" / "seed_zones.geojson").read_text(encoding="utf-8"))["features"]


def test_parse_forecast_stats():
    series = parse_forecast_stats(load("geoglows_forecast_stats.json"))
    assert series.river_id == 670046499
    assert series.units == "cms"
    assert len(series.points) == 280
    assert series.points[3].dt.isoformat().startswith("2026-12-20T03:00")
    assert series.points[3].avg == pytest.approx(21.0)
    assert series.points[4].avg is None  # "" se interpreta como dato faltante
    assert series.points[4].high_res == pytest.approx(20.8)


def test_horizonte_3_6_horas():
    series = parse_forecast_stats(load("geoglows_forecast_stats.json"))
    points = points_in_horizon(series)
    assert [p.dt.hour for p in points] == [3, 4, 5, 6]
    assert all(p.dt.date() == series.start.date() for p in points)


def test_pronostico_3_6h_asociado_a_zone_existente():
    mapping = load("geoglows_zone_mapping.json")
    zone = next(f for f in load_zones() if f["properties"]["code"] == mapping["zone_code"])
    geom = shape(zone["geometry"])
    client = MockGeoglowsClient(mapping=mapping,
                                forecast_payload=load("geoglows_forecast_stats.json"))
    assoc = associate_zone_to_forecast(mapping["point_lat"], mapping["point_lon"], client)
    assert assoc.river_id == mapping["river_id"]
    assert assoc.outlet == (mapping["outlet_lat"], mapping["outlet_lon"])
    # validación espacial grabada: el outlet del tramo cae dentro del polígono de la zona existente
    assert geom.contains(Point(assoc.outlet[1], assoc.outlet[0])) is True
    assert assoc.points, "debe haber pronóstico 3-6 h asociado a la zona"
    assert all(3 <= (p.dt - assoc.series.start).total_seconds() / 3600 <= 6 for p in assoc.points)
    assert any(p.high_res is not None for p in assoc.points)


def test_mapeabilidad_registrada():
    report = {r["zone_code"]: r for r in load("geoglows_zone_mappability.json")}
    assert report["GYE-NOBOL-01"]["outlets_inside"]
    assert report["ESM-ESMER-01"]["outlets_inside"] == []  # requiere capa de correspondencia


def test_http_client_usa_paquete_geoglows(monkeypatch):
    calls: dict = {}

    def fake_latlon(lat, lon, metadata_table_path=None):
        calls["latlon"] = (lat, lon, metadata_table_path)
        return 670046499

    def fake_outlet(river_id, metadata_table_path=None):
        calls["outlet"] = river_id
        return [-1.912556, -79.619667]

    def fake_dates(**kwargs):
        calls["dates"] = kwargs
        return {"dates": ["2026122000", "2026121900"]}

    def fake_forecast_stats(**kwargs):
        calls["forecast_stats"] = kwargs
        return load("geoglows_forecast_stats.json")

    monkeypatch.setattr(gg, "latlon_to_river", fake_latlon)
    monkeypatch.setattr(gg, "river_to_latlon", fake_outlet)
    monkeypatch.setattr(gg, "dates", fake_dates)
    monkeypatch.setattr(gg, "forecast_stats", fake_forecast_stats)

    client = HttpGeoglowsClient(metadata_table_path="/tmp/geoglows-meta.parquet")
    assert client.river_for_point(-1.92, -79.62) == 670046499
    assert client.outlet(670046499) == (-1.912556, -79.619667)
    series = client.forecast_stats(670046499)  # sin date: usa `dates` para la más reciente
    assert series.river_id == 670046499
    assert calls["latlon"][2] == "/tmp/geoglows-meta.parquet"
    assert calls["forecast_stats"]["date"] == "2026122000"
    assert calls["forecast_stats"]["format"] == "json"
    assert calls["forecast_stats"]["data_source"] == "rest"


def test_payloads_malformed_fallan():
    with pytest.raises(InamhiFormatError):
        parse_forecast_stats({"foo": 1})
    with pytest.raises(InamhiFormatError):
        parse_forecast_stats({"datetime": [], "metadata": {}})
