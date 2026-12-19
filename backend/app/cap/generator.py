"""Generador CAP 1.2.

Reglas de diseño (ver docs/MODO_COMUNITARIO.md):
- El XML se construye con lxml en el namespace CAP 1.2 y se VALIDA contra el XSD oficial antes de
  devolverse. Si no valida, se lanza `CapValidationError`: nunca se devuelve XML inválido.
- `[NO OFICIAL]` va siempre en el titular, salvo que la instancia opere en modo `official`
  (convenio institucional) Y la alerta esté aprobada. En modo comunitario, `approved` significa
  "aprobada por un moderador de la comunidad", NO por SNGR, así que el prefijo se conserva.
- `status` del CAP es `Actual` solo en producción; fuera de ella sale `Test`.
- `msgType` `Update`/`Cancel` incluyen `<references>` con `sender,identifier,sent` del mensaje
  anterior (SPEC §8). Pendiente (ROADMAP): firma XMLDSig.
"""
from __future__ import annotations

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

from lxml import etree
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.cap.identifiers import next_cap_identifier
from app.cap.severity_map import to_cap
from app.config import Settings, get_settings
from app.db.models import Alert

NS = "urn:oasis:names:tc:emergency:cap:1.2"
XSD_PATH = Path(__file__).parent / "schemas" / "cap_1_2.xsd"
LOCAL_TZ = ZoneInfo("America/Guayaquil")
TAG = "[NO OFICIAL]"
REMINDER_911 = "Ante emergencia llame al 911."
IDENTIFIER_RE = re.compile(r"^SOAT-EC-\d{8}-\d{4,}$")
SENT_STATES = {"approved", "sending", "sent", "partial"}
MSG_TYPES = {"Alert", "Update", "Cancel"}
EVENT_CATEGORY = {"Landslide": "Geo", "Tsunami": "Geo"}  # el resto: Met


class CapError(ValueError):
    """Entrada inválida: falla ANTES de construir el XML."""


class CapValidationError(CapError):
    """El XML generado no cumple el XSD de CAP 1.2."""


@dataclass(frozen=True)
class ZoneGeo:
    code: str
    name: str
    province: str
    # Anillo exterior en orden GeoJSON (lon, lat); CAP lo necesita como lat,lon.
    ring_lonlat: tuple[tuple[float, float], ...] | None = None
    circle: tuple[float, float, float] | None = None  # (lat, lon, radio_km), si no hay polígono


@lru_cache(maxsize=1)
def _schema() -> etree.XMLSchema:
    return etree.XMLSchema(etree.parse(str(XSD_PATH)))


def validate_cap_tree(tree: etree._Element | etree._ElementTree) -> None:
    schema = _schema()
    if not schema.validate(tree):
        details = "; ".join(
            f"línea {e.line}: {e.message}" for e in schema.error_log  # type: ignore[attr-defined]
        )
        raise CapValidationError(f"CAP inválido contra cap_1_2.xsd: {details}")


def validate_cap_xml(xml: str | bytes) -> None:
    """Valida un CAP ya serializado (p. ej. recibido de otra fuente)."""
    data = xml.encode("utf-8") if isinstance(xml, str) else xml
    try:
        tree = etree.fromstring(data)
    except etree.XMLSyntaxError as exc:
        raise CapValidationError(f"XML mal formado: {exc}") from exc
    validate_cap_tree(tree)


def is_official(alert: Alert, settings: Settings) -> bool:
    """True solo si el aviso puede presentarse sin la etiqueta de no oficial."""
    return settings.alert_mode == "official" and alert.status in SENT_STATES


def normalize_headline(headline: str, *, official: bool) -> str:
    """Quita cualquier prefijo previo y aplica el correcto (idempotente: nunca se duplica)."""
    base = re.sub(r"^\s*\[\s*NO\s+OFICIAL\s*\]\s*", "", headline or "", flags=re.IGNORECASE).strip()
    return base if official else f"{TAG} {base}".strip()


def ensure_911(instruction: str | None) -> str:
    text_ = (instruction or "").strip()
    return text_ if "911" in text_ else f"{text_} {REMINDER_911}".strip()


def format_time(dt: datetime) -> str:
    """ISO 8601 con desfase de Ecuador (-05:00), sin fracciones: lo exige el XSD."""
    if dt.tzinfo is None:
        raise CapError("las fechas deben tener zona horaria")
    return dt.astimezone(LOCAL_TZ).isoformat(timespec="seconds")


def polygon_text(ring_lonlat: Sequence[Sequence[float]]) -> str:
    """GeoJSON (lon,lat) -> CAP: pares 'lat,lon' separados por espacio, anillo cerrado."""
    pts = [(float(p[0]), float(p[1])) for p in ring_lonlat]
    if len(pts) < 4 or pts[0] != pts[-1]:
        raise CapError("el polígono debe tener >= 4 puntos y estar cerrado")
    return " ".join(f"{lat:.6f},{lon:.6f}" for lon, lat in pts)


def _sub(parent: etree._Element, tag: str, value: str | None = None) -> etree._Element:
    el = etree.SubElement(parent, f"{{{NS}}}{tag}")
    if value is not None:
        el.text = value
    return el


def _require_fields(alert: Alert, zones: Sequence[ZoneGeo], references: str | None) -> None:
    if not zones:
        raise CapError("la alerta no tiene zonas: no se genera CAP sin área")
    missing = [f for f in ("event", "severity", "urgency", "headline") if not getattr(alert, f)]
    if missing:
        raise CapError(f"faltan campos obligatorios en la alerta: {missing}")
    if not alert.cap_identifier or not IDENTIFIER_RE.match(alert.cap_identifier):
        raise CapError(f"identificador CAP inválido: {alert.cap_identifier!r}")
    msg_type = alert.msg_type or "Alert"
    if msg_type not in MSG_TYPES:
        raise CapError(f"msgType inválido: {msg_type!r}")
    if msg_type != "Alert" and not references:
        raise CapError(f"msgType {msg_type} requiere <references> del mensaje anterior")


def _check_sender(settings: Settings) -> None:
    sender = settings.cap_sender.strip().lower()
    domain = sender.rsplit("@", 1)[-1]
    if not sender or domain == "gob.ec" or domain.endswith(".gob.ec"):
        raise CapError("remitente inválido: un proyecto comunitario no puede usar dominios .gob.ec")


def generate_cap(
    alert: Alert,
    zones: Sequence[ZoneGeo],
    *,
    now: datetime | None = None,
    settings: Settings | None = None,
    response_type: str | None = None,
    references: str | None = None,
) -> str:
    """Construye, valida contra el XSD y devuelve el CAP 1.2 como texto UTF-8.

    `references` es obligatorio para `msgType` Update/Cancel: `sender,identifier,sent` del
    mensaje anterior (SPEC §8).
    """
    settings = settings or get_settings()
    now = now or datetime.now(UTC)
    _require_fields(alert, zones, references)
    _check_sender(settings)
    official = is_official(alert, settings)
    msg_type = alert.msg_type or "Alert"

    root = etree.Element(f"{{{NS}}}alert", nsmap={None: NS})
    _sub(root, "identifier", alert.cap_identifier)
    _sub(root, "sender", settings.cap_sender)
    _sub(root, "sent", format_time(now))
    _sub(root, "status", settings.cap_status)
    _sub(root, "msgType", msg_type)
    _sub(root, "scope", "Public")
    if not official:
        _sub(root, "note", settings.disclaimer)
    if msg_type != "Alert":
        _sub(root, "references", references)

    info = _sub(root, "info")
    _sub(info, "language", "es-EC")
    _sub(info, "category", EVENT_CATEGORY.get(alert.event, "Met"))
    _sub(info, "event", alert.event)
    _sub(info, "responseType", response_type or alert.response_type or "Prepare")
    _sub(info, "urgency", alert.urgency)
    _sub(info, "severity", to_cap(alert.severity))
    _sub(info, "certainty", alert.certainty or "Likely")
    if alert.expires_at:
        _sub(info, "expires", format_time(alert.expires_at))
    if not official:
        _sub(info, "senderName", settings.cap_sender_name)
    _sub(info, "headline", normalize_headline(alert.headline, official=official))
    if alert.description:
        _sub(info, "description", alert.description)
    _sub(info, "instruction", ensure_911(alert.instruction))

    for z in zones:
        area = _sub(info, "area")
        _sub(area, "areaDesc", f"{z.name}, {z.province}")
        if z.ring_lonlat:
            _sub(area, "polygon", polygon_text(z.ring_lonlat))
        elif z.circle:
            lat, lon, km = z.circle
            _sub(area, "circle", f"{lat:.6f},{lon:.6f} {km:g}")
        geo = _sub(area, "geocode")
        _sub(geo, "valueName", "zone_code")
        _sub(geo, "value", z.code)

    validate_cap_tree(root)  # nunca se devuelve XML inválido
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8", pretty_print=True).decode()


# ---------------------------------------------------------------- integración con la BD

_ZONES_Q = text("""
SELECT z.code, z.name, z.province, ST_AsGeoJSON(z.geom) AS gj
FROM alert_zones az JOIN zones z ON z.id = az.zone_id
WHERE az.alert_id = :id ORDER BY z.code
""")


def load_alert_zones(session: Session, alert: Alert) -> list[ZoneGeo]:
    out = []
    for r in session.execute(_ZONES_Q, {"id": alert.id}):
        ring = json.loads(r.gj)["coordinates"][0]  # solo el anillo exterior (CAP no admite huecos)
        out.append(ZoneGeo(r.code, r.name, r.province, tuple((p[0], p[1]) for p in ring)))
    return out


def ensure_identifier(session: Session, alert: Alert, now: datetime) -> str:
    """Asigna un identificador consecutivo diario persistido en `cap_counters` si falta."""
    if not alert.cap_identifier:
        alert.cap_identifier = next_cap_identifier(session, now)
    return alert.cap_identifier


def _references_for(
    session: Session, alert: Alert, settings: Settings, now: datetime
) -> str | None:
    """Update/Cancel referencian el mensaje anterior: `sender,identifier,sent` (SPEC §8)."""
    if (alert.msg_type or "Alert") == "Alert":
        return None
    if not alert.parent_alert_id:
        raise CapError(f"msgType {alert.msg_type} requiere parent_alert_id")
    parent = session.get(Alert, alert.parent_alert_id)
    if parent is None or not parent.cap_identifier:
        raise CapError("el mensaje anterior no existe o no tiene identificador CAP")
    return f"{settings.cap_sender},{parent.cap_identifier},{format_time(parent.sent_at or now)}"


def generate_for_alert(
    session: Session, alert: Alert, now: datetime | None = None, settings: Settings | None = None
) -> str:
    """Genera el CAP de una alerta persistida (zonas y tipo de respuesta desde la BD)."""
    now = now or datetime.now(UTC)
    settings = settings or get_settings()
    ensure_identifier(session, alert, now)
    return generate_cap(
        alert, load_alert_zones(session, alert), now=now, settings=settings,
        references=_references_for(session, alert, settings, now),
    )
