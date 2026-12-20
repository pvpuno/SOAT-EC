"""Gestión de particiones mensuales de `readings` (PARTITION BY RANGE (ts)).

Las particiones siguen la nomenclatura `readings_YYYY_MM`. `ensure_monthly_partitions` crea la
partición del mes actual y los meses siguientes que falten (idempotente); se activa en cada ciclo
con `PARTITION_MANAGEMENT=true` o se ejecuta a mano con `scripts/manage_partitions.py`.
`drop_partitions_older_than` elimina particiones más viejas que la retención, solo a petición
explícita. La partición `readings_default` nunca se toca.
"""
import re
from datetime import datetime

from sqlalchemy import text
from sqlalchemy.orm import Session

PARTITION_RE = re.compile(r"^readings_(\d{4})_(\d{2})$")


def _add_months(year: int, month: int, n: int) -> tuple[int, int]:
    total = year * 12 + (month - 1) + n
    return total // 12, total % 12 + 1


def _existing_partitions(session: Session) -> dict[str, tuple[int, int]]:
    """Particiones nombradas `readings_YYYY_MM` de la tabla padre `readings`."""
    rows = session.execute(text("""
        SELECT c.relname FROM pg_inherits i
        JOIN pg_class c ON c.oid = i.inhrelid
        JOIN pg_class p ON p.oid = i.inhparent
        JOIN pg_namespace n ON n.oid = p.relnamespace
        WHERE p.relname = 'readings' AND n.nspname = current_schema()
    """)).all()
    out: dict[str, tuple[int, int]] = {}
    for (name,) in rows:
        m = PARTITION_RE.match(name)
        if m:
            out[name] = (int(m.group(1)), int(m.group(2)))
    return out


def _default_rows_in_range(session: Session, start: str, end: str) -> int:
    """Filas de `readings_default` que caerían en el rango [start, end) de la nueva partición."""
    if session.scalar(text("SELECT to_regclass('readings_default')")) is None:
        return 0
    return session.scalar(text("SELECT count(*) FROM readings_default "
                               "WHERE ts >= :start AND ts < :end"), {"start": start, "end": end}) or 0


def _create_partition_moving_default_rows(session: Session, name: str, start: str, end: str) -> None:
    """Crea la partición moviendo primero las filas del mes desde `readings_default`.

    PostgreSQL rechaza crear la partición si `default` ya contiene filas de ese rango
    (`check_default_partition_contents`), así que las apartamos en una tabla temporal dentro de la
    misma transacción, creamos la partición y las reinsertamos (el enrutado las lleva a ella).
    """
    session.execute(text("CREATE TEMP TABLE _stage_readings "
                         "(LIKE readings_default INCLUDING DEFAULTS)"))
    session.execute(text("INSERT INTO _stage_readings SELECT * FROM readings_default "
                         "WHERE ts >= :start AND ts < :end"), {"start": start, "end": end})
    session.execute(text("DELETE FROM readings_default WHERE ts >= :start AND ts < :end"),
                    {"start": start, "end": end})
    # Identificadores y fechas generadas internamente (sin entrada de usuario).
    session.execute(text(f"CREATE TABLE {name} PARTITION OF readings FOR VALUES FROM "
                         f"('{start}') TO ('{end}')"))
    session.execute(text("INSERT INTO readings SELECT * FROM _stage_readings"))
    session.execute(text("DROP TABLE _stage_readings"))


def ensure_monthly_partitions(session: Session, now: datetime, months_ahead: int = 2) -> list[str]:
    """Crea las particiones del mes actual y de `months_ahead` meses siguientes que falten."""
    existing = _existing_partitions(session)
    created: list[str] = []
    for i in range(months_ahead + 1):
        year, month = _add_months(now.year, now.month, i)
        name = f"readings_{year:04d}_{month:02d}"
        if name in existing:
            continue
        next_year, next_month = _add_months(year, month, 1)
        start, end = f"{year:04d}-{month:02d}-01", f"{next_year:04d}-{next_month:02d}-01"
        if _default_rows_in_range(session, start, end):
            _create_partition_moving_default_rows(session, name, start, end)
        else:
            session.execute(text(f"CREATE TABLE {name} PARTITION OF readings FOR VALUES FROM "
                                 f"('{start}') TO ('{end}')"))
        created.append(name)
    if created:
        session.commit()
    return created


def drop_partitions_older_than(session: Session, now: datetime, retain_months: int) -> list[str]:
    """Elimina las particiones nombradas más viejas que `retain_months` (borra sus lecturas)."""
    cutoff = _add_months(now.year, now.month, -retain_months)
    dropped: list[str] = []
    for name, ym in _existing_partitions(session).items():
        if ym < cutoff:
            session.execute(text(f"DROP TABLE {name}"))
            dropped.append(name)
    if dropped:
        session.commit()
    return sorted(dropped)
