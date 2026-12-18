from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query

from kubepilot.core.cluster_config import (
    NoMonitoringCluster,
    cluster_prometheus_client,
    resolve_cluster,
)
from kubepilot.core.config import get_settings
from kubepilot.observability.monitoring import workloads
from kubepilot.optimizer.models import ResourceRecommendation, WorkloadMetrics
from kubepilot.optimizer.recommender import recommend_resources
from kubepilot.policy.guardrails import apply_guardrails
from kubepilot.security.auth import require_roles

router = APIRouter()
settings = get_settings()


def prometheus(cluster_id: str | None = None):
    cluster = resolve_cluster(cluster_id)
    return cluster_prometheus_client(cluster, get_settings().prometheus_timeout_seconds)


@router.post("/v1/recommendations/resources", tags=["recommendations"])
def resource_recommendation(metrics: WorkloadMetrics,
                            _user=Depends(require_roles("operator", "admin"))) -> dict:
    try:
        candidate = recommend_resources(metrics, settings.cpu_safety_factor, settings.memory_safety_factor)
        safe = apply_guardrails(candidate, settings)
        return {"mode": "recommendation-only", "namespace": metrics.namespace,
                "workload": metrics.workload, "recommendation": safe.model_dump(),
                "note": "No Kubernetes resources were changed."}
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/v1/recommendations/live", tags=["recommendations"])
async def live_recommendations(
    cluster_id: str | None = Query(default=None, max_length=36),
    _user=Depends(require_roles("operator", "admin")),
):
    try:
        rows = await workloads(prometheus(cluster_id))
    except NoMonitoringCluster as exc:
        raise HTTPException(status_code=404, detail="No monitoring cluster is configured") from exc
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Prometheus metrics unavailable") from exc
    observed_at = datetime.now(timezone.utc)
    items = []
    for row in rows:
        if "cpu_p95_millicores" not in row or "memory_p95_mib" not in row:
            continue
        metrics = WorkloadMetrics(namespace=row["namespace"], workload=row["pod"],
                                  cpu_p95_millicores=max(row["cpu_p95_millicores"], 1),
                                  memory_p95_mib=max(row["memory_p95_mib"], 1),
                                  metrics_age_seconds=float(row.get("metrics_age_seconds", 999999)),
                                  oom_count_24h=int(row.get("oom_count_24h", 0)),
                                  cpu_throttling_ratio=(float(row["cpu_throttling_ratio"]) if "cpu_throttling_ratio" in row else None))
        try:
            candidate = apply_guardrails(recommend_resources(
                metrics, settings.cpu_safety_factor, settings.memory_safety_factor
            ), settings)
        except ValueError:
            candidate = ResourceRecommendation(
                rationale=["Metrics are stale or incomplete; refresh telemetry before considering tuning."],
                requires_investigation=True,
            )
        items.append({"namespace": row["namespace"], "workload": row["pod"],
                      "observed_at": observed_at.isoformat(),
                      "metrics": metrics.model_dump(),
                      "recommendation": candidate.model_dump(),
                      "mode": "recommendation-only"})
    return {"source": "prometheus", "generated_at": observed_at.isoformat(), "items": items}
