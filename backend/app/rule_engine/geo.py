"""Consultas geoespaciales. Distancias en METROS con geography; nunca grados."""
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session


@dataclass(frozen=True)
class ZoneTarget:
    id: UUID
    code: str
    name: str
    vulnerability: float | None
    vuln_weight: float | None = None


_Q = text("""
SELECT z.id, z.code, z.name, z.vulnerability, z.vuln_weight
FROM zones z JOIN stations s ON s.id = :station_id
WHERE ST_DWithin(z.geom::geography, s.geom::geography, :buffer_m)
  AND (CAST(:min_vuln AS numeric) IS NULL OR z.vulnerability >= :min_vuln)
ORDER BY z.code
""")


def target_zones(
    session: Session, station_id: UUID, buffer_m: float, min_vulnerability: float | None = None
) -> list[ZoneTarget]:
    rows = session.execute(
        _Q, {"station_id": station_id, "buffer_m": buffer_m, "min_vuln": min_vulnerability}
    )
    return [
        ZoneTarget(
            r.id, r.code, r.name,
            float(r.vulnerability) if r.vulnerability is not None else None,
            float(r.vuln_weight) if r.vuln_weight is not None else None,
        )
        for r in rows
    ]
