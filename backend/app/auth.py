"""Autenticación de moderadores: scrypt (stdlib) para contraseñas y JWT HS256 de vida corta.

El rol efectivo SIEMPRE se lee de la base de datos (no del token): desactivar a un moderador o
cambiarle el rol surte efecto de inmediato.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
from datetime import datetime, timedelta

import jwt

from app.config import Settings

ISSUER = "soat-ec"
ROLES = {"viewer": 1, "operator": 2, "approver": 3, "admin": 4}
MIN_PASSWORD_LEN = 12
_N, _R, _P = 2**14, 8, 1


def _b64(b: bytes) -> str:
    return base64.b64encode(b).decode()


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    h = hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P, dklen=32)
    return f"scrypt${_N}${_R}${_P}${_b64(salt)}${_b64(h)}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, n, r, p, salt, digest = stored.split("$")
        if scheme != "scrypt":
            return False
        calc = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt),
                              n=int(n), r=int(r), p=int(p), dklen=32)
        return hmac.compare_digest(calc, base64.b64decode(digest))
    except (ValueError, TypeError):
        return False


# Para igualar tiempos cuando el usuario no existe (evita enumerar cuentas por latencia)
DUMMY_HASH = hash_password("dummy-password-for-timing")


def create_token(username: str, role: str, settings: Settings, now: datetime) -> str:
    claims = {"sub": username, "role": role, "iss": ISSUER, "iat": now,
              "exp": now + timedelta(minutes=settings.jwt_ttl_min)}
    return jwt.encode(claims, settings.jwt_secret, algorithm="HS256")


def decode_token(token: str, settings: Settings) -> dict:
    """Lanza jwt.InvalidTokenError si es inválido, está vencido o usa otro algoritmo."""
    return jwt.decode(
        token, settings.jwt_secret, algorithms=["HS256"], issuer=ISSUER,
        options={"require": ["exp", "iat", "sub", "iss"]},
    )


def role_at_least(role: str, minimum: str) -> bool:
    return ROLES.get(role, 0) >= ROLES[minimum]
