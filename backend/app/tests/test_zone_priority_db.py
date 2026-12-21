from datetime import timedelta

import pytest
from sqlalchemy import select

from app.config import Settings
from app.db.models import Rule, Zone
from app.rule_engine.conditions import ReadingPoint
from app.rule_engine.evaluator import evaluate_rule, load_station
from app.rule_engine.geo import target_zones
from app.tests.common import NOW

pytestmark = pytest.mark.db


def test_dos_zonas_con_distinto_peso_producen_distinta_prioridad(s, monkeypatch):
    rule = s.scalar(select(Rule))
    loaded = load_station(s, "H1", NOW)
    assert rule is not None and loaded is not None
    station, ctx = loaded
    ctx.readings = [
        ReadingPoint(NOW - timedelta(minutes=30), 6.0),
        ReadingPoint(NOW - timedelta(minutes=15), 6.0),
        ReadingPoint(NOW, 6.0),
    ]
    zones = {
        zone.code: zone
        for zone in s.scalars(
            select(Zone).where(Zone.code.in_(["ESM-ESMER-01", "GYE-NOBOL-01"]))
        ).all()
    }
    for code, weight in (("ESM-ESMER-01", 0.1), ("GYE-NOBOL-01", 0.5)):
        zones[code].vulnerability = 0.8
        zones[code].vuln_weight = weight
    s.flush()
    targets = [
        target
        for target in target_zones(s, station.id, 400_000, 0.5)
        if target.code in zones
    ]
    assert {target.code for target in targets} == set(zones)
    monkeypatch.setattr(
        "app.rule_engine.evaluator.geo.target_zones", lambda *args, **kwargs: targets
    )

    proposal = evaluate_rule(s, rule, station, ctx, NOW, Settings(vuln_weight=0.25))

    assert proposal is not None
    priorities = {item["code"]: item["response_priority"] for item in proposal.evidence["zones"]}
    assert priorities["ESM-ESMER-01"] == pytest.approx(1.08)
    assert priorities["GYE-NOBOL-01"] == pytest.approx(1.40)
    assert priorities["ESM-ESMER-01"] != priorities["GYE-NOBOL-01"]
