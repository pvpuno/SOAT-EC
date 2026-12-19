"""Regla de dos personas: aprobaciones por alerta, tipo de respuesta persistido y quórum en BD

Revision ID: 0004
Revises: 0003
"""
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

SQL_UP = """
ALTER TABLE alerts ADD COLUMN response_type TEXT NOT NULL DEFAULT 'Prepare'
    CHECK (response_type IN ('Shelter','Evacuate','Prepare','Execute','Avoid','Monitor',
                             'Assess','AllClear','None'));
ALTER TABLE alerts ADD COLUMN approvals_required INTEGER NOT NULL DEFAULT 1
    CHECK (approvals_required BETWEEN 1 AND 5);

CREATE TABLE alert_approvals (
    alert_id    UUID NOT NULL REFERENCES alerts(id) ON DELETE CASCADE,
    moderator   TEXT NOT NULL,
    approved_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (alert_id, moderator)   -- una persona no puede aprobar dos veces
);

-- Defensa en profundidad: aunque falle el código de la aplicación, ninguna alerta puede pasar a
-- 'aprobada' (ni saltar a enviada) sin reunir las aprobaciones de personas distintas que exige.
CREATE FUNCTION enforce_approval_quorum() RETURNS trigger AS $$
DECLARE
    released CONSTANT text[] := ARRAY['approved','sending','sent','partial'];
BEGIN
    IF NEW.status = ANY (released)
       AND (TG_OP = 'INSERT' OR NOT (OLD.status = ANY (released))) THEN
        IF (SELECT count(*) FROM alert_approvals WHERE alert_id = NEW.id) < NEW.approvals_required THEN
            RAISE EXCEPTION 'quórum de aprobaciones insuficiente para la alerta %', NEW.id
                USING ERRCODE = '23514';
        END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER alerts_approval_quorum
    BEFORE INSERT OR UPDATE OF status ON alerts
    FOR EACH ROW EXECUTE FUNCTION enforce_approval_quorum();
"""


def upgrade() -> None:
    op.execute(SQL_UP)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS alerts_approval_quorum ON alerts")
    op.execute("DROP FUNCTION IF EXISTS enforce_approval_quorum()")
    op.execute("DROP TABLE IF EXISTS alert_approvals")
    op.execute("ALTER TABLE alerts DROP COLUMN IF EXISTS approvals_required, "
               "DROP COLUMN IF EXISTS response_type")
