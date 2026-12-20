"""Conector `official_relay`: ingesta de avisos oficiales públicos como copia fiel.

El tipo `official_relay` ya existía en el modelo (con `source_ref` obligatorio y la excepción de
auto-aprobación de docs/MODO_COMUNITARIO.md), pero nada lo alimentaba. Este módulo parsea un
payload JSON de una fuente oficial y crea alertas `official_relay` idempotentes por `source_ref`.

Reglas:
- Copia fiel: no se reescribe el contenido oficial; en modo comunitario el CAP conserva
  `[NO OFICIAL]` y el disclaimer, y `source_ref` apunta al original.
- `source_ref` es obligatorio (CHECK `relay_needs_source`) y sirve de clave de idempotencia.
- `relay_auto_approve=true` permite despachar sin moderador solo para esta copia fiel
  (approvals_required=1 con aprobación del sistema); las reglas comunitarias siguen exigiendo
  moderación y quórum de personas distintas.
- La fuente real de avisos oficiales está pendiente (ROADMAP, issue `help wanted`); aquí se
  ingieren payloads JSON, igual que el ingestor INAMHI opera con mock hasta validar su contrato.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cap.generator import generate_for_alert
from app.cap.identifiers import next_cap_identifier
from app.config import Settings, get_settings
from app.db.models import Alert, AlertApproval, AlertZone, AuditLog, Zone
from app.moderation import RESPONSE_TYPES, SEVERITIES, URGENCIES, required_approvals

EVENTS = {"Flood", "FlashFlood", "Landslide", "Tsunami", "Storm", "Other"}
SYSTEM_ACTOR = "system:official_relay"


class OfficialRelayError(ValueError):
    """Payload oficial inválido: falla antes de insertar."""


@dataclass(frozen=True)
class RelayAlertData:
    source_ref: str
    event: str
    severity: str
    urgency: str
    headline: str
    zone_codes: tuple[str, ...]
    certainty: str = "Likely"
    response_type: str = "Prepare"
    description: str | None = None
    instruction: str | None = None
    expires_at: datetime | None = None


def parse_relay_alert(payload: dict) -> RelayAlertData:
    if not isinstance(payload, dict):
        raise OfficialRelayError("cada aviso debe ser un objeto JSON")
    source_ref = str(payload.get("source_ref") or "").strip()
    headline = str(payload.get("headline") or "").strip()
    zone_codes = tuple(payload.get("zones") or ())
    if not source_ref:
        raise OfficialRelayError("source_ref es obligatorio para official_relay")
    if not headline:
        raise OfficialRelayError("headline es obligatorio")
    if not zone_codes:
        raise OfficialRelayError("se requieren zonas (códigos)")
    event, severity, urgency = payload.get("event"), payload.get("severity"), payload.get("urgency")
    response_type = payload.get("response_type") or "Prepare"
    for key, value, valid in (("event", event, EVENTS), ("severity", severity, SEVERITIES),
                              ("urgency", urgency, URGENCIES),
                              ("response_type", response_type, RESPONSE_TYPES)):
        if value not in valid:
            raise OfficialRelayError(f"{key} inválido: {value!r}")
    expires_at = payload.get("expires_at")
    if isinstance(expires_at, str):
        try:
            expires_at = datetime.fromisoformat(expires_at)
        except ValueError as exc:
            raise OfficialRelayError(f"expires_at ISO inválido: {exc}") from exc
    if expires_at is not None and expires_at.tzinfo is None:
        raise OfficialRelayError("expires_at debe tener zona horaria")
    return RelayAlertData(
        source_ref=source_ref, event=event, severity=severity, urgency=urgency,
        headline=headline, zone_codes=zone_codes,
        certainty=payload.get("certainty") or "Likely", response_type=response_type,
        description=payload.get("description"), instruction=payload.get("instruction"),
        expires_at=expires_at,
    )


def create_relay_alert(session: Session, data: RelayAlertData, now: datetime,
                       settings: Settings | None = None) -> Alert | None:
    """Crea la alerta `official_relay` si `source_ref` no fue ingerida antes (idempotente)."""
    settings = settings or get_settings()
    existing = session.scalar(select(Alert).where(Alert.origin == "official_relay",
                                                  Alert.source_ref == data.source_ref).limit(1))
    if existing is not None:
        return None
    zones = []
    for code in data.zone_codes:
        zone = session.scalar(select(Zone).where(Zone.code == code))
        if zone is None:
            raise OfficialRelayError(f"zona desconocida: {code}")
        zones.append(zone)
    auto = settings.relay_auto_approve
    alert = Alert(
        cap_identifier=next_cap_identifier(session, now),
        origin="official_relay", source_ref=data.source_ref,
        status="pending", created_at=now,
        severity=data.severity, urgency=data.urgency, certainty=data.certainty,
        event=data.event, response_type=data.response_type,
        headline=data.headline, description=data.description, instruction=data.instruction,
        expires_at=data.expires_at or now + timedelta(hours=12),
        approvals_required=(1 if auto else
                            required_approvals(data.severity, data.response_type, settings)),
        evidence={"relay_source_ref": data.source_ref},
    )
    session.add(alert)
    session.flush()
    session.add_all([AlertZone(alert_id=alert.id, zone_id=z.id) for z in zones])
    session.flush()
    if auto:
        # Excepción de MODO_COMUNITARIO: copia fiel que puede despacharse automáticamente.
        session.add(AlertApproval(alert_id=alert.id, moderator=SYSTEM_ACTOR, approved_at=now))
        session.flush()
        alert.status, alert.approved_by, alert.approved_at = "approved", SYSTEM_ACTOR, now
        session.flush()  # el trigger de quórum valida la aprobación del sistema
    alert.cap_xml = generate_for_alert(session, alert, now, settings)
    session.add(AuditLog(actor=SYSTEM_ACTOR, role="system", action="relay_ingest", entity="alert",
                         entity_id=str(alert.id), ts=now,
                         after={"source_ref": data.source_ref, "status": alert.status,
                                "zones": [z.code for z in zones]}))
    session.flush()
    return alert


def ingest_payload(session: Session, payload: dict, now: datetime,
                   settings: Settings | None = None) -> list[Alert]:
    """Ingresa uno o varios avisos desde `{"alerts": [...]}` (o un objeto JSON único)."""
    settings = settings or get_settings()
    items = payload.get("alerts") if isinstance(payload, dict) else None
    if items is None:
        items = [payload]
    if not isinstance(items, list):
        raise OfficialRelayError("'alerts' debe ser una lista")
    out: list[Alert] = []
    for item in items:
        alert = create_relay_alert(session, parse_relay_alert(item), now, settings)
        if alert is not None:
            out.append(alert)
    session.commit()
    return out
