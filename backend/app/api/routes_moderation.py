"""Cola de moderación. Lectura: viewer o superior. Aprobar/rechazar: approver o superior."""
from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.api.deps import (
    AS_APPROVER,
    AS_OPERATOR,
    AS_VIEWER,
    client_ip,
    get_now,
    get_session,
)
from app.api.schemas import AlertModeration, AlertModerationDetail, AuditEntry, RejectIn, UpdateIn
from app.db.models import Alert, AlertApproval, AuditLog, Moderator
from app.moderation import (
    AlertExpired,
    AlertNotFound,
    ModerationError,
    approve_alert,
    create_cancel,
    create_update,
    reject_alert,
)

router = APIRouter(prefix="/api/v1/moderation", tags=["moderación"])
SLA_SECONDS = 180  # SPEC §7.4: a los 3 min la propuesta se considera fuera de SLA
STATUSES = {"pending", "approved", "rejected", "expired", "sending", "sent", "partial", "failed",
            "cancelled"}


def _zone_codes(session: Session, alert_ids: list[UUID]) -> dict[UUID, list[str]]:
    if not alert_ids:
        return {}
    rows = session.execute(text(
        "SELECT az.alert_id, z.code FROM alert_zones az JOIN zones z ON z.id = az.zone_id "
        "WHERE az.alert_id = ANY(CAST(:ids AS uuid[])) ORDER BY z.code"),
        {"ids": [str(i) for i in alert_ids]})
    out: dict[UUID, list[str]] = {i: [] for i in alert_ids}
    for r in rows:
        out[r.alert_id].append(r.code)
    return out


def _approvals(session: Session, alert_ids: list[UUID]) -> dict[UUID, list[str]]:
    out: dict[UUID, list[str]] = {i: [] for i in alert_ids}
    if alert_ids:
        rows = session.scalars(select(AlertApproval).where(AlertApproval.alert_id.in_(alert_ids))
                               .order_by(AlertApproval.approved_at, AlertApproval.moderator))
        for r in rows:
            out[r.alert_id].append(r.moderator)
    return out


def _view(a: Alert, zones: list[str], approvals: list[str], now: datetime, detail: bool = False):
    age = max(0, int((now - a.created_at).total_seconds()))
    data = {c: getattr(a, c) for c in AlertModeration.model_fields if hasattr(a, c)}
    data.update(zones=zones, approvals=approvals, age_seconds=age,
                sla_breached=a.status == "pending" and age > SLA_SECONDS)
    return (AlertModerationDetail(**data, cap_xml=a.cap_xml) if detail
            else AlertModeration(**data))


@router.get("/alerts", response_model=list[AlertModeration])
def list_alerts(
    status: str = Query("pending"),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    _: Moderator = AS_VIEWER,
    session: Session = Depends(get_session),
    now: datetime = Depends(get_now),
):
    """Alertas por estado (por defecto, las pendientes), las más antiguas primero."""
    if status not in STATUSES:
        raise HTTPException(422, f"status debe ser uno de {sorted(STATUSES)}")
    rows = session.scalars(select(Alert).where(Alert.status == status)
                           .order_by(Alert.created_at).limit(limit).offset(offset)).all()
    ids = [a.id for a in rows]
    zones, appr = _zone_codes(session, ids), _approvals(session, ids)
    return [_view(a, zones[a.id], appr[a.id], now) for a in rows]


@router.get("/alerts/{alert_id}", response_model=AlertModerationDetail)
def get_alert(
    alert_id: UUID,
    _: Moderator = AS_VIEWER,
    session: Session = Depends(get_session),
    now: datetime = Depends(get_now),
):
    """Detalle con evidencia (lecturas y umbrales) y el CAP exacto que se enviaría."""
    a = session.get(Alert, alert_id)
    if a is None:
        raise HTTPException(404, "alerta inexistente")
    return _view(a, _zone_codes(session, [a.id])[a.id], _approvals(session, [a.id])[a.id],
                 now, detail=True)


def _decide(session: Session, fn, *args, **kwargs):
    try:
        alert = fn(session, *args, **kwargs)
    except AlertNotFound as exc:
        session.rollback()
        raise HTTPException(404, str(exc)) from None
    except AlertExpired as exc:
        session.commit()  # conserva el paso a 'expired' y su auditoría
        raise HTTPException(409, str(exc)) from None
    except ModerationError as exc:
        session.rollback()
        raise HTTPException(409, str(exc)) from None
    session.commit()
    return alert


@router.post("/alerts/{alert_id}/approve", response_model=AlertModeration)
def approve(
    alert_id: UUID, request: Request,
    mod: Moderator = AS_APPROVER,
    session: Session = Depends(get_session),
    now: datetime = Depends(get_now),
):
    """Registra tu aprobación. Si la alerta exige dos personas, sigue `pending` hasta que otra
    persona DISTINTA la apruebe. NO envía nada: lo hace el worker de despacho."""
    a = _decide(session, approve_alert, alert_id, mod.username, now, ip=client_ip(request))
    return _view(a, _zone_codes(session, [a.id])[a.id], _approvals(session, [a.id])[a.id], now)


@router.post("/alerts/{alert_id}/reject", response_model=AlertModeration)
def reject(
    alert_id: UUID, body: RejectIn, request: Request,
    mod: Moderator = AS_APPROVER,
    session: Session = Depends(get_session),
    now: datetime = Depends(get_now),
):
    """Rechaza una alerta pendiente; el motivo queda en la auditoría."""
    a = _decide(session, reject_alert, alert_id, mod.username, body.reason, now,
                ip=client_ip(request))
    return _view(a, _zone_codes(session, [a.id])[a.id], _approvals(session, [a.id])[a.id], now)


@router.post("/alerts/{alert_id}/cancel", response_model=AlertModeration)
def cancel(
    alert_id: UUID, body: RejectIn, request: Request,
    mod: Moderator = AS_APPROVER,
    session: Session = Depends(get_session),
    now: datetime = Depends(get_now),
):
    """Cancela un aviso PUBLICADO: crea una hija `Cancel` que requiere aprobación (con el quórum
    de la original). Al despacharse se envía CAP `Cancel` con <references> y el aviso deja de
    listarse como activo. NO envía nada por sí mismo: lo hace el worker."""
    a = _decide(session, create_cancel, alert_id, mod.username, body.reason, now,
                ip=client_ip(request))
    return _view(a, _zone_codes(session, [a.id])[a.id], _approvals(session, [a.id])[a.id], now)


@router.post("/alerts/{alert_id}/update", response_model=AlertModeration)
def update(
    alert_id: UUID, body: UpdateIn, request: Request,
    mod: Moderator = AS_APPROVER,
    session: Session = Depends(get_session),
    now: datetime = Depends(get_now),
):
    """Actualiza/escala un aviso PUBLICADO (p. ej. Prepare → Evacuate): crea una hija `Update`
    con su propia ronda de aprobaciones. Al despacharse se envía CAP `Update` con <references>.
    NO envía nada por sí mismo: lo hace el worker."""
    changes = body.model_dump(exclude={"reason"}, exclude_unset=True)
    a = _decide(session, create_update, alert_id, mod.username, body.reason, changes, now,
                ip=client_ip(request))
    return _view(a, _zone_codes(session, [a.id])[a.id], _approvals(session, [a.id])[a.id], now)


@router.get("/audit", response_model=list[AuditEntry])
def audit(
    alert_id: UUID | None = None,
    limit: int = Query(100, ge=1, le=500),
    _: Moderator = AS_OPERATOR,
    session: Session = Depends(get_session),
):
    """Bitácora (solo lectura) de propuestas, decisiones y envíos."""
    q = select(AuditLog).order_by(AuditLog.id.desc()).limit(limit)
    if alert_id:
        q = q.where(AuditLog.entity == "alert", AuditLog.entity_id == str(alert_id))
    return session.scalars(q).all()
