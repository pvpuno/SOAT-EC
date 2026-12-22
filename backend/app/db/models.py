"""Modelos ORM (SQLAlchemy 2 + GeoAlchemy2).

La fuente de verdad del esquema es la migración Alembic (`0001_initial`), que usa SQL explícito
para PostGIS, particionado y CHECKs. `app/tests/test_models_metadata.py` verifica que ambos
coincidan en nombres de tablas. Distancias en metros: usar `geography` o EPSG:32717, nunca grados.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal

from geoalchemy2 import Geometry
from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, BYTEA, INET, JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

UUID_PK = {"primary_key": True, "server_default": text("gen_random_uuid()")}
NOW = {"server_default": func.now()}


class Base(DeclarativeBase):
    pass


class Zone(Base):
    __tablename__ = "zones"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), **UUID_PK)
    code: Mapped[str] = mapped_column(Text, unique=True)
    name: Mapped[str] = mapped_column(Text)
    province: Mapped[str] = mapped_column(Text)
    canton: Mapped[str] = mapped_column(Text)
    parish: Mapped[str | None] = mapped_column(Text)
    geom = mapped_column(Geometry("POLYGON", srid=4326, spatial_index=False), nullable=False)
    population: Mapped[int | None] = mapped_column(Integer)
    vulnerability: Mapped[Decimal | None] = mapped_column(Numeric(3, 2))
    vuln_weight: Mapped[Decimal | None] = mapped_column(Numeric)
    timezone: Mapped[str] = mapped_column(Text, server_default="America/Guayaquil")
    data_quality: Mapped[str] = mapped_column(Text, server_default="placeholder")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), **NOW)


class Station(Base):
    __tablename__ = "stations"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), **UUID_PK)
    code: Mapped[str] = mapped_column(Text, unique=True)
    name: Mapped[str | None] = mapped_column(Text)
    type: Mapped[str] = mapped_column(Text)  # pluvio | hidro | meteo
    source: Mapped[str] = mapped_column(Text)  # inamhi | iot
    geom = mapped_column(Geometry("POINT", srid=4326, spatial_index=False), nullable=False)
    metric: Mapped[str] = mapped_column(Text)
    threshold_warn: Mapped[Decimal | None] = mapped_column(Numeric)
    threshold_alert: Mapped[Decimal | None] = mapped_column(Numeric)
    threshold_crit: Mapped[Decimal | None] = mapped_column(Numeric)
    basin: Mapped[str | None] = mapped_column(Text)
    last_reading_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Reading(Base):
    __tablename__ = "readings"
    __table_args__ = (
        UniqueConstraint("station_id", "ts", "source"),
        {"postgresql_partition_by": "RANGE (ts)"},
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    station_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("stations.id"))
    value: Mapped[Decimal] = mapped_column(Numeric)
    unit: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str] = mapped_column(Text)
    quality: Mapped[str] = mapped_column(Text, server_default="ok")
    raw = mapped_column(JSONB)


class Rule(Base):
    __tablename__ = "rules"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), **UUID_PK)
    name: Mapped[str] = mapped_column(Text)
    version: Mapped[int] = mapped_column(Integer, server_default="1")
    enabled: Mapped[bool] = mapped_column(Boolean, server_default="true")
    condition = mapped_column(JSONB, nullable=False)
    action = mapped_column(JSONB, nullable=False)
    auto_approve: Mapped[bool] = mapped_column(Boolean, server_default="false")
    cooldown_min: Mapped[int] = mapped_column(Integer, server_default="60")
    created_by: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), **NOW)
    __table_args__ = (CheckConstraint("auto_approve = false", name="rules_no_auto_approve"),)


class Alert(Base):
    __tablename__ = "alerts"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), **UUID_PK)
    cap_identifier: Mapped[str] = mapped_column(Text, unique=True)
    # official_relay: copia fiel de un aviso oficial | community_rule: regla sobre datos públicos
    # | community_report: reporte ciudadano moderado
    origin: Mapped[str] = mapped_column(Text)
    source_ref: Mapped[str | None] = mapped_column(Text)  # URL/ID del aviso oficial original
    rule_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("rules.id"))
    parent_alert_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("alerts.id"))
    msg_type: Mapped[str] = mapped_column(Text, server_default="Alert")
    status: Mapped[str] = mapped_column(Text)
    severity: Mapped[str] = mapped_column(Text)
    urgency: Mapped[str] = mapped_column(Text)
    certainty: Mapped[str] = mapped_column(Text, server_default="Likely")
    response_type: Mapped[str] = mapped_column(Text, server_default="Prepare")
    response_priority: Mapped[Decimal] = mapped_column(
        Numeric, default=1.0, server_default="1.0", nullable=False
    )
    approvals_required: Mapped[int] = mapped_column(Integer, server_default="1")
    event: Mapped[str] = mapped_column(Text)
    headline: Mapped[str] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)
    instruction: Mapped[str | None] = mapped_column(Text)
    cap_xml: Mapped[str | None] = mapped_column(Text)
    evidence = mapped_column(JSONB)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approved_by: Mapped[str | None] = mapped_column(Text)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), **NOW)
    __table_args__ = (
        CheckConstraint(
            "origin <> 'official_relay' OR source_ref IS NOT NULL", name="relay_needs_source"
        ),
    )


class AlertZone(Base):
    __tablename__ = "alert_zones"
    alert_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("alerts.id", ondelete="CASCADE"), primary_key=True
    )
    zone_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("zones.id"), primary_key=True)


class AlertEvent(Base):
    __tablename__ = "alert_events"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    alert_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("alerts.id"))
    channel: Mapped[str] = mapped_column(Text)
    state: Mapped[str] = mapped_column(Text)
    detail = mapped_column(JSONB)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), **NOW)


class AuditLog(Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), **NOW)
    actor: Mapped[str] = mapped_column(Text)
    role: Mapped[str | None] = mapped_column(Text)
    action: Mapped[str] = mapped_column(Text)
    entity: Mapped[str] = mapped_column(Text)
    entity_id: Mapped[str] = mapped_column(Text)
    before = mapped_column(JSONB)
    after = mapped_column(JSONB)
    ip = mapped_column(INET)


class Shelter(Base):
    __tablename__ = "shelters"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), **UUID_PK)
    name: Mapped[str] = mapped_column(Text)
    geom = mapped_column(Geometry("POINT", srid=4326, spatial_index=False), nullable=False)
    capacity: Mapped[int | None] = mapped_column(Integer)
    occupied: Mapped[int] = mapped_column(Integer, server_default="0")
    status: Mapped[str] = mapped_column(Text)
    contact: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), **NOW)


class Subscription(Base):
    """PII cifrada en reposo (LOPDP). Nunca loggear phone/device_token: usar redact()."""

    __tablename__ = "subscriptions"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), **UUID_PK)
    device_token = mapped_column(BYTEA)
    phone = mapped_column(BYTEA)
    geom = mapped_column(Geometry("POINT", srid=4326, spatial_index=False))  # ~500 m
    zone_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("zones.id"))
    language: Mapped[str] = mapped_column(Text, server_default="es")
    channels = mapped_column(ARRAY(Text), server_default=text("ARRAY['push']"))
    consent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    consent_ver: Mapped[str] = mapped_column(Text)


class Forecast(Base):
    __tablename__ = "forecasts"
    __table_args__ = (UniqueConstraint("source", "station_id", "valid_from"),)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    station_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("stations.id"))
    source: Mapped[str] = mapped_column(Text)
    issued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    valid_from: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    valid_to: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    precip_mm: Mapped[Decimal] = mapped_column(Numeric)
    raw = mapped_column(JSONB)


class CapCounter(Base):
    __tablename__ = "cap_counters"
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    n: Mapped[int] = mapped_column(Integer)


class Moderator(Base):
    __tablename__ = "moderators"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), **UUID_PK)
    username: Mapped[str] = mapped_column(Text, unique=True)
    password_hash: Mapped[str] = mapped_column(Text)
    role: Mapped[str] = mapped_column(Text)  # viewer < operator < approver < admin
    active: Mapped[bool] = mapped_column(Boolean, server_default="true")
    failed_attempts: Mapped[int] = mapped_column(Integer, server_default="0")
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), **NOW)


class AlertApproval(Base):
    """Una fila por persona que aprobó. La PK impide aprobar dos veces la misma alerta."""

    __tablename__ = "alert_approvals"
    alert_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("alerts.id", ondelete="CASCADE"), primary_key=True
    )
    moderator: Mapped[str] = mapped_column(Text, primary_key=True)
    approved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), **NOW)


class ZoneReachMapping(Base):
    __tablename__ = "zone_reach_mapping"
    mapping_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), **UUID_PK)
    zone_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("zones.id"), nullable=False)
    river_id: Mapped[str] = mapped_column(String(9), nullable=False)
    relation_type: Mapped[str] = mapped_column(Text, nullable=False)
    distance_km: Mapped[Decimal | None] = mapped_column(Numeric)
    network_distance_km: Mapped[Decimal | None] = mapped_column(Numeric)
    travel_time_h: Mapped[Decimal | None] = mapped_column(Numeric)
    contributing_area_fraction: Mapped[Decimal | None] = mapped_column(Numeric)
    strahler_order: Mapped[int | None] = mapped_column(SmallInteger)
    confidence: Mapped[str] = mapped_column(Text, nullable=False)
    validation_status: Mapped[str] = mapped_column(Text, nullable=False, server_default="pending")
    validated_by: Mapped[str | None] = mapped_column(String(255))
    validated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    activation_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    source_network_version: Mapped[str | None] = mapped_column(String(100))
    notes: Mapped[str | None] = mapped_column(Text)
    __table_args__ = (UniqueConstraint("zone_id", "river_id", "relation_type"),)


class ZoneForecastCoverage(Base):
    __tablename__ = "zone_forecast_coverage"
    zone_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("zones.id"), primary_key=True)
    coverage_status: Mapped[str] = mapped_column(Text, nullable=False)
    last_validation: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reason: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), **NOW)


class RatingCurve(Base):
    __tablename__ = "rating_curves"
    curve_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), **UUID_PK)
    station_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("stations.id"), nullable=False)
    river_id: Mapped[str | None] = mapped_column(String(9))
    formula_type: Mapped[str] = mapped_column(Text, nullable=False)
    coefficient_a: Mapped[Decimal] = mapped_column(Numeric, nullable=False)
    coefficient_b: Mapped[Decimal] = mapped_column(Numeric, nullable=False)
    stage_offset: Mapped[Decimal] = mapped_column(Numeric, nullable=False, server_default="0")
    stage_min_m: Mapped[Decimal | None] = mapped_column(Numeric)
    stage_max_m: Mapped[Decimal | None] = mapped_column(Numeric)
    discharge_min_m3s: Mapped[Decimal | None] = mapped_column(Numeric)
    discharge_max_m3s: Mapped[Decimal | None] = mapped_column(Numeric)
    valid_from: Mapped[date | None] = mapped_column(Date)
    valid_to: Mapped[date | None] = mapped_column(Date)
    uncertainty_metadata = mapped_column(JSONB)
    source_document: Mapped[str | None] = mapped_column(Text)
    validation_status: Mapped[str] = mapped_column(Text, nullable=False, server_default="pending")


class ZoneThreshold(Base):
    __tablename__ = "zone_thresholds"
    threshold_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), **UUID_PK)
    zone_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("zones.id"), nullable=False)
    metric: Mapped[str] = mapped_column(Text, nullable=False)
    threshold_category: Mapped[str] = mapped_column(Text, nullable=False)
    threshold_value: Mapped[Decimal] = mapped_column(Numeric, nullable=False)
    unit: Mapped[str] = mapped_column(String(20), nullable=False)
    season_month: Mapped[int | None] = mapped_column(SmallInteger)
    valid_from: Mapped[date | None] = mapped_column(Date)
    valid_to: Mapped[date | None] = mapped_column(Date)
    source_type: Mapped[str | None] = mapped_column(String(100))
    source_reference: Mapped[str | None] = mapped_column(Text)
    validation_status: Mapped[str] = mapped_column(Text, nullable=False, server_default="pending")


class ForecastEvaluation(Base):
    __tablename__ = "forecast_evaluations"
    evaluation_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), **UUID_PK)
    forecast_run_id: Mapped[str | None] = mapped_column(Text)
    zone_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("zones.id"), nullable=False)
    river_id: Mapped[str | None] = mapped_column(String(9))
    threshold_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("zone_thresholds.threshold_id")
    )
    forecast_issue_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    predicted_event_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    predicted_arrival_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ensemble_valid_count: Mapped[int | None] = mapped_column(Integer)
    ensemble_exceedance_count: Mapped[int | None] = mapped_column(Integer)
    exceedance_probability: Mapped[Decimal | None] = mapped_column(Numeric)
    mapping_confidence: Mapped[str | None] = mapped_column(Text)
    data_quality: Mapped[str | None] = mapped_column(Text)
    lead_time_hours: Mapped[Decimal | None] = mapped_column(Numeric)
    decision: Mapped[str] = mapped_column(Text, nullable=False)
    decision_reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), **NOW)
