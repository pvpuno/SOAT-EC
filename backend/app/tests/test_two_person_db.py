"""Regla de dos personas: lógica, límites y garantía a nivel de base de datos."""
import json
from datetime import timedelta

import pytest
from lxml import etree
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.cap.generator import NS
from app.config import Settings, assert_production_ready, get_settings
from app.dispatcher.base import DispatchError, MockChannel, dispatch_alert
from app.moderation import (
    AlertExpired,
    AlreadyApproved,
    ModerationError,
    approve_alert,
    reject_alert,
    required_approvals,
)
from app.tests.common import NOW, cycle

# ------------------------------------------------------------------ unitarios (sin BD)


@pytest.mark.parametrize("severity,response,expected", [
    ("minor", "Prepare", 1), ("moderate", "Prepare", 1), ("moderate", "Monitor", 1),
    ("severe", "Prepare", 2), ("extreme", "Prepare", 2),
    ("moderate", "Evacuate", 2), ("minor", "Evacuate", 2),
])
def test_matriz_de_aprobaciones_requeridas(severity, response, expected):
    assert required_approvals(severity, response, Settings()) == expected


def test_configuracion_cambia_el_umbral():
    assert required_approvals("severe", "Prepare", Settings(min_approvals_high_risk=3)) == 3
    assert required_approvals("moderate", "Evacuate",
                              Settings(two_person_for_evacuate=False)) == 1
    assert required_approvals("moderate", "Prepare",
                              Settings(two_person_severities=["moderate"])) == 2


def test_produccion_no_arranca_sin_regla_de_dos_personas():
    base = {"env": "prod", "jwt_secret": "a" * 40, "cap_sender": "alertas@mi-comunidad.org"}
    assert_production_ready(Settings(**base))
    with pytest.raises(RuntimeError, match="MIN_APPROVALS"):
        assert_production_ready(Settings(**base, min_approvals_high_risk=1))
    with pytest.raises(RuntimeError, match="TWO_PERSON"):
        assert_production_ready(Settings(**base, two_person_severities=["extreme"]))


# ------------------------------------------------------------------ con BD


def set_action(s, **patch):
    s.execute(text("UPDATE rules SET action = action || CAST(:p AS jsonb)"),
              {"p": json.dumps(patch)})
    s.commit()


def one_alert(s):
    (a,) = cycle(s, [5.2, 5.3, 5.5]).alerts
    return a


@pytest.mark.db
def test_severa_exige_dos_y_responde_prepare_por_defecto(s):
    a = one_alert(s)
    assert (a.approvals_required, a.response_type, a.status) == (2, "Prepare", "pending")
    r = etree.fromstring(a.cap_xml.encode())
    assert r.findtext("c:info/c:responseType", namespaces={"c": NS}) == "Prepare"


@pytest.mark.db
def test_moderada_con_prepare_basta_una_persona(s):
    set_action(s, severity="moderate")
    a = one_alert(s)
    assert a.approvals_required == 1
    approve_alert(s, a.id, "ana", NOW)
    assert a.status == "approved" and a.approved_by == "ana"


@pytest.mark.db
def test_moderada_con_evacuate_exige_dos(s):
    set_action(s, severity="moderate", response_type="Evacuate")
    a = one_alert(s)
    assert (a.approvals_required, a.response_type) == (2, "Evacuate")
    r = etree.fromstring(a.cap_xml.encode())
    assert r.findtext("c:info/c:responseType", namespaces={"c": NS}) == "Evacuate"


@pytest.mark.db
def test_extrema_exige_dos(s):
    set_action(s, severity="extreme")
    assert one_alert(s).approvals_required == 2


@pytest.mark.db
def test_umbral_configurable_a_tres_personas(s, monkeypatch):
    monkeypatch.setenv("MIN_APPROVALS_HIGH_RISK", "3")
    get_settings.cache_clear()
    try:
        a = one_alert(s)
        assert a.approvals_required == 3
        for i, name in enumerate(("a", "b", "c"), start=1):
            approve_alert(s, a.id, name, NOW)
            assert a.status == ("approved" if i == 3 else "pending")
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()


@pytest.mark.db
def test_la_misma_persona_no_cuenta_dos_veces(s):
    a = one_alert(s)
    approve_alert(s, a.id, "ana", NOW)
    with pytest.raises(AlreadyApproved, match="otra persona"):
        approve_alert(s, a.id, "ana", NOW + timedelta(minutes=1))
    assert s.execute(text("SELECT count(*) FROM alert_approvals")).scalar() == 1
    assert a.status == "pending"


@pytest.mark.db
def test_una_aprobacion_no_habilita_el_despacho(s):
    a = one_alert(s)
    approve_alert(s, a.id, "ana", NOW)
    push = MockChannel("push")
    with pytest.raises(DispatchError, match="aprobadas"):
        dispatch_alert(s, a, {"push": push}, NOW)
    assert push.sent == []
    approve_alert(s, a.id, "beto", NOW)
    assert dispatch_alert(s, a, {"push": push}, NOW).status == "sent"
    assert a.approved_by == "ana, beto"


@pytest.mark.db
def test_auditoria_registra_cada_aprobacion_con_su_progreso(s):
    a = one_alert(s)
    approve_alert(s, a.id, "ana", NOW)
    approve_alert(s, a.id, "beto", NOW)
    rows = s.execute(text("SELECT actor, after FROM audit_log WHERE action='approve' "
                          "ORDER BY id")).all()
    assert [(r.actor, r.after["approvals"], r.after["required"], r.after["status"])
            for r in rows] == [("ana", 1, 2, "pending"), ("beto", 2, 2, "approved")]


@pytest.mark.db
def test_un_solo_rechazo_veta_aunque_ya_haya_una_aprobacion(s):
    a = one_alert(s)
    approve_alert(s, a.id, "ana", NOW)
    reject_alert(s, a.id, "beto", "sensor con falla", NOW)
    assert a.status == "rejected"
    with pytest.raises(ModerationError):
        approve_alert(s, a.id, "carla", NOW)


@pytest.mark.db
def test_no_se_completa_el_quorum_con_la_alerta_vencida(s):
    a = one_alert(s)
    approve_alert(s, a.id, "ana", NOW)
    with pytest.raises(AlertExpired):
        approve_alert(s, a.id, "beto", a.expires_at + timedelta(minutes=1))
    assert a.status == "expired"


# ---- la base de datos hace cumplir el quórum aunque el código de la app falle


@pytest.mark.db
def test_bd_rechaza_aprobar_sin_quorum_por_sql_directo(s):
    a = one_alert(s)
    for attempt in ("approved", "sent", "sending", "partial"):
        with pytest.raises(IntegrityError, match="quórum"):
            s.execute(text("UPDATE alerts SET status = :st WHERE id = :id"),
                      {"st": attempt, "id": a.id})
        s.rollback()
    s.execute(text("INSERT INTO alert_approvals(alert_id, moderator) VALUES (:id, 'ana')"),
              {"id": a.id})
    s.commit()  # la aprobación de Ana queda firme; el rollback del intento no debe borrarla
    with pytest.raises(IntegrityError, match="quórum"):   # 1 de 2 sigue sin alcanzar
        s.execute(text("UPDATE alerts SET status='approved' WHERE id = :id"), {"id": a.id})
    s.rollback()
    s.execute(text("INSERT INTO alert_approvals(alert_id, moderator) VALUES (:id, 'beto')"),
              {"id": a.id})
    s.execute(text("UPDATE alerts SET status='approved' WHERE id = :id"), {"id": a.id})
    s.commit()
    assert s.execute(text("SELECT status FROM alerts")).scalar() == "approved"


@pytest.mark.db
def test_bd_rechaza_insertar_una_alerta_ya_aprobada(s):
    with pytest.raises(IntegrityError, match="quórum"):
        s.execute(text(
            "INSERT INTO alerts(cap_identifier,origin,status,severity,urgency,event,headline,"
            "approvals_required) VALUES ('SOAT-EC-20261218-0900','community_rule','approved',"
            "'severe','Immediate','Flood','h',2)"))
    s.rollback()


@pytest.mark.db
def test_bd_impide_aprobacion_duplicada_de_la_misma_persona(s):
    a = one_alert(s)
    s.execute(text("INSERT INTO alert_approvals(alert_id, moderator) VALUES (:id,'ana')"),
              {"id": a.id})
    with pytest.raises(IntegrityError):
        s.execute(text("INSERT INTO alert_approvals(alert_id, moderator) VALUES (:id,'ana')"),
                  {"id": a.id})
    s.rollback()


@pytest.mark.db
def test_pasos_no_liberadores_no_requieren_quorum(s):
    a = one_alert(s)
    for st in ("rejected", "expired", "cancelled"):
        s.execute(text("UPDATE alerts SET status = :st WHERE id = :id"), {"st": st, "id": a.id})
    s.commit()
