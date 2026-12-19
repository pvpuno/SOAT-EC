"""Esquema inicial SOAT-EC

Revision ID: 0001
Revises:
"""
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

SQL_UP = """
CREATE EXTENSION IF NOT EXISTS postgis;
CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TABLE zones (
    id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    code          TEXT UNIQUE NOT NULL,
    name          TEXT NOT NULL,
    province      TEXT NOT NULL,
    canton        TEXT NOT NULL,
    parish        TEXT,
    geom          GEOMETRY(Polygon, 4326) NOT NULL CHECK (ST_IsValid(geom)),
    population    INTEGER,
    vulnerability NUMERIC(3,2) CHECK (vulnerability BETWEEN 0 AND 1),
    timezone      TEXT NOT NULL DEFAULT 'America/Guayaquil',
    data_quality  TEXT NOT NULL DEFAULT 'placeholder'
                  CHECK (data_quality IN ('placeholder','community','official')),
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX zones_geom_idx ON zones USING GIST (geom);

CREATE TABLE stations (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    code            TEXT UNIQUE NOT NULL,
    name            TEXT,
    type            TEXT NOT NULL CHECK (type IN ('pluvio','hidro','meteo')),
    source          TEXT NOT NULL CHECK (source IN ('inamhi','iot')),
    geom            GEOMETRY(Point, 4326) NOT NULL,
    metric          TEXT NOT NULL,
    threshold_warn  NUMERIC,
    threshold_alert NUMERIC,
    threshold_crit  NUMERIC,
    basin           TEXT,
    last_reading_at TIMESTAMPTZ,
    CHECK (threshold_warn < threshold_alert AND threshold_alert < threshold_crit)
);
CREATE INDEX stations_geom_idx ON stations USING GIST (geom);

CREATE TABLE readings (
    id          BIGSERIAL,
    station_id  UUID NOT NULL REFERENCES stations(id),
    ts          TIMESTAMPTZ NOT NULL,
    value       NUMERIC NOT NULL,
    unit        TEXT,
    source      TEXT NOT NULL,
    quality     TEXT NOT NULL DEFAULT 'ok' CHECK (quality IN ('ok','suspect','bad')),
    raw         JSONB,
    PRIMARY KEY (id, ts),
    UNIQUE (station_id, ts, source)
) PARTITION BY RANGE (ts);
CREATE TABLE readings_default PARTITION OF readings DEFAULT;

CREATE TABLE rules (
    id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name         TEXT NOT NULL,
    version      INTEGER NOT NULL DEFAULT 1,
    enabled      BOOLEAN NOT NULL DEFAULT true,
    condition    JSONB NOT NULL,
    action       JSONB NOT NULL,
    auto_approve BOOLEAN NOT NULL DEFAULT false,
    cooldown_min INTEGER NOT NULL DEFAULT 60,
    created_by   TEXT,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    -- Modo comunitario: un aviso propio nunca sale sin moderador (docs/MODO_COMUNITARIO.md)
    CONSTRAINT rules_no_auto_approve CHECK (auto_approve = false)
);

CREATE TABLE alerts (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    cap_identifier  TEXT UNIQUE NOT NULL,
    origin          TEXT NOT NULL CHECK (origin IN ('official_relay','community_rule','community_report')),
    source_ref      TEXT,
    rule_id         UUID REFERENCES rules(id),
    parent_alert_id UUID REFERENCES alerts(id),
    msg_type        TEXT NOT NULL DEFAULT 'Alert' CHECK (msg_type IN ('Alert','Update','Cancel')),
    status          TEXT NOT NULL CHECK (status IN
                    ('pending','approved','rejected','expired','sending','sent','partial','failed','cancelled')),
    severity        TEXT NOT NULL CHECK (severity IN ('minor','moderate','severe','extreme')),
    urgency         TEXT NOT NULL CHECK (urgency IN ('Immediate','Expected','Future','Past','Unknown')),
    certainty       TEXT NOT NULL DEFAULT 'Likely'
                    CHECK (certainty IN ('Observed','Likely','Possible','Unlikely','Unknown')),
    event           TEXT NOT NULL CHECK (event IN ('Flood','FlashFlood','Landslide','Tsunami','Storm','Other')),
    headline        TEXT NOT NULL,
    description     TEXT,
    instruction     TEXT,
    cap_xml         TEXT,
    evidence        JSONB,
    expires_at      TIMESTAMPTZ,
    approved_by     TEXT,
    approved_at     TIMESTAMPTZ,
    sent_at         TIMESTAMPTZ,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT relay_needs_source CHECK (origin <> 'official_relay' OR source_ref IS NOT NULL)
);

CREATE TABLE alert_zones (
    alert_id UUID NOT NULL REFERENCES alerts(id) ON DELETE CASCADE,
    zone_id  UUID NOT NULL REFERENCES zones(id),
    PRIMARY KEY (alert_id, zone_id)
);

CREATE TABLE alert_events (
    id       BIGSERIAL PRIMARY KEY,
    alert_id UUID NOT NULL REFERENCES alerts(id),
    channel  TEXT NOT NULL,
    state    TEXT NOT NULL CHECK (state IN ('queued','sent','delivered','failed','retrying')),
    detail   JSONB,
    ts       TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE audit_log (
    id        BIGSERIAL PRIMARY KEY,
    ts        TIMESTAMPTZ NOT NULL DEFAULT now(),
    actor     TEXT NOT NULL,
    role      TEXT,
    action    TEXT NOT NULL,
    entity    TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    before    JSONB,
    after     JSONB,
    ip        INET
);
REVOKE UPDATE, DELETE ON audit_log FROM PUBLIC;

CREATE TABLE shelters (
    id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name       TEXT NOT NULL,
    geom       GEOMETRY(Point, 4326) NOT NULL,
    capacity   INTEGER CHECK (capacity >= 0),
    occupied   INTEGER NOT NULL DEFAULT 0 CHECK (occupied >= 0),
    status     TEXT NOT NULL CHECK (status IN ('active','full','closed')),
    contact    TEXT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX shelters_geom_idx ON shelters USING GIST (geom);

CREATE TABLE subscriptions (
    id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    device_token BYTEA,
    phone        BYTEA,
    geom         GEOMETRY(Point, 4326),
    zone_id      UUID REFERENCES zones(id),
    language     TEXT NOT NULL DEFAULT 'es' CHECK (language IN ('es','qu','jiv')),
    channels     TEXT[] NOT NULL DEFAULT ARRAY['push'],
    consent_at   TIMESTAMPTZ NOT NULL,
    consent_ver  TEXT NOT NULL
);
"""

TABLES = [
    "subscriptions", "shelters", "audit_log", "alert_events", "alert_zones",
    "alerts", "rules", "readings", "stations", "zones",
]


def upgrade() -> None:
    op.execute(SQL_UP)


def downgrade() -> None:
    for t in TABLES:
        op.execute(f"DROP TABLE IF EXISTS {t} CASCADE")
