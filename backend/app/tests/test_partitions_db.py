"""Gestión de particiones mensuales de `readings` contra PostGIS real."""
from datetime import UTC, datetime

import pytest
from sqlalchemy import text

from app.config import Settings
from app.db.partitions import drop_partitions_older_than, ensure_monthly_partitions
from app.ingestor.inamhi import MockInamhiClient
from app.pipeline import run_cycle
from app.tests.common import NOW

pytestmark = pytest.mark.db


def partition_names(s) -> list[str]:
    rows = s.execute(text("""
        SELECT c.relname FROM pg_inherits i
        JOIN pg_class c ON c.oid = i.inhrelid
        JOIN pg_class p ON p.oid = i.inhparent
        JOIN pg_namespace n ON n.oid = p.relnamespace
        WHERE p.relname = 'readings' AND n.nspname = current_schema()
        ORDER BY c.relname
    """)).all()
    return [r.relname for r in rows]


def test_ensure_mueve_lecturas_de_default_al_nuevo_mes(s):
    station_id = s.execute(text("SELECT id FROM stations WHERE code = 'H1'")).scalar_one()
    ts = datetime(2026, 11, 15, 12, 0, tzinfo=UTC)  # mes sin partición previa en otros tests
    s.execute(text("INSERT INTO readings(station_id, ts, value, unit, source) "
                   "VALUES (:st, :ts, 2.0, 'm', 'test')"), {"st": station_id, "ts": ts})
    s.commit()
    assert s.execute(text("SELECT count(*) FROM readings_default WHERE ts = :ts"),
                     {"ts": ts}).scalar() == 1  # cayó en default
    created = ensure_monthly_partitions(s, datetime(2026, 11, 20, tzinfo=UTC), months_ahead=0)
    assert created == ["readings_2026_11"]
    where = s.execute(text("SELECT tableoid::regclass::text FROM readings "
                           "WHERE station_id = :st AND ts = :ts"), {"st": station_id, "ts": ts}
                      ).scalar_one()
    assert where == "readings_2026_11"  # la fila fue movida a la nueva partición
    assert s.execute(text("SELECT count(*) FROM readings_default WHERE ts = :ts"),
                     {"ts": ts}).scalar() == 0


def test_ensure_crea_mensuales_e_es_idempotente(s):
    created = ensure_monthly_partitions(s, NOW, months_ahead=2)
    assert created == ["readings_2026_12", "readings_2027_01", "readings_2027_02"]
    assert ensure_monthly_partitions(s, NOW, months_ahead=2) == []  # idempotente
    names = partition_names(s)
    assert "readings_default" in names
    for name in created:
        assert name in names


def test_lecturas_se_enrutan_a_la_particion_del_mes(s):
    ensure_monthly_partitions(s, NOW, months_ahead=1)
    station_id = s.execute(text("SELECT id FROM stations WHERE code = 'H1'")).scalar_one()
    ts = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
    s.execute(text("INSERT INTO readings(station_id, ts, value, unit, source) "
                   "VALUES (:st, :ts, 1.5, 'm', 'test')"), {"st": station_id, "ts": ts})
    s.commit()
    where = s.execute(text("SELECT tableoid::regclass::text FROM readings "
                           "WHERE station_id = :st AND ts = :ts"), {"st": station_id, "ts": ts}
                      ).scalar_one()
    assert where == "readings_2026_12"


def test_drop_solo_particiones_mas_viejas_que_la_retencion(s):
    ensure_monthly_partitions(s, NOW, months_ahead=1)
    s.execute(text("CREATE TABLE readings_2026_01 PARTITION OF readings FOR VALUES FROM "
                   "('2026-01-01') TO ('2026-02-01')"))
    s.commit()
    dropped = drop_partitions_older_than(s, NOW, retain_months=6)  # cutoff 2026-06-01
    assert dropped == ["readings_2026_01"]
    names = partition_names(s)
    assert "readings_default" in names and "readings_2026_12" in names
    assert "readings_2026_01" not in names


def test_run_cycle_con_gestion_activa_crea_particiones(s):
    run_cycle(s, MockInamhiClient(), NOW, settings=Settings(partition_management=True))
    assert "readings_2026_12" in partition_names(s)
