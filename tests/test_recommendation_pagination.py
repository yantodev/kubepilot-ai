import asyncio

from kubepilot.api import routes


class FakeClient:
    pass


def row(index: int):
    return {
        "namespace": "demo",
        "pod": f"api-{index}",
        "cpu_p95_millicores": 100.0,
        "memory_p95_mib": 200.0,
        "metrics_age_seconds": 20.0,
        "cpu_throttling_ratio": 0.0,
        "oom_count_24h": 0.0,
    }


def test_live_recommendations_returns_five_items_and_page_metadata(monkeypatch):
    async def fake_workloads(_client):
        return [row(index) for index in range(23)]

    monkeypatch.setattr(routes, "prometheus", lambda _cluster_id: FakeClient())
    monkeypatch.setattr(routes, "workloads", fake_workloads)

    result = asyncio.run(routes.live_recommendations(cluster_id="cluster-1", page=2, limit=5, _user=None))

    assert len(result["items"]) == 5
    assert result["items"][0]["workload"] == "api-13"
    assert result["page"] == 2
    assert result["limit"] == 5
    assert result["total"] == 23
    assert result["has_more"] is True


def test_live_recommendations_caps_limit_at_five():
    async def fake_workloads(_client):
        return [row(index) for index in range(12)]

    monkeypatch = __import__("pytest").MonkeyPatch()
    monkeypatch.setattr(routes, "prometheus", lambda _cluster_id: FakeClient())
    monkeypatch.setattr(routes, "workloads", fake_workloads)
    try:
        result = asyncio.run(routes.live_recommendations(cluster_id="cluster-1", page=1, limit=5, _user=None))
        assert len(result["items"]) == 5
    finally:
        monkeypatch.undo()
