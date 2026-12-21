"""Uso: python scripts/load_seed.py [ruta.geojson]  (por defecto data/seed_zones.geojson)"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db.hydrology_seed import load_hydrology_seed
from app.db.seed import load_zones
from app.db.session import SessionLocal

if __name__ == "__main__":
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parents[1] / "data/seed_zones.geojson"
    with SessionLocal() as s:
        print(f"{load_zones(s, path)} zonas cargadas desde {path}")
        print(load_hydrology_seed(s))
