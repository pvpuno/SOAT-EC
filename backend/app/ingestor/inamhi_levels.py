"""Conector CASTEHR (visor INAMHI) para inventario de estaciones e índices climáticos mensuales.

Fuente pública identificada el 2026-12-20 (detalle en docs/FUENTES_DATOS.md). La app Angular del
visor usa esta API sin autenticación para estos GET:

  GET {base}/castehr/stationsInventory/                        -> metadata de estaciones
  GET {base}/castehr/stationIndexSeriesInventory/{station_id}/ -> índices por estación
  GET {base}/castehr/monthIndexDataByLapse/{st}/{idx}/1/yIni=.. -> serie mensual (date YYYYMM)

ADVERTENCIAS de la fuente:
- NO son niveles de río en tiempo real: son índices climáticos mensuales de sequía
  (SPI, SSMI, SNDVI, STI, SPEI, Monitor), con datos históricos (p. ej. 2021–2025).
- Los campos `latitude`/`longitude` del JSON aparecen INVERTIDOS; `_normalize_coords` los corrige
  validándolos contra el bounding box de Ecuador.
- HTTP sobre IP pública, sin SLA ni licencia explícita: requiere autorización escrita de INAMHI
  antes de uso en producción. El orden de los segmentos de `monthIndexDataByLapse` se inferió del
  bundle de la app y se verificó solo para la estación 1; confirmarlo con INAMHI.

Patrón igual que ingestor/inamhi.py: `HttpLevelsClient` hereda el cliente HTTP educado (timeout,
reintentos, User-Agent) y `MockLevelsClient` trabaja con payloads grabados. Los tests usan fixtures
de backend/app/tests/fixtures/, sin red.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from app.ingestor.inamhi import LOCAL_TZ, HttpInamhiClient, InamhiFormatError, RawReading

log = logging.getLogger(__name__)

DEFAULT_BASE_URL = "http://200.110.94.20:8000"
LON_RANGE = (-92.5, -75.0)  # mismo bounding box de Ecuador que los seeds
LAT_RANGE = (-5.1, 1.8)


@dataclass(frozen=True)
class StationRef:
    id: int
    code: str
    name: str
    lat: float | None
    lng: float | None
    is_virtual: bool
    coordinates_swapped: bool


@dataclass(frozen=True)
class IndexSeriesRef:
    id_idx: int
    indice: str
    year_ini: int | None
    year_fin: int | None
    res_temp: str | None


def _normalize_coords(lat_raw: Any, lng_raw: Any) -> tuple[float | None, float | None, bool]:
    """Devuelve (lat, lng, swapped); (None, None, False) si no se pueden validar."""
    try:
        a, b = float(lat_raw), float(lng_raw)
    except (TypeError, ValueError):
        return None, None, False
    if LON_RANGE[0] <= a <= LON_RANGE[1] and LAT_RANGE[0] <= b <= LAT_RANGE[1]:
        return b, a, True  # el campo 'latitude' contiene longitudes y viceversa
    if LAT_RANGE[0] <= a <= LAT_RANGE[1] and LON_RANGE[0] <= b <= LON_RANGE[1]:
        return a, b, False
    return None, None, False


def parse_inventory(payload: Any) -> list[StationRef]:
    if not isinstance(payload, list):
        raise InamhiFormatError("stationsInventory: se esperaba una lista JSON")
    out, skipped = [], 0
    for item in payload:
        try:
            lat, lng, swapped = _normalize_coords(item.get("latitude"), item.get("longitude"))
            out.append(StationRef(id=int(item["id"]), code=str(item.get("code1") or item["name"]),
                                  name=str(item.get("name") or item.get("code1")), lat=lat, lng=lng,
                                  is_virtual=bool(item.get("is_virtual")),
                                  coordinates_swapped=swapped))
        except (KeyError, TypeError, ValueError):
            skipped += 1
    if skipped:
        log.warning("stationsInventory: %d estaciones malformadas omitidas", skipped)
    return out


def parse_index_series_inventory(payload: Any) -> list[IndexSeriesRef]:
    if not isinstance(payload, list):
        raise InamhiFormatError("stationIndexSeriesInventory: se esperaba una lista JSON")
    out, skipped = [], 0
    for item in payload:
        try:
            out.append(IndexSeriesRef(
                id_idx=int(item["id_idx"]), indice=str(item["indice"]),
                year_ini=item.get("año_ini", item.get("year_ini")),
                year_fin=item.get("año_fin", item.get("year_fin")),
                res_temp=item.get("res_temp")))
        except (KeyError, TypeError, ValueError):
            skipped += 1
    if skipped:
        log.warning("stationIndexSeriesInventory: %d series malformadas omitidas", skipped)
    return out


def parse_month_series(payload: Any, *, index: str,
                       station_code: str | None = None) -> list[RawReading]:
    """Convierte la serie mensual en `RawReading` (ts = primer día del mes, America/Guayaquil).

    Los valores `"NA"` (meses sin dato) se omiten; `unit` lleva el nombre del índice (SPI, SPEI…).
    """
    if not isinstance(payload, list) or not payload or not isinstance(payload[0], dict):
        raise InamhiFormatError("monthIndexDataByLapse: formato inesperado")
    block = payload[0]
    datos = block.get("datos")
    if not isinstance(datos, list):
        raise InamhiFormatError("monthIndexDataByLapse: bloque sin lista 'datos'")
    if station_code is None:
        estacion = block.get("estacion") or []
        station_code = estacion[0].get("code") if estacion else "DESCONOCIDA"
    out, skipped = [], 0
    for item in datos:
        try:
            if str(item.get("value")) == "NA":
                continue
            raw_date = str(item["date"])
            ts = datetime(int(raw_date[:4]), int(raw_date[4:6]), 1, tzinfo=LOCAL_TZ)
            out.append(RawReading(station_code, ts, float(item["value"]), index, dict(item)))
        except (KeyError, TypeError, ValueError):
            skipped += 1
    if skipped:
        log.warning("monthIndexDataByLapse: %d puntos malformados omitidos", skipped)
    return out


class LevelsClient(Protocol):
    def fetch_inventory(self) -> list[StationRef]: ...
    def fetch_index_series(self, station_id: int) -> list[IndexSeriesRef]: ...
    def fetch_month_series(self, station_id: int, index_id: int, index_name: str, *,
                           year_ini: int, month_ini: int, year_end: int,
                           month_end: int) -> list[RawReading]: ...


class HttpLevelsClient(HttpInamhiClient):
    """Cliente HTTP real de la API CASTEHR (hereda timeout, reintentos y User-Agent)."""

    def __init__(self, base_url: str = DEFAULT_BASE_URL, **kwargs: Any) -> None:
        super().__init__(base_url, **kwargs)

    def fetch_inventory(self) -> list[StationRef]:
        return parse_inventory(self._get("/castehr/stationsInventory/"))

    def fetch_index_series(self, station_id: int) -> list[IndexSeriesRef]:
        return parse_index_series_inventory(
            self._get(f"/castehr/stationIndexSeriesInventory/{station_id}/"))

    def fetch_month_series(self, station_id: int, index_id: int, index_name: str, *,
                           year_ini: int, month_ini: int, year_end: int,
                           month_end: int) -> list[RawReading]:
        path = (f"/castehr/monthIndexDataByLapse/{station_id}/{index_id}/1"
                f"/yIni={year_ini}/mIni={month_ini:02d}/yEnd={year_end}/mEnd={month_end:02d}/")
        return parse_month_series(self._get(path), index=index_name)


class MockLevelsClient:
    """Cliente en memoria construido con payloads grabados (fixtures), sin red."""

    def __init__(self, *, inventory_payload: Any = None, index_series_payload: Any = None,
                 month_series_payload: Any = None) -> None:
        self._inventory = inventory_payload if inventory_payload is not None else []
        self._index_series = index_series_payload if index_series_payload is not None else []
        self._month_series = month_series_payload if month_series_payload is not None else []

    def fetch_inventory(self) -> list[StationRef]:
        return parse_inventory(self._inventory)

    def fetch_index_series(self, station_id: int) -> list[IndexSeriesRef]:
        return parse_index_series_inventory(self._index_series)

    def fetch_month_series(self, station_id: int, index_id: int, index_name: str, *,
                           year_ini: int, month_ini: int, year_end: int,
                           month_end: int) -> list[RawReading]:
        return parse_month_series(self._month_series, index=index_name)
