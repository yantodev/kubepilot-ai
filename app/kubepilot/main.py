from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from kubepilot.api.auth import router as auth_router
from kubepilot.api.clusters import router as clusters_router
from kubepilot.api.governance import router as governance_router
from kubepilot.api.monitoring import router as monitoring_router
from kubepilot.api.prometheus_setup import router as prometheus_setup_router
from kubepilot.api.routes import router as recommendations_router
from kubepilot.api.tuning import router as tuning_router
from kubepilot.audit.store import init_store
from kubepilot.core.config import get_settings

settings = get_settings()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_store()
    yield


app = FastAPI(title=settings.app_name, version="0.2.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[origin.strip() for origin in settings.cors_origins.split(",") if origin.strip()],
    allow_credentials=True,
    allow_methods=["GET", "POST"],
    allow_headers=["Authorization", "Content-Type"],
)
app.include_router(auth_router)
app.include_router(clusters_router)
app.include_router(recommendations_router)
app.include_router(monitoring_router)
app.include_router(prometheus_setup_router)
app.include_router(governance_router)
app.include_router(tuning_router)


@app.get("/health", tags=["health"])
def health() -> dict[str, str]:
    return {"status": "ok", "service": settings.app_name}
