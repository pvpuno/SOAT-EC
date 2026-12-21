"""Moderación de avisos: aprobar/rechazar pendientes y Update/Cancel de avisos publicados.

Un `Update` o `Cancel` sobre un aviso publicado nace como ALERTA HIJA (`parent_alert_id`) en
estado `pending`, con su propia ronda de aprobaciones de personas distintas. Al despacharse se
emite el CAP correspondiente con `<references>` al mensaje anterior (ver app/cap/generator.py).
"""
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cap.generator import generate_for_alert
from app.cap.identifiers import next_cap_identifier
from app.config import Settings, get_settings
from app.db.models import Alert, AlertApproval, AlertZone, AuditLog


class ModerationError(RuntimeError):
    pass


class AlertNotFound(ModerationError):
    pass


class AlertExpired(ModerationError):
    pass


class AlreadyApproved(ModerationError):
    pass


PUBLISHED = ("sent", "partial")  # estados de un aviso ya despachado
ACTIVE_CHILD = ("pending", "approved", "sending")  # hijas Update/Cancel en curso
RESPONSE_TYPES = {"Shelter", "Evacuate", "Prepare", "Execute", "Avoid", "Monitor",
                  "Assess", "AllClear", "None"}
SEVERITIES = {"minor", "moderate", "severe", "extreme"}
URGENCIES = {"Immediate", "Expected", "Future", "Past", "Unknown"}


def required_approvals(severity: str, response_type: str, settings: Settings | None = None) -> int:
    """Aprobaciones de personas distintas exigidas: 1, o más si el riesgo es alto."""
    settings = settings or get_settings()
    high = severity in settings.two_person_severities or (
        response_type == "Evacuate" and settings.two_person_for_evacuate
    )
    return max(1, settings.min_approvals_high_risk) if high else 1


def approvers_of(session: Session, alert_id: UUID) -> list[str]:
    return list(session.scalars(
        select(AlertApproval.moderator).where(AlertApproval.alert_id == alert_id)
        .order_by(AlertApproval.approved_at, AlertApproval.moderator)))


def _lock_pending(session: Session, alert_id: UUID, now: datetime, actor: str, ip: str | None):
    """Bloquea la fila (evita doble decisión concurrente) y exige estado `pending` y vigente."""
    alert = session.get(Alert, alert_id, with_for_update=True, populate_existing=True)
    if alert is None:
        raise AlertNotFound("alerta inexistente")
    if alert.status != "pending":
        raise ModerationError(f"solo se moderan alertas pendientes (estado: {alert.status})")
    if alert.expires_at and now >= alert.expires_at:
        alert.status = "expired"
        session.add(AuditLog(actor=actor, role="moderator", action="expire", entity="alert",
                             entity_id=str(alert.id), ts=now, ip=ip,
                             before={"status": "pending"}, after={"status": "expired"}))
        session.flush()
        raise AlertExpired("la alerta venció antes de ser moderada; no se puede aprobar")
    return alert


def approve_alert(
    session: Session, alert_id: UUID, approver: str, now: datetime, ip: str | None = None
) -> Alert:
    """Registra la aprobación de `approver`. La alerta pasa a `approved` solo al reunir
    `approvals_required` personas DISTINTAS; mientras tanto sigue `pending`."""
    alert = _lock_pending(session, alert_id, now, approver, ip)
    previous = approvers_of(session, alert.id)
    if approver in previous:
        raise AlreadyApproved("ya aprobaste esta alerta; se requiere a otra persona distinta")
    session.add(AlertApproval(alert_id=alert.id, moderator=approver, approved_at=now))
    session.flush()
    everyone = [*previous, approver]
    if len(everyone) >= alert.approvals_required:
        alert.status, alert.approved_by, alert.approved_at = "approved", ", ".join(everyone), now
    session.add(AuditLog(
        actor=approver, role="moderator", action="approve", entity="alert",
        entity_id=str(alert.id), ts=now, ip=ip, before={"status": "pending"},
        after={"status": alert.status, "approvals": len(everyone),
               "required": alert.approvals_required}))
    session.flush()
    return alert


def reject_alert(
    session: Session, alert_id: UUID, rejecter: str, reason: str, now: datetime,
    ip: str | None = None,
) -> Alert:
    if len(reason.strip()) < 5:
        raise ModerationError("el rechazo requiere un motivo (mínimo 5 caracteres)")
    alert = _lock_pending(session, alert_id, now, rejecter, ip)
    alert.status = "rejected"
    session.add(AuditLog(actor=rejecter, role="moderator", action="reject", entity="alert",
                         entity_id=str(alert.id), ts=now, ip=ip,
                         before={"status": "pending"},
                         after={"status": "rejected", "reason": reason.strip()}))
    session.flush()
    return alert


# ------------------------------------------------- Update / Cancel de avisos publicados


def _lock_published(session: Session, alert_id: UUID, now: datetime) -> Alert:
    """Bloquea la fila y exige un aviso ya despachado y vigente."""
    alert = session.get(Alert, alert_id, with_for_update=True, populate_existing=True)
    if alert is None:
        raise AlertNotFound("alerta inexistente")
    if alert.status not in PUBLISHED:
        raise ModerationError(f"solo se actualiza/cancela un aviso publicado (estado: {alert.status})")
    if alert.expires_at and now >= alert.expires_at:
        raise ModerationError("el aviso ya venció; no se puede actualizar ni cancelar")
    return alert


def _latest_published_update(session: Session, alert: Alert) -> Alert:
    """Si ya hubo un `Update` publicado, el próximo Update/Cancel lo referencia a él (cadena)."""
    current = alert
    while True:
        child = session.scalar(
            select(Alert).where(Alert.parent_alert_id == current.id, Alert.msg_type == "Update",
                                Alert.status.in_(PUBLISHED))
            .order_by(Alert.created_at.desc()).limit(1))
        if child is None:
            return current
        current = child


def _spawn_child(
    session: Session, parent: Alert, msg_type: str, now: datetime, changes: dict[str, Any],
    evidence: dict[str, Any], approvals_required: int, settings: Settings,
) -> Alert:
    """Crea la hija `pending` con su propio quórum, copia zonas y deja el CAP de vista previa."""
    child = Alert(
        cap_identifier=next_cap_identifier(session, now),
        origin=parent.origin, source_ref=parent.source_ref, rule_id=parent.rule_id,
        parent_alert_id=parent.id, msg_type=msg_type, status="pending", created_at=now,
        severity=changes.get("severity", parent.severity),
        urgency=changes.get("urgency", parent.urgency),
        certainty=parent.certainty, event=parent.event,
        response_type=changes.get("response_type", parent.response_type),
        headline=changes.get("headline", parent.headline),
        description=changes.get("description", parent.description),
        instruction=changes.get("instruction", parent.instruction),
        expires_at=parent.expires_at, approvals_required=approvals_required, evidence=evidence,
        response_priority=parent.response_priority,
    )
    session.add(child)
    session.flush()
    zones = session.scalars(select(AlertZone).where(AlertZone.alert_id == parent.id)).all()
    session.add_all([AlertZone(alert_id=child.id, zone_id=z.zone_id) for z in zones])
    session.flush()
    child.cap_xml = generate_for_alert(session, child, now, settings)  # CAP exacto para moderar
    return child


def _check_no_child_in_progress(session: Session, parent: Alert, msg_type: str) -> None:
    duplicate = session.scalar(
        select(Alert).where(Alert.parent_alert_id == parent.id, Alert.msg_type == msg_type,
                            Alert.status.in_(ACTIVE_CHILD)).limit(1))
    if duplicate is not None:
        raise ModerationError(f"ya existe un {msg_type} en curso para este aviso")


def create_cancel(
    session: Session, alert_id: UUID, actor: str, reason: str, now: datetime,
    ip: str | None = None, settings: Settings | None = None,
) -> Alert:
    """Cancela un aviso PUBLICADO: crea una hija `Cancel` pendiente de aprobación.

    La cancelación conserva el quórum de la alerta original. Al despacharse, el CAP `Cancel` se
    envía con `<references>` y toda la cadena queda en estado `cancelled` (ver dispatcher).
    """
    settings = settings or get_settings()
    if len(reason.strip()) < 5:
        raise ModerationError("la cancelación requiere un motivo (mínimo 5 caracteres)")
    original = _lock_published(session, alert_id, now)
    parent = _latest_published_update(session, original)
    _check_no_child_in_progress(session, parent, "Cancel")
    child = _spawn_child(
        session, parent, "Cancel", now, {},
        evidence={"cancel_reason": reason.strip(), "parent_alert_id": str(parent.id)},
        approvals_required=parent.approvals_required, settings=settings,
    )
    session.add(AuditLog(actor=actor, role="moderator", action="cancel_requested", entity="alert",
                         entity_id=str(original.id), ts=now, ip=ip,
                         before={"status": original.status},
                         after={"cancel_alert_id": str(child.id), "msg_type": "Cancel",
                                "reason": reason.strip()}))
    session.flush()
    return child


def create_update(
    session: Session, alert_id: UUID, actor: str, reason: str, changes: dict[str, Any],
    now: datetime, ip: str | None = None, settings: Settings | None = None,
) -> Alert:
    """Actualiza/escala un aviso PUBLICADO (p. ej. Prepare → Evacuate).

    `changes` admite response_type, severity, urgency, headline, description e instruction. La
    hija `Update` exige `required_approvals` sobre los valores nuevos: `Evacuate` u otro riesgo
    alto necesitan dos personas DISTINTAS antes de despacharse.
    """
    settings = settings or get_settings()
    if len(reason.strip()) < 5:
        raise ModerationError("la actualización requiere un motivo (mínimo 5 caracteres)")
    allowed = {"response_type", "severity", "urgency", "headline", "description", "instruction"}
    changes = {k: v for k, v in changes.items() if k in allowed and v is not None}
    if not changes:
        raise ModerationError("la actualización no trae ningún cambio")
    for key, valid in (("response_type", RESPONSE_TYPES), ("severity", SEVERITIES),
                       ("urgency", URGENCIES)):
        if key in changes and changes[key] not in valid:
            raise ModerationError(f"{key} inválido: {changes[key]!r}")
    original = _lock_published(session, alert_id, now)
    parent = _latest_published_update(session, original)
    _check_no_child_in_progress(session, parent, "Update")
    severity = changes.get("severity", parent.severity)
    response_type = changes.get("response_type", parent.response_type)
    child = _spawn_child(
        session, parent, "Update", now, changes,
        evidence={"update_reason": reason.strip(), "changes": changes,
                  "parent_alert_id": str(parent.id)},
        approvals_required=required_approvals(severity, response_type, settings), settings=settings,
    )
    session.add(AuditLog(actor=actor, role="moderator", action="update_requested", entity="alert",
                         entity_id=str(original.id), ts=now, ip=ip,
                         before={"status": original.status, "response_type": original.response_type,
                                 "severity": original.severity},
                         after={"update_alert_id": str(child.id), "msg_type": "Update",
                                "changes": changes, "reason": reason.strip()}))
    session.flush()
    return child
