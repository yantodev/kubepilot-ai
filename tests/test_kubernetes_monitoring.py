import asyncio

import pytest

from kubepilot.observability import monitoring


class FakeKubernetesClient:
    async def version(self):
        return {"major": "1", "minor": "31"}

    async def nodes(self):
        return {"items": [
            {"metadata": {"name": "node-a"}, "status": {"conditions": [{"type": "Ready", "status": "True"}]}},
            {"metadata": {"name": "node-b"}, "status": {"conditions": [{"type": "Ready", "status": "False"}]}},
        ]}

    async def pods(self):
        return {"items": [{
            "metadata": {"namespace": "demo", "name": "api-123"},
            "status": {"phase": "Running"},
            "spec": {"containers": [
                {"resources": {"requests": {"cpu": "500m", "memory": "1Gi"}}},
                {"resources": {"requests": {"cpu": "250m", "memory": "128Mi"}}},
            ]},
        }, {
            "metadata": {"namespace": "demo", "name": "pending-123"},
            "status": {"phase": "Pending"},
            "spec": {"containers": []},
        }]}

    async def node_metrics(self):
        return {"items": [
            {"metadata": {"name": "node-a"}, "timestamp": "2099-01-01T00:00:00Z", "usage": {"cpu": "2", "memory": "2Gi"}},
            {"metadata": {"name": "node-b"}, "timestamp": "2099-01-01T00:00:00Z", "usage": {"cpu": "500m", "memory": "1Gi"}},
        ]}

    async def pod_metrics(self):
        return {"items": [{
            "metadata": {"namespace": "demo", "name": "api-123"},
            "timestamp": "2099-01-01T00:00:00Z",
            "containers": [{"name": "api", "usage": {"cpu": "125m", "memory": "256Mi"}}],
        }]}


def test_overview_uses_kubernetes_and_metrics_server(monkeypatch):
    monkeypatch.setattr(monitoring, "_now", lambda: 4070908800.0)

    result = asyncio.run(monitoring.overview(FakeKubernetesClient()))

    assert result["source"] == "kubernetes"
    assert result["cpu_cores"] == 2.5
    assert result["memory_mib"] == 3072.0
    assert result["nodes_ready"] == 1
    assert result["nodes_total"] == 2
    assert result["pods_running"] == 1
    assert result["pods_pending"] == 1


def test_workloads_returns_current_usage_and_requests_without_p95(monkeypatch):
    monkeypatch.setattr(monitoring, "_now", lambda: 4070908800.0)

    rows = asyncio.run(monitoring.workloads(FakeKubernetesClient(), strict=True, max_age_seconds=120))

    assert rows == [{
        "namespace": "demo",
        "pod": "api-123",
        "cpu_millicores": 125.0,
        "memory_mib": 256.0,
        "cpu_request_millicores": 750.0,
        "memory_request_mib": 1152.0,
        "metrics_age_seconds": 0.0,
        "oom_count_24h": None,
        "cpu_throttling_ratio": None,
    }]
    assert "cpu_p95_millicores" not in rows[0]
    assert "memory_p95_mib" not in rows[0]


def test_strict_workloads_reject_duplicate_pod_metrics(monkeypatch):
    client = FakeKubernetesClient()
    original = client.pod_metrics

    async def duplicate():
        payload = await original()
        payload["items"].append(payload["items"][0])
        return payload

    client.pod_metrics = duplicate
    monkeypatch.setattr(monitoring, "_now", lambda: 4070908800.0)

    with pytest.raises(ValueError, match="duplicate"):
        asyncio.run(monitoring.workloads(client, strict=True))
