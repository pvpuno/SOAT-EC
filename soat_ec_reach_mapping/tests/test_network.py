from shapely.geometry import LineString, Point, box

from app.hydrology.network import (
    DirectedRiverNetwork,
    Reach,
    apply_shared_relation,
    classify_pair,
    safe_database_record,
)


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
            "requires_travel_time_validation": True,
            "ambiguous": True,
        },
        {
            "zone_code": "ZONE-B",
            "river_id": "300000001",
            "relation_type": "upstream",
            "base_relation_type": "upstream",
            "topology_proven": route_b.found,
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
        "zone_id": "zone-uuid",
        "river_id": "670046499",
        "relation_type": "inside",
        "base_relation_type": "inside",
        "topology_proven": True,
        "distance_km": 0.0,
        "network_distance_km": 0.0,
        "contributing_area_fraction": 1.0,
        "strahler_order": 3,
        "confidence_proposed": "high",
        "inlet_linkno": "670046499",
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
