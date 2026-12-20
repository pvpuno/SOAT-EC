"""Uso: python scripts/load_shelters.py [ruta.geojson]  (por defecto data/seed_shelters.geojson)"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db.session import SessionLocal
from app.db.shelters import load_shelters

if __name__ == "__main__":
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parents[1] / "data/seed_shelters.geojson"
    with SessionLocal() as s:
        print(f"{load_shelters(s, path)} albergues cargados desde {path}")
