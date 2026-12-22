import asyncio

from kubepilot.api import monitoring


def test_workloads_returns_kubernetes_metrics_server_contract(monkeypatch):
    rows = [
        {
            "namespace": "kube-system",
            "pod": "coredns-0",
            "cpu_millicores": 2.0,
            "memory_mib": 16.0,
            "metrics_age_seconds": 30.0,
            "oom_count_24h": None,
            "cpu_throttling_ratio": None,
        },
    ]

    async def fake_workloads(_client):
        return rows

    monkeypatch.setattr(monitoring, "workloads", fake_workloads)
    monkeypatch.setattr(monitoring, "kubernetes", lambda _cluster_id=None: object())

    response = asyncio.run(monitoring.get_workloads(namespace=None, _user=None))

    assert response == {
        "items": rows,
        "source": "kubernetes",
        "metrics_source": "metrics-server",
    }
