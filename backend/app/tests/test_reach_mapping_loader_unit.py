import csv
from types import SimpleNamespace
from uuid import uuid4

from app.db.reach_mapping import load_reach_mapping_evidence


class ScalarResult:
    def __init__(self, values):
        self._values = values

    def all(self):
        return self._values


class ExistingMappingSession:
    def __init__(self, zone):
        self.zone = zone

    def scalars(self, statement):
        return ScalarResult([self.zone])

    def scalar(self, statement):
        return uuid4()

    def execute(self, statement):
        raise AssertionError("no se debe ejecutar un INSERT si la mapping ya existe")

    def commit(self):
        pass

    def rollback(self):
        pass


def write_candidate_csv(path, zone):
    row = {
        "zone_id": str(zone.id),
        "zone_code": zone.code,
        "river_id": "670046499",
        "relation_type": "inside",
        "base_relation_type": "inside",
        "inlet_linkno": "670046499",
        "path_linknos": "670046499",
        "topology_proven": "true",
        "database_insert_eligible": "true",
        "source_network_version": "TEST-NETWORK-V1",
    }
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(row))
        writer.writeheader()
        writer.writerow(row)


def test_existing_mapping_is_skipped_before_insert(tmp_path):
    zone = SimpleNamespace(id=uuid4(), code="ZONE-A")
    path = tmp_path / "candidates.csv"
    write_candidate_csv(path, zone)
    session = ExistingMappingSession(zone)

    assert load_reach_mapping_evidence(session, path) == {
        "mappings": 0,
        "skipped": 1,
    }
