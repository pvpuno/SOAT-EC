"""Moderación de avisos pendientes (aprobar / rechazar). Usada por la API y por scripts."""
from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db.models import Alert, AlertApproval, AuditLog


class ModerationError(RuntimeError):
    pass


class AlertNotFound(ModerationError):
    pass


class AlertExpired(ModerationError):
    pass


class AlreadyApproved(ModerationError):
    pass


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
