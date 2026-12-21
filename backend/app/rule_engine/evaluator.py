"""Orquestación del motor de reglas: carga datos, evalúa por zona y crea propuestas.

Toda propuesta nace en estado `pending`: en modo comunitario un moderador siempre decide.
Pendiente (ver ROADMAP): renovar/escalar con CAP `Update` cuando una alerta vigente sube de
severidad o vence con el evento aún activo.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.cap.generator import CapError, generate_for_alert
from app.cap.identifiers import next_cap_identifier
from app.config import Settings, get_settings
from app.db.models import Alert, AlertZone, AuditLog, Rule, Station
from app.moderation import required_approvals
from app.rule_engine import dedup, geo
from app.rule_engine.conditions import (
    ForecastPoint,
    ReadingPoint,
    StationCtx,
    eval_condition,
    hazard_threshold,
    primary_leaf,
    rearmed,
    response_priority,
    zone_vuln_weight,
)
from app.rule_engine.rules import RuleError, validate_rule
from app.rule_engine.templates import render

log = logging.getLogger(__name__)
HISTORY = 20
UNITS = {"level_m": "m", "precip_mm_h": "mm/h"}


@dataclass
class AlertProposal:
    rule: Rule
    station_code: str
    metric: str
    zones: list[geo.ZoneTarget]
    evidence: dict[str, Any]
    response_priority: float = 1.0


def load_station(session: Session, code: str, now: datetime) -> tuple[Station, StationCtx] | None:
    st = session.scalar(select(Station).where(Station.code == code))
    if st is None:
        return None
    rows = session.execute(text(
        "SELECT ts, value FROM readings WHERE station_id = :id AND quality = 'ok' "
        "ORDER BY ts DESC LIMIT :n"), {"id": st.id, "n": HISTORY}).all()
    readings = [ReadingPoint(r.ts, float(r.value)) for r in reversed(rows)]
    frows = session.execute(text(
        "SELECT valid_from, valid_to, precip_mm, source FROM forecasts "
        "WHERE station_id = :id AND valid_to > :now"), {"id": st.id, "now": now}).all()
    forecasts = [ForecastPoint(r.valid_from, r.valid_to, float(r.precip_mm), r.source)
                 for r in frows]
    thresholds = {k: (float(getattr(st, k)) if getattr(st, k) is not None else None)
                  for k in ("threshold_warn", "threshold_alert", "threshold_crit")}
    return st, StationCtx(st.code, st.type, st.metric, thresholds, readings, forecasts)


def evaluate_rule(
    session: Session, rule: Rule, station: Station, ctx: StationCtx, now: datetime,
    settings: Settings,
) -> AlertProposal | None:
    if not ctx.readings or now - ctx.readings[-1].ts > timedelta(minutes=settings.stale_after_min):
        return None  # estación sin datos recientes: nunca dispara reglas
    action, cond = rule.action, rule.condition
    tz = action["target_zones"]
    vf = tz.get("filter", {}).get("vulnerability")
    min_vuln = vf["value"] if vf and vf["op"] in (">=", ">") else None
    candidates = geo.target_zones(session, station.id, tz["buffer_m"], min_vuln)
    weights = {z.id: zone_vuln_weight(z, settings.vuln_weight) for z in candidates}
    hits = [z for z in candidates
            if eval_condition(cond, ctx, z.vulnerability, weights[z.id], now)]
    if not hits:
        return None

    blocked = dedup.blocked_zone_ids(session, rule.id, [z.id for z in hits],
                                     rule.cooldown_min, now)
    hits = [z for z in hits if z.id not in blocked]

    leaf = primary_leaf(cond)
    if leaf:
        base = ctx.thresholds.get(leaf["value_ref"])
        kept = []
        for z in hits:
            last = dedup.last_alert_at(session, rule.id, z.id)
            if last is not None and base is not None:
                since = [r.value for r in ctx.readings if r.ts > last]
                if not rearmed(since, hazard_threshold(base)):
                    continue  # el evento sigue activo: no repetir hasta re-armar
            kept.append(z)
        hits = kept
    if not hits:
        return None

    zones_evidence = []
    for z in hits:
        item: dict[str, Any] = {
            "code": z.code,
            "vulnerability": z.vulnerability,
            "vulnerability_score": z.vulnerability,
            "vuln_weight": weights[z.id],
            "response_priority": round(response_priority(z.vulnerability, weights[z.id]), 3),
        }
        if leaf and ctx.thresholds.get(leaf["value_ref"]) is not None:
            item["hazard_threshold"] = round(hazard_threshold(ctx.thresholds[leaf["value_ref"]]), 3)
            item["threshold_metric"] = ctx.threshold_metric
        zones_evidence.append(item)
    priority = max((item["response_priority"] for item in zones_evidence), default=1.0)
    evidence: dict[str, Any] = {
        "station": ctx.code, "metric": ctx.metric,
        "threshold_metric": ctx.threshold_metric,
        "readings": [{"ts": r.ts.isoformat(), "value": r.value} for r in ctx.readings[-5:]],
        "base_thresholds": ctx.thresholds,
        "zones": zones_evidence,
        "response_priority": priority,
    }
    return AlertProposal(rule, ctx.code, ctx.metric, hits, evidence, priority)


def create_alert(
    session: Session, prop: AlertProposal, now: datetime, settings: Settings | None = None
) -> Alert:
    a = prop.rule.action
    last = prop.evidence["readings"][-1]["value"]
    text_ = render(
        a.get("message_template", "flood_es_v1"),
        places=", ".join(z.name for z in prop.zones), station=prop.station_code,
        value=f"{last:g}", unit=UNITS.get(prop.metric, ""),
    )
    alert = Alert(
        cap_identifier=next_cap_identifier(session, now), origin="community_rule",
        rule_id=prop.rule.id, status="pending", created_at=now, severity=a["severity"], urgency=a["urgency"],
        certainty=a.get("certainty", "Likely"), event=a["event"], evidence=prop.evidence,
        response_type=a.get("response_type", "Prepare"), response_priority=prop.response_priority,
        approvals_required=required_approvals(
            a["severity"], a.get("response_type", "Prepare"), settings),
        expires_at=now + timedelta(hours=a.get("ttl_hours", 12)), **text_,
    )
    session.add(alert)
    session.flush()
    session.add_all(AlertZone(alert_id=alert.id, zone_id=z.id) for z in prop.zones)
    session.flush()
    # El moderador ve exactamente el mensaje que saldría (validado contra el XSD)
    alert.cap_xml = generate_for_alert(session, alert, now, settings)
    session.add(AuditLog(
        actor="system:rule-engine", role="system", action="propose", entity="alert",
        entity_id=str(alert.id),
        after={"cap_identifier": alert.cap_identifier, "rule_id": str(prop.rule.id),
               "zones": [z.code for z in prop.zones]},
    ))
    return alert


def run_rules_for_station(
    session: Session, station_code: str, now: datetime | None = None,
    settings: Settings | None = None,
) -> list[Alert]:
    now = now or datetime.now(UTC)
    settings = settings or get_settings()
    loaded = load_station(session, station_code, now)
    if loaded is None:
        return []
    station, ctx = loaded
    created: list[Alert] = []
    for rule in session.scalars(select(Rule).where(Rule.enabled.is_(True))):
        try:
            validate_rule(rule.condition, rule.action, rule.auto_approve)
        except RuleError as exc:
            log.error("regla %s inválida, se omite: %s", rule.id, exc)
            continue
        # Serializa evaluaciones concurrentes de la misma regla (evita alertas duplicadas)
        session.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"),
                        {"k": f"rule:{rule.id}"})
        prop = evaluate_rule(session, rule, station, ctx, now, settings)
        if prop:
            try:
                with session.begin_nested():  # un CAP inválido descarta solo esta alerta
                    created.append(create_alert(session, prop, now, settings))
            except CapError as exc:
                log.error("no se pudo generar CAP para la regla %s: %s", rule.id, exc)
    session.commit()
    return created
