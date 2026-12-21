"""Firma XMLDSig del CAP: firma, verificación, detección de alteraciones y despacho."""
from datetime import UTC, datetime, timedelta

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from lxml import etree

from app.cap.generator import ZoneGeo, generate_cap, validate_cap_xml
from app.cap.signer import DS_NS, sign_cap_xml, verify_cap_signature
from app.config import Settings
from app.db.models import Alert
from app.dispatcher.base import MockChannel, dispatch_alert
from app.tests.common import NOW, approve_quorum, cycle

DEV = Settings(env="dev", alert_mode="community", cap_sender="alertas@comunidad.example.org")
RING = ((-79.63, -1.93), (-79.61, -1.93), (-79.61, -1.91), (-79.63, -1.91), (-79.63, -1.93))
ZONE = ZoneGeo("GYE-NOBOL-01", "Nobol", "Guayas", RING)


def make_keypair():
    """Par RSA + certificado X509 auto firmado SOLO para tests."""
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "SOAT-EC test")])
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(datetime.now(UTC) - timedelta(days=1))
            .not_valid_after(datetime.now(UTC) + timedelta(days=1))
            .sign(key, hashes.SHA256()))
    key_pem = key.private_bytes(serialization.Encoding.PEM,
                                serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption()).decode()
    return key_pem, cert.public_bytes(serialization.Encoding.PEM).decode()


def unsigned_cap() -> str:
    alert = Alert(cap_identifier="SOAT-EC-20261218-0001", origin="community_rule", status="pending",
                  severity="severe", urgency="Immediate", certainty="Likely", event="Flood",
                  msg_type="Alert", headline="[NO OFICIAL] Posible crecida cerca de Nobol",
                  description="Aviso de prueba.", instruction="Siga a las autoridades.",
                  expires_at=NOW + timedelta(hours=12))
    xml = generate_cap(alert, [ZONE], now=NOW, settings=DEV)
    validate_cap_xml(xml)  # el XSD se valida ANTES de firmar (SPEC §8)
    return xml


def has_signature(xml: str) -> bool:
    return etree.fromstring(xml.encode()).find(f".//{{{DS_NS}}}Signature") is not None


def test_sin_firma_el_cap_no_trae_signature():
    assert not has_signature(unsigned_cap())


def test_firma_enveloped_y_verifica():
    key_pem, cert_pem = make_keypair()
    signed = sign_cap_xml(unsigned_cap(), key_pem, cert_pem)
    assert has_signature(signed)
    assert verify_cap_signature(signed, cert_pem) is True


def test_alterar_el_contenido_invalida_la_firma():
    key_pem, cert_pem = make_keypair()
    signed = sign_cap_xml(unsigned_cap(), key_pem, cert_pem)
    tampered = signed.replace("Posible crecida", "Crecida extrema")
    assert tampered != signed
    assert verify_cap_signature(tampered, cert_pem) is False


def test_otro_certificado_no_verifica():
    key_pem, cert_pem = make_keypair()
    _, other_cert = make_keypair()
    signed = sign_cap_xml(unsigned_cap(), key_pem, cert_pem)
    assert verify_cap_signature(signed, other_cert) is False


@pytest.mark.db
def test_despacho_firma_si_hay_par_configurado(s):
    key_pem, cert_pem = make_keypair()
    (a,) = cycle(s, [5.2, 5.3, 5.5]).alerts
    approve_quorum(s, a)
    settings = Settings(cap_private_key_pem=key_pem, cap_cert_pem=cert_pem)
    push = MockChannel("push")
    dispatch_alert(s, a, {"push": push}, NOW, settings)
    assert a.status == "sent"
    sent = push.sent[-1]["cap_xml"]
    assert has_signature(sent)
    assert verify_cap_signature(sent, cert_pem) is True
