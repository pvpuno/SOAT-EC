"""Carga idempotente de zonas desde GeoJSON (upsert por `code`)."""
import json
from pathlib import Path

from shapely.geometry import shape
from sqlalchemy import text
from sqlalchemy.orm import Session

# Bounding box de Ecuador (continental + Galápagos) para detectar coordenadas invertidas
LON_RANGE = (-92.5, -75.0)
LAT_RANGE = (-5.1, 1.8)
REQUIRED = ("code", "name", "province", "canton")


class SeedError(ValueError):
    pass


def validate_feature(f: dict) -> None:
    props = f.get("properties", {})
    missing = [k for k in REQUIRED if not props.get(k)]
    if missing:
        raise SeedError(f"{props.get('code', '?')}: faltan propiedades {missing}")
    geom = shape(f["geometry"])
    code = props["code"]
    if geom.geom_type != "Polygon":
        raise SeedError(f"{code}: se esperaba Polygon, no {geom.geom_type}")
    if not geom.is_valid:
        raise SeedError(f"{code}: geometría inválida")
    minx, miny, maxx, maxy = geom.bounds
    if not (LON_RANGE[0] <= minx and maxx <= LON_RANGE[1] and LAT_RANGE[0] <= miny and maxy <= LAT_RANGE[1]):
        raise SeedError(f"{code}: fuera de Ecuador (¿lat/lon invertidos?)")
    v = props.get("vulnerability")
    if v is not None and not 0 <= v <= 1:
        raise SeedError(f"{code}: vulnerability fuera de 0..1")


def load_features(path: Path) -> list[dict]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    feats = data["features"]
    codes = [f["properties"]["code"] for f in feats]
    if len(codes) != len(set(codes)):
        raise SeedError("códigos de zona duplicados")
    for f in feats:
        validate_feature(f)
    return feats


UPSERT = text("""
INSERT INTO zones (code, name, province, canton, parish, geom, population, vulnerability, data_quality)
VALUES (:code, :name, :province, :canton, :parish,
        ST_SetSRID(ST_GeomFromGeoJSON(:geom), 4326), :population, :vulnerability, :dq)
ON CONFLICT (code) DO UPDATE SET
  name = EXCLUDED.name, province = EXCLUDED.province, canton = EXCLUDED.canton,
  parish = EXCLUDED.parish, geom = EXCLUDED.geom, population = EXCLUDED.population,
  vulnerability = EXCLUDED.vulnerability, data_quality = EXCLUDED.data_quality
""")


def load_zones(session: Session, path: Path) -> int:
    feats = load_features(path)
    for f in feats:
        p = f["properties"]
        session.execute(UPSERT, {
            "code": p["code"], "name": p["name"], "province": p["province"],
            "canton": p["canton"], "parish": p.get("parish"),
            "geom": json.dumps(f["geometry"]), "population": p.get("population"),
            "vulnerability": p.get("vulnerability"), "dq": p.get("data_quality", "placeholder"),
        })
    session.commit()
    return len(feats)
