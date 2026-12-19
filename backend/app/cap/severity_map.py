"""Única fuente de verdad del mapeo severidad BD (minúscula) <-> CAP 1.2 (capitalizada)."""

DB_TO_CAP = {"minor": "Minor", "moderate": "Moderate", "severe": "Severe", "extreme": "Extreme"}
CAP_TO_DB = {v: k for k, v in DB_TO_CAP.items()}


def to_cap(severity: str) -> str:
    try:
        return DB_TO_CAP[severity]
    except KeyError:
        raise ValueError(f"Severidad desconocida: {severity!r}") from None


def from_cap(severity: str) -> str:
    try:
        return CAP_TO_DB[severity]
    except KeyError:
        raise ValueError(f"Severidad CAP desconocida: {severity!r}") from None
