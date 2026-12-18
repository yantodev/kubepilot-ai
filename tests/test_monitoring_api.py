import asyncio

from kubepilot.api import monitoring


def test_workloads_omits_pods_without_runtime_metric_age(monkeypatch):
    rows = [
        {
            "namespace": "kube-system",
            "pod": "coredns-0",
            "cpu_millicores": 2.0,
            "metrics_age_seconds": 30.0,
        },
        {
            "namespace": "kube-system",
            "pod": "helm-install-traefik-0",
            "cpu_request_millicores": 100.0,
        },
    ]

    async def fake_workloads(_client):
        return rows

    monkeypatch.setattr(monitoring, "workloads", fake_workloads)
    monkeypatch.setattr(monitoring, "prometheus", lambda _cluster_id=None: object())

    response = asyncio.run(monitoring.get_workloads(namespace=None, _user=None))

    assert response == {
        "items": [rows[0]],
        "source": "prometheus",
    }
