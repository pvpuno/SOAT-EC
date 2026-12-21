"""Conector GEOGLOWS (fuente satelital priorizada) para pronóstico de caudal por tramo de río.

Fuentes y licencia (detalle en docs/FUENTES_DATOS.md):
- REST: `https://geoglows.ecmwf.int/api/v2/{producto}/{river_id}?date=YYYYMMDD&format=json`
  productos: `forecast` (promedio), `forecaststats` (min/25%/mediana/75%/max de 51 ensembles),
  `forecastensembles` (52 series) y `dates` (fechas disponibles, más reciente primero).
- Cliente Python oficial: paquete `geoglows` (pygeoglows 2.2.0), usado en `HttpGeoglowsClient`.
- Datos bajo **CC BY 4.0** (geoglows.ecmwf.int/license) con atribución a GEOGLOWS/ECMWF.
- `river_id`: entero de 9 dígitos (LINKNO/COMID TDX-Hydro). El mapeo punto -> río usa la tabla
  `package-metadata-table.parquet` (~139 MB); el `v2-model-table.parquet` por defecto del paquete
  NO incluye `lat/lon` (inconsistencia del paquete documentada en docs/FUENTES_DATOS.md).

ADVERTENCIAS:
- El pronóstico es por **tramo de río**, no por polígono de zona. La asociación a una zona se hace
  por punto representativo (centroide) -> outlet más cercano, o por contención del outlet en el
  polígono cuando ocurre. Algunas zonas semilla NO contienen outlets; para asociación robusta se
  necesita una **capa de correspondencia tramo-río -> zona**. NO se integra al motor de reglas
  todavía (ver docs/FUENTES_DATOS.md).
- Valores `""` en las series de stats se interpretan como dato faltante.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol

import geoglows.data as gg

from app.ingestor.inamhi import InamhiFormatError


@dataclass(frozen=True)
class ForecastPoint:
    dt: datetime
    avg: float | None
    min: float | None
    max: float | None
    median: float | None
    high_res: float | None


@dataclass(frozen=True)
class ForecastSeries:
    river_id: int
    start: datetime
    units: str
    points: tuple[ForecastPoint, ...]


@dataclass(frozen=True)
class ZoneForecast:
    point_lat: float
    point_lon: float
    river_id: int
    outlet: tuple[float, float]
    series: ForecastSeries
    points: tuple[ForecastPoint, ...]  # filtrados por horizon_hours


def _parse_dt(value: Any) -> datetime:
    dt = datetime.fromisoformat(str(value))
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _num(value: Any) -> float | None:
    if value is None or value == "" or value == "NA":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _col(payload: dict, name: str, i: int) -> Any:
    col = payload.get(name) or []
    return col[i] if i < len(col) else None


def parse_forecast_stats(payload: Any) -> ForecastSeries:
    """Parsea la respuesta JSON oriented por columnas de `forecaststats`."""
    if not isinstance(payload, dict) or not isinstance(payload.get("datetime"), list):
        raise InamhiFormatError("forecaststats: formato inesperado")
    meta = payload.get("metadata") or {}
    try:
        river_id = int(meta["river_id"])
    except (KeyError, TypeError, ValueError):
        raise InamhiFormatError("forecaststats: metadata sin river_id") from None
    dates = payload["datetime"]
    start = _parse_dt(meta.get("start_date") or (dates[0] if dates else None))
    units = str((meta.get("units") or {}).get("short") or "cms")
    points: list[ForecastPoint] = []
    for i in range(len(dates)):
        try:
            dt = _parse_dt(dates[i])
        except (TypeError, ValueError):
            continue
        points.append(ForecastPoint(
            dt=dt, avg=_num(_col(payload, "flow_avg", i)), min=_num(_col(payload, "flow_min", i)),
            max=_num(_col(payload, "flow_max", i)), median=_num(_col(payload, "flow_med", i)),
            high_res=_num(_col(payload, "high_res", i))))
    return ForecastSeries(river_id=river_id, start=start, units=units, points=tuple(points))


def points_in_horizon(series: ForecastSeries,
                      horizon_hours: tuple[float, float] = (3.0, 6.0)) -> tuple[ForecastPoint, ...]:
    """Puntos con horizon entre `horizon_hours` respecto al `start` de la serie (p. ej. 3-6 h)."""
    lo, hi = horizon_hours
    return tuple(p for p in series.points
                 if lo <= (p.dt - series.start).total_seconds() / 3600 <= hi)


def associate_zone_to_forecast(point_lat: float, point_lon: float, client: GeoglowsClient, *,
                               horizon_hours: tuple[float, float] = (3.0, 6.0)) -> ZoneForecast:
    """Asocia un punto de zona (p. ej. centroide) a un tramo GEOGLOWS y a su pronóstico.

    El mapeo es por outlet más cercano al punto; la contención espacial del outlet en el polígono
    de la zona debe validarse aparte (ver docs/FUENTES_DATOS.md).
    """
    river_id = client.river_for_point(point_lat, point_lon)
    outlet = client.outlet(river_id)
    series = client.forecast_stats(river_id)
    return ZoneForecast(point_lat=point_lat, point_lon=point_lon, river_id=river_id, outlet=outlet,
                        series=series, points=points_in_horizon(series, horizon_hours))


class GeoglowsClient(Protocol):
    def river_for_point(self, lat: float, lon: float) -> int: ...
    def outlet(self, river_id: int) -> tuple[float, float]: ...
    def forecast_stats(self, river_id: int, date: str | None = None) -> ForecastSeries: ...


class HttpGeoglowsClient:
    """Cliente real que usa el paquete oficial `geoglows` (pygeoglows)."""

    def __init__(self, metadata_table_path: str | None = None) -> None:
        self.metadata_table_path = metadata_table_path or None

    def river_for_point(self, lat: float, lon: float) -> int:
        return int(gg.latlon_to_river(lat, lon, metadata_table_path=self.metadata_table_path))

    def outlet(self, river_id: int) -> tuple[float, float]:
        arr = gg.river_to_latlon(int(river_id), metadata_table_path=self.metadata_table_path)
        return float(arr[0]), float(arr[1])

    def forecast_stats(self, river_id: int, date: str | None = None) -> ForecastSeries:
        if date is None:
            date = self._latest_date()
        payload = gg.forecast_stats(river_id=int(river_id), date=date, format="json",
                                    data_source="rest")
        return parse_forecast_stats(payload)

    def _latest_date(self) -> str:
        payload = gg.dates(data_source="rest", format="json")
        dates = payload.get("dates") if isinstance(payload, dict) else payload
        if not dates:
            raise InamhiFormatError("dates: sin fechas de pronóstico")
        return str(dates[0])  # la API las lista de más reciente a más antigua


class MockGeoglowsClient:
    """Cliente en memoria construido con fixtures grabados (sin red)."""

    def __init__(self, *, mapping: dict, forecast_payload: dict) -> None:
        self._mapping = mapping
        self._forecast_payload = forecast_payload

    def _check_river(self, river_id: int) -> None:
        if int(river_id) != int(self._mapping["river_id"]):
            raise InamhiFormatError(f"river_id {river_id} no está en el fixture")

    def river_for_point(self, lat: float, lon: float) -> int:
        return int(self._mapping["river_id"])

    def outlet(self, river_id: int) -> tuple[float, float]:
        self._check_river(river_id)
        return float(self._mapping["outlet_lat"]), float(self._mapping["outlet_lon"])

    def forecast_stats(self, river_id: int, date: str | None = None) -> ForecastSeries:
        self._check_river(river_id)
        return parse_forecast_stats(self._forecast_payload)
