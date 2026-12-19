import asyncio
import json

from kubepilot.api import routes


class FakeLLM:
    async def complete(self, _prompt):
        return json.dumps({
            "summary": "Review the CPU request before changing it.",
            "priority": "medium",
            "confidence": "high",
            "risks": ["Validate peak traffic."],
            "next_steps": ["Review HPA behavior."],
        })


def test_ai_analysis_endpoint_uses_fresh_deterministic_evidence(monkeypatch):
    async def fake_workloads(_client):
        return [{
            "namespace": "payments",
            "pod": "checkout-7d9c",
            "cpu_p95_millicores": 250.0,
            "memory_p95_mib": 430.0,
            "metrics_age_seconds": 30.0,
            "cpu_request_millicores": 500.0,
            "memory_request_mib": 768.0,
            "cpu_throttling_ratio": 0.02,
            "oom_count_24h": 0.0,
        }]

    monkeypatch.setattr(routes, "workloads", fake_workloads)
    monkeypatch.setattr(routes, "prometheus", lambda _cluster_id: object())
    monkeypatch.setattr(routes, "llm_client", lambda: FakeLLM())

    body = routes.AIAnalysisRequest(
        cluster_id="cluster-1",
        namespace="payments",
        workload="checkout-7d9c",
    )
    result = asyncio.run(routes.analyze_recommendation(body, _user=None))

    assert result["analysis"]["source"] == "llm"
    assert result["recommendation"]["cpu_request_millicores"] == 325
    assert result["recommendation"]["memory_request_mib"] == 516
    assert result["cluster_id"] == "cluster-1"


def test_ai_analysis_endpoint_rejects_unknown_workload(monkeypatch):
    async def fake_workloads(_client):
        return []

    monkeypatch.setattr(routes, "workloads", fake_workloads)
    monkeypatch.setattr(routes, "prometheus", lambda _cluster_id: object())

    body = routes.AIAnalysisRequest(cluster_id="cluster-1", namespace="payments", workload="missing")
    result = asyncio.run(_call_and_capture(routes.analyze_recommendation, body))
    assert result.status_code == 404


async def _call_and_capture(handler, body):
    from fastapi import HTTPException

    try:
        await handler(body, _user=None)
    except HTTPException as exc:
        return exc
    raise AssertionError("handler did not raise HTTPException")
