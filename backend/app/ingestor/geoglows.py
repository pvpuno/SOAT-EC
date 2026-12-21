"""Conector GEOGLOWS para pronóstico de caudal por tramo de río.

El pronóstico es por tramo, no por polígono. La correspondencia tramo--zona
requiere validación hidrológica; el canal predictivo permanece deshabilitado
por defecto (ver docs/DISENO_HIDROLOGICO.md).
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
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
    qualities: dict[str, str] = field(default_factory=dict)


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
    points: tuple[ForecastPoint, ...]


def _parse_dt(value: Any) -> datetime:
    dt = datetime.fromisoformat(str(value))
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def parse_discharge(
    value: Any,
    *,
    timestamp: datetime | str | None = None,
    now: datetime | None = None,
    max_age: timedelta | float = timedelta(hours=6),
    stale: bool = False,
    api_error: bool = False,
    incomplete_ensemble: bool = False,
    ensemble_complete: bool = True,
) -> dict[str, Any]:
    """Normaliza un caudal y conserva su calidad; nunca transforma faltante en 0."""
    if api_error or isinstance(value, Exception):
        return {"value": None, "quality": "api_error"}
    if incomplete_ensemble or not ensemble_complete:
        return {"value": None, "quality": "incomplete_ensemble"}
    if timestamp is not None:
        ts = timestamp if isinstance(timestamp, datetime) else _parse_dt(timestamp)
        current = now or datetime.now(UTC)
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=UTC)
        if current.tzinfo is None:
            current = current.replace(tzinfo=UTC)
        age_limit = max_age if isinstance(max_age, timedelta) else timedelta(seconds=max_age)
        stale = stale or current - ts > age_limit
    if stale:
        return {"value": None, "quality": "stale"}
    if value is None or (isinstance(value, str) and value.strip().upper() in {"", "NA", "NULL"}):
        return {"value": None, "quality": "missing"}
    if isinstance(value, bool):
        return {"value": None, "quality": "invalid"}
    try:
        number = float(value)
    except (TypeError, ValueError):
        return {"value": None, "quality": "invalid"}
    if not math.isfinite(number):
        return {"value": None, "quality": "invalid"}
    return {"value": number, "quality": "valid"}


def _num(value: Any) -> float | None:
    return parse_discharge(value)["value"]


def _col(payload: dict, name: str, i: int) -> Any:
    col = payload.get(name) or []
    return col[i] if i < len(col) else None


def parse_forecast_stats(payload: Any) -> ForecastSeries:
    """Parsea la respuesta JSON oriented por columnas de `forecaststats`."""
    if not isinstance(payload, dict) or not isinstance(payload.get("datetime"), list):
        raise InamhiFormatError("forecaststats: formato inesperado")
    dates = payload["datetime"]
    if not dates:
        raise InamhiFormatError("forecaststats: sin fechas")
    meta = payload.get("metadata") or {}
    try:
        river_id = int(meta["river_id"])
    except (KeyError, TypeError, ValueError):
        raise InamhiFormatError("forecaststats: metadata sin river_id") from None
    try:
        start = _parse_dt(meta.get("start_date") or dates[0])
    except (TypeError, ValueError):
        raise InamhiFormatError("forecaststats: fecha inicial inválida") from None
    units = str((meta.get("units") or {}).get("short") or "cms")
    points: list[ForecastPoint] = []
    for i in range(len(dates)):
        try:
            dt = _parse_dt(dates[i])
        except (TypeError, ValueError):
            continue
        parsed = {
            name: parse_discharge(_col(payload, column, i))
            for name, column in (
                ("avg", "flow_avg"), ("min", "flow_min"), ("max", "flow_max"),
                ("median", "flow_med"), ("high_res", "high_res"),
            )
        }
        points.append(ForecastPoint(
            dt=dt,
            avg=parsed["avg"]["value"], min=parsed["min"]["value"],
            max=parsed["max"]["value"], median=parsed["median"]["value"],
            high_res=parsed["high_res"]["value"],
            qualities={name: result["quality"] for name, result in parsed.items()},
        ))
    return ForecastSeries(river_id=river_id, start=start, units=units, points=tuple(points))


def parse_forecast_ensembles(payload: Any) -> dict[str, Any]:
    """Normaliza `forecastensembles` y conserva calidad por miembro y fecha."""
    if not isinstance(payload, dict) or not isinstance(payload.get("datetime"), list):
        raise InamhiFormatError("forecastensembles: formato inesperado")
    dates = payload["datetime"]
    if not dates:
        raise InamhiFormatError("forecastensembles: sin fechas")
    normalized: dict[str, Any] = {
        "datetime": dates, "metadata": payload.get("metadata") or {}, "qualities": {},
    }
    found = False
    for key, column in payload.items():
        if not re.fullmatch(r"ensemble_\d+", key) and key not in {"high_res", "deterministic"}:
            continue
        if not isinstance(column, list):
            raise InamhiFormatError(f"forecastensembles: columna inválida {key}")
        parsed = [parse_discharge(value) for value in column]
        normalized[key] = [item["value"] for item in parsed]
        normalized["qualities"][key] = [item["quality"] for item in parsed]
        found = True
    if not found:
        raise InamhiFormatError("forecastensembles: sin miembros")
    return normalized


def points_in_horizon(
    series: ForecastSeries, horizon_hours: tuple[float, float] = (3.0, 6.0)
) -> tuple[ForecastPoint, ...]:
    lo, hi = horizon_hours
    return tuple(
        p for p in series.points
        if lo <= (p.dt - series.start).total_seconds() / 3600 <= hi
    )


def associate_zone_to_forecast(
    point_lat: float, point_lon: float, client: GeoglowsClient, *,
    horizon_hours: tuple[float, float] = (3.0, 6.0),
) -> ZoneForecast:
    river_id = client.river_for_point(point_lat, point_lon)
    outlet = client.outlet(river_id)
    series = client.forecast_stats(river_id)
    return ZoneForecast(
        point_lat=point_lat, point_lon=point_lon, river_id=river_id, outlet=outlet,
        series=series, points=points_in_horizon(series, horizon_hours),
    )


class GeoglowsClient(Protocol):
    def river_for_point(self, lat: float, lon: float) -> int: ...
    def outlet(self, river_id: int) -> tuple[float, float]: ...
    def forecast_stats(self, river_id: int, date: str | None = None) -> ForecastSeries: ...
    def forecast_ensembles(self, river_id: int, date: str | None = None) -> dict[str, Any]: ...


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
        date = date or self._latest_date()
        payload = gg.forecast_stats(
            river_id=int(river_id), date=date, format="json", data_source="rest"
        )
        return parse_forecast_stats(payload)

    def forecast_ensembles(self, river_id: int, date: str | None = None) -> dict[str, Any]:
        date = date or self._latest_date()
        payload = gg.forecast_ensembles(
            river_id=int(river_id), date=date, format="json", data_source="rest"
        )
        return parse_forecast_ensembles(payload)

    def _latest_date(self) -> str:
        payload = gg.dates(data_source="rest", format="json")
        dates = payload.get("dates") if isinstance(payload, dict) else payload
        if not dates:
            raise InamhiFormatError("dates: sin fechas de pronóstico")
        return str(dates[0])


class MockGeoglowsClient:
    """Cliente en memoria construido con fixtures grabados (sin red)."""

    def __init__(
        self, *, mapping: dict, forecast_payload: dict | None = None,
        ensemble_payload: dict | None = None,
    ) -> None:
        self._mapping = mapping
        self._forecast_payload = forecast_payload
        self._ensemble_payload = ensemble_payload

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
        if self._forecast_payload is None:
            raise InamhiFormatError("forecaststats: fixture no configurado")
        return parse_forecast_stats(self._forecast_payload)

    def forecast_ensembles(self, river_id: int, date: str | None = None) -> dict[str, Any]:
        self._check_river(river_id)
        if self._ensemble_payload is None:
            raise InamhiFormatError("forecastensembles: fixture no configurado")
        return parse_forecast_ensembles(self._ensemble_payload)
