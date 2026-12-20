from contextlib import asynccontextmanager
from datetime import datetime

from fastapi import Depends, FastAPI, Response
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api import routes_auth, routes_moderation, routes_public
from app.api.deps import get_now, get_session
from app.config import assert_production_ready, get_settings
from app.metrics import CONTENT_TYPE as METRICS_CONTENT_TYPE
from app.metrics import render_metrics


@asynccontextmanager
async def lifespan(_: FastAPI):
    assert_production_ready(get_settings())
    yield


app = FastAPI(
    title="SOAT-EC (comunitario, no oficial)",
    version="0.2.0",
    description=get_settings().disclaimer,
    lifespan=lifespan,
)
if get_settings().cors_origins:
    app.add_middleware(CORSMiddleware, allow_origins=get_settings().cors_origins,
                       allow_methods=["GET", "POST"], allow_headers=["Authorization", "Content-Type"])
app.include_router(routes_auth.router)
app.include_router(routes_moderation.router)
app.include_router(routes_public.router)


@app.get("/healthz", tags=["ops"])
def healthz() -> dict:
    """Liveness: el proceso responde."""
    return {"status": "ok"}


@app.get("/readyz", tags=["ops"])
def readyz(session: Session = Depends(get_session)) -> dict:
    """Readiness: la base de datos responde y PostGIS está disponible."""
    return {"status": "ready", "postgis": session.execute(text("SELECT PostGIS_Version()")).scalar()}


@app.get("/metrics", tags=["ops"])
def metrics(session: Session = Depends(get_session), now: datetime = Depends(get_now)):
    """Métricas operativas agregadas en formato Prometheus (text 0.0.4), sin PII."""
    return Response(render_metrics(session, now, get_settings()), media_type=METRICS_CONTENT_TYPE)


@app.get("/api/v1/about", tags=["meta"])
def about() -> dict:
    """Modo del proyecto y aviso legal. Las apps cliente deben mostrar `disclaimer`."""
    s = get_settings()
    return {"mode": s.alert_mode, "env": s.env, "official": False, "disclaimer": s.disclaimer}
