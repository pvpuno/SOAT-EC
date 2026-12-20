"""Conector official_relay: ingesta idempotente, auto-aprobación fiel y quórum de moderación."""
import pytest
from lxml import etree
from sqlalchemy import text

from app.cap.generator import NS, validate_cap_xml
from app.config import Settings
from app.dispatcher.base import MockChannel, dispatch_alert
from app.moderation import approve_alert
from app.relay.official import OfficialRelayError, ingest_payload, parse_relay_alert
from app.tests.common import NOW

pytestmark = pytest.mark.db
Q = {"c": NS}


def payload(**kw):
    base = {"source_ref": "https://alertas-oficiales.ejemplo.org/2026/001", "event": "Flood",
            "severity": "severe", "urgency": "Immediate", "headline": "Inundación en Nobol",
            "zones": ["ESM-ESMER-01"], "expires_at": "2026-12-19T02:00:00-05:00"}
    return {**base, **kw}


def test_ingesta_crea_relay_pendiente_con_fuente_y_cap_valido(s):
    (a,) = ingest_payload(s, payload(), NOW)
    assert a.origin == "official_relay" and a.source_ref == payload()["source_ref"]
    assert a.status == "pending" and a.approvals_required == 2
    validate_cap_xml(a.cap_xml)
    r = etree.fromstring(a.cap_xml.encode())
    assert r.findtext("c:info/c:headline", namespaces=Q).startswith("[NO OFICIAL]")
    zones = s.execute(text("SELECT z.code FROM alert_zones az JOIN zones z ON z.id = az.zone_id "
                           "WHERE az.alert_id = :id"), {"id": a.id}).scalars().all()
    assert list(zones) == ["ESM-ESMER-01"]
    assert s.execute(text("SELECT count(*) FROM audit_log WHERE action = 'relay_ingest'")).scalar() == 1


def test_idempotente_por_source_ref(s):
    first = ingest_payload(s, payload(), NOW)
    second = ingest_payload(s, payload(), NOW)
    assert len(first) == 1 and second == []
    assert s.execute(text("SELECT count(*) FROM alerts WHERE origin = 'official_relay'")).scalar() == 1


def test_relay_no_auto_requiere_quorum_de_moderacion(s):
    (a,) = ingest_payload(s, payload(), NOW)
    approve_alert(s, a.id, "ana", NOW)
    assert a.status == "pending"
    approve_alert(s, a.id, "beto", NOW)
    assert a.status == "approved"
    push = MockChannel("push")
    dispatch_alert(s, a, {"push": push}, NOW)
    assert a.status == "sent"


def test_auto_aprobacion_solo_para_copia_fiel(s):
    settings = Settings(relay_auto_approve=True)
    (a,) = ingest_payload(s, payload(), NOW, settings)
    assert a.status == "approved" and a.approvals_required == 1
    assert a.approved_by == "system:official_relay"
    push = MockChannel("push")
    dispatch_alert(s, a, {"push": push}, NOW, settings)
    assert a.status == "sent"
    r = etree.fromstring(push.sent[-1]["cap_xml"].encode())
    assert r.findtext("c:info/c:headline", namespaces=Q).startswith("[NO OFICIAL]")


def test_payload_invalido_falla_antes_de_insertar(s):
    with pytest.raises(OfficialRelayError, match="source_ref"):
        parse_relay_alert(payload(source_ref=""))
    with pytest.raises(OfficialRelayError, match="severity"):
        parse_relay_alert(payload(severity="catastrofica"))
    with pytest.raises(OfficialRelayError, match="zona horaria"):
        parse_relay_alert(payload(expires_at="2026-12-19T02:00:00"))
    with pytest.raises(OfficialRelayError, match="zona"):
        ingest_payload(s, payload(zones=["NO-EXISTE"]), NOW)
    assert s.execute(text("SELECT count(*) FROM alerts")).scalar() == 0
