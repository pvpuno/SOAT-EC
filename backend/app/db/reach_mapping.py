"""Importación fail-closed de evidencia GIS tramo--zona desde CSV."""
from __future__ import annotations

import csv
import re
import uuid
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from sqlalchemy import insert, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import Zone, ZoneReachMapping
from app.db.seed import SeedError

RELATION_TYPES = {"inside", "upstream", "shared"}
REQUIRED_COLUMNS = {
    "zone_code",
    "river_id",
    "relation_type",
    "base_relation_type",
    "inlet_linkno",
    "path_linknos",
    "topology_proven",
    "database_insert_eligible",
    "source_network_version",
}
RIVER_ID_PATTERN = re.compile(r"[1-9][0-9]{0,8}")


class ReachMappingEvidenceError(SeedError):
    """La evidencia no cumple el contrato de importación."""


def _boolean(value: str | None, field: str) -> bool:
    normalized = (value or "").strip().lower()
    if normalized not in {"true", "false"}:
        raise ReachMappingEvidenceError(f"{field} debe ser true o false")
    return normalized == "true"


def _number(
    row: dict[str, str], field: str, *, maximum: Decimal | None = None
) -> Decimal | None:
    raw = (row.get(field) or "").strip()
    if not raw:
        return None
    try:
        value = Decimal(raw)
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ReachMappingEvidenceError(f"{field} no es numérico") from exc
    if not value.is_finite() or value < 0:
        raise ReachMappingEvidenceError(f"{field} debe ser finito y no negativo")
    if maximum is not None and value > maximum:
        raise ReachMappingEvidenceError(f"{field} supera {maximum}")
    return value


def _strahler_order(row: dict[str, str]) -> int | None:
    value = _number(row, "strahler_order")
    if value is None:
        return None
    if value != value.to_integral_value() or not 0 <= value <= 32767:
        raise ReachMappingEvidenceError("strahler_order debe ser un entero entre 0 y 32767")
    return int(value)


def _river_id(row: dict[str, str]) -> str:
    value = (row.get("river_id") or "").strip()
    if not RIVER_ID_PATTERN.fullmatch(value):
        raise ReachMappingEvidenceError("river_id debe ser un entero positivo de hasta 9 dígitos")
    return value


def _evidence_path(row: dict[str, str]) -> list[str]:
    path = [part.strip() for part in (row.get("path_linknos") or "").split(";") if part.strip()]
    if not path or any(not RIVER_ID_PATTERN.fullmatch(part) for part in path):
        raise ReachMappingEvidenceError("path_linknos debe contener IDs de tramo válidos")
    return path


def _source_version(row: dict[str, str]) -> str:
    value = (row.get("source_network_version") or "").strip()
    if not value or len(value) > 100:
        raise ReachMappingEvidenceError(
            "source_network_version es obligatorio y debe tener como máximo 100 caracteres"
        )
    return value


def _zone(row: dict[str, str], zones: dict[str, Zone]) -> Zone:
    code = (row.get("zone_code") or "").strip()
    zone = zones.get(code)
    if zone is None:
        raise ReachMappingEvidenceError(f"{code or 'sin código'}: zona no cargada")
    raw_zone_id = (row.get("zone_id") or "").strip()
    if raw_zone_id:
        try:
            csv_zone_id = uuid.UUID(raw_zone_id)
        except (ValueError, TypeError, AttributeError) as exc:
            raise ReachMappingEvidenceError("zone_id del CSV no es un UUID") from exc
        if csv_zone_id != zone.id:
            raise ReachMappingEvidenceError("zone_id y zone_code del CSV no coinciden")
    return zone


def parse_evidence_row(
    row: dict[str, str], zones: dict[str, Zone]
) -> dict[str, Any] | None:
    """Validar una fila; devuelve None para evidencia no insertable."""
    eligible = _boolean(row.get("database_insert_eligible"), "database_insert_eligible")
    proven = _boolean(row.get("topology_proven"), "topology_proven")
    if not eligible or not proven:
        return None

    relation_type = (row.get("relation_type") or "").strip()
    if relation_type not in RELATION_TYPES:
        raise ReachMappingEvidenceError(f"relación insertable no válida: {relation_type!r}")
    base_relation = (row.get("base_relation_type") or "").strip()
    if base_relation not in {"inside", "upstream"}:
        raise ReachMappingEvidenceError("base_relation_type debe ser inside o upstream")
    if relation_type != "shared" and relation_type != base_relation:
        raise ReachMappingEvidenceError("relation_type y base_relation_type no coinciden")
    inlet_linkno = (row.get("inlet_linkno") or "").strip()
    if not RIVER_ID_PATTERN.fullmatch(inlet_linkno):
        raise ReachMappingEvidenceError("inlet_linkno no es un ID de tramo válido")
    path = _evidence_path(row)
    if inlet_linkno not in path:
        raise ReachMappingEvidenceError("inlet_linkno no pertenece a path_linknos")
    zone = _zone(row, zones)
    notes_parts = [
        "Evidencia GIS pendiente de validación hidrológica",
        f"base_relation_type={(row.get('base_relation_type') or '').strip()}",
        f"inlet_LINKNO={(row.get('inlet_linkno') or '').strip()}",
        f"area_fraction_method={(row.get('area_fraction_method') or '').strip()}",
        f"reason={(row.get('reason') or '').strip()}",
    ]
    return {
        "zone_id": zone.id,
        "zone_code": zone.code,
        "river_id": _river_id(row),
        "relation_type": relation_type,
        "distance_km": _number(row, "distance_km"),
        "network_distance_km": _number(row, "network_distance_km"),
        "travel_time_h": None,
        "contributing_area_fraction": _number(
            row, "contributing_area_fraction", maximum=Decimal(1)
        ),
        "strahler_order": _strahler_order(row),
        "confidence": "low",
        "validation_status": "pending",
        "validated_by": None,
        "validated_at": None,
        "activation_allowed": False,
        "source_network_version": _source_version(row),
        "notes": "; ".join(part for part in notes_parts if part.strip()),
    }


def read_evidence_records(
    path: Path, zones: dict[str, Zone]
) -> tuple[list[dict[str, Any]], int]:
    """Leer y validar todo el CSV antes de escribir en la base de datos."""
    source = Path(path)
    with source.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        missing = REQUIRED_COLUMNS - set(reader.fieldnames or [])
        if missing:
            raise ReachMappingEvidenceError(
                f"Faltan columnas obligatorias: {sorted(missing)}"
            )
        records: list[dict[str, Any]] = []
        skipped = 0
        for line_number, row in enumerate(reader, start=2):
            try:
                record = parse_evidence_row(row, zones)
            except SeedError as exc:
                raise ReachMappingEvidenceError(f"línea {line_number}: {exc}") from exc
            if record is None:
                skipped += 1
            else:
                records.append(record)
    return records, skipped


def load_reach_mapping_evidence(session: Session, path: Path) -> dict[str, int]:
    """Insertar evidencia nueva sin actualizar aprobaciones ni activaciones."""
    zones = {zone.code: zone for zone in session.scalars(select(Zone)).all()}
    records, skipped = read_evidence_records(Path(path), zones)
    unique: dict[tuple[Any, ...], dict[str, Any]] = {}
    for record in records:
        key = (record["zone_id"], record["river_id"], record["relation_type"])
        previous = unique.get(key)
        if previous is not None:
            if previous != record:
                raise ReachMappingEvidenceError(
                    f"Filas contradictorias para {key[1]} y {key[2]}"
                )
            skipped += 1
            continue
        unique[key] = record

    inserted = 0
    try:
        for record in unique.values():
            record_dict = {
                key: value for key, value in record.items() if key != "zone_code"
            }
            existing = session.scalar(
                select(ZoneReachMapping.mapping_id).where(
                    ZoneReachMapping.zone_id == record["zone_id"],
                    ZoneReachMapping.river_id == record["river_id"],
                    ZoneReachMapping.relation_type == record["relation_type"],
                )
            )
            if existing is not None:
                skipped += 1
                continue
            # psycopg + SQLAlchemy pueden reportar rowcount=-1 y RETURNING vacío
            # con ON CONFLICT DO NOTHING; SELECT previo + IntegrityError es portable.
            try:
                with session.begin_nested():
                    session.execute(insert(ZoneReachMapping).values(**record_dict))
                    session.flush()
                inserted += 1
            except IntegrityError:
                skipped += 1
        session.commit()
    except Exception:
        session.rollback()
        raise
    return {"mappings": inserted, "skipped": skipped}
