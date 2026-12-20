"""Ingresa avisos oficiales (origin='official_relay') desde un archivo JSON.

Uso: python scripts/relay_payload.py archivo.json
El JSON puede ser {"alerts": [{...}, ...]} o un objeto único. Requiere DATABASE_URL (o backend/.env).
La fuente real de avisos oficiales está pendiente (ROADMAP, issue `help wanted`).
"""
import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db.session import SessionLocal
from app.relay.official import ingest_payload


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("archivo", type=Path)
    args = ap.parse_args()
    payload = json.loads(args.archivo.read_text(encoding="utf-8"))
    with SessionLocal() as s:
        alerts = ingest_payload(s, payload, datetime.now(UTC))
    for a in alerts:
        print(f"creada {a.cap_identifier} origin=official_relay source_ref={a.source_ref} "
              f"status={a.status}")
    print(f"total nuevas: {len(alerts)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
