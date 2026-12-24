#!/usr/bin/env python3
"""Compute auditable SOAT-EC zone-to-GEOGLOWS reach evidence.

Default behaviour is read-only: it writes CSV/GeoJSON evidence and never
updates zone_reach_mapping. Use --insert only after reviewing the exports.
Only geometrically/topologically proven pairs are insertable. Database records
are always pending, low-confidence, travel_time_h=NULL and activation_allowed=FALSE.
"""
from __future__ import annotations

import argparse
import json
import logging
import math
import os
import re
import sys
import uuid
from pathlib import Path
from typing import Any

import geopandas as gpd
import pandas as pd
from shapely.errors import GEOSException
from shapely.geometry import MultiLineString, box
from sqlalchemy import create_engine, text

# Allow `python scripts/compute_zone_reach_mapping.py` from repository root.
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.hydrology.network import (
    DirectedRiverNetwork,
    Reach,
    apply_shared_relation,
    classify_pair,
    mark_primary_and_conflicts,
    normalise_linkno,
    outlet_distance_to_zone_km,
    safe_database_record,
)

LOG = logging.getLogger("soat_ec.mapping")
DEFAULT_ZONE_CODES = [
    "GYE-NOBOL-01",
    "ESM-ATACA-01",
    "ESM-MUISN-01",
    "ESM-BORBO-01",
    "ESM-SLORE-01",
    "ESM-ESMER-01",
    "ESM-RVERD-01",
    "ESM-QUINI-01",
    "MAN-PORTO-01",
]
# Wider radii are explicit investigation radii, not automatic assignment rules.
DEFAULT_RADIUS_OVERRIDES_KM = {
    "ESM-RVERD-01": 15.0,  # reported closest outlet ~12.8 km
    "ESM-QUINI-01": 10.0,
    "MAN-PORTO-01": 10.0,
}
AREA_FRACTION_LONG_RANGE = 0.05
AREA_FRACTION_METHOD = (
    "conservative_outlet_area_ratio: candidate DSContArea/areasqkm divided by "
    "first_zone_crossing_reach DSContArea/areasqkm; denominator is the "
    "crossing-reach downstream outlet area (upper-bound proxy, not exact area "
    "at the polygon boundary intersection)"
)


def safe_identifier(value: str) -> str:
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", value):
        raise ValueError(f"Identificador SQL no permitido: {value!r}")
    return value


def qualified_table(schema: str, table: str) -> str:
    return f'"{safe_identifier(schema)}"."{safe_identifier(table)}"'


def _col_lookup(columns: list[str]) -> dict[str, str]:
    return {str(c).strip().lower(): str(c) for c in columns}


def choose_column(columns: list[str], aliases: tuple[str, ...], *, required: bool = False) -> str | None:
    lookup = _col_lookup(columns)
    for alias in aliases:
        if alias.lower() in lookup:
            return lookup[alias.lower()]
    if required:
        raise ValueError(f"No se encontró columna; se esperaba una de {aliases}; disponibles={columns}")
    return None


def load_zone_geometries(engine, args: argparse.Namespace) -> gpd.GeoDataFrame:
    table = qualified_table(args.zones_schema, args.zones_table)
    zone_id_col = safe_identifier(args.zone_id_column)
    zone_code_col = safe_identifier(args.zone_code_column)
    geom_col = safe_identifier(args.zone_geom_column)
    query = text(
        f"SELECT \"{zone_id_col}\" AS zone_id, \"{zone_code_col}\" AS zone_code, "
        f"ST_AsEWKB(ST_Transform(\"{geom_col}\", 4326)) AS geom_wkb "
        f"FROM {table} WHERE \"{zone_code_col}\" = ANY(CAST(:zone_codes AS text[]))"
    )
    # GeoAlchemy2 wraps EWKB as a typed geometry before Shapely conversion.
    try:
        from geoalchemy2.elements import WKBElement
        from geoalchemy2.shape import to_shape
    except ImportError as exc:
        raise RuntimeError("Instale geoalchemy2 desde requirements.txt para leer geometría PostGIS") from exc
    with engine.connect() as connection:
        result = connection.execute(query, {"zone_codes": args.zone_codes}).mappings().all()
    if not result:
        raise RuntimeError("PostGIS no devolvió ninguna zona; verificar tabla, columnas y zone_codes")
    records = []
    for row in result:
        raw_wkb = row["geom_wkb"]
        if raw_wkb is None:
            geom = None
        elif isinstance(raw_wkb, WKBElement):
            geom = to_shape(raw_wkb)
        else:
            geom = to_shape(WKBElement(raw_wkb, srid=4326, extended=True))
        if geom is None or geom.is_empty or not geom.is_valid:
            raise RuntimeError(f"Geometría nula/inválida en zona {row['zone_code']}")
        records.append({"zone_id": row["zone_id"], "zone_code": str(row["zone_code"]), "geom": geom})
    zones = gpd.GeoDataFrame(records, geometry="geom", crs=4326)
    found = set(zones["zone_code"].astype(str))
    missing = sorted(set(args.zone_codes) - found)
    if missing:
        raise RuntimeError(f"Zonas solicitadas ausentes en PostGIS: {missing}")
    return zones


def read_metadata(path: str | None) -> pd.DataFrame | None:
    if not path:
        return None
    source = Path(path)
    if not source.exists():
        raise FileNotFoundError(source)
    suffix = source.suffix.lower()
    if suffix in {".parquet", ".pq", ".geoparquet"}:
        return pd.read_parquet(source)
    if suffix in {".csv", ".txt"}:
        return pd.read_csv(source)
    if suffix in {".gpkg", ".shp", ".geojson"}:
        return gpd.read_file(source)
    raise ValueError(f"Formato metadata no soportado: {suffix}")


def _to_float(value: Any) -> float | None:
    try:
        if value is None or pd.isna(value):
            return None
        value = float(value)
        return value if math.isfinite(value) else None
    except (TypeError, ValueError):
        return None


def _normalise_metadata(metadata: pd.DataFrame | None) -> tuple[dict[str, dict[str, Any]], dict[str, str]]:
    if metadata is None:
        return {}, {}
    columns = list(metadata.columns)
    link_col = choose_column(columns, ("LINKNO", "linkno", "river_id", "comid"), required=True)
    mapping = {
        "dslinkno": choose_column(columns, ("DSLINKNO", "dslinkno")),
        "strahler": choose_column(columns, ("strahler_order", "strmOrder", "strmorder", "stream_order")),
        "area": choose_column(columns, ("areasqkm", "area_sqkm", "DSContArea", "dscontarea")),
        "us_area": choose_column(columns, ("USContArea", "uscontarea", "us_cont_area_km2")),
        "ds_area": choose_column(columns, ("DSContArea", "dscontarea", "ds_cont_area_km2")),
        "lat": choose_column(columns, ("latitude", "lat", "outlet_lat", "outlet_latitude")),
        "lon": choose_column(columns, ("longitude", "lon", "lng", "outlet_lon", "outlet_longitude")),
    }
    records: dict[str, dict[str, Any]] = {}
    for _, row in metadata.iterrows():
        if pd.isna(row[link_col]):
            continue
        linkno = normalise_linkno(row[link_col])
        if linkno is None:
            raise ValueError(f"LINKNO inválido en metadata: {row[link_col]!r}")
        records[linkno] = {
            key: row[col] if col and col in row.index else None
            for key, col in mapping.items()
        }
    return records, mapping


def load_nexus_downstream(path: str | None, layer: str | None = None) -> tuple[dict[str, str], dict[str, Any]]:
    """Derive LINKNO -> DSLINKNO from RFS nexus DSLINKNO/USLINKNOs.

    Each nexus row names the downstream link and a comma-separated list of
    immediately upstream links. The function inverts that relation into the
    one-downstream-edge-per-reach graph expected by DirectedRiverNetwork.
    """
    if not path:
        return {}, {"nexus_features": 0, "nexus_upstream_links_mapped": 0, "nexus_conflicts": []}
    nexus = gpd.read_file(path, layer=layer)
    if nexus.empty:
        raise RuntimeError("El archivo nexus está vacío")
    dsl_col = choose_column(list(nexus.columns), ("DSLINKNO", "dslinkno"), required=True)
    us_col = choose_column(list(nexus.columns), ("USLINKNOs", "uslinknos", "USLINKNOS", "upstream_links"), required=True)
    mapping: dict[str, str] = {}
    conflicts: list[dict[str, str]] = []
    for _, row in nexus.iterrows():
        downstream = normalise_linkno(row[dsl_col])
        if not downstream:
            continue
        raw_upstream = row[us_col]
        if raw_upstream is None:
            continue
        try:
            if pd.isna(raw_upstream):
                continue
        except (TypeError, ValueError):
            pass
        values = raw_upstream if isinstance(raw_upstream, (list, tuple, set)) else str(raw_upstream).split(",")
        for raw_upstream_id in values:
            upstream = normalise_linkno(raw_upstream_id)
            if upstream is None:
                continue
            existing = mapping.get(upstream)
            if existing and existing != downstream:
                conflicts.append({"LINKNO": upstream, "DSLINKNO_1": existing, "DSLINKNO_2": downstream})
            else:
                mapping[upstream] = downstream
    diagnostics = {
        "nexus_features": len(nexus),
        "nexus_upstream_links_mapped": len(mapping),
        "nexus_conflicts": conflicts,
    }
    if conflicts:
        raise RuntimeError(f"USLINKNOs asocia un mismo LINKNO a más de un DSLINKNO: {conflicts[:10]}")
    return mapping, diagnostics


def _geoglows_outlet(linkno: str, metadata_table_path: str | None) -> tuple[float, float] | None:
    """Optional fallback only; package lookup supplies an outlet, not topology."""
    try:
        import geoglows
        try:
            lat, lon = geoglows.streams.river_to_latlon(
                int(linkno), metadata_table_path=metadata_table_path
            )
        except TypeError:
            lat, lon = geoglows.streams.river_to_latlon(int(linkno))
        return float(lat), float(lon)
    except (ImportError, AttributeError, TypeError, ValueError, OSError, KeyError, IndexError) as exc:
        LOG.warning("river_to_latlon falló para %s: %s", linkno, exc)
        return None


def load_network(args: argparse.Namespace) -> tuple[DirectedRiverNetwork, gpd.GeoDataFrame, dict[str, Any], gpd.GeoDataFrame]:
    network_path = Path(args.streams_file)
    if not network_path.exists():
        raise FileNotFoundError(network_path)
    streams = gpd.read_file(network_path, layer=args.streams_layer)
    if streams.empty:
        raise RuntimeError("El archivo de streams no contiene segmentos")
    if streams.crs is None:
        raise RuntimeError("El archivo streams no declara CRS; no se asignará uno por suposición")
    streams = streams.to_crs(4326)
    columns = list(streams.columns)
    link_col = choose_column(columns, ("LINKNO", "linkno", "river_id", "comid"), required=True)
    dsl_col = choose_column(columns, ("DSLINKNO", "dslinkno"))
    strahler_col = choose_column(columns, ("strahler_order", "strmOrder", "strmorder", "stream_order"))
    area_col = choose_column(columns, ("areasqkm", "area_sqkm"))
    us_area_col = choose_column(columns, ("USContArea", "uscontarea", "us_cont_area_km2"))
    ds_area_col = choose_column(columns, ("DSContArea", "dscontarea", "ds_cont_area_km2"))
    lat_col = choose_column(columns, ("latitude", "lat", "outlet_lat", "outlet_latitude"))
    lon_col = choose_column(columns, ("longitude", "lon", "lng", "outlet_lon", "outlet_longitude"))

    metadata = read_metadata(args.metadata_file)
    meta, _ = _normalise_metadata(metadata)
    nexus_downstream, nexus_diagnostics = load_nexus_downstream(args.nexus_file, args.nexus_layer)
    reaches: list[Reach] = []
    missing_outlets: list[str] = []
    for _, row in streams.iterrows():
        raw_link = row[link_col]
        if pd.isna(raw_link):
            continue
        linkno = normalise_linkno(raw_link)
        if linkno is None:
            raise ValueError(f"LINKNO inválido en streams: {raw_link!r}")
        meta_row = meta.get(linkno, {})
        dsl_candidates = []
        if dsl_col and pd.notna(row[dsl_col]):
            dsl_candidates.append(("streams", row[dsl_col]))
        if meta_row.get("dslinkno") is not None and pd.notna(meta_row.get("dslinkno")):
            dsl_candidates.append(("metadata", meta_row.get("dslinkno")))
        if linkno in nexus_downstream:
            dsl_candidates.append(("nexus", nexus_downstream[linkno]))
        normalised_ds = {
            normalise_linkno(value)
            for _source, value in dsl_candidates
            if normalise_linkno(value) is not None
        }
        if len(normalised_ds) > 1:
            detail = ", ".join(f"{source}={value}" for source, value in dsl_candidates)
            raise RuntimeError(f"DSLINKNO contradictorio para LINKNO={linkno}: {detail}")
        dslinkno = next(iter(normalised_ds)) if normalised_ds else None
        strahler = row[strahler_col] if strahler_col and pd.notna(row[strahler_col]) else meta_row.get("strahler")
        area = row[area_col] if area_col and pd.notna(row[area_col]) else meta_row.get("area")
        us_area = row[us_area_col] if us_area_col and pd.notna(row[us_area_col]) else meta_row.get("us_area")
        ds_area = row[ds_area_col] if ds_area_col and pd.notna(row[ds_area_col]) else meta_row.get("ds_area")
        lat = row[lat_col] if lat_col and pd.notna(row[lat_col]) else meta_row.get("lat")
        lon = row[lon_col] if lon_col and pd.notna(row[lon_col]) else meta_row.get("lon")
        outlet_xy = None
        if lat is not None and lon is not None and pd.notna(lat) and pd.notna(lon):
            outlet_xy = (float(lon), float(lat))
        elif args.geoglows_outlet_fallback:
            fallback = _geoglows_outlet(linkno, args.geoglows_metadata_table_path)
            if fallback:
                fallback_lat, fallback_lon = fallback
                outlet_xy = (fallback_lon, fallback_lat)
        if outlet_xy is None:
            missing_outlets.append(linkno)
        reaches.append(
            Reach.create(
                linkno=linkno,
                dslinkno=dslinkno,
                geometry=row.geometry,
                outlet=outlet_xy,
                strahler_order=strahler,
                areasqkm=area,
                us_cont_area_km2=us_area,
                ds_cont_area_km2=ds_area,
            )
        )

    if len(reaches) > 1 and not any(reach.dslinkno for reach in reaches):
        raise RuntimeError(
            "No se cargó ningún DSLINKNO. Proporcione metadata con DSLINKNO o "
            "--nexus-file nexus_{vpu}.gpkg con DSLINKNO/USLINKNOs."
        )
    network = DirectedRiverNetwork(
        reaches,
        max_junction_gap_m=args.max_junction_gap_m,
        max_downstream_hops=args.max_downstream_hops,
    )
    outlet_rows = [
        {"river_id": reach.linkno, "geometry": reach.outlet}
        for reach in reaches
        if reach.outlet is not None
    ]
    outlets = gpd.GeoDataFrame(outlet_rows, geometry="geometry", crs=4326)
    if outlets.empty:
        raise RuntimeError("No se pudo cargar ningún outlet; revisar latitude/longitude o fallback geoglows")
    stream_gdf = gpd.GeoDataFrame(
        [{"river_id": reach.linkno, "geometry": reach.geometry} for reach in reaches],
        geometry="geometry",
        crs=4326,
    )
    diagnostics = {
        "stream_features": len(streams),
        "loaded_reaches": len(reaches),
        "outlets_loaded": len(outlets),
        "reaches_without_outlet": len(missing_outlets),
        "missing_outlet_linknos_sample": missing_outlets[:100],
        "dangling_downstream_edges": len(network.dangling_downstream_edges),
        "dangling_downstream_edges_sample": network.dangling_downstream_edges[:100],
        "topology_cycles": network.topology_cycles(),
        "max_junction_gap_m": args.max_junction_gap_m,
        **nexus_diagnostics,
    }
    return network, outlets, diagnostics, stream_gdf


def candidate_outlets_for_zone(
    outlets: gpd.GeoDataFrame,
    zone_geometry: Any,
    radius_km: float,
) -> list[str]:
    """Use a conservative WGS84 bounding box, then exact ellipsoidal distances."""
    representative = zone_geometry.representative_point()
    lat_pad = radius_km / 110.0 + 0.02
    cos_lat = max(0.2, abs(math.cos(math.radians(representative.y))))
    lon_pad = radius_km / (111.0 * cos_lat) + 0.02
    minx, miny, maxx, maxy = zone_geometry.bounds
    query_box = box(minx - lon_pad, miny - lat_pad, maxx + lon_pad, maxy + lat_pad)
    try:
        positions = outlets.sindex.query(query_box, predicate="intersects")
        subset = outlets.iloc[list(positions)]
    except (AttributeError, TypeError, ValueError, GEOSException):
        subset = outlets[outlets.geometry.intersects(query_box)]
    return subset["river_id"].astype(str).tolist()


def zone_crossing_linknos(streams: gpd.GeoDataFrame, zone_geometry: Any) -> list[str]:
    try:
        positions = streams.sindex.query(zone_geometry, predicate="intersects")
        subset = streams.iloc[list(positions)]
    except (AttributeError, TypeError, ValueError, GEOSException):
        subset = streams[streams.geometry.intersects(zone_geometry)]
    return subset["river_id"].astype(str).tolist()


def evaluate_zone(
    zone_row: Any,
    network: DirectedRiverNetwork,
    outlets: gpd.GeoDataFrame,
    streams: gpd.GeoDataFrame,
    *,
    radius_km: float,
    outlet_metadata_complete: bool = True,
) -> tuple[list[dict[str, Any]], dict[str, Any], list[dict[str, Any]]]:
    zone_code = str(zone_row.zone_code)
    zone_id = zone_row.zone_id
    zone_geometry = zone_row.geom
    candidate_ids = candidate_outlets_for_zone(outlets, zone_geometry, radius_km)
    crossing_ids = zone_crossing_linknos(streams, zone_geometry)
    rows: list[dict[str, Any]] = []
    route_features: list[dict[str, Any]] = []
    outlet_by_id = outlets.set_index("river_id").geometry

    for river_id in candidate_ids:
        outlet = outlet_by_id.get(river_id)
        if outlet is None:
            continue
        distance_km, outlet_inside = outlet_distance_to_zone_km(outlet, zone_geometry)
        if distance_km > radius_km:
            continue
        route = network.trace_downstream_to_zone(river_id, zone_geometry)
        decision = classify_pair(
            distance_km=distance_km,
            outlet_inside=outlet_inside,
            route=route,
            area_fraction_threshold_long_range=AREA_FRACTION_LONG_RANGE,
        )
        reach = network.reaches[river_id]
        row = {
            "zone_id": str(zone_id),
            "zone_code": zone_code,
            "river_id": river_id,
            "relation_type": decision["relation_type"],
            "base_relation_type": decision["base_relation_type"],
            "distance_km": round(distance_km, 2),
            "network_distance_km": (
                round(route.network_distance_km, 2)
                if route.found and route.network_distance_km is not None
                else None
            ),
            "contributing_area_fraction": (
                round(route.contributing_area_fraction, 6)
                if route.found and route.contributing_area_fraction is not None
                else None
            ),
            "candidate_area_km2": route.candidate_area_km2 if route.found else None,
            "zone_inlet_area_km2_conservative": route.inlet_area_conservative_km2 if route.found else None,
            "inlet_linkno": route.inlet_linkno,
            "strahler_order": reach.strahler_order,
            "confidence_proposed": decision["confidence_proposed"],
            "ambiguous": decision["ambiguous"],
            "requires_travel_time_validation": decision["requires_travel_time_validation"],
            "travel_time_h": None,
            "topology_proven": bool(route.found),
            "database_insert_eligible": decision["database_insert_eligible"],
            "outlet_inside": outlet_inside,
            "crossing_linknos_in_zone": ";".join(crossing_ids),
            "path_linknos": ";".join(route.path_linknos),
            "junction_gaps_m": ";".join(f"{v:.1f}" for v in route.junction_gaps_m),
            "area_fraction_method": AREA_FRACTION_METHOD if route.found else None,
            "reason": decision["reason"] + (f" Route: {' -> '.join(route.path_linknos)}." if route.found else f" Path failure: {route.reason}."),
            "next_action": decision["next_action"],
            "primary_candidate": False,
            "search_radius_km": radius_km,
            "network_distance_note": "Geodesic length along directed centreline; candidate reach length excluded because origin is its outlet.",
        }
        rows.append(row)
        if route.found and route.path_geometries:
            route_features.append(
                {
                    "zone_id": str(zone_id),
                    "zone_code": zone_code,
                    "river_id": river_id,
                    "relation_type": decision["relation_type"],
                    "base_relation_type": decision["base_relation_type"],
                    "path_linknos": row["path_linknos"],
                    "geometry": MultiLineString(
                        [list(line.coords) for line in route.path_geometries if line and len(line.coords) >= 2]
                    ) if any(line and len(line.coords) >= 2 for line in route.path_geometries) else None,
                }
            )

    proven = [r for r in rows if r["topology_proven"]]
    if not rows and outlet_metadata_complete:
        summary_status = "no_geoglows"
        summary_reason = (
            f"No outlet metadata point within {radius_km:.1f} km. This is a negative result "
            "only for the loaded network version/domain and tested radius; it is not proof "
            "that no local river or station exists."
        )
    elif not rows and not outlet_metadata_complete:
        summary_status = "incomplete_outlet_metadata"
        summary_reason = (
            f"No outlet candidate could be selected within {radius_km:.1f} km, but some reaches "
            "lack outlet coordinates; no_geoglows cannot be confirmed."
        )
    elif proven:
        summary_status = "mapping_candidates_found"
        summary_reason = f"{len(proven)} topologically proven pair(s); see candidate-level evidence."
    elif any(r["relation_type"] == "pending_review" for r in rows):
        summary_status = "pending_review"
        summary_reason = "At least one outlet is near or has incomplete topology/geometry; connectivity is unresolved."
    elif not outlet_metadata_complete:
        summary_status = "incomplete_outlet_metadata"
        summary_reason = "No eligible route was found among known outlets, but missing outlet coordinates prevent a negative conclusion."
    else:
        summary_status = "no_geoglows"
        summary_reason = "Outlets were found in the search radius, but no directed LINKNO→DSLINKNO route reaches a zone-crossing centreline."

    summary = {
        "zone_id": str(zone_id),
        "zone_code": zone_code,
        "search_radius_km": radius_km,
        "outlets_within_radius": len(rows),
        "topologically_proven_pairs": len(proven),
        "stream_segments_intersecting_zone": len(crossing_ids),
        "crossing_linknos": ";".join(crossing_ids),
        "decision_status": summary_status,
        "reason": summary_reason,
    }
    if not rows:
        unresolved_relation = "no_geoglows" if outlet_metadata_complete else "pending_review"
        rows.append(
            {
                "zone_id": str(zone_id),
                "zone_code": zone_code,
                "river_id": None,
                "relation_type": unresolved_relation,
                "base_relation_type": None,
                "distance_km": None,
                "network_distance_km": None,
                "contributing_area_fraction": None,
                "candidate_area_km2": None,
                "zone_inlet_area_km2_conservative": None,
                "inlet_linkno": None,
                "strahler_order": None,
                "confidence_proposed": "low",
                "ambiguous": not outlet_metadata_complete,
                "requires_travel_time_validation": False,
                "travel_time_h": None,
                "topology_proven": False,
                "database_insert_eligible": False,
                "outlet_inside": False,
                "crossing_linknos_in_zone": ";".join(crossing_ids),
                "path_linknos": "",
                "junction_gaps_m": "",
                "area_fraction_method": None,
                "reason": summary_reason,
                "next_action": "Completar outlets/VPU y volver a ejecutar; solicitar estación hidrológica local si no hay correspondencia.",
                "primary_candidate": False,
                "search_radius_km": radius_km,
                "network_distance_note": "No calculable: no se identificó outlet candidato dentro del radio.",
            }
        )
    return rows, summary, route_features


def write_outputs(
    out_dir: Path,
    rows: list[dict[str, Any]],
    summaries: list[dict[str, Any]],
    route_features: list[dict[str, Any]],
    outlet_features: list[dict[str, Any]],
    run_manifest: dict[str, Any],
) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    candidates = pd.DataFrame(rows)
    if not candidates.empty:
        candidates.to_csv(out_dir / "zone_reach_candidates.csv", index=False, encoding="utf-8-sig")
    pd.DataFrame(summaries).to_csv(out_dir / "zone_summary.csv", index=False, encoding="utf-8-sig")
    # Candidate point GeoJSON; it is deliberately not represented as a route.
    if outlet_features:
        gpd.GeoDataFrame(outlet_features, geometry="geometry", crs=4326).to_file(
            out_dir / "zone_reach_candidates.geojson", driver="GeoJSON"
        )
    if route_features:
        route_df = gpd.GeoDataFrame(
            [item for item in route_features if item.get("geometry") is not None],
            geometry="geometry",
            crs=4326,
        )
        if not route_df.empty:
            route_df.to_file(out_dir / "zone_reach_routes.geojson", driver="GeoJSON")
    (out_dir / "run_manifest.json").write_text(
        json.dumps(run_manifest, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )


def insert_pending_rows(engine, rows: list[dict[str, Any]], args: argparse.Namespace) -> dict[str, int]:
    """Insert explicit candidates with the real uniqueness constraint."""
    table = qualified_table(args.mapping_schema, args.mapping_table)
    inserted = 0
    skipped = 0
    insert_sql = text(
        f"INSERT INTO {table} (mapping_id, zone_id, river_id, relation_type, distance_km, "
        "network_distance_km, travel_time_h, contributing_area_fraction, strahler_order, "
        "confidence, validation_status, validated_by, validated_at, activation_allowed, "
        "source_network_version, notes) "
        "VALUES (:mapping_id, :zone_id, :river_id, :relation_type, :distance_km, "
        ":network_distance_km, NULL, :contributing_area_fraction, :strahler_order, "
        "'low', 'pending', NULL, NULL, FALSE, :source_network_version, :notes) "
        "ON CONFLICT (zone_id, river_id, relation_type) DO NOTHING"
    )
    with engine.begin() as connection:
        for row in rows:
            record = safe_database_record(row, source_network_version=args.network_version)
            if record is None:
                skipped += 1
                continue
            record["zone_id"] = uuid.UUID(record["zone_id"])
            record["mapping_id"] = uuid.uuid4()
            result = connection.execute(insert_sql, record)
            if result.rowcount == 1:
                inserted += 1
            else:
                skipped += 1
    return {"inserted": inserted, "skipped": skipped}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db-url", default=os.getenv("DATABASE_URL"), help="SQLAlchemy PostgreSQL URL; default DATABASE_URL")
    parser.add_argument("--zones-schema", default="public")
    parser.add_argument("--zones-table", default="zones")
    parser.add_argument("--zone-id-column", default="id")
    parser.add_argument("--zone-code-column", default="code")
    parser.add_argument("--zone-geom-column", default="geom")
    parser.add_argument("--zone-codes", nargs="+", default=DEFAULT_ZONE_CODES)
    parser.add_argument("--streams-file", required=True, help="GEOGLOWS streams_{vpu}.gpkg with line geometry and LINKNO/DSLINKNO")
    parser.add_argument("--streams-layer", default=None, help="GPKG layer; if omitted, GeoPandas uses default layer")
    parser.add_argument("--metadata-file", default=None, help="Optional GEOGLOWS metadata parquet/csv with outlet lat/lon and area/order")
    parser.add_argument("--nexus-file", default=None, help="Optional RFS nexus_{vpu}.gpkg; derives LINKNO->DSLINKNO from USLINKNOs")
    parser.add_argument("--nexus-layer", default=None, help="GPKG layer for nexus file")
    parser.add_argument("--geoglows-outlet-fallback", action="store_true", help="Call geoglows.streams.river_to_latlon for missing outlet coordinates; may be slow")
    parser.add_argument("--geoglows-metadata-table-path", default=None)
    parser.add_argument("--default-radius-km", type=float, default=5.0)
    parser.add_argument("--max-junction-gap-m", type=float, default=25.0)
    parser.add_argument("--max-downstream-hops", type=int, default=10000)
    parser.add_argument("--network-version", required=True, help="Immutable source label, e.g. GEOGLOWS_RFSv2_<download-date>_<VPU>")
    parser.add_argument("--out-dir", default="output/reach_mapping")
    parser.add_argument("--mapping-schema", default="public")
    parser.add_argument("--mapping-table", default="zone_reach_mapping")
    parser.add_argument("--insert", action="store_true", help="Insert proven pairs as pending/low/disabled; default is evidence-only")
    parser.add_argument("--log-level", default="INFO")
    args = parser.parse_args()
    if not args.db_url:
        parser.error("Defina --db-url o DATABASE_URL")
    if args.default_radius_km <= 0:
        parser.error("--default-radius-km debe ser positivo")
    return args


def main() -> int:
    args = parse_args()
    logging.basicConfig(
        level=getattr(logging, args.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    engine = create_engine(args.db_url, pool_pre_ping=True, future=True)
    LOG.info("Leyendo polígonos PostGIS...")
    zones = load_zone_geometries(engine, args)
    LOG.info("Cargando red GEOGLOWS...")
    network, outlets, diagnostics, streams = load_network(args)

    all_rows: list[dict[str, Any]] = []
    all_summaries: list[dict[str, Any]] = []
    all_routes: list[dict[str, Any]] = []
    point_features: list[dict[str, Any]] = []
    for zone in zones.itertuples():
        radius = DEFAULT_RADIUS_OVERRIDES_KM.get(str(zone.zone_code), args.default_radius_km)
        rows, summary, route_features = evaluate_zone(
            zone,
            network,
            outlets,
            streams,
            radius_km=radius,
            outlet_metadata_complete=(diagnostics["reaches_without_outlet"] == 0),
        )
        all_rows.extend(rows)
        all_summaries.append(summary)
        all_routes.extend(route_features)
        LOG.info(
            "%s: status=%s, radius=%.1f km, candidates=%d, topological=%d",
            zone.zone_code,
            summary["decision_status"],
            radius,
            summary["outlets_within_radius"],
            summary["topologically_proven_pairs"],
        )

    all_rows = mark_primary_and_conflicts(all_rows)
    all_rows = apply_shared_relation(all_rows)
    # Synchronise map layers with final shared/conflict classification.
    final_by_pair = {
        (str(row["zone_code"]), str(row["river_id"])): row
        for row in all_rows
        if row.get("river_id")
    }
    for feature in all_routes:
        final = final_by_pair.get((str(feature["zone_code"]), str(feature["river_id"])))
        if final:
            feature["relation_type"] = final["relation_type"]
            feature["base_relation_type"] = final["base_relation_type"]
    outlet_by_id = outlets.set_index("river_id").geometry
    for row in all_rows:
        river_id = row.get("river_id")
        if river_id and str(river_id) in outlet_by_id.index:
            point_features.append({**row, "geometry": outlet_by_id.loc[str(river_id)]})
    manifest = {
        "network_version": args.network_version,
        "generated_at_utc": pd.Timestamp.now(tz="UTC").isoformat(),
        "zone_codes": args.zone_codes,
        "zone_table": f"{args.zones_schema}.{args.zones_table}",
        "streams_file": str(Path(args.streams_file).resolve()),
        "metadata_file": str(Path(args.metadata_file).resolve()) if args.metadata_file else None,
        "nexus_file": str(Path(args.nexus_file).resolve()) if args.nexus_file else None,
        "default_radius_km": args.default_radius_km,
        "radius_overrides_km": DEFAULT_RADIUS_OVERRIDES_KM,
        "long_range_area_fraction_threshold": AREA_FRACTION_LONG_RANGE,
        "travel_time_h_policy": "always NULL; requires INAMHI hydrographs or calibrated routing model",
        "database_insert_requested": bool(args.insert),
        "database_insert_policy": "only proven pairs; confidence=low; validation_status=pending; activation_allowed=false",
        "diagnostics": diagnostics,
        "zone_summaries": all_summaries,
        "limitations": [
            "GEOGLOWS centreline is a global hydrofabric and is not a surveyed local channel or hydraulic-structure inventory.",
            "Network distance is measured along supplied centreline geometry in DSLINKNO direction; missing downstream links or geometry gaps invalidate a route.",
            "Area fraction denominator uses the downstream-outlet area of the first crossing reach as a conservative upper-bound proxy; it is not exact at the polygon boundary crossing.",
            "No travel time is estimated.",
        ],
    }
    out_dir = Path(args.out_dir)
    write_outputs(out_dir, all_rows, all_summaries, all_routes, point_features, manifest)

    insert_stats = {"inserted": 0, "skipped": 0}
    if args.insert:
        insert_stats = insert_pending_rows(engine, all_rows, args)
        manifest["database_insert_result"] = insert_stats
        (out_dir / "run_manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
        )

    LOG.info("Evidencia escrita en %s", out_dir.resolve())
    LOG.info("Insert DB: %s", insert_stats)
    LOG.info("Ningún registro fue aprobado ni habilitado para activación")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
