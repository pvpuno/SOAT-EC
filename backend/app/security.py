"""Utilidades de seguridad. `redact()` es obligatorio antes de loggear datos de usuarios."""
import re
from typing import Any

PII_KEYS = {"phone", "device_token", "email", "token", "password", "authorization"}
_PHONE_RE = re.compile(r"(?<!\d)(\+?\d[\d\s\-]{7,}\d)(?!\d)")


def _mask(value: str) -> str:
    return value[:2] + "***" + value[-2:] if len(value) > 6 else "***"


def redact(obj: Any) -> Any:
    """Devuelve una copia con PII enmascarada (dicts, listas y cadenas)."""
    if isinstance(obj, dict):
        return {
            k: ("[REDACTED]" if str(k).lower() in PII_KEYS else redact(v)) for k, v in obj.items()
        }
    if isinstance(obj, (list, tuple)):
        return [redact(v) for v in obj]
    if isinstance(obj, str):
        return _PHONE_RE.sub(lambda m: _mask(m.group(1)), obj)
    return obj
