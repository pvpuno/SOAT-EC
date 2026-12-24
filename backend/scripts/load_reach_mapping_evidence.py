"""Cargar evidencia CSV revisada de correspondencias tramo--zona."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db.reach_mapping import load_reach_mapping_evidence
from app.db.seed import SeedError
from app.db.session import SessionLocal


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path, help="zone_reach_candidates.csv generado y revisado")
    args = parser.parse_args()
    with SessionLocal() as session:
        try:
            result = load_reach_mapping_evidence(session, args.csv)
        except SeedError as exc:
            session.rollback()
            parser.exit(1, f"Evidencia rechazada: {exc}\n")
    print(
        f"Correspondencias insertadas: {result['mappings']}; "
        f"filas omitidas o duplicadas: {result['skipped']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
