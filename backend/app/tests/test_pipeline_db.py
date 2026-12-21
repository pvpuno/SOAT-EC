"""Flujo completo contra PostGIS: ingesta -> reglas -> CAP -> moderación -> despacho simulado.
Requiere TEST_DATABASE_URL (fixtures `engine` y `s` en conftest.py)."""
import time
from datetime import timedelta

import pytest
from sqlalchemy import text

from app.config import Settings
from app.db.models import Rule
from app.ingestor.inamhi import MockInamhiClient, RawForecast
from app.pipeline import run_cycle
from app.rule_engine.evaluator import run_rules_for_station
from app.tests.common import ACTION, LEAF, NOW, approve_quorum, cycle, readings

pytestmark = pytest.mark.db


def test_umbral_superado_genera_propuesta_pendiente(s):
    t0 = time.perf_counter()
    out = cycle(s, [5.2, 5.3, 5.5])  # superan el umbral físico base de 5.0 m
    assert time.perf_counter() - t0 < 30
    (a,) = out.alerts
    assert a.status == "pending" and a.origin == "community_rule"
    assert a.cap_identifier == "SOAT-EC-20261218-0001"
    assert a.headline.startswith("[NO OFICIAL]") and "911" in a.description
    zones = s.execute(text("SELECT z.code FROM alert_zones az JOIN zones z ON z.id=az.zone_id")).all()
    assert [z.code for z in zones] == ["ESM-ESMER-01"]  # buffer de 3 km en metros
    assert a.evidence["zones"][0]["hazard_threshold"] == pytest.approx(5.0)
    assert a.evidence["zones"][0]["response_priority"] > 1.0
    audit = s.execute(text("SELECT action, actor FROM audit_log")).all()
    assert audit == [("propose", "system:rule-engine")]


def test_pico_aislado_no_genera_alerta(s):
    assert cycle(s, [3.0, 3.1, 6.0]).alerts == []


def test_ingesta_idempotente_y_sin_duplicar_alertas(s):
    first = cycle(s, [5.2, 5.3, 5.5])
    second = cycle(s, [5.2, 5.3, 5.5])
    assert len(first.alerts) == 1 and second.alerts == []
    assert second.poll.readings_inserted == 0
    assert s.execute(text("SELECT count(*) FROM readings")).scalar() == 3
    assert s.execute(text("SELECT count(*) FROM alerts")).scalar() == 1


def test_cooldown_y_vigencia_bloquean_nuevas_propuestas(s):
    cycle(s, [5.2, 5.3, 5.5])
    later = NOW + timedelta(hours=2)  # alerta aún vigente (ttl 12 h)
    assert cycle(s, [5.6, 5.7, 5.8], now=later).alerts == []


def test_histeresis_tras_expirar_exige_rearme(s):
    cycle(s, [5.2, 5.3, 5.5])
    s.execute(text("UPDATE alerts SET status='expired', created_at=created_at - interval '5 hours'"))
    s.commit()
    later = NOW + timedelta(hours=3)
    assert cycle(s, [5.6, 5.7, 5.8], now=later).alerts == []   # nunca bajó: sigue el evento
    t2 = later + timedelta(hours=1)
    cycle(s, [3.0, 3.1, 3.2], now=t2)                          # re-armado (< 0.9 x 5.0)
    t3 = t2 + timedelta(hours=1)
    assert len(cycle(s, [5.6, 5.7, 5.8], now=t3).alerts) == 1


def test_estacion_obsoleta_no_dispara(s):
    old = NOW - timedelta(hours=3)
    c = MockInamhiClient()
    c.readings["H1"] = readings([9.0, 9.0, 9.0], old)
    assert run_cycle(s, c, old).alerts  # con datos frescos sí dispara...
    s.execute(text("TRUNCATE alert_zones, alerts, audit_log CASCADE"))
    s.commit()
    assert run_rules_for_station(s, "H1", NOW, Settings()) == []  # ...3 h después, no


def test_lecturas_malas_se_guardan_pero_no_cuentan(s):
    out = cycle(s, [4.5, 4.6, -5.0, 99.0])
    assert out.alerts == []
    q = dict(s.execute(text("SELECT quality, count(*) FROM readings GROUP BY quality")).all())
    assert q == {"ok": 2, "bad": 2}


def test_regla_con_pronostico(s):
    s.execute(text("DELETE FROM rules"))
    s.add(Rule(name="r2", action=ACTION, condition={"all": [LEAF, {
        "source": "inamhi", "within_hours": 6, "forecast_precip_mm": {"op": ">=", "value": 80}}]}))
    s.commit()
    assert cycle(s, [5.2, 5.3, 5.5]).alerts == []  # sin pronóstico
    s.execute(text("TRUNCATE alert_zones, alerts, audit_log, readings CASCADE"))
    s.execute(text("UPDATE stations SET last_reading_at = NULL"))
    s.commit()
    fc = [RawForecast("H1", NOW, NOW + timedelta(hours=6), 95.0)]
    assert len(cycle(s, [5.2, 5.3, 5.5], forecasts=fc).alerts) == 1


def test_identificadores_cap_secuenciales(s):
    cycle(s, [5.2, 5.3, 5.5])
    s.execute(text("UPDATE alerts SET status='cancelled', created_at=created_at - interval '5 hours'"))
    s.commit()
    # Otra provincia (zona de Nobol, vulnerabilidad 0.7): alerta independiente
    s.execute(text("INSERT INTO stations(code,type,source,geom,metric,threshold_alert) VALUES "
                   "('H2','hidro','inamhi',ST_SetSRID(ST_MakePoint(-79.62,-1.92),4326),'level_m',5)"))
    s.commit()
    c = MockInamhiClient()
    c.readings["H2"] = readings([9.0, 9.0, 9.0], code="H2")
    out = run_cycle(s, c, NOW)
    assert [a.cap_identifier for a in out.alerts] == ["SOAT-EC-20261218-0002"]


def test_auto_approve_rechazado_por_la_bd(s):
    from sqlalchemy.exc import IntegrityError
    with pytest.raises(IntegrityError):
        s.add(Rule(name="x", condition={}, action={}, auto_approve=True))
        s.commit()
    s.rollback()


# ===================== CAP + moderación + despacho simulado (E2E) =====================
import re
from uuid import UUID

from lxml import etree

from app.cap.generator import NS, CapError, ensure_identifier, validate_cap_xml
from app.db.models import Alert
from app.dispatcher.base import DispatchError, MockChannel, dispatch_alert
from app.moderation import ModerationError, approve_alert


def _xml(alert):
    return etree.fromstring(alert.cap_xml.encode("utf-8"))


def _t(root, path):
    return root.findtext(path, namespaces={"c": NS})


def test_e2e_alerta_pendiente_lleva_no_oficial_en_el_xml(s):
    (a,) = cycle(s, [5.2, 5.3, 5.5]).alerts
    assert a.status == "pending"
    validate_cap_xml(a.cap_xml)                       # válido contra el XSD oficial
    r = _xml(a)
    assert _t(r, "c:info/c:headline").startswith("[NO OFICIAL]")
    assert "NO OFICIAL" in _t(r, "c:note") and "911" in _t(r, "c:info/c:instruction")
    assert _t(r, "c:status") == "Test" and _t(r, "c:identifier") == a.cap_identifier
    assert _t(r, "c:info/c:area/c:geocode/c:value") == "ESM-ESMER-01"
    assert _t(r, "c:info/c:area/c:polygon").count(",") == 5   # 5 pares lat,lon (anillo cerrado)
    assert re.fullmatch(r".*-05:00", _t(r, "c:sent"))


def test_e2e_el_dispatcher_rechaza_alertas_pendientes(s):
    (a,) = cycle(s, [5.2, 5.3, 5.5]).alerts
    push = MockChannel("push")
    with pytest.raises(DispatchError, match="aprobadas"):
        dispatch_alert(s, a, {"push": push}, NOW)
    assert push.sent == []


def test_e2e_aprobacion_y_despacho_conserva_el_prefijo(s):
    (a,) = cycle(s, [5.2, 5.3, 5.5]).alerts
    assert a.approvals_required == 2          # severe => dos personas distintas
    approve_quorum(s, a, NOW + timedelta(minutes=2))
    push = MockChannel("push")
    res = dispatch_alert(s, a, {"push": push}, NOW + timedelta(minutes=3))
    s.commit()
    assert (res.status, res.delivered, res.failed) == ("sent", ["push"], [])
    (msg,) = push.sent
    r = etree.fromstring(msg["cap_xml"].encode("utf-8"))
    assert _t(r, "c:info/c:headline").startswith("[NO OFICIAL]")   # moderador != SNGR
    assert _t(r, "c:sent") == "2026-12-18T09:03:00-05:00"          # regenerado al despachar
    actions = [x.action for x in s.execute(text("SELECT action FROM audit_log ORDER BY id"))]
    assert actions == ["propose", "approve", "approve", "dispatch"]
    assert s.execute(text("SELECT state FROM alert_events")).scalars().all() == ["sent"]


def test_e2e_canal_caido_o_ausente_marca_partial_sin_frenar_a_los_demas(s):
    s.execute(text("UPDATE rules SET action = jsonb_set(action, '{channels}', "
                   "'[\"push\",\"sms\",\"telegram\"]')"))
    s.commit()
    (a,) = cycle(s, [5.2, 5.3, 5.5]).alerts
    approve_quorum(s, a, NOW)
    push, sms = MockChannel("push"), MockChannel("sms", fail=True)
    res = dispatch_alert(s, a, {"push": push, "sms": sms}, NOW)  # telegram no configurado
    assert res.status == "partial" and res.delivered == ["push"]
    assert sorted(res.failed) == ["sms", "telegram"] and len(push.sent) == 1


def test_todos_los_canales_caidos_marca_failed(s):
    (a,) = cycle(s, [5.2, 5.3, 5.5]).alerts
    approve_quorum(s, a, NOW)
    assert dispatch_alert(s, a, {"push": MockChannel("push", fail=True)}, NOW).status == "failed"
    assert a.sent_at is None


def test_solo_se_aprueban_alertas_pendientes(s):
    (a,) = cycle(s, [5.2, 5.3, 5.5]).alerts
    approve_quorum(s, a, NOW)
    assert a.status == "approved"
    with pytest.raises(ModerationError):
        approve_alert(s, a.id, "mod-z", NOW)       # ya no está pendiente
    with pytest.raises(ModerationError):
        approve_alert(s, UUID(int=0), "mod-a", NOW)


def test_identificador_unico_y_consecutivo_entre_llamadas(s):
    ids = []
    for _ in range(3):
        a = Alert()
        ids.append(ensure_identifier(s, a, NOW))
        assert ensure_identifier(s, a, NOW) == ids[-1]   # idempotente sobre la misma alerta
    assert ids == [f"SOAT-EC-20261218-000{n}" for n in (1, 2, 3)]
    assert ensure_identifier(s, Alert(), NOW + timedelta(days=1)) == "SOAT-EC-20261219-0001"


def test_alerta_persistida_sin_zonas_falla_antes_de_generar(s):
    from app.cap.generator import generate_for_alert
    a = Alert(cap_identifier="SOAT-EC-20261218-0099", origin="community_rule", status="pending",
              severity="severe", urgency="Immediate", event="Flood", headline="h")
    s.add(a)
    s.flush()
    with pytest.raises(CapError, match="zonas"):
        generate_for_alert(s, a, NOW)


def test_cap_invalido_descarta_solo_esa_alerta_y_revierte_el_contador(s, monkeypatch):
    def boom(*a, **k):
        raise CapError("simulado")
    monkeypatch.setattr("app.rule_engine.evaluator.generate_for_alert", boom)
    assert cycle(s, [5.2, 5.3, 5.5]).alerts == []
    assert s.execute(text("SELECT count(*) FROM alerts")).scalar() == 0
    assert s.execute(text("SELECT count(*) FROM cap_counters")).scalar() == 0  # savepoint revertido
