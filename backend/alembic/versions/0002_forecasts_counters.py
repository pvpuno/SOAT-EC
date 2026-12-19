"""Pronósticos, contador de identificadores CAP e índice geography

Revision ID: 0002
Revises: 0001
"""
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

SQL_UP = """
CREATE TABLE forecasts (
    id         BIGSERIAL PRIMARY KEY,
    station_id UUID NOT NULL REFERENCES stations(id),
    source     TEXT NOT NULL,
    issued_at  TIMESTAMPTZ,
    valid_from TIMESTAMPTZ NOT NULL,
    valid_to   TIMESTAMPTZ NOT NULL,
    precip_mm  NUMERIC NOT NULL CHECK (precip_mm >= 0),
    raw        JSONB,
    CHECK (valid_to > valid_from),
    UNIQUE (source, station_id, valid_from)
);
CREATE INDEX forecasts_station_valid_idx ON forecasts (station_id, valid_to);

CREATE TABLE cap_counters (
    day DATE PRIMARY KEY,
    n   INTEGER NOT NULL
);

-- Las consultas ST_DWithin(geom::geography, ...) no usan el GIST sobre geometry
CREATE INDEX zones_geog_idx ON zones USING GIST ((geom::geography));
CREATE INDEX stations_geog_idx ON stations USING GIST ((geom::geography));
"""


def upgrade() -> None:
    op.execute(SQL_UP)


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS stations_geog_idx, zones_geog_idx")
    op.execute("DROP TABLE IF EXISTS cap_counters, forecasts CASCADE")
