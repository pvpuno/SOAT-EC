"""Endpoints públicos (sin autenticación). Nunca exponen evidencia interna ni moderadores."""
import json
import re
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import select, text
from sqlalchemy.orm import Session, aliased

from app.api.deps import get_app_settings, get_now, get_session
from app.api.schemas import AlertPublic, AlertsPublicOut
from app.config import Settings
from app.db.models import Alert

router = APIRouter(prefix="/api/v1", tags=["público"])
PUBLISHED = ("sent", "partial")
ID_RE = re.compile(r"^SOAT-EC-\d{8}-\d{4,}$")
MAX_ZONES = 500


@router.get("/alerts", response_model=AlertsPublicOut)
def public_alerts(
    status: str = Query("active", pattern="^active$"),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
    now: datetime = Depends(get_now),
):
    """Avisos comunitarios vigentes (ya aprobados y despachados). NO OFICIAL.

    Si existe un `Update` publicado de la cadena, solo se muestra el mensaje más reciente: el
    antecesor queda oculto. Los `Cancel` despachados ponen la cadena en `cancelled`.
    """
    child = aliased(Alert)
    superseded = select(child.id).where(child.parent_alert_id == Alert.id,
                                        child.msg_type == "Update",
                                        child.status.in_(PUBLISHED))
    rows = session.scalars(
        select(Alert).where(Alert.status.in_(PUBLISHED),
                            (Alert.expires_at.is_(None)) | (Alert.expires_at > now),
                            ~superseded.exists())
        .order_by(Alert.sent_at.desc())).all()
    zmap: dict = {a.id: [] for a in rows}
    if rows:
        q = text("SELECT az.alert_id, z.code FROM alert_zones az JOIN zones z ON z.id=az.zone_id "
                 "WHERE az.alert_id = ANY(CAST(:ids AS uuid[])) ORDER BY z.code")
        for r in session.execute(q, {"ids": [str(a.id) for a in rows]}):
            zmap[r.alert_id].append(r.code)
    return AlertsPublicOut(disclaimer=settings.disclaimer, alerts=[
        AlertPublic(zones=zmap[a.id], **{k: getattr(a, k) for k in (
            "cap_identifier", "event", "severity", "urgency", "certainty", "headline",
            "description", "instruction", "sent_at", "expires_at")}) for a in rows])


@router.get("/alerts/{cap_identifier}/cap", response_class=Response)
def public_cap(cap_identifier: str, session: Session = Depends(get_session)):
    """CAP 1.2 de un aviso ya publicado. Los pendientes o rechazados dan 404."""
    if not ID_RE.match(cap_identifier):
        raise HTTPException(404, "aviso no encontrado")
    a = session.scalar(select(Alert).where(Alert.cap_identifier == cap_identifier,
                                           Alert.status.in_(PUBLISHED)))
    if a is None or not a.cap_xml:
        raise HTTPException(404, "aviso no encontrado")
    return Response(a.cap_xml, media_type="application/cap+xml")


def _parse_bbox(bbox: str) -> tuple[float, float, float, float]:
    try:
        x0, y0, x1, y1 = (float(v) for v in bbox.split(","))
    except ValueError:
        raise HTTPException(422, "bbox debe ser minLon,minLat,maxLon,maxLat") from None
    if not (-180 <= x0 < x1 <= 180 and -90 <= y0 < y1 <= 90):
        raise HTTPException(422, "bbox fuera de rango o con mínimos >= máximos")
    return x0, y0, x1, y1


def _feature(r) -> dict:
    return {"type": "Feature", "geometry": json.loads(r.gj), "properties": {
        "code": r.code, "name": r.name, "province": r.province, "canton": r.canton,
        "parish": r.parish, "population": r.population,
        "vulnerability": float(r.vulnerability) if r.vulnerability is not None else None,
        "data_quality": r.data_quality}}


@router.get("/zones")
def zones(bbox: str | None = None, session: Session = Depends(get_session)):
    """Zonas como GeoJSON. `data_quality=placeholder` indica datos de ejemplo, no oficiales."""
    base = ("SELECT code,name,province,canton,parish,population,vulnerability,data_quality,"
            "ST_AsGeoJSON(geom) AS gj FROM zones")
    params: dict = {}
    if bbox:
        x0, y0, x1, y1 = _parse_bbox(bbox)
        base += " WHERE ST_Intersects(geom, ST_MakeEnvelope(:x0,:y0,:x1,:y1,4326))"
        params = {"x0": x0, "y0": y0, "x1": x1, "y1": y1}
    rows = session.execute(text(base + f" ORDER BY code LIMIT {MAX_ZONES}"), params).all()
    return {"type": "FeatureCollection", "features": [_feature(r) for r in rows]}


@router.get("/zones/{code}")
def zone(code: str, session: Session = Depends(get_session)):
    r = session.execute(text(
        "SELECT code,name,province,canton,parish,population,vulnerability,data_quality,"
        "ST_AsGeoJSON(geom) AS gj FROM zones WHERE code = :c"), {"c": code}).first()
    if r is None:
        raise HTTPException(404, "zona no encontrada")
    return _feature(r)


def _parse_point(value: str) -> tuple[float, float]:
    """`near=lat,lng` -> (lat, lon) validados."""
    try:
        lat_s, lon_s = value.split(",")
        lat, lon = float(lat_s), float(lon_s)
    except ValueError:
        raise HTTPException(422, "near debe ser 'lat,lng'") from None
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise HTTPException(422, "near fuera de rango")
    return lat, lon


@router.get("/shelters")
def shelters(near: str | None = None, radius_m: float = Query(5000, gt=0, le=100000),
             session: Session = Depends(get_session)):
    """Albergues como GeoJSON. Con `near=lat,lng` filtra por radio en metros (geography) e
    incluye `distance_m` ordenado por distancia; sin `near` lista todos por nombre (SPEC §9)."""
    cols = "name, capacity, occupied, status, contact, ST_AsGeoJSON(geom) AS gj"
    params: dict = {}
    where, order = "", "name"
    if near is not None:
        lat, lon = _parse_point(near)
        point = "ST_SetSRID(ST_MakePoint(:lon, :lat), 4326)::geography"
        cols += f", ST_Distance(geom::geography, {point}) AS distance_m"
        where = f"WHERE ST_DWithin(geom::geography, {point}, :radius)"
        order = "distance_m"
        params = {"lat": lat, "lon": lon, "radius": radius_m}
    rows = session.execute(text(f"SELECT {cols} FROM shelters {where} ORDER BY {order}"), params).all()
    features = []
    for r in rows:
        props = {"name": r.name, "capacity": r.capacity, "occupied": r.occupied,
                 "status": r.status, "contact": r.contact}
        if near is not None:
            props["distance_m"] = round(r.distance_m, 1)
        features.append({"type": "Feature", "geometry": json.loads(r.gj), "properties": props})
    return {"type": "FeatureCollection", "features": features}
