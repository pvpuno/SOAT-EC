"""CAP Update/Cancel: cancelación de avisos publicados y escalada Prepare → Evacuate.

Las hijas `Update`/`Cancel` (`parent_alert_id`) nacen `pending` con su propia ronda de
aprobaciones; al despacharse emiten el CAP con `<references>` al mensaje anterior.
"""
import json
from datetime import timedelta

import pytest
from lxml import etree
from sqlalchemy import text

from app.cap.generator import NS
from app.dispatcher.base import MockChannel, dispatch_alert
from app.moderation import ModerationError, approve_alert, create_cancel, create_update
from app.tests.common import NOW, approve_quorum, cycle

pytestmark = pytest.mark.db
Q = {"c": NS}


def set_action(s, **patch):
    s.execute(text("UPDATE rules SET action = action || CAST(:p AS jsonb)"),
              {"p": json.dumps(patch)})
    s.commit()


def published(s, **patch):
    """Alerta del motor ya aprobada y despachada (publicada)."""
    if patch:
        set_action(s, **patch)
    (a,) = cycle(s, [5.2, 5.3, 5.5]).alerts
    approve_quorum(s, a)
    dispatch_alert(s, a, {"push": MockChannel("push")}, NOW)
    assert a.status == "sent"
    return a


def sent_cap(channel):
    return etree.fromstring(channel.sent[-1]["cap_xml"].encode())


def test_cancel_publicada_despacha_cancel_y_cierra_la_cadena(s):
    parent = published(s)
    child = create_cancel(s, parent.id, "ana", "falsa alarma", NOW)
    assert (child.msg_type, child.status, child.parent_alert_id) == ("Cancel", "pending", parent.id)
    assert child.approvals_required == parent.approvals_required
    r = etree.fromstring(child.cap_xml.encode())
    assert r.findtext("c:msgType", namespaces=Q) == "Cancel"
    assert parent.cap_identifier in r.findtext("c:references", namespaces=Q)

    approve_alert(s, child.id, "ana", NOW)
    assert child.status == "pending"  # el quórum de la original también aplica a la hija
    approve_alert(s, child.id, "beto", NOW)
    assert child.status == "approved"

    push = MockChannel("push")
    dispatch_alert(s, child, {"push": push}, NOW + timedelta(minutes=1))
    assert child.status == "cancelled" and parent.status == "cancelled"
    sent = sent_cap(push)
    assert sent.findtext("c:msgType", namespaces=Q) == "Cancel"
    assert parent.cap_identifier in sent.findtext("c:references", namespaces=Q)


def test_escalar_prepare_a_evacuate_exige_dos_y_despacha_update(s):
    parent = published(s, severity="moderate")  # Prepare con 1 aprobación
    child = create_update(s, parent.id, "ana", "sube el nivel del río",
                          {"response_type": "Evacuate"}, NOW)
    assert (child.msg_type, child.response_type, child.status) == ("Update", "Evacuate", "pending")
    assert child.approvals_required == 2  # Evacuate exige dos personas DISTINTAS
    approve_alert(s, child.id, "ana", NOW)
    assert child.status == "pending"
    approve_alert(s, child.id, "beto", NOW)
    assert child.status == "approved"

    push = MockChannel("push")
    dispatch_alert(s, child, {"push": push}, NOW + timedelta(minutes=1))
    assert child.status == "sent" and parent.status == "sent"
    sent = sent_cap(push)
    assert sent.findtext("c:msgType", namespaces=Q) == "Update"
    assert sent.findtext("c:info/c:responseType", namespaces=Q) == "Evacuate"
    assert parent.cap_identifier in sent.findtext("c:references", namespaces=Q)


def test_solo_publicadas_admiten_update_o_cancel(s):
    (a,) = cycle(s, [5.2, 5.3, 5.5]).alerts  # pending, no publicada
    with pytest.raises(ModerationError, match="publicado"):
        create_cancel(s, a.id, "ana", "motivo válido", NOW)
    with pytest.raises(ModerationError, match="publicado"):
        create_update(s, a.id, "ana", "motivo válido", {"severity": "extreme"}, NOW)


def test_no_duplicar_update_o_cancel_en_curso(s):
    parent = published(s)
    create_cancel(s, parent.id, "ana", "motivo válido", NOW)
    with pytest.raises(ModerationError, match="en curso"):
        create_cancel(s, parent.id, "beto", "otro motivo válido", NOW)
    with pytest.raises(ModerationError, match="ningún cambio"):
        create_update(s, parent.id, "ana", "motivo válido", {}, NOW)


def test_update_posterior_encadena_al_update_publicado(s):
    parent = published(s, severity="moderate")
    u1 = create_update(s, parent.id, "ana", "ajuste de redacción",
                       {"headline": "Crecida moderada cerca de Esmeraldas"}, NOW)
    approve_alert(s, u1.id, "ana", NOW)  # moderate + Prepare: 1 aprobación
    assert u1.status == "approved"
    dispatch_alert(s, u1, {"push": MockChannel("push")}, NOW + timedelta(minutes=1))
    assert u1.status == "sent"

    u2 = create_update(s, parent.id, "beto", "ahora sí evacuar", {"response_type": "Evacuate"}, NOW)
    assert u2.parent_alert_id == u1.id  # referencia al último Update publicado de la cadena
    r = etree.fromstring(u2.cap_xml.encode())
    assert u1.cap_identifier in r.findtext("c:references", namespaces=Q)


def test_cancel_tras_update_cierra_toda_la_cadena(s):
    parent = published(s, severity="moderate")
    u1 = create_update(s, parent.id, "ana", "ajuste de redacción",
                       {"headline": "Crecida moderada cerca de Esmeraldas"}, NOW)
    approve_alert(s, u1.id, "ana", NOW)
    dispatch_alert(s, u1, {"push": MockChannel("push")}, NOW + timedelta(minutes=1))
    assert u1.status == "sent"

    c1 = create_cancel(s, parent.id, "beto", "el evento cesó", NOW)
    assert c1.parent_alert_id == u1.id and c1.approvals_required == 1  # quórum de u1
    approve_alert(s, c1.id, "ana", NOW)  # otra ronda: la misma persona puede aprobar la hija
    assert c1.status == "approved"
    dispatch_alert(s, c1, {"push": MockChannel("push")}, NOW + timedelta(minutes=2))
    assert (c1.status, u1.status, parent.status) == ("cancelled", "cancelled", "cancelled")


def test_update_rechaza_valores_invalidos_y_motivo_corto(s):
    parent = published(s)
    with pytest.raises(ModerationError, match="inválido"):
        create_update(s, parent.id, "ana", "motivo válido", {"response_type": "Huir"}, NOW)
    with pytest.raises(ModerationError, match="motivo"):
        create_update(s, parent.id, "ana", "no", {"severity": "extreme"}, NOW)
