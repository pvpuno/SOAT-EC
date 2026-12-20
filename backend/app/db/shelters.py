"""Carga idempotente de albergues desde GeoJSON (upsert por `name`)."""
import json
from pathlib import Path

from shapely.geometry import shape
from sqlalchemy import text
from sqlalchemy.orm import Session

# Bounding box de Ecuador para detectar coordenadas invertidas (misma regla que las zonas)
LON_RANGE = (-92.5, -75.0)
LAT_RANGE = (-5.1, 1.8)
REQUIRED = ("name", "capacity", "status")
STATUSES = {"active", "full", "closed"}


class ShelterSeedError(ValueError):
    pass


def validate_feature(f: dict) -> None:
    props = f.get("properties", {})
    missing = [k for k in REQUIRED if props.get(k) is None or props.get(k) == ""]
    if missing:
        raise ShelterSeedError(f"{props.get('name', '?')}: faltan propiedades {missing}")
    if props["status"] not in STATUSES:
        raise ShelterSeedError(f"{props['name']}: status inválido {props['status']!r}")
    capacity, occupied = props["capacity"], props.get("occupied") or 0
    if not isinstance(capacity, int) or capacity < 0:
        raise ShelterSeedError(f"{props['name']}: capacity inválida")
    if not isinstance(occupied, int) or not 0 <= occupied <= capacity:
        raise ShelterSeedError(f"{props['name']}: occupied fuera de 0..capacity")
    geom = shape(f["geometry"])
    if geom.geom_type != "Point":
        raise ShelterSeedError(f"{props['name']}: se esperaba Point, no {geom.geom_type}")
    if not (LON_RANGE[0] <= geom.x <= LON_RANGE[1] and LAT_RANGE[0] <= geom.y <= LAT_RANGE[1]):
        raise ShelterSeedError(f"{props['name']}: fuera de Ecuador (¿lat/lon invertidos?)")


def load_features(path: Path) -> list[dict]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    feats = data["features"]
    names = [f["properties"]["name"] for f in feats]
    if len(names) != len(set(names)):
        raise ShelterSeedError("nombres de albergue duplicados")
    for f in feats:
        validate_feature(f)
    return feats


def load_shelters(session: Session, path: Path) -> int:
    feats = load_features(path)
    for f in feats:
        p = f["properties"]
        params = {"name": p["name"], "geom": json.dumps(f["geometry"]),
                  "capacity": p["capacity"], "occupied": p.get("occupied") or 0,
                  "status": p["status"], "contact": p.get("contact")}
        existing = session.execute(text("SELECT id FROM shelters WHERE name = :name"),
                                   {"name": p["name"]}).scalar()
        if existing:
            session.execute(text("""
                UPDATE shelters SET geom = ST_SetSRID(ST_GeomFromGeoJSON(:geom), 4326),
                    capacity = :capacity, occupied = :occupied, status = :status,
                    contact = :contact, updated_at = now()
                WHERE id = :id"""), {**params, "id": existing})
        else:
            session.execute(text("""
                INSERT INTO shelters (name, geom, capacity, occupied, status, contact)
                VALUES (:name, ST_SetSRID(ST_GeomFromGeoJSON(:geom), 4326),
                        :capacity, :occupied, :status, :contact)"""), params)
    session.commit()
    return len(feats)
