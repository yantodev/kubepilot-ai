import asyncio
import stat

import httpx
import pytest
from fastapi.testclient import TestClient

from kubepilot.core.config import Settings
from kubepilot.main import app
from kubepilot.security.auth import Principal, current_principal


@pytest.fixture
def setup_client(tmp_path, monkeypatch):
    from kubepilot.core import prometheus_config

    settings = Settings(_env_file=None, prometheus_url="http://localhost:9090",
                        prometheus_config_file=tmp_path / "prometheus.json")
    monkeypatch.setattr(prometheus_config, "get_settings", lambda: settings)
    app.dependency_overrides[current_principal] = lambda: Principal("tester", frozenset({"admin"}))
    with TestClient(app) as client:
        yield client, settings
    app.dependency_overrides.clear()


def test_setup_persists_private_configuration_without_exposing_token(setup_client):
    client, settings = setup_client
    response = client.post("/v1/monitoring/prometheus/config", json={
        "prometheus_url": "http://127.0.0.1:9090", "prometheus_token": "test-prometheus-token",
    })
    assert response.status_code == 200
    assert response.json()["token_configured"] is True
    assert "test-prometheus-token" not in response.text
    assert stat.S_IMODE(settings.prometheus_config_file.stat().st_mode) == 0o600
    response = client.get("/v1/monitoring/prometheus/config")
    assert response.json()["prometheus_url"] == "http://127.0.0.1:9090"
    assert response.json()["source"] == "setup"
    assert "test-prometheus-token" not in response.text
    from kubepilot.api.monitoring import prometheus
    effective = prometheus()
    assert effective.base_url == "http://127.0.0.1:9090/"
    assert effective.bearer_token.get_secret_value() == "test-prometheus-token"


def test_empty_token_preserves_and_explicit_clear_removes_token(setup_client):
    client, _ = setup_client
    body = {"prometheus_url": "http://localhost:9090", "prometheus_token": "keep-me"}
    assert client.post("/v1/monitoring/prometheus/config", json=body).status_code == 200
    body["prometheus_token"] = ""
    assert client.post("/v1/monitoring/prometheus/config", json=body).json()["token_configured"]
    body["clear_token"] = True
    assert not client.post("/v1/monitoring/prometheus/config", json=body).json()["token_configured"]


def test_changed_target_cannot_inherit_old_token(setup_client):
    client, _ = setup_client
    client.post("/v1/monitoring/prometheus/config", json={
        "prometheus_url": "http://localhost:9090", "prometheus_token": "private-token",
    })
    response = client.post("/v1/monitoring/prometheus/config", json={"prometheus_url": "http://127.0.0.1:9090"})
    assert response.status_code == 422
    assert "private-token" not in response.text
    assert client.get("/v1/monitoring/prometheus/config").json()["prometheus_url"] == "http://localhost:9090"


@pytest.mark.parametrize("url", [
    "ftp://localhost:9090", "http://169.254.169.254", "https://other.example.test",
    "https://user:password@localhost:9090", "http://localhost:9090?token=secret", "http://[",
    "http://localhost:0", "http://localhost:9090/#fragment",
])
def test_setup_rejects_unsafe_or_unapproved_urls(setup_client, url):
    client, settings = setup_client
    response = client.post("/v1/monitoring/prometheus/config", json={"prometheus_url": url})
    assert response.status_code == 422
    assert not settings.prometheus_config_file.exists()


@pytest.mark.parametrize("body", [
    {"prometheus_url": "http://localhost:9090", "prometheus_token": "secret\r\ninjection"},
    {"prometheus_url": "http://localhost:9090", "prometheus_token": "secret", "extra": "secret"},
    {"prometheus_url": "http://localhost:9090", "prometheus_token": {"secret": "value"}},
    {"prometheus_url": "http://localhost:9090", "clear_token": "yes"},
])
def test_validation_errors_never_echo_request_secrets(setup_client, body):
    client, _ = setup_client
    response = client.post("/v1/monitoring/prometheus/config", json=body)
    assert response.status_code == 422
    assert "secret" not in response.text


@pytest.mark.parametrize("method,path", [
    ("get", "/v1/monitoring/prometheus/config"),
    ("post", "/v1/monitoring/prometheus/config"),
    ("post", "/v1/monitoring/prometheus/test"),
])
def test_monitoring_viewer_cannot_manage_prometheus_setup(setup_client, method, path):
    client, _ = setup_client
    app.dependency_overrides[current_principal] = lambda: Principal("viewer", frozenset({"viewer"}))
    response = getattr(client, method)(path)
    assert response.status_code == 403


def test_connection_test_uses_unsaved_token_and_does_not_persist(setup_client, monkeypatch):
    from kubepilot.observability.prometheus import PrometheusClient

    client, settings = setup_client
    seen = []

    async def query(self, expression):
        seen.append((self.base_url, self.bearer_token.get_secret_value(), expression))
        return {"resultType": "vector", "result": [{"metric": {}, "value": [1, "1"]}]}

    monkeypatch.setattr(PrometheusClient, "query", query)
    response = client.post("/v1/monitoring/prometheus/test", json={
        "prometheus_url": "http://localhost:9090", "prometheus_token": "unsaved-token",
    })
    assert response.status_code == 200
    assert response.json()["status"] == "connected"
    assert seen == [("http://localhost:9090/", "unsaved-token", "vector(1)")]
    assert not settings.prometheus_config_file.exists()


def test_connection_failure_is_sanitized_and_does_not_change_config(setup_client, monkeypatch):
    from kubepilot.observability.prometheus import PrometheusClient

    client, settings = setup_client

    async def query(self, expression):
        raise RuntimeError("private-token upstream details")

    monkeypatch.setattr(PrometheusClient, "query", query)
    response = client.post("/v1/monitoring/prometheus/test", json={"prometheus_url": "http://localhost:9090"})
    assert response.status_code == 503
    assert "private-token" not in response.text
    assert not settings.prometheus_config_file.exists()


def test_corrupt_saved_configuration_fails_closed(setup_client):
    client, settings = setup_client
    settings.prometheus_config_file.write_text('{"bad":"private-token"}')
    settings.prometheus_config_file.chmod(0o600)
    response = client.get("/v1/monitoring/prometheus/config")
    assert response.status_code == 503
    assert "private-token" not in response.text


def test_failed_atomic_save_preserves_previous_configuration(setup_client, monkeypatch):
    from kubepilot.core import prometheus_config

    client, settings = setup_client
    body = {"prometheus_url": "http://localhost:9090", "prometheus_token": "previous-token"}
    assert client.post("/v1/monitoring/prometheus/config", json=body).status_code == 200

    def replace_failed(*args):
        raise OSError("Disk full")

    monkeypatch.setattr(prometheus_config.os, "replace", replace_failed)
    body["prometheus_token"] = "replacement-token"
    response = client.post("/v1/monitoring/prometheus/config", json=body)
    assert response.status_code == 503
    current, _ = prometheus_config.effective_connection()
    assert current.prometheus_token.get_secret_value() == "previous-token"
    assert not list(settings.prometheus_config_file.parent.glob(".prometheus-*"))


@pytest.mark.parametrize("action", ["config", "test"])
def test_oversized_setup_is_rejected_without_echoing_body(setup_client, action):
    client, _ = setup_client
    response = client.post(f"/v1/monitoring/prometheus/{action}",
                           content='{"prometheus_token":"' + "a" * 32768 + '"}',
                           headers={"Content-Type": "application/json"})
    assert response.status_code == 413
    assert "aaaa" not in response.text


def test_remote_auth_requires_https_and_explicit_host_allowlist(setup_client):
    client, settings = setup_client
    settings.prometheus_allowed_hosts = "metrics.example.test"
    body = {"prometheus_url": "http://metrics.example.test", "prometheus_token": "test-token"}
    assert client.post("/v1/monitoring/prometheus/config", json=body).status_code == 422
    body["prometheus_url"] = "https://metrics.example.test/prometheus"
    response = client.post("/v1/monitoring/prometheus/config", json=body)
    assert response.status_code == 200
    assert response.json()["prometheus_url"] == body["prometheus_url"]


def test_environment_prometheus_token_is_used_without_exposing_it(setup_client):
    from pydantic import SecretStr

    from kubepilot.core.prometheus_config import prometheus_client

    client, settings = setup_client
    settings.prometheus_bearer_token = SecretStr("environment-token")
    response = client.get("/v1/monitoring/prometheus/config")
    assert response.json()["token_configured"] is True
    assert "environment-token" not in response.text
    assert prometheus_client().bearer_token.get_secret_value() == "environment-token"


def test_unicode_url_with_maximum_token_remains_readable_after_save(setup_client):
    client, settings = setup_client
    url = "http://localhost:9090/" + "\U0001f600" * 2000
    response = client.post("/v1/monitoring/prometheus/config", json={
        "prometheus_url": url, "prometheus_token": "a" * 16384,
    })
    assert response.status_code == 200
    assert settings.prometheus_config_file.stat().st_size <= 32768
    response = client.get("/v1/monitoring/prometheus/config")
    assert response.status_code == 200
    assert response.json()["prometheus_url"] == url


def test_prometheus_client_sends_bearer_without_following_redirects(monkeypatch):
    from kubepilot.observability import prometheus

    factory = httpx.AsyncClient
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"status": "success", "data": {"result": []}})

    def transport_client(**kwargs):
        assert kwargs["trust_env"] is False
        assert kwargs["follow_redirects"] is False
        return factory(**kwargs, transport=httpx.MockTransport(handler))

    monkeypatch.setattr(prometheus.httpx, "AsyncClient", transport_client)
    adapter = prometheus.PrometheusClient("https://metrics.example.test/prometheus", bearer_token="test-token")
    assert "test-token" not in repr(adapter)
    asyncio.run(adapter.query("up"))
    assert str(seen[0].url).startswith("https://metrics.example.test/prometheus/api/v1/query")
    assert seen[0].headers["authorization"] == "Bearer test-token"
    assert "test-token" not in str(seen[0].url)
