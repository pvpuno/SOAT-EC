import copy
import json
from pathlib import Path

import pytest

from app.db.seed import SeedError, load_features, validate_feature

SEED = Path(__file__).parents[2] / "data/seed_zones.geojson"


def test_seed_carga_y_valida():
    feats = load_features(SEED)
    provinces = {f["properties"]["province"] for f in feats}
    assert {"Esmeraldas", "Guayas", "Manabí"} <= provinces
    assert sum(f["properties"]["province"] == "Esmeraldas" for f in feats) == 7


def test_seed_marcado_como_placeholder():
    assert all(f["properties"]["data_quality"] == "placeholder" for f in load_features(SEED))


def test_detecta_coordenadas_invertidas():
    f = copy.deepcopy(load_features(SEED)[0])
    f["geometry"]["coordinates"] = [[[y, x] for x, y in f["geometry"]["coordinates"][0]]]
    with pytest.raises(SeedError):
        validate_feature(f)


def test_detecta_codigo_duplicado(tmp_path):
    data = json.loads(SEED.read_text(encoding="utf-8"))
    data["features"].append(data["features"][0])
    p = tmp_path / "dup.geojson"
    p.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(SeedError):
        load_features(p)
