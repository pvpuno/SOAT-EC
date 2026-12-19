"""Límite de tasa por IP en /auth/login.

Cuenta los intentos de login FALLIDOS recientes (`audit_log.action='login_failed'` con `ip`) en una
ventana deslizante. Al vivir en la base de datos funciona entre réplicas y sobrevive reinicios, sin
necesitar Redis. Si no hay IP válida, el límite se omite (el bloqueo por cuenta sigue activo).
"""
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import AuditLog


def failed_attempts_in_window(session: Session, ip: str, now: datetime, settings: Settings) -> int:
    since = now - timedelta(minutes=settings.login_ip_window_min)
    return session.scalar(
        select(func.count(AuditLog.id)).where(AuditLog.action == "login_failed",
                                              AuditLog.ip == ip, AuditLog.ts > since)) or 0


def ip_rate_exceeded(session: Session, ip: str | None, now: datetime, settings: Settings) -> bool:
    return ip is not None and failed_attempts_in_window(session, ip, now, settings) \
        >= settings.login_ip_max_failed
