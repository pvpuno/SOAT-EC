"""API de autenticación, moderación y endpoints públicos contra PostGIS real."""
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import jwt
import pytest
from fastapi.testclient import TestClient
from lxml import etree
from sqlalchemy import text

from app.api.deps import get_app_settings, get_client_ip, get_now, get_session
from app.auth import create_token, hash_password
from app.cap.generator import NS, validate_cap_xml
from app.config import Settings
from app.db.models import Alert, Moderator
from app.dispatcher.base import (
    DispatchError,
    MockChannel,
    dispatch_alert,
    dispatch_approved,
    expire_stale,
)
from app.main import app
from app.tests.common import cycle

pytestmark = pytest.mark.db
PW = "contraseña-larga-123"
M = "/api/v1/moderation"


@pytest.fixture
def client(s):
    def _session():
        yield s

    app.dependency_overrides[get_session] = _session
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def make_mod(s, username, role="approver", active=True):
    s.add(Moderator(username=username, password_hash=hash_password(PW), role=role, active=active))
    s.commit()


def login(client, username, password=PW):
    return client.post("/api/v1/auth/login", json={"username": username, "password": password})


def auth(client, s, username="ana", role="approver"):
    make_mod(s, username, role)
    return {"Authorization": f"Bearer {login(client, username).json()['access_token']}"}


def approve_all(client, s, alert, names=("ana", "beto", "carla")):
    """Aprueba por API con las personas distintas que exija la alerta."""
    for n in names[: alert.approvals_required]:
        r = client.post(f"{M}/alerts/{alert.id}/approve", headers=auth(client, s, n))
        assert r.status_code == 200, r.text


def pending(s):
    now = datetime.now(UTC)
    (a,) = cycle(s, [5.2, 5.3, 5.5], now=now).alerts
    return a, now


# ------------------------------------------------------------------ login


def test_login_correcto(client, s):
    make_mod(s, "ana", "approver")
    r = login(client, "ana")
    assert r.status_code == 200
    body = r.json()
    assert body["role"] == "approver" and body["expires_in"] == 3600 and body["token_type"] == "bearer"


def test_login_fallido_no_revela_si_existe_el_usuario(client, s):
    make_mod(s, "ana")
    a = login(client, "ana", "incorrecta")
    b = login(client, "no-existe", "incorrecta")
    assert a.status_code == b.status_code == 401 and a.json() == b.json()


def test_bloqueo_tras_intentos_fallidos_y_desbloqueo_por_tiempo(client, s):
    make_mod(s, "ana")
    assert [login(client, "ana", "mala").status_code for _ in range(5)] == [401] * 5
    assert login(client, "ana").status_code == 429            # bloqueada aunque acierte
    assert s.execute(text("SELECT count(*) FROM audit_log WHERE action='login_locked'")).scalar() == 1
    later = datetime.now(UTC) + timedelta(minutes=16)
    app.dependency_overrides[get_now] = lambda: later
    assert login(client, "ana").status_code == 200


def test_cuenta_desactivada_no_entra_y_su_token_deja_de_valer(client, s):
    make_mod(s, "off", active=False)
    assert login(client, "off").status_code == 401
    h = auth(client, s, "ana")
    assert client.get(f"{M}/alerts", headers=h).status_code == 200
    s.execute(text("UPDATE moderators SET active = false WHERE username = 'ana'"))
    s.commit()
    assert client.get(f"{M}/alerts", headers=h).status_code == 401


def test_rol_se_lee_de_la_bd_no_del_token(client, s):
    h = auth(client, s, "ana", "approver")
    s.execute(text("UPDATE moderators SET role = 'viewer'"))
    s.commit()
    a, _ = pending(s)
    assert client.post(f"{M}/alerts/{a.id}/approve", headers=h).status_code == 403


@pytest.mark.parametrize("headers", [
    {}, {"Authorization": "Bearer basura"}, {"Authorization": "Basic abc"},
])
def test_sin_credenciales_validas_401(client, headers):
    assert client.get(f"{M}/alerts", headers=headers).status_code == 401


def test_tokens_falsos_o_vencidos_401(client, s):
    make_mod(s, "ana")
    now = datetime.now(UTC)
    other = Settings(jwt_secret="z" * 40)
    forged = create_token("ana", "admin", other, now)
    old = create_token("ana", "admin", Settings(), now - timedelta(hours=3))
    none_alg = jwt.encode({"sub": "ana", "iss": "soat-ec", "iat": now,
                           "exp": now + timedelta(hours=1)}, None, algorithm="none")
    for tok in (forged, old, none_alg):
        r = client.get(f"{M}/alerts", headers={"Authorization": f"Bearer {tok}"})
        assert r.status_code == 401


# ------------------------------------------------------------------ roles y lectura


def test_viewer_lee_pero_no_decide_y_operator_lee_auditoria(client, s):
    a, _ = pending(s)
    hv = auth(client, s, "vera", "viewer")
    assert client.get(f"{M}/alerts", headers=hv).status_code == 200
    assert client.post(f"{M}/alerts/{a.id}/approve", headers=hv).status_code == 403
    assert client.post(f"{M}/alerts/{a.id}/reject", headers=hv,
                       json={"reason": "no procede"}).status_code == 403
    assert client.get(f"{M}/audit", headers=hv).status_code == 403
    ho = auth(client, s, "omar", "operator")
    assert client.get(f"{M}/audit", headers=ho).status_code == 200
    assert client.post(f"{M}/alerts/{a.id}/approve", headers=ho).status_code == 403


def test_lista_pendientes_con_evidencia_y_sla(client, s):
    a, now = pending(s)
    h = auth(client, s)
    (item,) = client.get(f"{M}/alerts", headers=h).json()
    assert item["cap_identifier"] == a.cap_identifier and item["zones"] == ["ESM-ESMER-01"]
    assert item["evidence"]["zones"][0]["hazard_threshold"] == pytest.approx(5.0)
    assert item["evidence"]["zones"][0]["response_priority"] > 1.0
    assert item["sla_breached"] is False and "cap_xml" not in item
    app.dependency_overrides[get_now] = lambda: now + timedelta(minutes=4)
    assert client.get(f"{M}/alerts", headers=h).json()[0]["sla_breached"] is True


def test_detalle_incluye_el_cap_exacto(client, s):
    a, _ = pending(s)
    d = client.get(f"{M}/alerts/{a.id}", headers=auth(client, s)).json()
    assert "[NO OFICIAL]" in d["cap_xml"] and "evidence" in d
    validate_cap_xml(d["cap_xml"])


def test_validaciones_de_consulta(client, s):
    h = auth(client, s)
    assert client.get(f"{M}/alerts?status=inventado", headers=h).status_code == 422
    assert client.get(f"{M}/alerts?limit=1000", headers=h).status_code == 422
    assert client.get(f"{M}/alerts/{uuid4()}", headers=h).status_code == 404
    assert client.get(f"{M}/alerts/no-es-uuid", headers=h).status_code == 422
    assert client.post(f"{M}/alerts/{uuid4()}/approve", headers=h).status_code == 404


# ------------------------------------------------------------------ aprobar / rechazar


def test_aprobar_no_envia_nada(client, s):
    a, _ = pending(s)
    r = client.post(f"{M}/alerts/{a.id}/approve", headers=auth(client, s, "ana"))
    assert r.status_code == 200 and r.json()["status"] == "pending"      # 1 de 2
    assert r.json()["approvals"] == ["ana"] and r.json()["approvals_required"] == 2
    r = client.post(f"{M}/alerts/{a.id}/approve", headers=auth(client, s, "beto"))
    assert r.json()["status"] == "approved" and r.json()["approved_by"] == "ana, beto"
    assert s.execute(text("SELECT count(*) FROM alert_events")).scalar() == 0   # nada se envió
    assert client.get("/api/v1/alerts?status=active").json()["alerts"] == []
    acts = s.execute(text("SELECT actor, action FROM audit_log ORDER BY id")).all()
    assert acts == [("system:rule-engine", "propose"), ("ana", "approve"), ("beto", "approve")]

def test_la_misma_persona_no_puede_aprobar_dos_veces(client, s):
    a, _ = pending(s)
    h = auth(client, s, "ana")
    assert client.post(f"{M}/alerts/{a.id}/approve", headers=h).status_code == 200
    r = client.post(f"{M}/alerts/{a.id}/approve", headers=h)
    assert r.status_code == 409 and "otra persona" in r.json()["detail"]
    assert s.execute(text("SELECT count(*) FROM alert_approvals")).scalar() == 1
    assert s.execute(text("SELECT status FROM alerts")).scalar() == "pending"


def test_decision_tras_el_quorum_da_409(client, s):
    a, _ = pending(s)
    approve_all(client, s, a)
    h = auth(client, s, "dani")
    assert client.post(f"{M}/alerts/{a.id}/approve", headers=h).status_code == 409
    assert client.post(f"{M}/alerts/{a.id}/reject", headers=h,
                       json={"reason": "demasiado tarde"}).status_code == 409

def test_rechazo_exige_motivo_y_queda_auditado(client, s):
    a, _ = pending(s)
    h = auth(client, s)
    assert client.post(f"{M}/alerts/{a.id}/reject", headers=h, json={"reason": "no"}).status_code == 422
    assert client.post(f"{M}/alerts/{a.id}/reject", headers=h, json={}).status_code == 422
    r = client.post(f"{M}/alerts/{a.id}/reject", headers=h, json={"reason": "sensor con falla"})
    assert r.status_code == 200 and r.json()["status"] == "rejected"
    after = s.execute(text("SELECT after FROM audit_log WHERE action='reject'")).scalar()
    assert after["reason"] == "sensor con falla"
    assert client.post(f"{M}/alerts/{a.id}/approve", headers=h).status_code == 409


def test_no_se_aprueba_una_alerta_vencida(client, s):
    a, _ = pending(s)
    h = auth(client, s)
    app.dependency_overrides[get_now] = lambda: a.expires_at + timedelta(minutes=1)
    r = client.post(f"{M}/alerts/{a.id}/approve", headers=h)
    assert r.status_code == 409 and "venció" in r.json()["detail"]
    assert s.execute(text("SELECT status FROM alerts")).scalar() == "expired"
    assert s.execute(text("SELECT count(*) FROM audit_log WHERE action='expire'")).scalar() == 1


# ------------------------------------------------------------------ worker / despacho


def test_worker_despacha_aprobadas_y_publica(client, s):
    a, now = pending(s)
    approve_all(client, s, a)
    push = MockChannel("push")
    (res,) = dispatch_approved(s, {"push": push}, now + timedelta(minutes=1))
    s.commit()
    assert res.status == "sent" and len(push.sent) == 1
    assert dispatch_approved(s, {"push": push}, now) == []        # no reenvía

def test_worker_no_envia_aprobadas_vencidas(client, s):
    a, now = pending(s)
    approve_all(client, s, a)
    push = MockChannel("push")
    assert dispatch_approved(s, {"push": push}, a.expires_at + timedelta(minutes=1)) == []
    assert push.sent == [] and s.execute(text("SELECT status FROM alerts")).scalar() == "expired"
    with pytest.raises(DispatchError):
        dispatch_alert(s, a, {"push": push}, now)                  # ya no está aprobada

def test_expire_stale(client, s):
    a, now = pending(s)
    assert expire_stale(s, now) == 0
    assert expire_stale(s, a.expires_at + timedelta(seconds=1)) == 1
    s.commit()
    assert s.execute(text("SELECT status FROM alerts")).scalar() == "expired"


# ------------------------------------------------------------------ público


def publish(client, s):
    a, now = pending(s)
    approve_all(client, s, a)
    dispatch_approved(s, {"push": MockChannel("push")}, now + timedelta(minutes=1))
    s.commit()
    return a, now

def test_publico_oculta_pendientes_y_muestra_solo_lo_enviado(client, s):
    a, _ = pending(s)
    assert client.get("/api/v1/alerts?status=active").json()["alerts"] == []
    assert client.get(f"/api/v1/alerts/{a.cap_identifier}/cap").status_code == 404


def test_publico_muestra_aviso_sin_datos_internos(client, s):
    publish(client, s)
    body = client.get("/api/v1/alerts?status=active").json()
    assert "NO OFICIAL" in body["disclaimer"]
    (item,) = body["alerts"]
    assert item["official"] is False and item["zones"] == ["ESM-ESMER-01"]
    assert item["headline"].startswith("[NO OFICIAL]")
    assert not {"evidence", "approved_by", "id", "cap_xml", "origin"} & set(item)


def test_publico_cap_xml_valido_y_con_tipo_de_contenido(client, s):
    a, _ = publish(client, s)
    r = client.get(f"/api/v1/alerts/{a.cap_identifier}/cap")
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/cap+xml")
    validate_cap_xml(r.text)
    assert client.get("/api/v1/alerts/../../etc/passwd/cap").status_code == 404
    assert client.get("/api/v1/alerts/SOAT-EC-20990101-0001/cap").status_code == 404


def test_publico_oculta_avisos_vencidos(client, s):
    a, _ = publish(client, s)
    app.dependency_overrides[get_now] = lambda: a.expires_at + timedelta(minutes=1)
    assert client.get("/api/v1/alerts?status=active").json()["alerts"] == []


def test_publico_solo_admite_status_active(client):
    assert client.get("/api/v1/alerts?status=pending").status_code == 422


def test_zonas_geojson_y_bbox(client):
    allz = client.get("/api/v1/zones").json()
    assert len(allz["features"]) == 9
    assert {f["properties"]["data_quality"] for f in allz["features"]} == {"placeholder"}
    one = client.get("/api/v1/zones?bbox=-79.7,0.9,-79.6,1.0").json()
    assert [f["properties"]["code"] for f in one["features"]] == ["ESM-ESMER-01"]
    assert one["features"][0]["geometry"]["type"] == "Polygon"
    assert client.get("/api/v1/zones?bbox=-79.6,0.9,-79.7,1.0").status_code == 422
    assert client.get("/api/v1/zones?bbox=a,b,c,d").status_code == 422
    assert client.get("/api/v1/zones?bbox=1,2,3").status_code == 422
    assert client.get("/api/v1/zones/ESM-ESMER-01").status_code == 200
    assert client.get("/api/v1/zones/NO-EXISTE").status_code == 404


def test_ops_y_about(client):
    assert client.get("/healthz").json() == {"status": "ok"}
    assert client.get("/readyz").json()["status"] == "ready"
    about = client.get("/api/v1/about").json()
    assert about["official"] is False and "NO OFICIAL" in about["disclaimer"]


# ------------------------------------------------------------------ Update / Cancel


def approve_existing(client, alert, names):
    """Aprueba con moderadores YA creados (publish ya insertó ana/beto; solo login)."""
    for n in names[: alert.approvals_required]:
        token = login(client, n).json()["access_token"]
        r = client.post(f"{M}/alerts/{alert.id}/approve",
                        headers={"Authorization": f"Bearer {token}"})
        assert r.status_code == 200, r.text


def test_api_cancel_publicada_flujo_hasta_despacho(client, s):
    a, now = publish(client, s)
    h = auth(client, s, "dana")  # solicitante nuevo; ana/beto ya existen de publish()
    r = client.post(f"{M}/alerts/{a.id}/cancel", headers=h, json={"reason": "falsa alarma"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["msg_type"] == "Cancel" and body["status"] == "pending"
    assert body["parent_alert_id"] == str(a.id)
    assert len(client.get("/api/v1/alerts?status=active").json()["alerts"]) == 1  # aún activo

    child = s.get(Alert, UUID(body["id"]))
    approve_existing(client, child, ("ana", "beto"))  # la hija conserva el quórum de la original
    push = MockChannel("push")
    dispatch_approved(s, {"push": push}, now + timedelta(minutes=2))
    s.commit()
    assert child.status == "cancelled" and a.status == "cancelled"
    assert client.get("/api/v1/alerts?status=active").json()["alerts"] == []
    assert client.get(f"/api/v1/alerts/{a.cap_identifier}/cap").status_code == 404
    sent = etree.fromstring(push.sent[-1]["cap_xml"].encode())
    assert sent.findtext("c:msgType", namespaces={"c": NS}) == "Cancel"


def test_api_update_escala_a_evacuate_con_dos_aprobaciones(client, s):
    a, now = publish(client, s)
    h = auth(client, s, "dana")  # solicitante nuevo; ana/beto ya existen de publish()
    r = client.post(f"{M}/alerts/{a.id}/update", headers=h,
                    json={"reason": "sube el nivel", "response_type": "Evacuate"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["msg_type"] == "Update" and body["response_type"] == "Evacuate"
    assert body["approvals_required"] == 2 and body["status"] == "pending"

    child = s.get(Alert, UUID(body["id"]))
    approve_existing(client, child, ("ana", "beto"))
    assert child.status == "approved"
    dispatch_approved(s, {"push": MockChannel("push")}, now + timedelta(minutes=2))
    s.commit()
    assert child.status == "sent"
    (item,) = client.get("/api/v1/alerts?status=active").json()["alerts"]
    assert item["cap_identifier"] == child.cap_identifier  # la lista pública muestra el Update

    assert client.post(f"{M}/alerts/{a.id}/update", headers=h,
                       json={"reason": "sin cambios"}).status_code == 409
    assert client.post(f"{M}/alerts/{a.id}/update", headers=h,
                       json={"reason": "valor malo", "response_type": "Huir"}).status_code == 422


def test_api_update_cancel_solo_publicadas_y_con_roles(client, s):
    a, _ = pending(s)  # pending: no publicada
    h = auth(client, s, "ana")
    assert client.post(f"{M}/alerts/{a.id}/cancel", headers=h,
                       json={"reason": "motivo válido"}).status_code == 409
    assert client.post(f"{M}/alerts/{a.id}/update", headers=h,
                       json={"reason": "motivo válido", "severity": "extreme"}).status_code == 409
    assert client.post(f"{M}/alerts/{uuid4()}/cancel", headers=h,
                       json={"reason": "motivo válido"}).status_code == 404
    hv = auth(client, s, "vera", "viewer")
    assert client.post(f"{M}/alerts/{a.id}/cancel", headers=hv,
                       json={"reason": "motivo válido"}).status_code == 403
    assert client.post(f"{M}/alerts/{a.id}/update", headers=hv,
                       json={"reason": "motivo válido", "severity": "extreme"}).status_code == 403


# ------------------------------------------------------------------ rate limit por IP


def test_rate_limit_por_ip_429_con_retry_after_y_ventana(client, s):
    app.dependency_overrides[get_client_ip] = lambda: "203.0.113.10"
    app.dependency_overrides[get_app_settings] = lambda: Settings(login_ip_max_failed=3)
    try:
        for _ in range(3):
            assert login(client, "no-existe", "incorrecta").status_code == 401
        r = login(client, "no-existe", "incorrecta")
        assert r.status_code == 429 and "Retry-After" in r.headers
        later = datetime.now(UTC) + timedelta(minutes=2)
        app.dependency_overrides[get_now] = lambda: later
        assert login(client, "no-existe", "incorrecta").status_code == 401  # ventana pasada
    finally:
        for k in (get_client_ip, get_app_settings, get_now):
            app.dependency_overrides.pop(k, None)


def test_rate_limit_ocurre_antes_de_verificar_password(client, s):
    make_mod(s, "ana")
    app.dependency_overrides[get_client_ip] = lambda: "203.0.113.11"
    app.dependency_overrides[get_app_settings] = lambda: Settings(login_ip_max_failed=2)
    try:
        assert login(client, "ana", "mala").status_code == 401
        assert login(client, "ana", "mala").status_code == 401
        r = login(client, "ana", PW)  # incluso con contraseña correcta: el límite va primero
        assert r.status_code == 429 and "IP" in r.json()["detail"]
    finally:
        for k in (get_client_ip, get_app_settings):
            app.dependency_overrides.pop(k, None)


def test_rate_limit_se_omite_sin_ip_valida(client, s):
    app.dependency_overrides[get_app_settings] = lambda: Settings(login_ip_max_failed=1)
    try:
        for _ in range(3):  # TestClient usa host 'testclient': client_ip devuelve None
            assert login(client, "no-existe", "x").status_code == 401
    finally:
        app.dependency_overrides.pop(get_app_settings, None)
