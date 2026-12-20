"""Conector INAMHI.

IMPORTANTE: el contrato JSON de abajo es una SUPOSICIÓN de trabajo para poder desarrollar con
mocks. Antes de usarlo contra el servicio real hay que (1) revisar la documentación y los
términos de uso de INAMHI y (2) adaptar SOLO `parse_readings`/`parse_forecast` y las rutas de
`HttpInamhiClient`; el resto del sistema depende de `RawReading`/`RawForecast`.

Investigación de fuentes reales (2026-12-20) en `docs/FUENTES_DATOS.md`: geoservicios WFS
(GeoNode), servicios/alertas (WordPress + boletines PDF) y datosabiertos.gob.ec. Falta validar el
endpoint de niveles de río en tiempo real del visor y las licencias por dataset/capa.

Contrato supuesto:
  GET {base}/stations/{code}/readings?since=<iso>
      {"readings": [{"ts": "2026-12-18T14:00:00-05:00", "value": 3.42, "unit": "m"}]}
  GET {base}/stations/{code}/forecast
      {"forecast": [{"valid_from": "...", "valid_to": "...", "precip_mm": 12.5}]}
Las marcas de tiempo sin zona horaria se interpretan como America/Guayaquil.
"""
from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol
from zoneinfo import ZoneInfo

import httpx

log = logging.getLogger(__name__)
LOCAL_TZ = ZoneInfo("America/Guayaquil")


class InamhiError(RuntimeError):
    pass


class InamhiFormatError(InamhiError):
    pass


@dataclass(frozen=True)
class RawReading:
    station_code: str
    ts: datetime
    value: float
    unit: str | None = None
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class RawForecast:
    station_code: str
    valid_from: datetime
    valid_to: datetime
    precip_mm: float
    raw: dict[str, Any] = field(default_factory=dict)


class InamhiClient(Protocol):
    def fetch_readings(self, code: str, since: datetime | None) -> list[RawReading]: ...
    def fetch_forecast(self, code: str) -> list[RawForecast]: ...


def _parse_dt(value: Any) -> datetime:
    dt = datetime.fromisoformat(str(value))
    return dt if dt.tzinfo else dt.replace(tzinfo=LOCAL_TZ)


def parse_readings(code: str, payload: Any) -> list[RawReading]:
    if not isinstance(payload, dict) or not isinstance(payload.get("readings"), list):
        raise InamhiFormatError(f"{code}: respuesta sin lista 'readings'")
    out, skipped = [], 0
    for item in payload["readings"]:
        try:
            out.append(RawReading(code, _parse_dt(item["ts"]), float(item["value"]),
                                  item.get("unit"), dict(item)))
        except (KeyError, TypeError, ValueError):
            skipped += 1
    if skipped:
        log.warning("%s: %d lecturas malformadas omitidas", code, skipped)
    return out


def parse_forecast(code: str, payload: Any) -> list[RawForecast]:
    if not isinstance(payload, dict) or not isinstance(payload.get("forecast"), list):
        raise InamhiFormatError(f"{code}: respuesta sin lista 'forecast'")
    out, skipped = [], 0
    for item in payload["forecast"]:
        try:
            vf, vt = _parse_dt(item["valid_from"]), _parse_dt(item["valid_to"])
            mm = float(item["precip_mm"])
            if vt <= vf or mm < 0:
                raise ValueError
            out.append(RawForecast(code, vf, vt, mm, dict(item)))
        except (KeyError, TypeError, ValueError):
            skipped += 1
    if skipped:
        log.warning("%s: %d puntos de pronóstico omitidos", code, skipped)
    return out


class HttpInamhiClient:
    """Cliente HTTP educado: timeout, reintentos con backoff y User-Agent identificable."""

    def __init__(
        self,
        base_url: str,
        *,
        timeout: float = 10.0,
        retries: int = 3,
        backoff: float = 0.5,
        user_agent: str = "SOAT-EC-community/0.1",
        client: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.retries, self.backoff, self._sleep = retries, backoff, sleep
        self._http = client or httpx.Client(timeout=timeout, headers={"User-Agent": user_agent})

    def _get(self, path: str, params: dict | None = None) -> Any:
        last: Exception | None = None
        for attempt in range(self.retries):
            try:
                r = self._http.get(f"{self.base_url}{path}", params=params)
                if r.status_code == 429 or r.status_code >= 500:
                    raise InamhiError(f"HTTP {r.status_code} en {path}")
                if r.status_code >= 400:
                    raise InamhiFormatError(f"HTTP {r.status_code} en {path} (no se reintenta)")
                return r.json()
            except InamhiFormatError:
                raise
            except (httpx.TransportError, InamhiError, ValueError) as exc:
                last = exc
                if attempt < self.retries - 1:
                    self._sleep(self.backoff * 2**attempt)
        raise InamhiError(f"{path}: falló tras {self.retries} intentos: {last}")

    def fetch_readings(self, code: str, since: datetime | None) -> list[RawReading]:
        params = {"since": since.isoformat()} if since else None
        return parse_readings(code, self._get(f"/stations/{code}/readings", params))

    def fetch_forecast(self, code: str) -> list[RawForecast]:
        return parse_forecast(code, self._get(f"/stations/{code}/forecast"))


class MockInamhiClient:
    """Cliente en memoria para desarrollo sin red y para tests."""

    def __init__(self) -> None:
        self.readings: dict[str, list[RawReading]] = {}
        self.forecasts: dict[str, list[RawForecast]] = {}

    def fetch_readings(self, code: str, since: datetime | None) -> list[RawReading]:
        return [r for r in self.readings.get(code, []) if since is None or r.ts > since]

    def fetch_forecast(self, code: str) -> list[RawForecast]:
        return list(self.forecasts.get(code, []))
