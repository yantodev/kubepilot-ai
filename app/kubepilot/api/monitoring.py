from fastapi import APIRouter, Depends, HTTPException, Query

from kubepilot.core.prometheus_config import prometheus_client
from kubepilot.observability.monitoring import overview, workloads
from kubepilot.observability.prometheus import PrometheusClient
from kubepilot.security.auth import require_roles

router = APIRouter(prefix="/v1/monitoring", tags=["monitoring"])


def prometheus() -> PrometheusClient:
    return prometheus_client()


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
        # Some short-lived/system pods expose resource requests before cAdvisor
        # exposes runtime samples. Do not return those partial rows as workload
        # telemetry: the dashboard validates metric age and would reject the
        # entire response instead of displaying the valid rows.
        complete_rows = [row for row in rows if "metrics_age_seconds" in row]
        return {"items": [row for row in complete_rows if namespace is None or row["namespace"] == namespace],
                "source": "prometheus"}
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Prometheus workload metrics unavailable") from exc
