import math

from kubepilot.optimizer.models import ResourceRecommendation, WorkloadMetrics


def recommend_resources(
    metrics: WorkloadMetrics, cpu_safety_factor: float, memory_safety_factor: float
) -> ResourceRecommendation:
    # Deterministic candidate calculation only; this function never applies changes.
    if metrics.metrics_age_seconds > 120:
        raise ValueError("metrics are stale; refusing to calculate a recommendation")
    if metrics.slo_breach:
        return ResourceRecommendation(
            cpu_request_millicores=1,
            memory_request_mib=1,
            rationale=["SLO breach detected; investigate before tuning."],
            requires_investigation=True,
        )
    if metrics.oom_count_24h > 0:
        return ResourceRecommendation(
            cpu_request_millicores=1,
            memory_request_mib=1,
            rationale=["OOM events detected; investigate memory behavior before tuning."],
            requires_investigation=True,
        )
    cpu = math.ceil(metrics.cpu_p95_millicores * cpu_safety_factor)
    memory = math.ceil(metrics.memory_p95_mib * memory_safety_factor)
    reasons = [
        f"CPU candidate = ceil(P95 {metrics.cpu_p95_millicores}m x {cpu_safety_factor}).",
        f"Memory candidate = ceil(P95 {metrics.memory_p95_mib}Mi x {memory_safety_factor}).",
        "Validate peak traffic, startup behavior, HPA targets, and node capacity.",
    ]
    if metrics.cpu_throttling_ratio >= 0.10:
        reasons.append("CPU throttling elevated; inspect CPU limits before reducing resources.")
    return ResourceRecommendation(
        cpu_request_millicores=cpu,
        memory_request_mib=memory,
        rationale=reasons,
    )
