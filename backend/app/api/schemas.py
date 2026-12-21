from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class LoginIn(BaseModel):
    username: str = Field(min_length=3, max_length=40)
    password: str = Field(min_length=1, max_length=200)


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    role: str


class RejectIn(BaseModel):
    reason: str = Field(min_length=5, max_length=500)


class UpdateIn(BaseModel):
    """Cambios para escalar/corregir un aviso publicado; siempre con motivo auditado."""

    reason: str = Field(min_length=5, max_length=500)
    response_type: Literal["Shelter", "Evacuate", "Prepare", "Execute", "Avoid", "Monitor",
                           "Assess", "AllClear", "None"] | None = None
    severity: Literal["minor", "moderate", "severe", "extreme"] | None = None
    urgency: Literal["Immediate", "Expected", "Future", "Past", "Unknown"] | None = None
    headline: str | None = Field(default=None, min_length=1, max_length=500)
    description: str | None = Field(default=None, max_length=5000)
    instruction: str | None = Field(default=None, max_length=2000)


class AlertPublic(BaseModel):
    """Vista pública: sin evidencia interna ni identidad de moderadores."""

    cap_identifier: str
    event: str
    severity: str
    urgency: str
    certainty: str
    headline: str
    description: str | None
    instruction: str | None
    sent_at: datetime | None
    expires_at: datetime | None
    zones: list[str]
    official: bool = False


class AlertsPublicOut(BaseModel):
    disclaimer: str
    alerts: list[AlertPublic]


class AlertModeration(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    cap_identifier: str
    status: str
    msg_type: str  # Alert | Update | Cancel
    parent_alert_id: UUID | None  # presente en las hijas Update/Cancel
    origin: str
    severity: str
    urgency: str
    event: str
    response_type: str
    response_priority: float = 1.0
    headline: str
    description: str | None
    instruction: str | None
    evidence: dict[str, Any] | None
    zones: list[str]
    approvals_required: int
    approvals: list[str]  # personas que ya aprobaron (quórum = approvals_required)
    created_at: datetime
    expires_at: datetime | None
    approved_by: str | None
    approved_at: datetime | None
    age_seconds: int
    sla_breached: bool


class AlertModerationDetail(AlertModeration):
    cap_xml: str | None


class AuditEntry(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    ts: datetime
    actor: str
    action: str
    entity_id: str
    before: dict[str, Any] | None
    after: dict[str, Any] | None
