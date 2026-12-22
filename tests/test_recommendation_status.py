from kubepilot.optimizer.models import ResourceRecommendation, WorkloadMetrics
from kubepilot.optimizer.recommender import recommendation_status


def metrics(**overrides):
    data = {
        "namespace": "demo",
        "workload": "api",
        "cpu_millicores": 250,
        "memory_mib": 430,
        "metrics_age_seconds": 30,
        "oom_count_24h": 0,
    }
    data.update(overrides)
    return WorkloadMetrics(**data)


def test_stale_metrics_are_danger():
    candidate = ResourceRecommendation(requires_investigation=True, rationale=["stale"])
    assert recommendation_status(metrics(metrics_age_seconds=300), candidate) == "danger"


def test_oom_is_danger():
    candidate = ResourceRecommendation(requires_investigation=True, rationale=["oom"])
    assert recommendation_status(metrics(oom_count_24h=1), candidate) == "danger"


def test_high_cpu_throttling_is_warning():
    candidate = ResourceRecommendation(cpu_request_millicores=325, memory_request_mib=516, rationale=[])
    assert recommendation_status(metrics(cpu_throttling_ratio=0.1), candidate) == "warning"


def test_normal_workload_is_health():
    candidate = ResourceRecommendation(cpu_request_millicores=325, memory_request_mib=516, rationale=[])
    assert recommendation_status(metrics(oom_count_24h=0), candidate) == "health"


def test_unknown_oom_history_is_danger():
    candidate = ResourceRecommendation(cpu_request_millicores=325, memory_request_mib=516, rationale=[])
    assert recommendation_status(metrics(oom_count_24h=None), candidate) == "danger"


def test_classification_uses_same_freshness_policy_as_candidate():
    candidate = ResourceRecommendation(cpu_request_millicores=325, memory_request_mib=516, rationale=[])
    assert recommendation_status(metrics(metrics_age_seconds=61), candidate, 60) == "danger"
    assert recommendation_status(metrics(metrics_age_seconds=121), candidate, 180) == "health"
