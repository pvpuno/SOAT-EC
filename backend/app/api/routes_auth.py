from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_app_settings, get_now, get_session
from app.api.schemas import LoginIn, TokenOut
from app.auth import DUMMY_HASH, create_token, verify_password
from app.config import Settings
from app.db.models import AuditLog, Moderator

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


@router.post("/login", response_model=TokenOut)
def login(
    body: LoginIn,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
    now=Depends(get_now),
) -> TokenOut:
    """Devuelve un JWT de vida corta. Bloquea la cuenta tras varios intentos fallidos."""
    mod = session.scalar(select(Moderator).where(Moderator.username == body.username.lower()))
    if mod and mod.locked_until and mod.locked_until > now:
        raise HTTPException(429, "demasiados intentos; inténtalo más tarde")
    ok = verify_password(body.password, mod.password_hash if mod else DUMMY_HASH)
    if not (mod and mod.active and ok):
        if mod:
            mod.failed_attempts += 1
            if mod.failed_attempts >= settings.login_max_attempts:
                mod.locked_until = now + timedelta(minutes=settings.login_lock_min)
                mod.failed_attempts = 0
                session.add(AuditLog(actor=mod.username, role=mod.role, action="login_locked",
                                     entity="moderator", entity_id=str(mod.id), ts=now))
            session.commit()
        raise HTTPException(401, "usuario o contraseña incorrectos")
    mod.failed_attempts, mod.locked_until = 0, None
    session.commit()
    return TokenOut(access_token=create_token(mod.username, mod.role, settings, now),
                    expires_in=settings.jwt_ttl_min * 60, role=mod.role)
