import os

import pytest
from sqlalchemy import create_engine, text

DB_URL = os.environ.get("TEST_DATABASE_URL")


@pytest.fixture(scope="session")
def db_engine():
    if not DB_URL:
        pytest.skip("TEST_DATABASE_URL no definido")
    return create_engine(DB_URL)


@pytest.fixture(scope="module")
def engine(db_engine):
    """BD migrada desde cero (alembic) y con las zonas de ejemplo cargadas."""
    import subprocess
    import sys

    from sqlalchemy.orm import Session

    from app.db.hydrology_seed import load_hydrology_seed
    from app.db.seed import load_zones
    from app.tests.common import ROOT

    env = {"DATABASE_URL": db_engine.url.render_as_string(hide_password=False),
           "PATH": "/usr/bin:/usr/local/bin"}
    for cmd in (["downgrade", "base"], ["upgrade", "head"]):
        subprocess.run([sys.executable, "-m", "alembic", *cmd], cwd=ROOT, env=env, check=True)
    with Session(db_engine) as s:
        load_zones(s, ROOT / "data/seed_zones.geojson")
        load_hydrology_seed(s)
    return db_engine


@pytest.fixture
def s(engine):
    """Sesión limpia con una estación H1 (Esmeraldas) y una regla de crecida."""
    from sqlalchemy.orm import Session

    from app.db.hydrology_seed import load_hydrology_seed
    from app.db.models import Rule
    from app.tests.common import ACTION, LEAF

    with Session(engine) as session:
        session.execute(text(
            "TRUNCATE alert_events, alert_zones, alerts, audit_log, rules, forecasts, readings,"
            " stations, cap_counters, moderators, shelters, zone_reach_mapping,"
            " zone_forecast_coverage, rating_curves, zone_thresholds, forecast_evaluations"
            " RESTART IDENTITY CASCADE"))
        load_hydrology_seed(session)
        session.execute(text(
            "INSERT INTO stations(code,type,source,geom,metric,threshold_warn,threshold_alert,"
            "threshold_crit) VALUES ('H1','hidro','inamhi',"
            "ST_SetSRID(ST_MakePoint(-79.65,0.96),4326),'level_m',3,5,7)"))
        session.add(Rule(name="r", condition={"all": [LEAF]}, action=ACTION))
        session.commit()
        yield session
