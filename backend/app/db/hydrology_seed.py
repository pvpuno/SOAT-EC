"""Carga idempotente de candidatos tramo--zona y cobertura de pronóstico."""
from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Zone, ZoneForecastCoverage, ZoneReachMapping
from app.db.seed import SeedError

DEFAULT_PATH = Path(__file__).parents[2] / "data/hydrology_seed.json"
NUMERIC_FIELDS = {
    "distance_km",
    "network_distance_km",
    "travel_time_h",
    "contributing_area_fraction",
}


def _zone(code: str, zones: dict[str, Zone]) -> Zone:
    zone = zones.get(code)
    if zone is None:
        raise SeedError(f"{code}: zona no cargada; ejecute primero data/seed_zones.geojson")
    return zone


def _values(item: dict[str, Any]) -> dict[str, Any]:
    values = {key: value for key, value in item.items() if key != "zone_code"}
    for key in NUMERIC_FIELDS:
        if values.get(key) is not None:
            values[key] = Decimal(str(values[key]))
    return values


def load_hydrology_seed(session: Session, path: Path = DEFAULT_PATH) -> dict[str, int]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    zones = {zone.code: zone for zone in session.scalars(select(Zone)).all()}
    inserted = {"mappings": 0, "coverage": 0}

    for item in data.get("zone_reach_mapping", []):
        zone = _zone(item["zone_code"], zones)
        river_id = str(item["river_id"])
        relation_type = item["relation_type"]
        existing = session.scalar(
            select(ZoneReachMapping).where(
                ZoneReachMapping.zone_id == zone.id,
                ZoneReachMapping.river_id == river_id,
                ZoneReachMapping.relation_type == relation_type,
            )
        )
        if existing is not None:
            continue
        values = _values(item)
        session.add(
            ZoneReachMapping(
                zone_id=zone.id,
                river_id=river_id,
                relation_type=relation_type,
                distance_km=values.get("distance_km"),
                network_distance_km=values.get("network_distance_km"),
                travel_time_h=values.get("travel_time_h"),
                contributing_area_fraction=values.get("contributing_area_fraction"),
                strahler_order=values.get("strahler_order"),
                confidence=values["confidence"],
                validation_status="pending",
                validated_by=None,
                validated_at=None,
                activation_allowed=False,
                source_network_version=values.get("source_network_version"),
                notes=values.get("notes"),
            )
        )
        inserted["mappings"] += 1

    for item in data.get("zone_forecast_coverage", []):
        zone = _zone(item["zone_code"], zones)
        existing = session.get(ZoneForecastCoverage, zone.id)
        if existing is not None:
            continue
        session.add(
            ZoneForecastCoverage(
                zone_id=zone.id,
                coverage_status=item["coverage_status"],
                last_validation=None,
                reason=item.get("reason"),
            )
        )
        inserted["coverage"] += 1

    session.commit()
    return inserted
