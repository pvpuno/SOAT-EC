import re
from pathlib import Path

from app.db.models import Base

VERSIONS = Path(__file__).parents[2] / "alembic/versions"
SQL = "\n".join(p.read_text() for p in sorted(VERSIONS.glob("*.py")))


def test_tablas_orm_coinciden_con_migracion():
    sql_tables = set(re.findall(r"CREATE TABLE (\w+) \(", SQL))
    sql_tables.discard("readings_default")
    assert set(Base.metadata.tables) == sql_tables


def test_columnas_orm_existen_en_migracion():
    sql = SQL
    for table in Base.metadata.tables.values():
        m = re.search(rf"CREATE TABLE {table.name} \((.*?)\n\)", sql, re.DOTALL)
        assert m, table.name
        added = set(re.findall(rf"ALTER TABLE {table.name} ADD COLUMN (\w+)", sql))
        for col in table.columns:
            in_create = re.search(rf"^\s+{col.name}\s", m.group(1), re.MULTILINE)
            assert in_create or col.name in added, f"{table.name}.{col.name}"
