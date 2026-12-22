from fastapi import APIRouter, Depends, HTTPException, Query

from kubepilot.core.cluster_config import (
    NoKubernetesCluster,
    cluster_client,
    resolve_cluster,
)
from kubepilot.core.config import get_settings
from kubepilot.observability.monitoring import overview, workloads
from kubepilot.security.auth import require_roles

__all__ = ["NoKubernetesCluster", "router"]

router = APIRouter(prefix="/v1/monitoring", tags=["monitoring"])


def kubernetes(cluster_id: str | None = None):
    cluster = resolve_cluster(cluster_id)
    return cluster_client(cluster, get_settings().kubernetes_timeout_seconds)


@router.get("/overview")
async def get_overview(
    cluster_id: str | None = Query(default=None, max_length=36),
    _user=Depends(require_roles("viewer", "operator", "admin")),
):
    try:
        return await overview(kubernetes(cluster_id))
    except NoKubernetesCluster as exc:
        raise HTTPException(status_code=404, detail="No Kubernetes cluster is configured") from exc
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Kubernetes API or metrics-server unavailable") from exc


@router.get("/workloads")
async def get_workloads(
    namespace: str | None = Query(default=None, max_length=63),
    cluster_id: str | None = Query(default=None, max_length=36),
    _user=Depends(require_roles("viewer", "operator", "admin")),
):
    try:
        rows = await workloads(kubernetes(cluster_id))
        return {
            "items": [row for row in rows if namespace is None or row["namespace"] == namespace],
            "source": "kubernetes",
            "metrics_source": "metrics-server",
        }
    except NoKubernetesCluster as exc:
        raise HTTPException(status_code=404, detail="No Kubernetes cluster is configured") from exc
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Kubernetes workload metrics unavailable") from exc
