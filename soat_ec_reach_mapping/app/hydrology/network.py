"""Directed GEOGLOWS reach-network traversal and geometric evidence.

The graph follows LINKNO -> DSLINKNO (downstream). Geometry is only used to
measure along-channel distance and to test whether a directed route reaches a
zone. Euclidean outlet distance is never substituted for network distance.
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from math import isfinite
from typing import Any
from uuid import UUID

from pyproj import CRS, Geod, Transformer
from shapely.geometry import (
    GeometryCollection,
    LineString,
    MultiLineString,
    Point,
)
from shapely.ops import linemerge, nearest_points, substring, transform

WGS84 = CRS.from_epsg(4326)
GEOD = Geod(ellps="WGS84")


def normalise_linkno(value: Any) -> str | None:
    """Normalise integer-like LINKNO/DSLINKNO values without inventing IDs."""
    if value is None or isinstance(value, bool):
        return None
    try:
        number = Decimal(str(value).strip())
    except (InvalidOperation, TypeError, ValueError):
        return None
    if not number.is_finite() or number != number.to_integral_value():
        return None
    number = int(number)
    if number <= 0:
        return None
    return str(number)


def normalise_strahler_order(value: Any) -> int | None:
    """Return an integer Strahler order without truncating source metadata."""
    if value is None or isinstance(value, bool):
        return None
    try:
        number = Decimal(str(value).strip())
    except (InvalidOperation, TypeError, ValueError):
        return None
    if not number.is_finite() or number != number.to_integral_value():
        return None
    number = int(number)
    if not 0 <= number <= 32767:
        return None
    return number


def normalise_zone_id(value: Any) -> str | None:
    """Return a canonical UUID for the SOAT zones primary key."""
    if value is None or isinstance(value, bool):
        return None
    try:
        return str(UUID(str(value).strip()))
    except (ValueError, TypeError, AttributeError):
        return None


def _as_point(value: Any) -> Point | None:
    if value is None:
        return None
    if isinstance(value, Point):
        return value
    if isinstance(value, (tuple, list)) and len(value) >= 2:
        return Point(float(value[0]), float(value[1]))
    return None


def geodesic_distance_m(a: Point, b: Point) -> float:
    """WGS84 geodesic point distance in metres."""
    _, _, distance = GEOD.inv(a.x, a.y, b.x, b.y)
    return abs(float(distance))


def geodesic_length_m(geometry: Any) -> float:
    """Length along WGS84 line geometry in metres, not planar degrees."""
    if geometry is None or geometry.is_empty:
        return 0.0
    if geometry.geom_type in {"LineString", "LinearRing"}:
        return abs(float(GEOD.geometry_length(geometry)))
    if geometry.geom_type == "MultiLineString":
        return sum(geodesic_length_m(part) for part in geometry.geoms)
    if geometry.geom_type == "GeometryCollection":
        return sum(geodesic_length_m(g) for g in geometry.geoms)
    return 0.0


def local_aeqd_transformers(zone_geometry: Any) -> tuple[Transformer, Transformer]:
    """Create a local metric projection for linear referencing near a zone."""
    if zone_geometry is None or zone_geometry.is_empty:
        raise ValueError("La geometría de zona está vacía")
    centroid = zone_geometry.representative_point()
    local = CRS.from_proj4(
        f"+proj=aeqd +lat_0={centroid.y:.10f} +lon_0={centroid.x:.10f} "
        "+datum=WGS84 +units=m +no_defs"
    )
    forward = Transformer.from_crs(WGS84, local, always_xy=True)
    inverse = Transformer.from_crs(local, WGS84, always_xy=True)
    return forward, inverse


def outlet_distance_to_zone_km(outlet: Point, zone_geometry: Any) -> tuple[float, bool]:
    """Return outlet-to-polygon-boundary distance (km) and inside flag.

    Distances are refined with the WGS84 ellipsoid. Points covered by the
    polygon (including its boundary) receive exactly 0 km.
    """
    if outlet is None or outlet.is_empty:
        raise ValueError("Outlet sin coordenadas")
    forward, inverse = local_aeqd_transformers(zone_geometry)
    zone_m = transform(forward.transform, zone_geometry)
    outlet_m = transform(forward.transform, outlet)
    inside = bool(zone_m.covers(outlet_m))
    if inside:
        return 0.0, True
    nearest_outlet_m, nearest_boundary_m = nearest_points(outlet_m, zone_m.boundary)
    nearest_outlet = transform(inverse.transform, nearest_outlet_m)
    nearest_boundary = transform(inverse.transform, nearest_boundary_m)
    return geodesic_distance_m(nearest_outlet, nearest_boundary) / 1000.0, False


def _line_parts(geometry: Any) -> list[LineString]:
    if geometry is None or geometry.is_empty:
        return []
    if isinstance(geometry, LineString):
        return [geometry]
    if isinstance(geometry, MultiLineString):
        merged = linemerge(geometry)
        if isinstance(merged, LineString):
            return [merged]
        if isinstance(merged, MultiLineString):
            return list(merged.geoms)
    if isinstance(geometry, GeometryCollection):
        parts: list[LineString] = []
        for item in geometry.geoms:
            parts.extend(_line_parts(item))
        return parts
    return []


def _first_intersection_point_on_line(
    line_metric: LineString, polygon_metric: Any
) -> tuple[Point, float] | None:
    """First line/polygon intersection in line coordinate order (metres)."""
    if not line_metric.intersects(polygon_metric):
        return None
    intersection = line_metric.intersection(polygon_metric)
    candidates: list[Point] = []

    def collect(geom: Any) -> None:
        if geom is None or geom.is_empty:
            return
        if isinstance(geom, Point):
            candidates.append(geom)
        elif isinstance(geom, (LineString, MultiLineString)):
            if isinstance(geom, LineString):
                coords = list(geom.coords)
                if coords:
                    candidates.append(Point(coords[0]))
                    candidates.append(Point(coords[-1]))
            else:
                for part in geom.geoms:
                    collect(part)
        elif hasattr(geom, "geoms"):
            for part in geom.geoms:
                collect(part)

    collect(intersection)
    if not candidates:
        return None
    projected = [(line_metric.project(point), point) for point in candidates]
    measure, point = min(projected, key=lambda item: item[0])
    return point, float(measure)


def _orient_next_reach(
    geometry: Any,
    junction: Point,
    declared_outlet: Point | None,
    max_junction_gap_m: float,
) -> tuple[LineString | None, float, str | None]:
    """Orient a downstream reach from its upstream junction to its outlet.

    DSLINKNO determines the topological direction. The previous reach outlet
    identifies the upstream endpoint; the current reach outlet (when supplied)
    is an independent orientation check. A gap larger than the configured QA
    tolerance invalidates the route; the gap is never added as river distance.
    """
    parts = _line_parts(geometry)
    if not parts:
        return None, float("inf"), "geometry_missing_or_not_linear"

    options: list[tuple[float, LineString, bool]] = []
    for part in parts:
        first = Point(part.coords[0])
        last = Point(part.coords[-1])
        d_first = geodesic_distance_m(junction, first)
        d_last = geodesic_distance_m(junction, last)
        reverse = d_last < d_first
        oriented = LineString(list(part.coords)[::-1]) if reverse else part
        gap = min(d_first, d_last)
        options.append((gap, oriented, reverse))
    gap, oriented, _ = min(options, key=lambda item: item[0])
    if gap > max_junction_gap_m:
        return None, gap, "junction_gap_exceeds_tolerance"

    if declared_outlet is not None:
        end = Point(oriented.coords[-1])
        start = Point(oriented.coords[0])
        d_end = geodesic_distance_m(end, declared_outlet)
        d_start = geodesic_distance_m(start, declared_outlet)
        # The declared outlet must be closer to the downstream endpoint. The
        # tolerance allows small cartographic offsets but not reversed flow.
        if d_start + 1.0 < d_end:
            return None, gap, "declared_outlet_conflicts_with_DSLINKNO_direction"
        if d_end > max_junction_gap_m:
            return None, gap, "declared_outlet_not_on_downstream_endpoint"

    return oriented, gap, None


@dataclass(frozen=True)
class Reach:
    linkno: str
    dslinkno: str | None
    geometry: Any
    outlet: Point | None
    strahler_order: int | None = None
    areasqkm: float | None = None
    us_cont_area_km2: float | None = None
    ds_cont_area_km2: float | None = None

    @classmethod
    def create(
        cls,
        linkno: Any,
        dslinkno: Any,
        geometry: Any,
        outlet: Any,
        strahler_order: Any = None,
        areasqkm: Any = None,
        us_cont_area_km2: Any = None,
        ds_cont_area_km2: Any = None,
    ) -> Reach:
        def numeric(value: Any) -> float | None:
            if value is None or isinstance(value, bool):
                return None
            try:
                number = float(value)
            except (TypeError, ValueError, OverflowError):
                return None
            return number if isfinite(number) and number >= 0 else None

        return cls(
            linkno=normalise_linkno(linkno) or "",
            dslinkno=normalise_linkno(dslinkno),
            geometry=geometry,
            outlet=_as_point(outlet),
            strahler_order=normalise_strahler_order(strahler_order),
            areasqkm=numeric(areasqkm),
            us_cont_area_km2=numeric(us_cont_area_km2),
            ds_cont_area_km2=numeric(ds_cont_area_km2),
        )

    @property
    def outlet_area_km2(self) -> float | None:
        """Accumulated area at a reach outlet; DSContArea has precedence."""
        return self.ds_cont_area_km2 if self.ds_cont_area_km2 is not None else self.areasqkm


@dataclass
class RouteTrace:
    found: bool
    base_relation_type: str | None = None
    network_distance_km: float | None = None
    inlet_linkno: str | None = None
    candidate_area_km2: float | None = None
    inlet_area_conservative_km2: float | None = None
    contributing_area_fraction: float | None = None
    path_linknos: list[str] = field(default_factory=list)
    path_geometries: list[LineString] = field(default_factory=list)
    reason: str = ""
    junction_gaps_m: list[float] = field(default_factory=list)


class DirectedRiverNetwork:
    """A directed reach graph derived from LINKNO and DSLINKNO.

    A reach has at most one immediate downstream link. Multiple reaches may
    point to the same DSLINKNO, preserving tributary confluences in the reverse
    adjacency. Strahler order is carried as metadata and is never a filter.
    """

    def __init__(
        self,
        reaches: Iterable[Reach],
        *,
        max_junction_gap_m: float = 25.0,
        max_downstream_hops: int = 10000,
    ) -> None:
        self.reaches: dict[str, Reach] = {}
        for reach in reaches:
            if not reach.linkno:
                raise ValueError("Reach sin LINKNO válido")
            if reach.linkno in self.reaches:
                raise ValueError(f"LINKNO duplicado: {reach.linkno}")
            self.reaches[reach.linkno] = reach
        self.max_junction_gap_m = float(max_junction_gap_m)
        self.max_downstream_hops = int(max_downstream_hops)
        self.upstream: dict[str, list[str]] = {key: [] for key in self.reaches}
        self.dangling_downstream_edges: list[tuple[str, str]] = []
        for linkno, reach in self.reaches.items():
            downstream = reach.dslinkno
            if downstream is None:
                continue
            if downstream not in self.reaches:
                self.dangling_downstream_edges.append((linkno, downstream))
                continue
            self.upstream[downstream].append(linkno)

    def upstream_ancestors(self, linkno: Any, *, include_self: bool = True) -> set[str]:
        """Return all upstream ancestors by reverse DSLINKNO traversal."""
        start = normalise_linkno(linkno)
        if start is None or start not in self.reaches:
            return set()
        found: set[str] = {start} if include_self else set()
        queue = [start]
        while queue:
            current = queue.pop(0)
            for upstream_id in self.upstream.get(current, []):
                if upstream_id not in found:
                    found.add(upstream_id)
                    queue.append(upstream_id)
        return found

    def topology_cycles(self) -> list[list[str]]:
        """Detect cycles in the downstream graph (one outgoing edge per node)."""
        state: dict[str, int] = {}
        cycles: list[list[str]] = []
        for start in self.reaches:
            if state.get(start, 0) != 0:
                continue
            path: list[str] = []
            positions: dict[str, int] = {}
            current: str | None = start
            while current is not None and current in self.reaches and state.get(current, 0) == 0:
                if current in positions:
                    cycles.append(path[positions[current] :] + [current])
                    break
                positions[current] = len(path)
                path.append(current)
                current = self.reaches[current].dslinkno
            for node in path:
                state[node] = 2
        return cycles

    def trace_downstream_to_zone(
        self,
        candidate_linkno: Any,
        zone_geometry: Any,
    ) -> RouteTrace:
        """Trace from candidate outlet downstream to first zone entry.

        The candidate reach itself is not added to distance: its outlet is the
        starting control point. The next reach is followed in DSLINKNO direction.
        For an outlet already covered by the zone, a direct inside association is
        returned only when that reach centreline also intersects the polygon.
        """
        candidate_id = normalise_linkno(candidate_linkno)
        if candidate_id is None or candidate_id not in self.reaches:
            return RouteTrace(False, reason="candidate_LINKNO_not_in_network")
        candidate = self.reaches[candidate_id]
        if candidate.outlet is None:
            return RouteTrace(False, reason="candidate_outlet_coordinates_missing")

        forward, inverse = local_aeqd_transformers(zone_geometry)
        zone_metric = transform(forward.transform, zone_geometry)
        candidate_outlet_metric = transform(forward.transform, candidate.outlet)
        outlet_inside = bool(zone_metric.covers(candidate_outlet_metric))
        candidate_geom_metric = transform(forward.transform, candidate.geometry) if candidate.geometry else None
        candidate_intersects = bool(
            candidate_geom_metric is not None
            and not candidate_geom_metric.is_empty
            and candidate_geom_metric.intersects(zone_metric)
        )

        if outlet_inside:
            if candidate_intersects:
                area = candidate.outlet_area_km2
                return RouteTrace(
                    found=True,
                    base_relation_type="inside",
                    network_distance_km=0.0,
                    inlet_linkno=candidate_id,
                    candidate_area_km2=area,
                    # For an inside reach, outlet area is not necessarily the
                    # area at the first polygon-entry point on the same reach.
                    # Do not manufacture a 1.0 fraction from identical IDs.
                    inlet_area_conservative_km2=None,
                    contributing_area_fraction=None,
                    path_linknos=[candidate_id],
                    path_geometries=_line_parts(candidate.geometry),
                    reason="outlet_inside_and_centreline_intersects_zone; inlet area at boundary crossing unavailable",
                )
            return RouteTrace(
                False,
                reason="outlet_inside_but_candidate_centreline_does_not_intersect_zone",
            )

        accumulated_m = 0.0
        current_id = candidate.dslinkno
        previous_outlet = candidate.outlet
        seen = {candidate_id}
        path_ids: list[str] = []
        path_geometries: list[LineString] = []
        junction_gaps: list[float] = []

        for _ in range(self.max_downstream_hops):
            if current_id is None:
                return RouteTrace(
                    False,
                    reason="downstream_chain_terminates_before_zone",
                    path_linknos=path_ids,
                    path_geometries=path_geometries,
                    junction_gaps_m=junction_gaps,
                )
            if current_id in seen:
                return RouteTrace(
                    False,
                    reason="cycle_detected_in_downstream_chain",
                    path_linknos=path_ids,
                    path_geometries=path_geometries,
                    junction_gaps_m=junction_gaps,
                )
            seen.add(current_id)
            reach = self.reaches.get(current_id)
            if reach is None:
                return RouteTrace(
                    False,
                    reason=f"DSLINKNO_target_missing:{current_id}",
                    path_linknos=path_ids,
                    path_geometries=path_geometries,
                    junction_gaps_m=junction_gaps,
                )

            line, gap_m, orientation_error = _orient_next_reach(
                reach.geometry,
                previous_outlet,
                reach.outlet,
                self.max_junction_gap_m,
            )
            junction_gaps.append(gap_m)
            if orientation_error or line is None:
                return RouteTrace(
                    False,
                    reason=orientation_error or "cannot_orient_downstream_reach",
                    path_linknos=path_ids,
                    path_geometries=path_geometries,
                    junction_gaps_m=junction_gaps,
                )

            line_metric = transform(forward.transform, line)
            crossing = _first_intersection_point_on_line(line_metric, zone_metric)
            path_ids.append(current_id)
            if crossing is not None:
                _crossing_point_metric, partial_m = crossing
                partial_metric = substring(line_metric, 0.0, partial_m)
                partial_wgs84 = (
                    transform(inverse.transform, partial_metric)
                    if partial_m > 0
                    else LineString([line.coords[0], line.coords[0]])
                )
                partial_length_m = geodesic_length_m(partial_wgs84)
                accumulated_m += partial_length_m
                path_geometries.append(partial_wgs84 if partial_m > 0 else LineString([line.coords[0], line.coords[0]]))

                candidate_area = candidate.outlet_area_km2
                # DSContArea/areasqkm at the outlet of the first intersecting
                # reach is a conservative upper bound for area at an interior
                # entry point; no false precision is created by linear interpolation.
                inlet_area = reach.outlet_area_km2
                fraction: float | None = None
                if candidate_area is not None and inlet_area is not None and inlet_area > 0:
                    raw_fraction = candidate_area / inlet_area
                    if raw_fraction <= 1.000001:
                        fraction = min(raw_fraction, 1.0)
                return RouteTrace(
                    found=True,
                    base_relation_type="upstream",
                    network_distance_km=accumulated_m / 1000.0,
                    inlet_linkno=current_id,
                    candidate_area_km2=candidate_area,
                    inlet_area_conservative_km2=inlet_area,
                    contributing_area_fraction=fraction,
                    path_linknos=path_ids,
                    path_geometries=path_geometries,
                    reason="directed_DSLINKNO_path_reaches_zone_centreline",
                    junction_gaps_m=junction_gaps,
                )

            full_length = geodesic_length_m(line)
            accumulated_m += full_length
            path_geometries.append(line)
            previous_outlet = reach.outlet or Point(line.coords[-1])
            current_id = reach.dslinkno

        return RouteTrace(
            False,
            reason="max_downstream_hops_exceeded",
            path_linknos=path_ids,
            path_geometries=path_geometries,
            junction_gaps_m=junction_gaps,
        )


INSERTABLE_RELATIONS = {"inside", "upstream", "shared"}


def is_insertable_candidate(row: dict[str, Any]) -> bool:
    """Return whether a row has explicit, fail-closed persistence eligibility."""
    return bool(
        row.get("topology_proven") is True
        and row.get("database_insert_eligible") is True
        and row.get("relation_type") in INSERTABLE_RELATIONS
    )


def _classify_pair(
    *,
    distance_km: float,
    outlet_inside: bool,
    route: RouteTrace,
    area_fraction_threshold_long_range: float = 0.05,
) -> dict[str, Any]:
    """Apply SOAT-EC's proposed classification rules to one zone/reach pair."""
    distance = round(float(distance_km), 2)
    if route.found and route.base_relation_type == "inside" and outlet_inside:
        return {
            "relation_type": "inside",
            "base_relation_type": "inside",
            "confidence_proposed": "high",
            "ambiguous": False,
            "requires_travel_time_validation": False,
            "reason": "Outlet inside polygon and its reach centreline intersects the zone.",
            "next_action": "Verificar la geometría local y documentar el tramo; revisión humana antes de aprobar.",
        }

    if route.found and route.base_relation_type == "upstream":
        fraction = route.contributing_area_fraction
        if distance > 5.0 and (
            fraction is None or fraction < area_fraction_threshold_long_range
        ):
            return {
                "relation_type": "no_geoglows",
                "base_relation_type": "upstream",
                "confidence_proposed": "low",
                "ambiguous": True,
                "requires_travel_time_validation": False,
                "reason": (
                    "Existe ruta topológica, pero outlet >5 km y la fracción aportante "
                    f"no demuestra el umbral de {area_fraction_threshold_long_range:.0%}."
                ),
                "next_action": "Conservar como candidato descartado; revisar área de cuenca y criterio con hidrólogo.",
            }
        return {
            "relation_type": "upstream",
            "base_relation_type": "upstream",
            "confidence_proposed": "medium",
            "ambiguous": True,
            "requires_travel_time_validation": True,
            "reason": "Ruta aguas abajo demostrada; la propagación temporal requiere validación observada/calibrada.",
            "next_action": "Validar estación/serie, estimar tiempo de viaje con hidrogramas y revisión INAMHI/SNGR.",
        }

    incomplete_route_prefixes = (
        "DSLINKNO_target_missing",
        "junction_gap_exceeds_tolerance",
        "declared_outlet_conflicts_with_DSLINKNO_direction",
        "declared_outlet_not_on_downstream_endpoint",
        "geometry_missing_or_not_linear",
        "max_downstream_hops_exceeded",
        "cycle_detected_in_downstream_chain",
        "candidate_outlet_coordinates_missing",
    )
    if distance < 2.0 or route.reason.startswith(incomplete_route_prefixes):
        detail = (
            f"Outlet próximo ({distance:.2f} km), pero no se demuestra ruta dirigida hacia la zona."
            if distance < 2.0
            else f"La evaluación topológica es incompleta ({route.reason}); no se declara ausencia de conexión."
        )
        return {
            "relation_type": "pending_review",
            "base_relation_type": None,
            "confidence_proposed": "low",
            "ambiguous": True,
            "requires_travel_time_validation": False,
            "reason": detail,
            "next_action": "Completar geometría/VPU y resolver el enlace; no asignar por proximidad ni cerrar no_geoglows.",
        }

    return {
        "relation_type": "no_geoglows",
        "base_relation_type": None,
        "confidence_proposed": "low",
        "ambiguous": False,
        "requires_travel_time_validation": False,
        "reason": "No se demuestra conectividad topológica; distancia geométrica no es evidencia suficiente.",
        "next_action": "Buscar estación INAMHI/fuente local o ampliar la red GIS si el dominio VPU está incompleto.",
    }


def classify_pair(
    *,
    distance_km: float,
    outlet_inside: bool,
    route: RouteTrace,
    area_fraction_threshold_long_range: float = 0.05,
) -> dict[str, Any]:
    """Classify a pair and explicitly mark whether it is persistible evidence."""
    decision = _classify_pair(
        distance_km=distance_km,
        outlet_inside=outlet_inside,
        route=route,
        area_fraction_threshold_long_range=area_fraction_threshold_long_range,
    )
    decision["database_insert_eligible"] = bool(
        route.found and decision["relation_type"] in {"inside", "upstream"}
    )
    return decision


def apply_shared_relation(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Mark repeated topologically proven river IDs as shared across zones.

    `base_relation_type` is retained because a shared mapping may still require
    travel-time validation when its underlying relation is upstream.
    """
    zones_by_river: dict[str, set[str]] = {}
    for row in rows:
        if is_insertable_candidate(row) and row.get("river_id") and row.get("zone_code"):
            zones_by_river.setdefault(str(row["river_id"]), set()).add(str(row["zone_code"]))
    for row in rows:
        river_id = str(row.get("river_id") or "")
        if is_insertable_candidate(row) and len(zones_by_river.get(river_id, set())) > 1:
            row["base_relation_type"] = row.get("base_relation_type") or row.get("relation_type")
            row["relation_type"] = "shared"
            row["database_insert_eligible"] = True
            row["reason"] = (row.get("reason", "") + " Same river reach is topologically associated with multiple zones.").strip()
            row["requires_travel_time_validation"] = row.get("base_relation_type") == "upstream"
            row["ambiguous"] = True
            if row.get("confidence_proposed") == "high":
                row["confidence_proposed"] = "medium"
    return rows


def mark_primary_and_conflicts(
    rows: list[dict[str, Any]], *, area_tie_tolerance: float = 0.01
) -> list[dict[str, Any]]:
    """Select a preferred candidate but retain every tributary candidate.

    Inside relationships outrank upstream; within the same relation class the
    larger contributing-area fraction is preferred. Similar top fractions or
    conflicting relation classes require human review.
    """
    by_zone: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        row["primary_candidate"] = False
        if is_insertable_candidate(row) and row.get("zone_code"):
            by_zone.setdefault(str(row["zone_code"]), []).append(row)
    for zone_rows in by_zone.values():
        zone_rows.sort(
            key=lambda r: (
                0 if r.get("base_relation_type") == "inside" else 1,
                -(r.get("contributing_area_fraction") if r.get("contributing_area_fraction") is not None else -1.0),
            )
        )
        for index, row in enumerate(zone_rows):
            row["primary_candidate"] = index == 0
        if len(zone_rows) > 1:
            first, second = zone_rows[0], zone_rows[1]
            conflict = first.get("base_relation_type") != second.get("base_relation_type")
            f1 = first.get("contributing_area_fraction")
            f2 = second.get("contributing_area_fraction")
            tie = f1 is not None and f2 is not None and abs(f1 - f2) <= area_tie_tolerance
            if conflict or tie:
                for row in zone_rows:
                    row["ambiguous"] = True
                    if row.get("confidence_proposed") == "high":
                        row["confidence_proposed"] = "medium"
                    row["next_action"] = (
                        "Revisar candidatos concurrentes; se conserva el tributario y no se descarta por Strahler."
                    )
    return rows


def _record_number(
    value: Any, *, maximum: Decimal | None = None
) -> Decimal | None:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if isinstance(value, bool):
        return None
    try:
        number = Decimal(str(value).strip())
    except (InvalidOperation, TypeError, ValueError):
        return None
    if not number.is_finite() or number < 0:
        return None
    if maximum is not None and number > maximum:
        return None
    return number


def _blank(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _evidence_path(value: Any) -> list[str] | None:
    if isinstance(value, str):
        raw_values = value.split(";")
    elif isinstance(value, (list, tuple)):
        raw_values = value
    else:
        return None
    path: list[str] = []
    for raw_value in raw_values:
        if _blank(raw_value):
            continue
        linkno = normalise_linkno(raw_value)
        if linkno is None:
            return None
        path.append(linkno)
    return path or None


def safe_database_record(row: dict[str, Any], *, source_network_version: str) -> dict[str, Any] | None:
    """Build a validated pending-only record; unresolved rows remain CSV-only."""
    if not is_insertable_candidate(row) or not isinstance(source_network_version, str):
        return None
    source_version = source_network_version.strip()
    if not source_version or len(source_version) > 100:
        return None
    zone_id = normalise_zone_id(row.get("zone_id"))
    river_id = normalise_linkno(row.get("river_id"))
    if zone_id is None or river_id is None or len(river_id) > 9:
        return None
    relation_type = row["relation_type"]
    base_relation = row.get("base_relation_type")
    inlet_linkno = normalise_linkno(row.get("inlet_linkno"))
    path = _evidence_path(row.get("path_linknos"))
    if base_relation not in {"inside", "upstream"} or inlet_linkno is None or path is None:
        return None
    if relation_type != "shared" and relation_type != base_relation:
        return None
    if inlet_linkno not in path:
        return None

    numbers: dict[str, Decimal | None] = {}
    for field_name, maximum in (
        ("distance_km", None),
        ("network_distance_km", None),
        ("contributing_area_fraction", Decimal(1)),
    ):
        raw_value = row.get(field_name)
        number = _record_number(raw_value, maximum=maximum)
        if not _blank(raw_value) and number is None:
            return None
        numbers[field_name] = number

    raw_strahler = row.get("strahler_order")
    strahler_order = normalise_strahler_order(raw_strahler)
    if not _blank(raw_strahler) and strahler_order is None:
        return None

    notes = (
        f"base_relation_type={row.get('base_relation_type')}; "
        f"inlet_LINKNO={row.get('inlet_linkno')}; "
        f"area_fraction_method={row.get('area_fraction_method')}; "
        f"travel_time_h intentionally NULL: INAMHI observed hydrographs or calibrated routing model required; "
        f"proposed_confidence={row.get('confidence_proposed')}; "
        f"reason={row.get('reason')}"
    )
    return {
        "zone_id": zone_id,
        "river_id": river_id,
        "relation_type": row["relation_type"],
        "distance_km": numbers["distance_km"],
        "network_distance_km": numbers["network_distance_km"],
        "travel_time_h": None,
        "contributing_area_fraction": numbers["contributing_area_fraction"],
        "strahler_order": strahler_order,
        "confidence": "low",
        "validation_status": "pending",
        "validated_by": None,
        "validated_at": None,
        "activation_allowed": False,
        "source_network_version": source_version,
        "notes": notes,
    }
