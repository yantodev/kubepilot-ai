from fastapi import APIRouter, Depends, HTTPException, Query

from kubepilot.core.cluster_config import (
    NoMonitoringCluster,
    cluster_prometheus_client,
    resolve_cluster,
)
from kubepilot.core.config import get_settings
from kubepilot.observability.monitoring import overview, workloads
from kubepilot.observability.prometheus import PrometheusClient
from kubepilot.security.auth import require_roles

__all__ = ["NoMonitoringCluster", "router"]

router = APIRouter(prefix="/v1/monitoring", tags=["monitoring"])


def prometheus(cluster_id: str | None = None) -> PrometheusClient:
    cluster = resolve_cluster(cluster_id)
    return cluster_prometheus_client(cluster, get_settings().prometheus_timeout_seconds)


@router.get("/overview")
async def get_overview(
    cluster_id: str | None = Query(default=None, max_length=36),
    _user=Depends(require_roles("viewer", "operator", "admin")),
):
    try:
        return await overview(prometheus(cluster_id))
    except NoMonitoringCluster as exc:
        raise HTTPException(status_code=404, detail="No monitoring cluster is configured") from exc
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Prometheus metrics unavailable") from exc


@router.get("/workloads")
async def get_workloads(
    namespace: str | None = Query(default=None, max_length=63),
    cluster_id: str | None = Query(default=None, max_length=36),
    _user=Depends(require_roles("viewer", "operator", "admin")),
):
    try:
        rows = await workloads(prometheus(cluster_id))
        # Some short-lived/system pods expose resource requests before cAdvisor
        # exposes runtime samples. Do not return those partial rows as workload
        # telemetry: the dashboard validates metric age and would reject the
        # entire response instead of displaying the valid rows.
        complete_rows = [row for row in rows if "metrics_age_seconds" in row]
        return {"items": [row for row in complete_rows if namespace is None or row["namespace"] == namespace],
                "source": "prometheus"}
    except NoMonitoringCluster as exc:
        raise HTTPException(status_code=404, detail="No monitoring cluster is configured") from exc
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Prometheus workload metrics unavailable") from exc
