"""Simulación E2E: inyecta lecturas sobre el umbral y verifica el flujo completo.

Uso: python scripts/simulate_flood.py [--province esmeraldas|guayas|manabi] [--cleanup]
Crea datos con prefijo SIM- (nunca en producción). Requiere el seed cargado.
"""
import argparse
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select, text

from app.config import get_settings
from app.db.models import Rule, Station
from app.db.session import SessionLocal
from app.ingestor.inamhi import MockInamhiClient, RawReading
from app.pipeline import run_cycle
from app.rule_engine.rules import validate_rule

POINTS = {"esmeraldas": (-79.65, 0.96), "guayas": (-79.62, -1.92), "manabi": (-80.45, -1.05)}
RULE = {
    "condition": {"all": [{"station_type": "hidro", "metric": "level_m", "op": ">=",
                           "value_ref": "threshold_alert",
                           "window": {"n": 3, "min_consecutive": 3}}]},
    "action": {"event": "Flood", "severity": "severe", "urgency": "Immediate",
               "target_zones": {"mode": "intersect_buffer", "buffer_m": 3000,
                                "filter": {"vulnerability": {"op": ">=", "value": 0.5}}},
               "channels": ["push"], "message_template": "flood_es_v1", "ttl_hours": 12},
}


def cleanup(s) -> None:
    s.execute(text("DELETE FROM alert_events WHERE alert_id IN "
                   "(SELECT id FROM alerts WHERE rule_id IN (SELECT id FROM rules WHERE name LIKE 'SIM-%'))"))
    s.execute(text("DELETE FROM alerts WHERE rule_id IN (SELECT id FROM rules WHERE name LIKE 'SIM-%')"))
    s.execute(text("DELETE FROM rules WHERE name LIKE 'SIM-%'"))
    s.execute(text("DELETE FROM readings WHERE station_id IN (SELECT id FROM stations WHERE code LIKE 'SIM-%')"))
    s.execute(text("DELETE FROM forecasts WHERE station_id IN (SELECT id FROM stations WHERE code LIKE 'SIM-%')"))
    s.execute(text("DELETE FROM stations WHERE code LIKE 'SIM-%'"))
    s.commit()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--province", default="esmeraldas", choices=POINTS)
    ap.add_argument("--cleanup", action="store_true")
    args = ap.parse_args()
    if get_settings().env == "prod":
        print("Rechazado: la simulación no corre en producción.")
        return 2
    with SessionLocal() as s:
        cleanup(s)
        if args.cleanup:
            print("Datos SIM- eliminados.")
            return 0
        lon, lat = POINTS[args.province]
        code = f"SIM-H-{args.province[:3].upper()}"
        s.execute(text(
            "INSERT INTO stations(code,name,type,source,geom,metric,threshold_warn,threshold_alert,"
            "threshold_crit) VALUES (:c,'Estación simulada','hidro','inamhi',"
            "ST_SetSRID(ST_MakePoint(:lon,:lat),4326),'level_m',3,5,7)"),
            {"c": code, "lon": lon, "lat": lat})
        validate_rule(RULE["condition"], RULE["action"])
        s.add(Rule(name=f"SIM-{args.province}", **RULE))
        s.commit()

        now = datetime.now(UTC)
        client = MockInamhiClient()
        client.readings[code] = [
            RawReading(code, now - timedelta(minutes=15 * i), 4.2 + 0.1 * (2 - i), "m")
            for i in (2, 1, 0)
        ]
        t0 = time.perf_counter()
        summary = run_cycle(s, client, now)
        dt = time.perf_counter() - t0
        print(f"Ciclo en {dt:.2f}s | lecturas nuevas: {summary.poll.readings_inserted} "
              f"| propuestas: {len(summary.alerts)}")
        for a in summary.alerts:
            print(f"  {a.cap_identifier} [{a.status}] {a.severity} -> {a.headline}")
        second = run_cycle(s, client, now)
        print(f"Segundo ciclo (idempotencia/dedup): {len(second.alerts)} propuestas nuevas")
        ok = len(summary.alerts) == 1 and not second.alerts and dt < 30
        print("RESULTADO:", "OK" if ok else "FALLÓ")
        station = s.scalar(select(Station).where(Station.code == code))
        print("Limpia con: python scripts/simulate_flood.py --cleanup" if station else "")
        return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
