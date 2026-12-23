import geopandas as gpd
import pytest
from shapely.geometry import Point

from scripts.compute_zone_reach_mapping import load_nexus_downstream


def test_nexus_uslinknos_is_inverted_to_linkno_downstream(tmp_path):
    path = tmp_path / "nexus.gpkg"
    nexus = gpd.GeoDataFrame(
        {
            "DSLINKNO": [500000001, 500000010],
            "USLINKNOs": ["100000001,100000002", "100000003"],
        },
        geometry=[Point(0, 0), Point(1, 1)],
        crs=4326,
    )
    nexus.to_file(path, layer="nexus", driver="GPKG")
    mapping, diagnostics = load_nexus_downstream(str(path), "nexus")
    assert mapping == {
        "100000001": "500000001",
        "100000002": "500000001",
        "100000003": "500000010",
    }
    assert diagnostics["nexus_upstream_links_mapped"] == 3


def test_nexus_conflicting_downstream_edges_fail_closed(tmp_path):
    path = tmp_path / "nexus_conflict.gpkg"
    nexus = gpd.GeoDataFrame(
        {
            "DSLINKNO": [500000001, 500000010],
            "USLINKNOs": ["100000001", "100000001"],
        },
        geometry=[Point(0, 0), Point(1, 1)],
        crs=4326,
    )
    nexus.to_file(path, layer="nexus", driver="GPKG")
    with pytest.raises(RuntimeError, match="más de un DSLINKNO"):
        load_nexus_downstream(str(path), "nexus")
