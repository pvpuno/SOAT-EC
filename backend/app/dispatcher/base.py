"""Despacho de alertas. Solo se envían alertas APROBADAS por un moderador.

Aquí solo hay canales simulados (`MockChannel`); push/SMS/Telegram reales llegan en fases
posteriores. El CAP se regenera al despachar: así `sent` y el estado reflejan el momento real.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cap.generator import generate_for_alert
from app.cap.signer import sign_cap_xml
from app.config import Settings, get_settings
from app.db.models import Alert, AlertEvent, AuditLog, Rule


class DispatchError(RuntimeError):
    pass


class Channel(Protocol):
    name: str

    def send(self, *, alert_id: str, cap_xml: str, headline: str) -> None: ...


@dataclass
class MockChannel:
    name: str
    fail: bool = False
    sent: list[dict] = field(default_factory=list)

    def send(self, *, alert_id: str, cap_xml: str, headline: str) -> None:
        if self.fail:
            raise ConnectionError(f"canal simulado '{self.name}' caído")
        self.sent.append({"alert_id": alert_id, "cap_xml": cap_xml, "headline": headline})


@dataclass
class DispatchResult:
    status: str
    delivered: list[str]
    failed: list[str]


def _requested_channels(session: Session, alert: Alert, available: dict[str, Channel]) -> list[str]:
    if alert.rule_id:
        rule = session.get(Rule, alert.rule_id)
        if rule:
            return list(rule.action.get("channels", []))
    return list(available)


def _cancel_chain(session: Session, alert: Alert, now: datetime) -> None:
    """Al despacharse un `Cancel`, cierra también los ancestros publicados de la cadena."""
    parent_id = alert.parent_alert_id
    while parent_id is not None:
        parent = session.get(Alert, parent_id)
        if parent is None:
            return
        if parent.status in ("approved", "sent", "partial"):
            before = parent.status
            parent.status = "cancelled"
            session.add(AuditLog(actor="system:dispatcher", role="system", action="cancel",
                                 entity="alert", entity_id=str(parent.id), ts=now,
                                 before={"status": before}, after={"status": "cancelled"}))
        parent_id = parent.parent_alert_id


def dispatch_alert(
    session: Session, alert: Alert, channels: dict[str, Channel], now: datetime,
    settings: Settings | None = None,
) -> DispatchResult:
    if alert.status != "approved":
        raise DispatchError(f"solo se despachan alertas aprobadas (estado: {alert.status})")
    if alert.expires_at and now >= alert.expires_at:
        alert.status = "expired"
        session.add(AuditLog(actor="system:dispatcher", role="system", action="expire",
                             entity="alert", entity_id=str(alert.id), ts=now,
                             before={"status": "approved"}, after={"status": "expired"}))
        session.flush()
        raise DispatchError("la alerta aprobada ya venció; no se envía")
    settings = settings or get_settings()
    alert.cap_xml = generate_for_alert(session, alert, now, settings)  # validado contra XSD
    if settings.cap_private_key_pem and settings.cap_cert_pem:
        alert.cap_xml = sign_cap_xml(alert.cap_xml, settings.cap_private_key_pem,
                                     settings.cap_cert_pem)  # SPEC §8: firmar DESPUÉS de validar
    alert.status = "sending"
    delivered: list[str] = []
    failed: list[str] = []
    for name in _requested_channels(session, alert, channels):
        ch = channels.get(name)
        try:
            if ch is None:
                raise LookupError("canal no configurado")
            ch.send(alert_id=str(alert.id), cap_xml=alert.cap_xml, headline=alert.headline)
            delivered.append(name)
            session.add(AlertEvent(alert_id=alert.id, channel=name, state="sent", ts=now))
        except Exception as exc:  # noqa: BLE001 - un canal caído no debe frenar a los demás
            failed.append(name)
            session.add(AlertEvent(alert_id=alert.id, channel=name, state="failed", ts=now,
                                   detail={"error": type(exc).__name__}))
    alert.status = "sent" if delivered and not failed else "partial" if delivered else "failed"
    alert.sent_at = now if delivered else None
    if alert.msg_type == "Cancel" and delivered:
        alert.status = "cancelled"  # el Cancel se envió: el aviso deja de estar activo
        _cancel_chain(session, alert, now)
    session.add(AuditLog(actor="system:dispatcher", role="system", action="dispatch",
                         entity="alert", entity_id=str(alert.id), ts=now,
                         after={"status": alert.status, "delivered": delivered, "failed": failed}))
    session.flush()
    return DispatchResult(alert.status, delivered, failed)


def expire_stale(session: Session, now: datetime) -> int:
    """Marca como vencidas las alertas pendientes/aprobadas pasadas de su `expires_at`."""
    rows = session.scalars(
        select(Alert).where(Alert.status.in_(("pending", "approved")), Alert.expires_at <= now)
        .with_for_update(skip_locked=True)
    ).all()
    for a in rows:
        before = a.status
        a.status = "expired"
        session.add(AuditLog(actor="system:worker", role="system", action="expire",
                             entity="alert", entity_id=str(a.id), ts=now,
                             before={"status": before}, after={"status": "expired"}))
    session.flush()
    return len(rows)


def dispatch_approved(
    session: Session, channels: dict[str, Channel], now: datetime,
    settings: Settings | None = None,
) -> list[DispatchResult]:
    """Despacha las alertas aprobadas (una a una; un fallo no detiene a las demás)."""
    out = []
    alerts = session.scalars(
        select(Alert).where(Alert.status == "approved").order_by(Alert.approved_at)
        .with_for_update(skip_locked=True)
    ).all()
    for a in alerts:
        try:
            out.append(dispatch_alert(session, a, channels, now, settings))
        except DispatchError:
            continue  # p. ej. venció: ya quedó registrada como 'expired'
    return out
