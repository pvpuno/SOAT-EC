"""Uso: python scripts/load_seed.py [ruta.geojson] [--reach-mapping-csv ruta.csv]."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db.hydrology_seed import load_hydrology_seed
from app.db.reach_mapping import load_reach_mapping_evidence
from app.db.seed import load_zones
from app.db.session import SessionLocal


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "geojson",
        nargs="?",
        type=Path,
        default=Path(__file__).parents[1] / "data/seed_zones.geojson",
    )
    parser.add_argument("--reach-mapping-csv", type=Path)
    args = parser.parse_args()
    with SessionLocal() as session:
        print(f"{load_zones(session, args.geojson)} zonas cargadas desde {args.geojson}")
        print(load_hydrology_seed(session))
        if args.reach_mapping_csv:
            print(load_reach_mapping_evidence(session, args.reach_mapping_csv))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
