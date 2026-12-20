"""Gestión manual de particiones de `readings`.

Crea las particiones mensuales futuras que falten y, opcionalmente, elimina las más viejas que la
retención (borra sus lecturas). Requiere DATABASE_URL (o backend/.env).

Uso: python scripts/manage_partitions.py [--months-ahead N] [--drop-older-than MONTHS]
"""
import argparse
import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db.partitions import drop_partitions_older_than, ensure_monthly_partitions
from app.db.session import SessionLocal


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--months-ahead", type=int, default=2,
                    help="meses futuros a asegurar además del actual (default 2)")
    ap.add_argument("--drop-older-than", type=int, default=None, metavar="MONTHS",
                    help="elimina particiones más viejas que esta retención en meses")
    args = ap.parse_args()
    now = datetime.now(UTC)
    with SessionLocal() as s:
        created = ensure_monthly_partitions(s, now, args.months_ahead)
        print(f"creadas: {created or 'ninguna (ya existían)'}")
        if args.drop_older_than is not None:
            dropped = drop_partitions_older_than(s, now, args.drop_older_than)
            print(f"eliminadas (retención {args.drop_older_than} meses): {dropped or 'ninguna'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
