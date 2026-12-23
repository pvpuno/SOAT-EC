from shapely.geometry import Point, box

from app.hydrology.network import outlet_distance_to_zone_km


def test_inside_outlet_distance_is_exactly_zero():
    zone = box(-0.01, -0.01, 0.01, 0.01)
    distance, inside = outlet_distance_to_zone_km(Point(0.0, 0.0), zone)
    assert distance == 0.0
    assert inside is True


def test_outside_distance_is_positive_and_not_degrees():
    zone = box(0.01, -0.002, 0.015, 0.002)
    distance, inside = outlet_distance_to_zone_km(Point(0.0, 0.0), zone)
    assert inside is False
    assert 1.0 < distance < 1.2
