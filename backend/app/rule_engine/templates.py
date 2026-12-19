"""Plantillas de mensaje. Todas llevan la etiqueta [NO OFICIAL] (docs/MODO_COMUNITARIO.md)."""
from app.config import get_settings

TAG = "[NO OFICIAL]"

_TEMPLATES = {
    "flood_es_v1": {
        "headline": "{tag} Posible crecida cerca de {places}",
        "description": (
            "Aviso comunitario automático: la estación {station} registra {value} {unit}, "
            "por encima del umbral de referencia para la zona."
        ),
        "instruction": (
            "Manténgase informado por los canales oficiales y siga las indicaciones de las "
            "autoridades. En una emergencia llame al 911."
        ),
    },
}
DEFAULT = "flood_es_v1"


def render(template: str, **ctx: str) -> dict[str, str]:
    t = _TEMPLATES.get(template, _TEMPLATES[DEFAULT])
    out = {k: v.format(tag=TAG, **ctx) for k, v in t.items()}
    out["description"] = f"{out['description']} {get_settings().disclaimer}"
    return out
