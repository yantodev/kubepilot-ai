"""Fail-closed validation tests for the Hermes dashboard telemetry adapter."""

import asyncio
import importlib.util
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI

PLUGIN_API = Path(__file__).resolve().parents[1] / "plugins/hermes/kubepilot/dashboard/plugin_api.py"


@pytest.fixture
def dashboard_api():
    spec = importlib.util.spec_from_file_location("kubepilot_dashboard_plugin_api_test", PLUGIN_API)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def plugin_request(module, method, path, **kwargs):
    app = FastAPI()
    app.include_router(module.router)

    async def send():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://hermes.test") as client:
            return await client.request(method, path, **kwargs)

    return asyncio.run(send())


def overview_payload(**overrides):
    payload = {
        "observed_at": datetime.now(timezone.utc).isoformat(),
        "source": "prometheus",
        "cpu_cores": 1.25,
        "memory_mib": 512.0,
        "pods_running": 3,
        "pods_pending": 0,
        "nodes_ready": 1,
        "nodes_total": 1,
    }
    payload.update(overrides)
    return payload


def workload_payload(**overrides):
    item = {
        "namespace": "demo",
        "pod": "web-0",
        "cpu_millicores": 25.0,
        "memory_mib": 64.0,
        "cpu_p95_millicores": 40.0,
        "memory_p95_mib": 72.0,
        "metrics_age_seconds": 12.0,
        "cpu_request_millicores": 100.0,
        "memory_request_mib": 128.0,
        "cpu_throttling_ratio": 0.0,
        "oom_count_24h": 0,
    }
    item.update(overrides)
    return {"source": "prometheus", "items": [item]}


@pytest.mark.parametrize(
    "url",
    ["http://metrics.example.test", "ftp://127.0.0.1:8000", "https://user:pass@example.test", "http://["],
)
def test_dashboard_refuses_unsafe_or_remote_http_configuration(dashboard_api, monkeypatch, url):
    monkeypatch.setenv("KUBEPILOT_API_URL", url)
    with pytest.raises(dashboard_api.TelemetryUnavailable):
        dashboard_api._settings()


def test_dashboard_allows_loopback_development_configuration_without_token(dashboard_api, monkeypatch):
    monkeypatch.setenv("KUBEPILOT_API_URL", "http://127.0.0.1:8000")
    monkeypatch.delenv("KUBEPILOT_API_TOKEN", raising=False)
    base_url, timeout, max_age, token = dashboard_api._settings()
    assert (base_url, timeout, max_age, token) == ("http://127.0.0.1:8000", 10.0, 180, None)


def test_dashboard_requires_token_for_remote_https(dashboard_api, monkeypatch):
    monkeypatch.setenv("KUBEPILOT_API_URL", "https://metrics.example.test")
    monkeypatch.delenv("KUBEPILOT_API_TOKEN", raising=False)
    with pytest.raises(dashboard_api.TelemetryUnavailable):
        dashboard_api._settings()


@pytest.mark.parametrize("token", [" ", "Bearer bad", "bad\\r\\nx-header: value", "ü"])
def test_dashboard_rejects_malformed_bearer_token(dashboard_api, monkeypatch, token):
    monkeypatch.setenv("KUBEPILOT_API_URL", "https://metrics.example.test")
    monkeypatch.setenv("KUBEPILOT_API_TOKEN", token)
    with pytest.raises(dashboard_api.TelemetryUnavailable):
        dashboard_api._settings()


def test_dashboard_config_exposes_safe_setup_state_without_token(dashboard_api, monkeypatch):
    monkeypatch.setenv("KUBEPILOT_API_URL", "http://127.0.0.1:8000")
    monkeypatch.setenv("KUBEPILOT_API_TOKEN", "safe-test-token")
    result = asyncio.run(dashboard_api.config())
    assert result["ok"] is True
    assert result["data"]["api_url"] == "http://127.0.0.1:8000"
    assert result["data"]["token_configured"] is True
    assert "safe-test-token" not in json.dumps(result)


def test_overview_accepts_fresh_prometheus_snapshot(dashboard_api):
    payload = overview_payload()
    dashboard_api._validate_overview(payload, 180)


@pytest.mark.parametrize(
    "payload",
    [
        overview_payload(observed_at=(datetime.now(timezone.utc) - timedelta(seconds=181)).isoformat()),
        overview_payload(observed_at=(datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()),
        overview_payload(observed_at="not-a-timestamp"),
        overview_payload(source="static-fixture"),
        overview_payload(cpu_cores=float("nan")),
        overview_payload(nodes_ready=2, nodes_total=1),
    ],
)
def test_overview_rejects_stale_malformed_or_contradictory_snapshot(dashboard_api, payload):
    with pytest.raises(dashboard_api.TelemetryUnavailable):
        dashboard_api._validate_overview(payload, 180)


def test_workloads_allow_oom_evidence_for_ui_warning(dashboard_api):
    payload = workload_payload(oom_count_24h=2)
    dashboard_api._validate_workloads(payload, 180)
    assert payload["items"][0]["oom_count_24h"] == 2


@pytest.mark.parametrize(
    "item",
    [
        {"metrics_age_seconds": 181},
        {"cpu_throttling_ratio": 1.01},
        {"oom_count_24h": 0.5},
        {"cpu_millicores": float("inf")},
    ],
)
def test_workloads_reject_stale_invalid_or_out_of_bounds_evidence(dashboard_api, item):
    payload = workload_payload(**item)
    with pytest.raises(dashboard_api.TelemetryUnavailable):
        dashboard_api._validate_workloads(payload, 180)


def test_dashboard_forwards_prometheus_setup_to_fixed_upstream_path(dashboard_api, monkeypatch):
    seen = []

    async def api_json(path, *, method="GET", body=None):
        seen.append((path, method, body))
        return {"prometheus_url": "http://localhost:9090", "token_configured": True,
                "source": "setup", "allowed_hosts": ["localhost"]}

    monkeypatch.setattr(dashboard_api, "_api_json", api_json)
    response = plugin_request(dashboard_api, "POST", "/prometheus-config", json={
        "prometheus_url": "http://localhost:9090", "prometheus_token": "fake-secret",
    })
    assert response.status_code == 200
    assert response.json()["data"]["token_configured"] is True
    assert "fake-secret" not in response.text
    assert response.headers["cache-control"] == "no-store"
    assert seen[0][0:2] == ("/v1/monitoring/prometheus/config", "POST")
    assert seen[0][2]["prometheus_token"] == "fake-secret"


def test_dashboard_setup_refuses_cross_site_or_non_json_writes(dashboard_api, monkeypatch):
    async def forbidden(*args, **kwargs):
        pytest.fail("invalid setup request reached KubePilot")

    monkeypatch.setattr(dashboard_api, "_api_json", forbidden)
    response = plugin_request(dashboard_api, "POST", "/prometheus-config", content="token=fake-secret")
    assert response.status_code == 415
    response = plugin_request(dashboard_api, "POST", "/prometheus-config", json={}, headers={"Origin": "https://untrusted.example.test"})
    assert response.status_code == 403


def test_dashboard_setup_never_relays_upstream_secrets(dashboard_api, monkeypatch):
    async def api_json(*args, **kwargs):
        return {"prometheus_url": "http://localhost:9090", "token_configured": True,
                "source": "setup", "allowed_hosts": ["localhost"], "prometheus_token": "fake-secret"}

    monkeypatch.setattr(dashboard_api, "_api_json", api_json)
    response = plugin_request(dashboard_api, "GET", "/prometheus-config")
    assert response.status_code == 200
    assert "fake-secret" not in response.text
