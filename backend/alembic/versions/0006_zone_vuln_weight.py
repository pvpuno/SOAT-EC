"""Peso de vulnerabilidad configurable por zona, con fallback al default global.

Revision ID: 0006
Revises: 0005
"""
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE zones ADD COLUMN vuln_weight NUMERIC")


def downgrade() -> None:
    op.execute("ALTER TABLE zones DROP COLUMN IF EXISTS vuln_weight")
