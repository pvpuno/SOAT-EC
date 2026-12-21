"""Métricas Prometheus (/metrics) y watchdog de estaciones obsoletas contra PostGIS real."""
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.api.deps import get_now, get_session
from app.main import app
from app.tests.common import NOW, cycle
from app.watchdog import report_stale_stations

pytestmark = pytest.mark.db


@pytest.fixture
def client(s):
    def _session():
        yield s

    app.dependency_overrides[get_session] = _session
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def test_metrics_endpoint_agregados_y_formato(client, s):
    cycle(s, [4.2, 4.3, 4.5])  # estación fresca + una alerta pending
    app.dependency_overrides[get_now] = lambda: NOW  # las lecturas del cycle están fechadas en NOW
    r = client.get("/metrics")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/plain; version=0.0.4")
    assert "stations_total 1" in r.text
    assert "stations_stale_total 0" in r.text
    assert "# TYPE stations_stale_total gauge" in r.text
    assert 'alerts_by_status{status="pending"} 1' in r.text


def test_metrics_muestra_estacion_obsoleta(client, s):
    cycle(s, [4.2, 4.3, 4.5])
    s.execute(text("UPDATE stations SET last_reading_at = :ts"),
              {"ts": datetime.now(UTC) - timedelta(hours=3)})
    s.commit()
    assert "stations_stale_total 1" in client.get("/metrics").text


def test_watchdog_reporta_una_vez_por_estacion_y_dia(s):
    cycle(s, [4.2, 4.3, 4.5])
    now = datetime.now(UTC)
    s.execute(text("UPDATE stations SET last_reading_at = :ts"),
              {"ts": now - timedelta(hours=3)})
    s.commit()
    assert report_stale_stations(s, now) == ["H1"]
    assert report_stale_stations(s, now + timedelta(hours=1)) == []  # ya reportada < 24 h
    assert s.execute(
        text("SELECT count(*) FROM audit_log WHERE action='station_stale'")).scalar() == 1
    assert report_stale_stations(s, now + timedelta(hours=25)) == ["H1"]  # vuelve a reportar
