import asyncio

from kubepilot.api import routes


class FakeClient:
    pass


def item(name, throttle=0.0, oom=0.0):
    return {
        "namespace": "demo",
        "pod": name,
        "cpu_p95_millicores": 100.0,
        "memory_p95_mib": 200.0,
        "metrics_age_seconds": 20.0,
        "cpu_throttling_ratio": throttle,
        "oom_count_24h": oom,
    }


def test_live_recommendations_orders_danger_warning_health_before_pagination(monkeypatch):
    async def fake_workloads(_client):
        return [item("health"), item("warning", throttle=0.2), item("danger", oom=1.0)]

    monkeypatch.setattr(routes, "prometheus", lambda _cluster_id: FakeClient())
    monkeypatch.setattr(routes, "workloads", fake_workloads)

    result = asyncio.run(routes.live_recommendations(cluster_id="cluster-1", page=1, limit=5, _user=None))

    assert [entry["status"] for entry in result["items"]] == ["danger", "warning", "health"]
    assert [entry["workload"] for entry in result["items"]] == ["danger", "warning", "health"]
