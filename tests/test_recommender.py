import pytest

from kubepilot.optimizer.models import WorkloadMetrics
from kubepilot.optimizer.recommender import recommend_resources


def sample(**overrides):
    data = {
        "namespace": "demo",
        "workload": "api",
        "cpu_millicores": 250,
        "memory_mib": 430,
        "metrics_age_seconds": 30,
    }
    data.update(overrides)
    return WorkloadMetrics(**data)


def test_deterministic_candidate():
    result = recommend_resources(sample(), 1.3, 1.2)
    assert result.cpu_request_millicores == 325
    assert result.memory_request_mib == 516


def test_stale_metrics_fail_closed():
    with pytest.raises(ValueError, match="stale"):
        recommend_resources(sample(metrics_age_seconds=300), 1.3, 1.2)


def test_slo_breach_blocks_tuning():
    assert recommend_resources(sample(slo_breach=True), 1.3, 1.2).requires_investigation


def test_oom_blocks_tuning():
    assert recommend_resources(sample(oom_count_24h=1), 1.3, 1.2).requires_investigation


def test_missing_oom_history_is_not_treated_as_zero():
    result = recommend_resources(sample(), 1.3, 1.2)
    assert not result.requires_investigation


def test_configured_freshness_boundary_is_used():
    assert recommend_resources(sample(metrics_age_seconds=60), 1.3, 1.2, 60).cpu_request_millicores
    with pytest.raises(ValueError, match="stale"):
        recommend_resources(sample(metrics_age_seconds=61), 1.3, 1.2, 60)


@pytest.mark.parametrize("value", [float("nan"), float("inf")])
def test_nonfinite_metrics_are_rejected(value):
    with pytest.raises(ValueError):
        sample(cpu_millicores=value)
