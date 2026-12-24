import pytest
from app.hydrology.network import (
    DirectedRiverNetwork,
    Reach,
    apply_shared_relation,
    classify_pair,
    normalise_linkno,
    safe_database_record,
)
from shapely.geometry import LineString, box


def test_inside_outlet_is_zero_distance_and_high_confidence():
    zone = box(-0.01, -0.01, 0.01, 0.01)
    reach = Reach.create(
        linkno=670046499,
        dslinkno=None,
        geometry=LineString([(-0.02, 0.0), (0.0, 0.0), (0.02, 0.0)]),
        outlet=(0.0, 0.0),
        strahler_order=3,
        areasqkm=250.0,
    )
    network = DirectedRiverNetwork([reach])
    trace = network.trace_downstream_to_zone("670046499", zone)
    decision = classify_pair(
        distance_km=0.0,
        outlet_inside=True,
        route=trace,
    )
    assert trace.found is True
    assert trace.network_distance_km == 0.0
    assert decision["relation_type"] == "inside"
    assert decision["confidence_proposed"] == "high"
    assert decision["ambiguous"] is False
    assert decision["requires_travel_time_validation"] is False


def make_upstream_network(strahler_order=1):
    # Candidate reach ends at (0,0); its downstream reach flows east and crosses
    # the risk polygon. The low Strahler order is deliberately retained.
    candidate = Reach.create(
        linkno=100000001,
        dslinkno=100000002,
        geometry=LineString([(-0.01, 0.0), (0.0, 0.0)]),
        outlet=(0.0, 0.0),
        strahler_order=strahler_order,
        areasqkm=10.0,
    )
    inlet = Reach.create(
        linkno=100000002,
        dslinkno=100000003,
        geometry=LineString([(0.0, 0.0), (0.02, 0.0)]),
        outlet=(0.02, 0.0),
        strahler_order=2,
        areasqkm=100.0,
    )
    downstream = Reach.create(
        linkno=100000003,
        dslinkno=None,
        geometry=LineString([(0.02, 0.0), (0.03, 0.0)]),
        outlet=(0.03, 0.0),
        strahler_order=2,
        areasqkm=120.0,
    )
    return DirectedRiverNetwork([candidate, inlet, downstream])


def test_unconnected_outlet_under_2km_is_pending_review_not_upstream():
    zone = box(0.01, -0.002, 0.015, 0.002)
    orphan = Reach.create(
        linkno=200000001,
        dslinkno=None,
        geometry=LineString([(0.0, 0.0), (0.001, 0.0)]),
        outlet=(0.001, 0.0),
        strahler_order=1,
        areasqkm=1.0,
    )
    network = DirectedRiverNetwork([orphan])
    trace = network.trace_downstream_to_zone("200000001", zone)
    decision = classify_pair(distance_km=1.0, outlet_inside=False, route=trace)
    assert trace.found is False
    assert decision["relation_type"] == "pending_review"
    assert decision["ambiguous"] is True
    assert decision["confidence_proposed"] == "low"
    assert decision["requires_travel_time_validation"] is False


def test_topologically_connected_upstream_requires_travel_time_validation():
    zone = box(0.01, -0.002, 0.015, 0.002)
    network = make_upstream_network(strahler_order=1)
    trace = network.trace_downstream_to_zone("100000001", zone)
    decision = classify_pair(distance_km=1.11, outlet_inside=False, route=trace)
    assert trace.found is True
    assert trace.base_relation_type == "upstream"
    assert trace.inlet_linkno == "100000002"
    assert 1.0 < trace.network_distance_km < 1.2
    assert trace.contributing_area_fraction == 0.1
    assert decision["relation_type"] == "upstream"
    assert decision["requires_travel_time_validation"] is True
    assert decision["ambiguous"] is True
    # Strahler 1 is not excluded from the network traversal.
    assert network.reaches["100000001"].strahler_order == 1


def test_shared_reach_emits_independent_zone_pairs():
    zone_a = box(0.01, -0.002, 0.015, 0.002)
    zone_b = box(0.03, -0.002, 0.035, 0.002)
    candidate = Reach.create(
        linkno=300000001,
        dslinkno=300000002,
        geometry=LineString([(-0.01, 0.0), (0.0, 0.0)]),
        outlet=(0.0, 0.0),
        strahler_order=1,
        areasqkm=8.0,
    )
    downstream = Reach.create(
        linkno=300000002,
        dslinkno=None,
        geometry=LineString([(0.0, 0.0), (0.05, 0.0)]),
        outlet=(0.05, 0.0),
        strahler_order=2,
        areasqkm=80.0,
    )
    network = DirectedRiverNetwork([candidate, downstream])
    route_a = network.trace_downstream_to_zone("300000001", zone_a)
    route_b = network.trace_downstream_to_zone("300000001", zone_b)
    rows = [
        {
            "zone_code": "ZONE-A",
            "river_id": "300000001",
            "relation_type": "upstream",
            "base_relation_type": "upstream",
            "topology_proven": route_a.found,
            "database_insert_eligible": True,
            "requires_travel_time_validation": True,
            "ambiguous": True,
        },
        {
            "zone_code": "ZONE-B",
            "river_id": "300000001",
            "relation_type": "upstream",
            "base_relation_type": "upstream",
            "topology_proven": route_b.found,
            "database_insert_eligible": True,
            "requires_travel_time_validation": True,
            "ambiguous": True,
        },
    ]
    assert route_a.found and route_b.found
    marked = apply_shared_relation(rows)
    assert len(marked) == 2
    assert {row["zone_code"] for row in marked} == {"ZONE-A", "ZONE-B"}
    assert all(row["relation_type"] == "shared" for row in marked)
    assert all(row["base_relation_type"] == "upstream" for row in marked)
    assert all(row["requires_travel_time_validation"] is True for row in marked)


def test_euclidean_proximity_alone_never_creates_upstream():
    zone = box(0.01, -0.002, 0.015, 0.002)
    candidate = Reach.create(
        linkno=400000001,
        dslinkno=None,
        geometry=LineString([(0.0, 0.0), (0.001, 0.0)]),
        outlet=(0.001, 0.0),
        strahler_order=2,
        areasqkm=50.0,
    )
    network = DirectedRiverNetwork([candidate])
    trace = network.trace_downstream_to_zone("400000001", zone)
    decision = classify_pair(distance_km=1.0, outlet_inside=False, route=trace)
    assert not trace.found
    assert decision["relation_type"] != "upstream"
    assert decision["requires_travel_time_validation"] is False


def test_long_range_upstream_requires_at_least_five_percent_area_fraction():
    route = type("Route", (), {
        "found": True,
        "base_relation_type": "upstream",
        "contributing_area_fraction": 0.04,
    })()
    rejected = classify_pair(distance_km=12.8, outlet_inside=False, route=route)
    assert rejected["relation_type"] == "no_geoglows"
    assert rejected["ambiguous"] is True
    route.contributing_area_fraction = 0.05
    accepted = classify_pair(distance_km=12.8, outlet_inside=False, route=route)
    assert accepted["relation_type"] == "upstream"
    assert accepted["requires_travel_time_validation"] is True


def test_database_record_is_always_pending_low_and_disabled():
    base = {
        "zone_id": "123e4567-e89b-12d3-a456-426614174000",
        "river_id": "670046499",
        "relation_type": "inside",
        "base_relation_type": "inside",
        "topology_proven": True,
        "database_insert_eligible": True,
        "confidence": "high",
        "validation_status": "approved",
        "activation_allowed": True,
        "travel_time_h": 12,
        "validated_by": "unexpected",
        "validated_at": "unexpected",
        "distance_km": 0.0,
        "network_distance_km": 0.0,
        "contributing_area_fraction": 1.0,
        "strahler_order": 3,
        "confidence_proposed": "high",
        "inlet_linkno": "670046499",
        "path_linknos": "670046499",
        "area_fraction_method": "test",
        "reason": "test evidence",
    }
    record = safe_database_record(base, source_network_version="TEST-V1")
    assert record is not None
    assert record["confidence"] == "low"
    assert record["validation_status"] == "pending"
    assert record["activation_allowed"] is False
    assert record["travel_time_h"] is None
    assert record["validated_by"] is None
    assert record["validated_at"] is None

    unproven = {**base, "topology_proven": False, "relation_type": "pending_review"}
    assert safe_database_record(unproven, source_network_version="TEST-V1") is None


@pytest.mark.parametrize("value", [True, False, 1.5, float("nan"), float("inf"), 0, -1])
def test_normalise_linkno_rejects_non_integer_or_non_positive_ids(value):
    assert normalise_linkno(value) is None


def test_normalise_linkno_accepts_integer_like_values():
    assert normalise_linkno("670046499.0") == "670046499"
    assert normalise_linkno(670046499) == "670046499"


def test_reach_does_not_truncate_fractional_strahler_order():
    reach = Reach.create(
        linkno=1,
        dslinkno=None,
        geometry=LineString([(0, 0), (1, 1)]),
        outlet=(1, 1),
        strahler_order=2.5,
    )
    assert reach.strahler_order is None


def test_long_range_rejection_cannot_be_persisted_or_promoted():
    route = type("Route", (), {
        "found": True,
        "base_relation_type": "upstream",
        "contributing_area_fraction": 0.04,
    })()
    decision = classify_pair(distance_km=12.8, outlet_inside=False, route=route)
    assert decision["relation_type"] == "no_geoglows"
    assert decision["database_insert_eligible"] is False
    row = {
        "zone_id": "123e4567-e89b-12d3-a456-426614174000",
        "zone_code": "ZONE-A",
        "river_id": "670046499",
        "relation_type": decision["relation_type"],
        "base_relation_type": decision["base_relation_type"],
        "topology_proven": True,
        "database_insert_eligible": decision["database_insert_eligible"],
        "distance_km": 12.8,
        "contributing_area_fraction": 0.04,
    }
    other = {
        **row,
        "zone_code": "ZONE-B",
        "relation_type": "upstream",
        "database_insert_eligible": True,
    }
    apply_shared_relation([row, other])
    assert row["relation_type"] == "no_geoglows"
    assert safe_database_record(row, source_network_version="TEST-V1") is None


def test_database_record_requires_explicit_eligibility_and_valid_values():
    base = {
        "zone_id": "123e4567-e89b-12d3-a456-426614174000",
        "river_id": "670046499",
        "relation_type": "inside",
        "base_relation_type": "inside",
        "inlet_linkno": "670046499",
        "path_linknos": "670046499",
        "topology_proven": True,
        "distance_km": 0,
        "contributing_area_fraction": 1,
        "strahler_order": 3,
    }
    assert safe_database_record(base, source_network_version="TEST-V1") is None
    assert safe_database_record(
        {**base, "database_insert_eligible": True, "zone_id": "not-a-uuid"},
        source_network_version="TEST-V1",
    ) is None
    assert safe_database_record(
        {**base, "database_insert_eligible": True, "contributing_area_fraction": 1.01},
        source_network_version="TEST-V1",
    ) is None
    assert safe_database_record(
        {**base, "database_insert_eligible": True, "strahler_order": 2.5},
        source_network_version="TEST-V1",
    ) is None
    assert safe_database_record(
        {**base, "database_insert_eligible": True, "path_linknos": ""},
        source_network_version="TEST-V1",
    ) is None
