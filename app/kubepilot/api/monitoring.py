from fastapi import APIRouter, Depends, HTTPException, Query

from kubepilot.core.config import get_settings
from kubepilot.observability.monitoring import overview, workloads
from kubepilot.observability.prometheus import PrometheusClient
from kubepilot.security.auth import require_roles

router = APIRouter(prefix="/v1/monitoring", tags=["monitoring"])
settings = get_settings()


def prometheus() -> PrometheusClient:
    return PrometheusClient(settings.prometheus_url, settings.prometheus_timeout_seconds)


@router.get("/overview")
async def get_overview(_user=Depends(require_roles("viewer", "operator", "admin"))):
    try:
        return await overview(prometheus())
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Prometheus metrics unavailable") from exc


@router.get("/workloads")
async def get_workloads(namespace: str | None = Query(default=None, max_length=63),
                        _user=Depends(require_roles("viewer", "operator", "admin"))):
    try:
        rows = await workloads(prometheus())
        return {"items": [row for row in rows if namespace is None or row["namespace"] == namespace],
                "source": "prometheus"}
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Prometheus workload metrics unavailable") from exc
