import re
from datetime import UTC, datetime, timedelta

import pytest
from lxml import etree

from app.cap.generator import (
    NS,
    CapError,
    CapValidationError,
    ZoneGeo,
    ensure_911,
    format_time,
    generate_cap,
    normalize_headline,
    polygon_text,
    validate_cap_xml,
)
from app.config import Settings
from app.db.models import Alert

NOW = datetime(2026, 12, 18, 14, 0, tzinfo=UTC)  # = 09:00 en Guayaquil
Q = {"c": NS}
RING = ((-79.63, -1.93), (-79.61, -1.93), (-79.61, -1.91), (-79.63, -1.91), (-79.63, -1.93))
ZONE = ZoneGeo("GYE-NOBOL-01", "Nobol – ribera del río Daule", "Guayas", RING)
DEV = Settings(env="dev", alert_mode="community", cap_sender="alertas@comunidad.example.org")
PROD = Settings(env="prod", alert_mode="community", cap_sender="alertas@comunidad.example.org")
OFFICIAL = Settings(env="prod", alert_mode="official", cap_sender="alertas@comunidad.example.org")
REFS = "alertas@comunidad.example.org,SOAT-EC-20261218-0001,2026-12-18T09:00:00-05:00"


def make_alert(**kw):
    base = {
        "cap_identifier": "SOAT-EC-20261218-0001", "origin": "community_rule",
        "status": "pending", "severity": "severe", "urgency": "Immediate",
        "certainty": "Likely", "event": "Flood", "msg_type": "Alert",
        "headline": "[NO OFICIAL] Posible crecida cerca de Nobol",
        "description": "Aviso comunitario automático.", "instruction": "Siga a las autoridades.",
        "expires_at": NOW + timedelta(hours=12),
    }
    return Alert(**{**base, **kw})


def parse(xml: str):
    return etree.fromstring(xml.encode("utf-8"))


def text_of(root, path):
    return root.findtext(path, namespaces=Q)


def test_genera_cap_que_valida_contra_el_xsd_oficial():
    xml = generate_cap(make_alert(), [ZONE], now=NOW, settings=DEV)
    validate_cap_xml(xml)  # no lanza
    assert xml.startswith("<?xml version='1.0' encoding='UTF-8'?>")
    assert parse(xml).tag == f"{{{NS}}}alert"


def test_campos_obligatorios_del_alert_y_del_info():
    r = parse(generate_cap(make_alert(), [ZONE], now=NOW, settings=PROD))
    assert text_of(r, "c:identifier") == "SOAT-EC-20261218-0001"
    assert text_of(r, "c:sender") == "alertas@comunidad.example.org"
    assert text_of(r, "c:status") == "Actual"
    assert text_of(r, "c:msgType") == "Alert"
    assert text_of(r, "c:scope") == "Public"
    i = "c:info/c:"
    assert text_of(r, i + "language") == "es-EC"
    assert text_of(r, i + "category") == "Met"
    assert text_of(r, i + "event") == "Flood"
    assert text_of(r, i + "responseType") == "Prepare"   # por defecto: la etapa previa
    assert text_of(r, i + "urgency") == "Immediate"
    assert text_of(r, i + "severity") == "Severe"       # mapeo minúscula (BD) -> CAP
    assert text_of(r, i + "certainty") == "Likely"
    assert text_of(r, i + "area/c:areaDesc") == "Nobol – ribera del río Daule, Guayas"
    assert text_of(r, i + "area/c:geocode/c:valueName") == "zone_code"
    assert text_of(r, i + "area/c:geocode/c:value") == "GYE-NOBOL-01"


def test_evacuate_solo_si_la_alerta_o_la_llamada_lo_piden():
    ev = parse(generate_cap(make_alert(response_type="Evacuate"), [ZONE], now=NOW, settings=DEV))
    assert text_of(ev, "c:info/c:responseType") == "Evacuate"
    forced = parse(generate_cap(make_alert(), [ZONE], now=NOW, settings=DEV,
                                response_type="Evacuate"))
    assert text_of(forced, "c:info/c:responseType") == "Evacuate"


def test_fuera_de_produccion_el_status_es_test():
    r = parse(generate_cap(make_alert(), [ZONE], now=NOW, settings=DEV))
    assert text_of(r, "c:status") == "Test"


def test_poligono_en_formato_cap_latitud_primero_y_cerrado():
    r = parse(generate_cap(make_alert(), [ZONE], now=NOW, settings=DEV))
    pts = text_of(r, "c:info/c:area/c:polygon").split(" ")
    assert pts[0] == "-1.930000,-79.630000" and pts[0] == pts[-1] and len(pts) == 5
    lat, lon = map(float, pts[1].split(","))
    assert (lat, lon) == (-1.93, -79.61)


def test_circulo_si_no_hay_poligono():
    z = ZoneGeo("X-1", "Punto", "Guayas", None, circle=(-1.92, -79.62, 2.5))
    r = parse(generate_cap(make_alert(), [z], now=NOW, settings=DEV))
    assert text_of(r, "c:info/c:area/c:circle") == "-1.920000,-79.620000 2.5"


def test_varias_zonas_generan_varias_areas():
    z2 = ZoneGeo("GYE-NOBOL-02", "Otra", "Guayas", RING)
    r = parse(generate_cap(make_alert(), [ZONE, z2], now=NOW, settings=DEV))
    assert len(r.findall("c:info/c:area", Q)) == 2


# ---- casos límite


def test_headline_lleva_prefijo_no_oficial_mientras_no_este_aprobada():
    r = parse(generate_cap(make_alert(headline="Posible crecida"), [ZONE], now=NOW, settings=DEV))
    assert text_of(r, "c:info/c:headline") == "[NO OFICIAL] Posible crecida"


def test_prefijo_no_se_duplica():
    r = parse(generate_cap(make_alert(headline="[no oficial]  Crecida"), [ZONE],
                           now=NOW, settings=DEV))
    assert text_of(r, "c:info/c:headline") == "[NO OFICIAL] Crecida"


def test_modo_oficial_aprobada_quita_el_prefijo():
    a = make_alert(status="approved")
    r = parse(generate_cap(a, [ZONE], now=NOW, settings=OFFICIAL))
    assert text_of(r, "c:info/c:headline") == "Posible crecida cerca de Nobol"
    assert r.find("c:note", Q) is None and r.find("c:info/c:senderName", Q) is None


def test_modo_oficial_pendiente_conserva_el_prefijo():
    r = parse(generate_cap(make_alert(status="pending"), [ZONE], now=NOW, settings=OFFICIAL))
    assert text_of(r, "c:info/c:headline").startswith("[NO OFICIAL]")


def test_modo_comunitario_aprobada_por_moderador_conserva_el_prefijo():
    """'approved' en la comunidad NO es aprobación de SNGR: nunca se presenta como oficial."""
    r = parse(generate_cap(make_alert(status="approved"), [ZONE], now=NOW, settings=PROD))
    assert text_of(r, "c:info/c:headline").startswith("[NO OFICIAL]")
    assert "NO OFICIAL" in text_of(r, "c:note")
    assert "comunidad" in text_of(r, "c:info/c:senderName")


def test_sent_con_zona_horaria_de_ecuador():
    r = parse(generate_cap(make_alert(), [ZONE], now=NOW, settings=DEV))
    sent = text_of(r, "c:sent")
    assert sent == "2026-12-18T09:00:00-05:00"
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d-05:00", sent)
    assert text_of(r, "c:info/c:expires") == "2026-12-18T21:00:00-05:00"


def test_sent_sin_fracciones_de_segundo():
    assert format_time(NOW.replace(microsecond=123456)) == "2026-12-18T09:00:00-05:00"
    with pytest.raises(CapError):
        format_time(datetime(2026, 1, 1, 12, 0))  # sin zona horaria


def test_recordatorio_911():
    assert "911" in ensure_911(None)
    assert ensure_911("Siga indicaciones.") == "Siga indicaciones. Ante emergencia llame al 911."
    assert ensure_911("Llame al 911 ya.") == "Llame al 911 ya."
    r = parse(generate_cap(make_alert(instruction=None), [ZONE], now=NOW, settings=DEV))
    assert text_of(r, "c:info/c:instruction") == "Ante emergencia llame al 911."


def test_normalize_headline():
    assert normalize_headline("[NO OFICIAL] X", official=True) == "X"
    assert normalize_headline("X", official=False) == "[NO OFICIAL] X"


def test_poligono_abierto_o_corto_se_rechaza():
    with pytest.raises(CapError):
        polygon_text(RING[:-1])
    with pytest.raises(CapError):
        polygon_text(RING[:3])


# ---- negativos: fallan ANTES de generar el XML


def test_alerta_sin_zonas_falla():
    with pytest.raises(CapError, match="zonas"):
        generate_cap(make_alert(), [], now=NOW, settings=DEV)


@pytest.mark.parametrize("kw", [{"cap_identifier": None}, {"cap_identifier": "ABC-1"},
                                {"headline": ""}, {"event": None}])
def test_alerta_incompleta_falla(kw):
    with pytest.raises(CapError):
        generate_cap(make_alert(**kw), [ZONE], now=NOW, settings=DEV)


def _linked_alert(msg_type: str) -> Alert:
    return make_alert(msg_type=msg_type, cap_identifier="SOAT-EC-20261218-0002")


@pytest.mark.parametrize("msg_type", ["Update", "Cancel"])
def test_update_y_cancel_con_references_validan_contra_el_xsd(msg_type):
    xml = generate_cap(_linked_alert(msg_type), [ZONE], now=NOW, settings=DEV, references=REFS)
    validate_cap_xml(xml)
    r = parse(xml)
    assert text_of(r, "c:msgType") == msg_type
    assert text_of(r, "c:identifier") == "SOAT-EC-20261218-0002"
    assert text_of(r, "c:references") == REFS


@pytest.mark.parametrize("msg_type", ["Update", "Cancel"])
def test_update_y_cancel_sin_references_fallan(msg_type):
    with pytest.raises(CapError, match="references"):
        generate_cap(_linked_alert(msg_type), [ZONE], now=NOW, settings=DEV)


def test_msg_type_desconocido_falla():
    with pytest.raises(CapError, match="msgType"):
        generate_cap(_linked_alert("Ack"), [ZONE], now=NOW, settings=DEV, references=REFS)


@pytest.mark.parametrize("sender", ["alertas@sngr.gob.ec", "x@gob.ec", "x@GOB.EC", ""])
def test_remitente_gubernamental_o_vacio_rechazado(sender):
    s = Settings(env="dev", cap_sender=sender)
    with pytest.raises(CapError, match="remitente"):
        generate_cap(make_alert(), [ZONE], now=NOW, settings=s)


def test_severidad_desconocida_falla():
    with pytest.raises(ValueError, match="Severidad"):
        generate_cap(make_alert(severity="catastrofica"), [ZONE], now=NOW, settings=DEV)


def test_xml_invalido_segun_xsd_lanza_con_detalle_y_no_devuelve_nada():
    with pytest.raises(CapValidationError, match="línea"):
        generate_cap(make_alert(urgency="Urgentisimo"), [ZONE], now=NOW, settings=DEV)
    with pytest.raises(CapValidationError):
        generate_cap(make_alert(), [ZONE], now=NOW, settings=DEV, response_type="Huir")


def test_validate_cap_xml_rechaza_malformado_y_fuera_de_esquema():
    with pytest.raises(CapValidationError, match="mal formado"):
        validate_cap_xml("<alert>")
    with pytest.raises(CapValidationError):
        validate_cap_xml(f'<alert xmlns="{NS}"><identifier>x</identifier></alert>')
