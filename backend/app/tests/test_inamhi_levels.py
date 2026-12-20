"""Tests del conector CASTEHR con fixtures grabados (sin red)."""
import json
from pathlib import Path

import pytest

from app.ingestor.inamhi import InamhiFormatError
from app.ingestor.inamhi_levels import (
    HttpLevelsClient,
    MockLevelsClient,
    parse_index_series_inventory,
    parse_inventory,
    parse_month_series,
)

FIX = Path(__file__).parent / "fixtures"


def load(name: str):
    return json.loads((FIX / name).read_text(encoding="utf-8"))


def test_parse_inventory_normaliza_coordenadas_invertidas():
    refs = parse_inventory(load("castehr_stations_inventory.json"))
    assert len(refs) == 3
    first = refs[0]
    assert first.code == "E000000001"
    assert first.coordinates_swapped is True
    assert first.lat == pytest.approx(-4.774968)  # el campo 'latitude' traía la longitud
    assert first.lng == pytest.approx(-79.275003)


def test_parse_index_series_inventory():
    refs = parse_index_series_inventory(load("castehr_index_series.json"))
    assert [r.indice for r in refs] == ["Monitor", "SPI", "SSMI", "SNDVI", "STI", "SPEI"]
    assert refs[1].year_ini == 2021 and refs[1].year_fin == 2025
    assert refs[1].res_temp == "Mensual"


def test_parse_month_series_omite_NA_y_convierte_fecha():
    readings = parse_month_series(load("castehr_month_series.json"), index="SPI")
    assert readings
    assert all(r.unit == "SPI" for r in readings)
    assert all(r.ts.tzinfo is not None for r in readings)
    assert readings[0].ts.year == 2021 and readings[0].ts.month == 6  # los 202101–202105 son NA
    assert readings[0].value == pytest.approx(-0.36)
    assert readings[0].station_code == "E000000001"
    assert len(readings) < 60  # hay meses "NA" que no se convierten en lecturas


def test_payloads_malformed_fallan():
    with pytest.raises(InamhiFormatError):
        parse_inventory({"no": "lista"})
    with pytest.raises(InamhiFormatError):
        parse_month_series({"foo": 1}, index="SPI")
    with pytest.raises(InamhiFormatError):
        parse_month_series([{"sin_datos": True}], index="SPI")


def test_mock_client_usa_fixtures():
    client = MockLevelsClient(inventory_payload=load("castehr_stations_inventory.json"),
                              index_series_payload=load("castehr_index_series.json"),
                              month_series_payload=load("castehr_month_series.json"))
    assert len(client.fetch_inventory()) == 3
    assert len(client.fetch_index_series(1)) == 6
    readings = client.fetch_month_series(1, 1, "SPI", year_ini=2021, month_ini=1,
                                         year_end=2025, month_end=12)
    assert readings and readings[0].station_code == "E000000001"


class _RecordingClient(HttpLevelsClient):
    """Sobrescribe `_get` para verificar las rutas sin hacer red."""

    def __init__(self) -> None:
        super().__init__("http://200.110.94.20:8000")
        self.requested: list[str] = []

    def _get(self, path: str, params: dict | None = None):
        self.requested.append(path)
        if "stationsInventory" in path:
            return load("castehr_stations_inventory.json")
        if "stationIndexSeriesInventory" in path:
            return load("castehr_index_series.json")
        return load("castehr_month_series.json")


def test_http_client_construye_rutas():
    client = _RecordingClient()
    client.fetch_inventory()
    client.fetch_index_series(1)
    readings = client.fetch_month_series(1, 1, "SPI", year_ini=2021, month_ini=1,
                                         year_end=2025, month_end=12)
    assert client.requested == [
        "/castehr/stationsInventory/",
        "/castehr/stationIndexSeriesInventory/1/",
        "/castehr/monthIndexDataByLapse/1/1/1/yIni=2021/mIni=01/yEnd=2025/mEnd=12/",
    ]
    assert readings and readings[0].unit == "SPI"
