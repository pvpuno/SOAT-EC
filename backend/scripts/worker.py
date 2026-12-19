"""Worker de desarrollo: sondea fuentes, vence alertas y despacha las aprobadas.

ATENCIÓN: los canales son SIMULADOS (MockChannel). Los canales reales (push/SMS/Telegram) aún no
existen; este script sirve para ver el flujo completo en local. Uso:
    python scripts/worker.py --once      # un ciclo
    python scripts/worker.py --every 60  # cada 60 s
"""
import argparse
import logging
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import get_settings
from app.db.session import SessionLocal
from app.dispatcher.base import MockChannel, dispatch_approved, expire_stale
from app.ingestor.inamhi import HttpInamhiClient, MockInamhiClient
from app.pipeline import run_cycle


def cycle_once(client, channels) -> None:
    now = datetime.now(UTC)
    with SessionLocal() as s:
        out = run_cycle(s, client, now)
        expired = expire_stale(s, now)
        sent = dispatch_approved(s, channels, now)
        s.commit()
    print(f"{now:%H:%M:%S} lecturas={out.poll.readings_inserted} propuestas={len(out.alerts)} "
          f"vencidas={expired} despachadas={[r.status for r in sent]} fallos={out.poll.failed}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--every", type=int, default=60)
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO)
    cfg = get_settings()
    if cfg.inamhi_base_url:
        client = HttpInamhiClient(cfg.inamhi_base_url, timeout=cfg.inamhi_timeout_s,
                                  user_agent=cfg.http_user_agent)
    else:
        print("INAMHI_BASE_URL vacío: usando el cliente simulado (sin red).")
        client = MockInamhiClient()
    channels = {n: MockChannel(n) for n in ("push", "telegram", "sms", "siren")}
    print("CANALES SIMULADOS: no se envía nada a nadie.")
    while True:
        cycle_once(client, channels)
        if args.once:
            return 0
        time.sleep(args.every)


if __name__ == "__main__":
    sys.exit(main())
