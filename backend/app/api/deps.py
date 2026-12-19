"""Dependencias de FastAPI: sesión, reloj (inyectable en tests) y control de acceso por rol."""
import ipaddress
from collections.abc import Callable, Iterator
from datetime import UTC, datetime

import jwt
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import decode_token, role_at_least
from app.config import Settings, get_settings
from app.db.models import Moderator
from app.db.session import SessionLocal

bearer = HTTPBearer(auto_error=False)


def get_session() -> Iterator[Session]:
    with SessionLocal() as session:
        yield session


def get_now() -> datetime:
    return datetime.now(UTC)


def get_app_settings() -> Settings:
    return get_settings()


def client_ip(request: Request) -> str | None:
    """IP del cliente para la auditoría; None si no es una IP válida."""
    host = request.client.host if request.client else None
    try:
        return str(ipaddress.ip_address(host)) if host else None
    except ValueError:
        return None


def get_client_ip(request: Request) -> str | None:
    """IP del cliente como dependencia inyectable (rate limiting y auditoría; override en tests)."""
    return client_ip(request)


def _unauthorized(detail: str = "credenciales inválidas") -> HTTPException:
    return HTTPException(401, detail, headers={"WWW-Authenticate": "Bearer"})


def current_moderator(
    cred: HTTPAuthorizationCredentials | None = Depends(bearer),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> Moderator:
    if cred is None:
        raise _unauthorized("se requiere autenticación")
    try:
        claims = decode_token(cred.credentials, settings)
    except jwt.InvalidTokenError:
        raise _unauthorized("token inválido o vencido") from None
    mod = session.scalar(select(Moderator).where(Moderator.username == claims["sub"]))
    if mod is None or not mod.active:
        raise _unauthorized("cuenta inexistente o desactivada")
    return mod


def require_role(minimum: str) -> Callable[..., Moderator]:
    def dep(mod: Moderator = Depends(current_moderator)) -> Moderator:
        if not role_at_least(mod.role, minimum):
            raise HTTPException(403, f"se requiere el rol '{minimum}' o superior")
        return mod

    return dep


# Singletons reutilizables como valor por defecto de parámetros (idioma de FastAPI)
AS_VIEWER = Depends(require_role("viewer"))
AS_OPERATOR = Depends(require_role("operator"))
AS_APPROVER = Depends(require_role("approver"))
