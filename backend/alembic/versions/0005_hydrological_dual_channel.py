"""Doble canal hidrológico, correspondencia tramo-zona y auditoría predictiva.

Revision ID: 0005
Revises: 0004
"""
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

SQL_UP = """
CREATE TABLE zone_reach_mapping (
    mapping_id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    zone_id                  UUID NOT NULL REFERENCES zones(id),
    river_id                 VARCHAR(9) NOT NULL,
    relation_type            TEXT NOT NULL
                             CHECK (relation_type IN ('inside','upstream','shared')),
    distance_km              NUMERIC,
    network_distance_km      NUMERIC,
    travel_time_h            NUMERIC,
    contributing_area_fraction NUMERIC CHECK (contributing_area_fraction BETWEEN 0 AND 1),
    strahler_order           SMALLINT,
    confidence               TEXT NOT NULL CHECK (confidence IN ('high','medium','low')),
    validation_status        TEXT NOT NULL DEFAULT 'pending'
                             CHECK (validation_status IN ('pending','reviewed','approved','rejected')),
    validated_by             VARCHAR(255),
    validated_at             TIMESTAMPTZ,
    activation_allowed       BOOLEAN NOT NULL DEFAULT false,
    source_network_version   VARCHAR(100),
    notes                    TEXT,
    UNIQUE (zone_id, river_id, relation_type)
);
CREATE INDEX zone_reach_mapping_zone_idx ON zone_reach_mapping (zone_id);
CREATE INDEX zone_reach_mapping_river_idx ON zone_reach_mapping (river_id);

CREATE TABLE zone_forecast_coverage (
    zone_id          UUID PRIMARY KEY REFERENCES zones(id),
    coverage_status  TEXT NOT NULL
                     CHECK (coverage_status IN ('validated','provisional','no_geoglows','requires_review')),
    last_validation  TIMESTAMPTZ,
    reason           TEXT,
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE rating_curves (
    curve_id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    station_id             UUID NOT NULL REFERENCES stations(id),
    river_id               VARCHAR(9),
    formula_type           TEXT NOT NULL,
    coefficient_a          NUMERIC NOT NULL,
    coefficient_b          NUMERIC NOT NULL,
    stage_offset           NUMERIC NOT NULL DEFAULT 0,
    stage_min_m            NUMERIC,
    stage_max_m            NUMERIC,
    discharge_min_m3s      NUMERIC,
    discharge_max_m3s      NUMERIC,
    valid_from             DATE,
    valid_to               DATE,
    uncertainty_metadata   JSONB,
    source_document        TEXT,
    validation_status      TEXT NOT NULL DEFAULT 'pending'
                           CHECK (validation_status IN ('pending','reviewed','approved','rejected'))
);
CREATE INDEX rating_curves_station_idx ON rating_curves (station_id, river_id);

CREATE TABLE zone_thresholds (
    threshold_id      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    zone_id           UUID NOT NULL REFERENCES zones(id),
    metric            TEXT NOT NULL CHECK (metric IN ('stage_m','discharge_m3s')),
    threshold_category TEXT NOT NULL
                      CHECK (threshold_category IN ('watch','warning','alert','critical','extreme')),
    threshold_value   NUMERIC NOT NULL,
    unit              VARCHAR(20) NOT NULL,
    season_month      SMALLINT CHECK (season_month BETWEEN 1 AND 12),
    valid_from        DATE,
    valid_to          DATE,
    source_type       VARCHAR(100),
    source_reference  TEXT,
    validation_status TEXT NOT NULL DEFAULT 'pending'
                      CHECK (validation_status IN ('pending','reviewed','approved','rejected'))
);
CREATE INDEX zone_thresholds_zone_metric_idx ON zone_thresholds (zone_id, metric);

CREATE TABLE forecast_evaluations (
    evaluation_id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    forecast_run_id            TEXT,
    zone_id                    UUID NOT NULL REFERENCES zones(id),
    river_id                   VARCHAR(9),
    threshold_id               UUID REFERENCES zone_thresholds(threshold_id),
    forecast_issue_time        TIMESTAMPTZ,
    predicted_event_time       TIMESTAMPTZ,
    predicted_arrival_time     TIMESTAMPTZ,
    ensemble_valid_count       INTEGER,
    ensemble_exceedance_count  INTEGER,
    exceedance_probability     NUMERIC,
    mapping_confidence         TEXT,
    data_quality               TEXT,
    lead_time_hours            NUMERIC,
    decision                   TEXT NOT NULL,
    decision_reason            TEXT,
    created_at                 TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX forecast_evaluations_zone_run_idx ON forecast_evaluations (zone_id, forecast_run_id);
CREATE INDEX forecast_evaluations_created_idx ON forecast_evaluations (created_at);

-- La vulnerabilidad ya no altera el umbral físico. La prioridad operational queda persistida.
ALTER TABLE alerts ADD COLUMN response_priority NUMERIC NOT NULL DEFAULT 1.0;
"""

TABLES = [
    "forecast_evaluations", "zone_thresholds", "rating_curves",
    "zone_forecast_coverage", "zone_reach_mapping",
]


def upgrade() -> None:
    op.execute(SQL_UP)


def downgrade() -> None:
    op.execute("ALTER TABLE alerts DROP COLUMN IF EXISTS response_priority")
    for table in TABLES:
        op.execute(f"DROP TABLE IF EXISTS {table} CASCADE")
