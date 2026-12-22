import asyncio
import json

import httpx
import pytest

from kubepilot.ai.analysis import analyze_evidence
from kubepilot.ai.client import (
    AIClient,
    AIConfigurationError,
    HolmesClient,
    parse_response_text,
)
from kubepilot.optimizer.models import ResourceRecommendation


def sample_metrics(**overrides):
    data = {
        "namespace": "payments",
        "workload": "checkout-7d9c",
        "cpu_millicores": 250.0,
        "memory_mib": 430.0,
        "metrics_age_seconds": 30.0,
        "cpu_request_millicores": 500.0,
        "memory_request_mib": 768.0,
        "cpu_throttling_ratio": 0.02,
        "oom_count_24h": 0,
    }
    data.update(overrides)
    return data


def test_parse_responses_api_text():
    payload = {
        "output": [{"type": "message", "content": [{"type": "output_text", "text": "{\"summary\":\"Looks safe\"}"}]}]
    }
    assert parse_response_text(payload) == '{"summary":"Looks safe"}'


def test_parse_chat_completion_text():
    payload = {"choices": [{"message": {"content": "{\"summary\":\"Looks safe\"}"}}]}
    assert parse_response_text(payload) == '{"summary":"Looks safe"}'


def test_ai_analysis_keeps_deterministic_candidate_and_normalizes_llm_fields(monkeypatch):
    async def fake_complete(_prompt):
        return json.dumps({
            "summary": "CPU request is above the observed current usage and can be reviewed.",
            "priority": "medium",
            "confidence": "high",
            "risks": ["Validate peak traffic before reducing the request."],
            "next_steps": ["Review HPA behavior."],
        })

    class FakeClient:
        complete = staticmethod(fake_complete)

    metrics = sample_metrics()
    deterministic = ResourceRecommendation(
        cpu_request_millicores=325,
        memory_request_mib=516,
        rationale=["deterministic evidence"],
    )
    result = asyncio.run(analyze_evidence(FakeClient(), metrics, deterministic))

    assert result["analysis"]["priority"] == "medium"
    assert result["analysis"]["confidence"] == "high"
    assert result["recommendation"] == deterministic.model_dump()
    assert result["analysis"]["source"] == "llm"


def test_ai_analysis_rejects_llm_numeric_authority(monkeypatch):
    async def fake_complete(_prompt):
        return json.dumps({
            "summary": "Use 999m CPU.",
            "priority": "high",
            "confidence": "high",
            "cpu_request_millicores": 999,
            "risks": [],
            "next_steps": [],
        })

    class FakeClient:
        complete = staticmethod(fake_complete)

    deterministic = ResourceRecommendation(
        cpu_request_millicores=325,
        memory_request_mib=516,
        rationale=["deterministic evidence"],
    )
    result = asyncio.run(analyze_evidence(FakeClient(), sample_metrics(), deterministic))

    assert result["recommendation"]["cpu_request_millicores"] == 325
    assert "cpu_request_millicores" not in result["analysis"]


def test_ai_client_requires_configuration():
    with pytest.raises(AIConfigurationError):
        AIClient(base_url="", api_key="", model="")


def test_ai_client_posts_responses_payload():
    requests = []

    async def handler(request):
        requests.append(request)
        return httpx.Response(200, json={"output": [{"type": "message", "content": [{"type": "output_text", "text": "{}"}]}]})

    transport = httpx.MockTransport(handler)
    client = AIClient(
        base_url="https://ai.example.test/v1",
        api_key="test-key",
        model="test-model",
        wire_api="responses",
        transport=transport,
    )

    assert asyncio.run(client.complete("hello")) == "{}"
    assert requests[0].url.path == "/v1/responses"
    assert requests[0].headers["authorization"] == "Bearer test-key"
    assert json.loads(requests[0].content)["model"] == "test-model"


def test_holmes_client_posts_structured_chat_request():
    requests = []

    async def handler(request):
        requests.append(request)
        return httpx.Response(
            200,
            json={"analysis": json.dumps({"summary": "Looks safe"})},
        )

    client = HolmesClient(
        base_url="http://holmes.test:5050",
        api_key="holmes-key",
        model="codex-lb",
        transport=httpx.MockTransport(handler),
    )

    assert asyncio.run(client.complete("analyze this evidence")) == '{"summary": "Looks safe"}'

    assert requests[0].url.path == "/api/chat"
    assert requests[0].headers["x-api-key"] == "holmes-key"
    payload = json.loads(requests[0].content)
    assert payload["model"] == "codex-lb"
    assert payload["ask"] == "analyze this evidence"
    assert payload["response_format"]["type"] == "json_schema"
