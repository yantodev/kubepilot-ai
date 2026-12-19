import asyncio

from kubepilot.api import routes


class FakeClient:
    pass


def make_row(name, throttle=0.0, oom=0.0):
    return {
        "namespace": "demo",
        "pod": name,
        "cpu_p95_millicores": 100.0,
        "memory_p95_mib": 200.0,
        "metrics_age_seconds": 20.0,
        "cpu_throttling_ratio": throttle,
        "oom_count_24h": oom,
    }


def test_only_warning_and_danger_items_are_analyzed(monkeypatch):
    calls = []

    async def fake_workloads(_client):
        return [make_row("health", 0.0), make_row("warning", 0.2), make_row("danger", 0.0, 1.0)]

    async def fake_analyze(_client, evidence, recommendation):
        calls.append(evidence["workload"])
        return {"analysis": {"summary": "ok"}}

    monkeypatch.setattr(routes, "prometheus", lambda _cluster_id: FakeClient())
    monkeypatch.setattr(routes, "workloads", fake_workloads)
    monkeypatch.setattr(routes, "analyze_evidence", fake_analyze)
    monkeypatch.setattr(routes, "llm_client", lambda: FakeClient())

    result = asyncio.run(routes.live_recommendations(cluster_id="cluster-1", page=1, limit=5, _user=None))

    assert set(calls) == {"warning", "danger"}
    statuses = {item["workload"]: item["status"] for item in result["items"]}
    assert statuses == {"health": "health", "warning": "warning", "danger": "danger"}
    assert "analysis" not in next(item for item in result["items"] if item["workload"] == "health")
    assert all("analysis" in item for item in result["items"] if item["workload"] != "health")
