import asyncio

from kubepilot.api import routes


class FakeClient:
    pass


def test_live_recommendations_uses_requested_cluster(monkeypatch):
    seen = []

    def fake_prometheus(cluster_id=None):
        seen.append(cluster_id)
        return FakeClient()

    async def fake_workloads(_client):
        return []

    monkeypatch.setattr(routes, "prometheus", fake_prometheus)
    monkeypatch.setattr(routes, "workloads", fake_workloads)

    result = asyncio.run(routes.live_recommendations(cluster_id="cluster-2", _user=None))

    assert result["source"] == "prometheus"
    assert result["items"] == []
    assert result["page"] == 1
    assert result["limit"] == 5
    assert result["total"] == 0
    assert result["has_more"] is False
    assert seen == ["cluster-2"]
