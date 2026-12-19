"""Requiere PostGIS: TEST_DATABASE_URL=postgresql+psycopg://... pytest -m db"""
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.seed import load_zones

pytestmark = pytest.mark.db
ROOT = Path(__file__).parents[2]


@pytest.fixture(scope="module")
def migrated(db_engine):
    env = {"DATABASE_URL": str(db_engine.url.render_as_string(hide_password=False)), "PATH": "/usr/bin:/usr/local/bin"}
    for cmd in (["downgrade", "base"], ["upgrade", "head"]):
        subprocess.run([sys.executable, "-m", "alembic", *cmd], cwd=ROOT, env=env, check=True)
    return db_engine


def test_seed_se_carga_y_es_idempotente(migrated):
    with Session(migrated) as s:
        n1 = load_zones(s, ROOT / "data/seed_zones.geojson")
        n2 = load_zones(s, ROOT / "data/seed_zones.geojson")
        total = s.execute(text("SELECT count(*) FROM zones")).scalar()
        invalid = s.execute(text("SELECT count(*) FROM zones WHERE NOT ST_IsValid(geom)")).scalar()
    assert n1 == n2 == total == 9 and invalid == 0


def test_buffer_en_metros_con_geography(migrated):
    """Cuadrados de ~2 km: a 5 km de Esmeraldas no debe haber zonas de otra provincia."""
    q = text("""SELECT count(*) FROM zones z, zones o
                WHERE o.code='ESM-ESMER-01' AND z.id<>o.id
                AND ST_DWithin(z.geom::geography, o.geom::geography, 5000)""")
    with Session(migrated) as s:
        assert s.execute(q).scalar() == 0


def test_check_umbrales_y_relay(migrated):
    with Session(migrated) as s:
        with pytest.raises(IntegrityError):
            s.execute(text("""INSERT INTO stations(code,type,source,geom,metric,threshold_warn,threshold_alert,threshold_crit)
              VALUES('X','hidro','inamhi',ST_SetSRID(ST_MakePoint(-79,1),4326),'level_m',5,3,9)"""))
        s.rollback()
        with pytest.raises(IntegrityError):
            s.execute(text("""INSERT INTO alerts(cap_identifier,origin,status,severity,urgency,event,headline)
              VALUES('T1','official_relay','pending','severe','Immediate','Flood','h')"""))  # sin source_ref
        s.rollback()


def test_regla_comunitaria_no_admite_auto_approve(migrated):
    with Session(migrated) as s:
        with pytest.raises(IntegrityError):
            s.execute(text("INSERT INTO rules(name,condition,action,auto_approve) VALUES('r','{}','{}',true)"))
        s.rollback()
