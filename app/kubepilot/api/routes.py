import asyncio
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from kubepilot.ai.analysis import analyze_evidence
from kubepilot.ai.client import AIConfigurationError, AIRequestError, HolmesClient
from kubepilot.core.cluster_config import (
    NoKubernetesCluster,
    cluster_client,
    resolve_cluster,
)
from kubepilot.core.config import get_settings
from kubepilot.observability.monitoring import workloads
from kubepilot.optimizer.models import ResourceRecommendation, WorkloadMetrics
from kubepilot.optimizer.recommender import recommend_resources, recommendation_status
from kubepilot.policy.guardrails import apply_guardrails
from kubepilot.security.auth import require_roles

router = APIRouter()
settings = get_settings()


class AIAnalysisRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cluster_id: str = Field(min_length=1, max_length=36)
    namespace: str = Field(min_length=1, max_length=63)
    workload: str = Field(min_length=1, max_length=253)


def llm_client() -> HolmesClient:
    settings = get_settings()
    try:
        return HolmesClient(
            base_url=settings.holmes_api_url,
            model=settings.holmes_model,
            api_key=settings.holmes_api_key.get_secret_value(),
            timeout_seconds=settings.holmes_timeout_seconds,
        )
    except AIConfigurationError as exc:
        raise HTTPException(status_code=503, detail="LLM analysis is not configured") from exc


def kubernetes(cluster_id: str | None = None):
    cluster = resolve_cluster(cluster_id)
    return cluster_client(cluster, get_settings().kubernetes_timeout_seconds)


def _recommendation_from_row(row: dict) -> tuple[WorkloadMetrics, ResourceRecommendation, dict]:
    metrics = WorkloadMetrics(
        namespace=row["namespace"],
        workload=row["pod"],
        cpu_millicores=max(row["cpu_millicores"], 1),
        memory_mib=max(row["memory_mib"], 1),
        metrics_age_seconds=float(row.get("metrics_age_seconds", 999999)),
        oom_count_24h=(int(row["oom_count_24h"]) if row.get("oom_count_24h") is not None else None),
        cpu_throttling_ratio=(
            float(row["cpu_throttling_ratio"])
            if "cpu_throttling_ratio" in row else None
        ),
    )
    try:
        candidate = apply_guardrails(
            recommend_resources(metrics, settings.cpu_safety_factor, settings.memory_safety_factor,
                                settings.metrics_max_age_seconds),
            settings,
        )
    except ValueError as exc:
        candidate = ResourceRecommendation(
            rationale=[str(exc), "LLM explanation is advisory; investigate the blocked condition first."],
            requires_investigation=True,
        )
    item = {
        "namespace": row["namespace"],
        "workload": row["pod"],
        "metrics": {
            **metrics.model_dump(),
            "oom_count_24h": row.get("oom_count_24h"),
            "cpu_request_millicores": row.get("cpu_request_millicores"),
            "memory_request_mib": row.get("memory_request_mib"),
        },
        "recommendation": candidate.model_dump(),
        "status": recommendation_status(metrics, candidate, settings.metrics_max_age_seconds),
        "mode": "recommendation-only",
    }
    return metrics, candidate, item


async def _automatic_analysis(row: dict, metrics: WorkloadMetrics, candidate: ResourceRecommendation, item: dict) -> None:
    if item["status"] == "health":
        return
    try:
        result = await analyze_evidence(
            llm_client(),
            {
                **metrics.model_dump(),
                "cpu_request_millicores": row.get("cpu_request_millicores"),
                "memory_request_mib": row.get("memory_request_mib"),
            },
            candidate,
        )
        item["analysis"] = result["analysis"]
    except (AIConfigurationError, AIRequestError, HTTPException):
        item["analysis_error"] = "Automatic LLM analysis is unavailable; deterministic evidence is shown."


@router.post("/v1/recommendations/resources", tags=["recommendations"])
def resource_recommendation(metrics: WorkloadMetrics,
                            _user=Depends(require_roles("operator", "admin"))) -> dict:
    try:
        candidate = recommend_resources(metrics, settings.cpu_safety_factor, settings.memory_safety_factor,
                                        settings.metrics_max_age_seconds)
        safe = apply_guardrails(candidate, settings)
        return {"mode": "recommendation-only", "namespace": metrics.namespace,
                "workload": metrics.workload, "recommendation": safe.model_dump(),
                "note": "No Kubernetes resources were changed."}
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/v1/recommendations/ai-analysis", tags=["recommendations"])
async def analyze_recommendation(
    body: AIAnalysisRequest,
    _user=Depends(require_roles("operator", "admin")),
):
    try:
        rows = await workloads(kubernetes(body.cluster_id))
    except NoKubernetesCluster as exc:
        raise HTTPException(status_code=404, detail="No Kubernetes cluster is configured") from exc
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Kubernetes API or metrics-server unavailable") from exc

    row = next(
        (
            item for item in rows
            if item.get("namespace") == body.namespace and item.get("pod") == body.workload
        ),
        None,
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Workload was not found in the current Kubernetes snapshot")

    metrics = WorkloadMetrics(
        namespace=row["namespace"],
        workload=row["pod"],
        cpu_millicores=max(row["cpu_millicores"], 1),
        memory_mib=max(row["memory_mib"], 1),
        metrics_age_seconds=float(row.get("metrics_age_seconds", 999999)),
        oom_count_24h=(int(row["oom_count_24h"]) if row.get("oom_count_24h") is not None else None),
        cpu_throttling_ratio=(
            float(row["cpu_throttling_ratio"])
            if "cpu_throttling_ratio" in row else None
        ),
    )
    try:
        deterministic = apply_guardrails(
            recommend_resources(metrics, settings.cpu_safety_factor, settings.memory_safety_factor,
                                settings.metrics_max_age_seconds),
            settings,
        )
    except ValueError as exc:
        deterministic = ResourceRecommendation(
            rationale=[str(exc), "LLM explanation is advisory; investigate the blocked condition first."],
            requires_investigation=True,
        )

    evidence = {
        **metrics.model_dump(),
        "cpu_request_millicores": row.get("cpu_request_millicores"),
        "memory_request_mib": row.get("memory_request_mib"),
    }
    try:
        result = await analyze_evidence(llm_client(), evidence, deterministic)
    except AIRequestError as exc:
        raise HTTPException(status_code=503, detail="LLM analysis failed; deterministic recommendation remains available") from exc
    return {"cluster_id": body.cluster_id, "namespace": body.namespace, "workload": body.workload, **result}


@router.get("/v1/recommendations/live", tags=["recommendations"])
async def live_recommendations(
    cluster_id: str | None = Query(default=None, max_length=36),
    page: int = Query(default=1, ge=1, le=100000),
    limit: int = Query(default=5, ge=1, le=5),
    _user=Depends(require_roles("operator", "admin")),
):
    try:
        rows = await workloads(kubernetes(cluster_id))
    except NoKubernetesCluster as exc:
        raise HTTPException(status_code=404, detail="No Kubernetes cluster is configured") from exc
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Kubernetes API or metrics-server unavailable") from exc

    # Direct unit callers do not pass FastAPI's Query defaults.
    if not isinstance(page, int):
        page = 1
    if not isinstance(limit, int):
        limit = 5
    observed_at = datetime.now(timezone.utc)
    all_items: list[tuple[dict, WorkloadMetrics, ResourceRecommendation, dict]] = []
    for row in rows:
        if "cpu_millicores" not in row or "memory_mib" not in row:
            continue
        metrics, candidate, item = _recommendation_from_row(row)
        item["observed_at"] = observed_at.isoformat()
        all_items.append((row, metrics, candidate, item))

    status_rank = {"danger": 0, "warning": 1, "health": 2}
    all_items.sort(key=lambda entry: (
        status_rank.get(entry[3]["status"], 99),
        entry[3]["namespace"],
        entry[3]["workload"],
    ))
    total = len(all_items)
    start = (page - 1) * limit
    selected = all_items[start:start + limit]
    await asyncio.gather(*(
        _automatic_analysis(row, metrics, candidate, item)
        for row, metrics, candidate, item in selected
    ))
    items = [item for _row, _metrics, _candidate, item in selected]
    return {
        "source": "kubernetes",
        "metrics_source": "metrics-server",
        "generated_at": observed_at.isoformat(),
        "items": items,
        "page": page,
        "limit": limit,
        "total": total,
        "has_more": start + len(items) < total,
    }
