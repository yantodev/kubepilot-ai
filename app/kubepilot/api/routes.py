from fastapi import APIRouter, HTTPException

from kubepilot.core.config import get_settings
from kubepilot.optimizer.models import WorkloadMetrics
from kubepilot.optimizer.recommender import recommend_resources
from kubepilot.policy.guardrails import apply_guardrails

router = APIRouter()
settings = get_settings()


@router.post("/v1/recommendations/resources", tags=["recommendations"])
def resource_recommendation(metrics: WorkloadMetrics) -> dict:
    try:
        candidate = recommend_resources(
            metrics, settings.cpu_safety_factor, settings.memory_safety_factor
        )
        safe = apply_guardrails(candidate, settings)
        return {
            "mode": "recommendation-only",
            "namespace": metrics.namespace,
            "workload": metrics.workload,
            "recommendation": safe.model_dump(),
            "note": "No Kubernetes resources were changed.",
        }
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
