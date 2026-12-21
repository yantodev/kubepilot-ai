from kubepilot.api import routes


def test_missing_oom_evidence_is_not_reported_as_zero_to_dashboard():
    row = {"namespace": "demo", "pod": "api", "cpu_p95_millicores": 100,
           "memory_p95_mib": 100, "metrics_age_seconds": 10}
    _metrics, _candidate, item = routes._recommendation_from_row(row)
    assert item["metrics"]["oom_count_24h"] is None
