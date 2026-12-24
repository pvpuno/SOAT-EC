import csv
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.db.models import Zone, ZoneReachMapping
from app.db.reach_mapping import (
    ReachMappingEvidenceError,
    load_reach_mapping_evidence,
    parse_evidence_row,
    read_evidence_records,
)

ZONE_ID = uuid4()
ZONES = {"ZONE-A": SimpleNamespace(id=ZONE_ID, code="ZONE-A")}


def evidence_row(**overrides):
    row = {
        "zone_id": str(ZONE_ID),
        "zone_code": "ZONE-A",
        "river_id": "670046499",
        "relation_type": "inside",
        "base_relation_type": "inside",
        "inlet_linkno": "670046499",
        "path_linknos": "670046499",
        "topology_proven": "true",
        "database_insert_eligible": "true",
        "source_network_version": "TEST-NETWORK-V1",
        "distance_km": "0.5",
        "network_distance_km": "0",
        "contributing_area_fraction": "1",
        "strahler_order": "3",
        "travel_time_h": "99",
        "confidence": "high",
        "validation_status": "approved",
        "validated_by": "unexpected",
        "validated_at": "unexpected",
        "activation_allowed": "true",
        "reason": "test evidence",
    }
    row.update(overrides)
    return row


def test_parse_forces_pending_low_and_disabled_state():
    record = parse_evidence_row(evidence_row(), ZONES)
    assert record is not None
    assert record["confidence"] == "low"
    assert record["validation_status"] == "pending"
    assert record["activation_allowed"] is False
    assert record["travel_time_h"] is None
    assert record["validated_by"] is None
    assert record["validated_at"] is None


def test_non_insertable_evidence_is_skipped():
    assert parse_evidence_row(
        evidence_row(
            relation_type="no_geoglows",
            database_insert_eligible="false",
        ),
        ZONES,
    ) is None
    assert parse_evidence_row(
        evidence_row(topology_proven="false"), ZONES
    ) is None


@pytest.mark.parametrize(
    "overrides",
    [
        {"river_id": "12.5"},
        {"river_id": "1234567890"},
        {"source_network_version": ""},
        {"contributing_area_fraction": "1.01"},
        {"strahler_order": "2.5"},
        {"path_linknos": ""},
        {"base_relation_type": "upstream"},
        {"inlet_linkno": "670052639"},
        {"zone_id": str(uuid4())},
    ],
)
def test_invalid_insertable_rows_fail_closed(overrides):
    with pytest.raises(ReachMappingEvidenceError):
        parse_evidence_row(evidence_row(**overrides), ZONES)


def test_csv_requires_explicit_eligibility_column(tmp_path):
    path = tmp_path / "candidates.csv"
    row = evidence_row()
    del row["database_insert_eligible"]
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(row))
        writer.writeheader()
        writer.writerow(row)
    with pytest.raises(ReachMappingEvidenceError, match="columnas obligatorias"):
        read_evidence_records(path, ZONES)


@pytest.mark.db
def test_database_loader_is_idempotent_and_ignores_activation_fields(s, tmp_path):
    zone = s.scalar(select(Zone).where(Zone.code == "GYE-NOBOL-01"))
    row = evidence_row(
        zone_id=str(zone.id),
        zone_code=zone.code,
        river_id="999999999",
        relation_type="upstream",
        base_relation_type="upstream",
        inlet_linkno="999999998",
        path_linknos="999999998",
    )
    path = tmp_path / "candidates.csv"
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(row))
        writer.writeheader()
        writer.writerow(row)

    assert load_reach_mapping_evidence(s, path) == {"mappings": 1, "skipped": 0}
    mapping = s.scalar(
        select(ZoneReachMapping).where(
            ZoneReachMapping.zone_id == zone.id,
            ZoneReachMapping.river_id == "999999999",
        )
    )
    assert mapping.confidence == "low"
    assert mapping.validation_status == "pending"
    assert mapping.activation_allowed is False
    assert mapping.travel_time_h is None
    assert mapping.validated_by is None
    assert mapping.validated_at is None
    assert load_reach_mapping_evidence(s, path) == {"mappings": 0, "skipped": 1}
