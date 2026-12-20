"""Carga y API pública de albergues contra PostGIS real."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.api.deps import get_session
from app.db.shelters import load_shelters
from app.main import app
from app.tests.common import ROOT

pytestmark = pytest.mark.db
SEED = ROOT / "data" / "seed_shelters.geojson"


@pytest.fixture
def client(s):
    def _session():
        yield s

    app.dependency_overrides[get_session] = _session
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture
def loaded(s):
    load_shelters(s, SEED)
    return s


def test_carga_idempotente_por_nombre(loaded):
    assert load_shelters(loaded, SEED) == 4
    assert loaded.execute(text("SELECT count(*) FROM shelters")).scalar() == 4


def test_endpoint_lista_todos_con_status(client, loaded):
    body = client.get("/api/v1/shelters").json()
    assert body["type"] == "FeatureCollection" and len(body["features"]) == 4
    assert {f["properties"]["status"] for f in body["features"]} == {"active", "full", "closed"}
    assert all(f["geometry"]["type"] == "Point" for f in body["features"])


def test_endpoint_near_filtra_por_radio_y_distancia(client, loaded):
    body = client.get("/api/v1/shelters?near=0.96,-79.65&radius_m=1000").json()
    assert len(body["features"]) == 1
    f = body["features"][0]
    assert f["properties"]["name"] == "Albergue Ejemplo Esmeraldas Norte"
    assert f["properties"]["distance_m"] < 1  # misma coordenada
    cercano = client.get("/api/v1/shelters?near=0.96,-79.65&radius_m=100000").json()
    assert len(cercano["features"]) == 2  # el de Esmeraldas y el cerrado de prueba (~78 km)
    distances = [f["properties"]["distance_m"] for f in cercano["features"]]
    assert distances == sorted(distances)  # ordenados por distancia en metros


def test_endpoint_validaciones(client, loaded):
    assert client.get("/api/v1/shelters?near=abc").status_code == 422
    assert client.get("/api/v1/shelters?near=0.96").status_code == 422
    assert client.get("/api/v1/shelters?near=100,0").status_code == 422
    assert client.get("/api/v1/shelters?radius_m=0").status_code == 422
    assert client.get("/api/v1/shelters?radius_m=-5").status_code == 422
