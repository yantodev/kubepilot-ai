import math

from kubepilot.optimizer.models import ResourceRecommendation, WorkloadMetrics


def recommendation_status(metrics: WorkloadMetrics, recommendation: ResourceRecommendation,
                          metrics_max_age_seconds: int = 120) -> str:
    """Classify evidence for UI urgency; never changes numeric recommendations."""
    if (metrics.metrics_age_seconds > metrics_max_age_seconds
            or metrics.oom_count_24h is None
            or metrics.oom_count_24h > 0
            or recommendation.requires_investigation):
        return "danger"
    if metrics.cpu_throttling_ratio is not None and metrics.cpu_throttling_ratio >= 0.10:
        return "warning"
    return "health"


def recommend_resources(
    metrics: WorkloadMetrics, cpu_safety_factor: float, memory_safety_factor: float,
    metrics_max_age_seconds: int = 120,
) -> ResourceRecommendation:
    if metrics.metrics_age_seconds > metrics_max_age_seconds:
        raise ValueError("metrics are stale; refusing to calculate a recommendation")
    if metrics.slo_breach:
        return ResourceRecommendation(
            rationale=["SLO breach detected; investigate before tuning."],
            requires_investigation=True,
        )
    if metrics.oom_count_24h is not None and metrics.oom_count_24h > 0:
        return ResourceRecommendation(
            rationale=["OOM events detected; investigate memory behavior before tuning."],
            requires_investigation=True,
        )
    cpu = math.ceil(metrics.cpu_millicores * cpu_safety_factor)
    memory = math.ceil(metrics.memory_mib * memory_safety_factor)
    reasons = [
        f"CPU candidate = ceil(current usage {metrics.cpu_millicores}m x {cpu_safety_factor}).",
        f"Memory candidate = ceil(current usage {metrics.memory_mib}Mi x {memory_safety_factor}).",
        "Current usage is not historical P95; validate peak traffic, startup behavior, HPA targets, and node capacity.",
    ]
    if metrics.cpu_throttling_ratio is not None and metrics.cpu_throttling_ratio >= 0.10:
        reasons.append("CPU throttling elevated; inspect CPU limits before reducing resources.")
    return ResourceRecommendation(
        cpu_request_millicores=cpu,
        memory_request_mib=memory,
        rationale=reasons,
    )
