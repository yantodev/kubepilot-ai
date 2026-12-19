import asyncio

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from kubepilot.audit import store
from kubepilot.main import app
from kubepilot.security.auth import Principal, current_principal


@pytest.fixture
def cluster_client(tmp_path, monkeypatch):
    from kubepilot.api import clusters as cluster_api

    engine = create_engine(f"sqlite:///{tmp_path / 'clusters.db'}")
    store.Base.metadata.create_all(engine)
    session_local = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr(cluster_api, "SessionLocal", session_local)
    from kubepilot.core import cluster_config
    monkeypatch.setattr(cluster_config, "SessionLocal", session_local)
    app.dependency_overrides[current_principal] = lambda: Principal("admin", frozenset({"admin", "viewer", "operator"}))
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()


def test_cluster_create_list_hides_token_and_persists_prometheus_settings(cluster_client):
    response = cluster_client.post(
        "/v1/clusters",
        json={
            "name": "Production",
            "description": "Primary k3s cluster",
            "prometheus_url": "https://prometheus.example.test",
            "prometheus_token": "secret-token",
        },
    )

    assert response.status_code == 201
    created = response.json()
    assert created["name"] == "Production"
    assert created["status"] == "unknown"
    assert created["token_configured"] is True
    assert "secret-token" not in response.text

    listed = cluster_client.get("/v1/clusters")
    assert listed.status_code == 200
    assert listed.json()["items"][0]["prometheus_url"] == "https://prometheus.example.test"
    assert "prometheus_token" not in listed.text


def test_cluster_update_can_clear_token_without_exposing_it(cluster_client):
    created = cluster_client.post(
        "/v1/clusters",
        json={"name": "Staging", "prometheus_url": "http://prometheus:9090", "prometheus_token": "keep-me"},
    ).json()

    response = cluster_client.patch(
        f"/v1/clusters/{created['id']}",
        json={"name": "Staging", "prometheus_url": "http://prometheus:9090", "clear_token": True},
    )

    assert response.status_code == 200
    assert response.json()["token_configured"] is False
    assert "keep-me" not in response.text


def test_cluster_delete_removes_monitoring_target(cluster_client):
    created = cluster_client.post(
        "/v1/clusters",
        json={"name": "Temporary", "prometheus_url": "http://prometheus:9090"},
    ).json()

    assert cluster_client.delete(f"/v1/clusters/{created['id']}").status_code == 204
    assert cluster_client.get("/v1/clusters").json()["items"] == []


def test_cluster_rejects_urls_with_embedded_credentials_or_query(cluster_client):
    for url in ("https://user:pass@example.test", "https://prometheus.example.test?token=secret"):
        response = cluster_client.post(
            "/v1/clusters",
            json={"name": "Invalid", "prometheus_url": url},
        )
        assert response.status_code == 422
        assert "secret" not in response.text


def test_monitoring_requires_a_configured_cluster(monkeypatch, tmp_path):
    from kubepilot.api import monitoring

    engine = create_engine(f"sqlite:///{tmp_path / 'empty.db'}")
    store.Base.metadata.create_all(engine)
    monkeypatch.setattr(
        __import__("kubepilot.core.cluster_config", fromlist=["SessionLocal"]),
        "SessionLocal",
        sessionmaker(bind=engine, expire_on_commit=False),
    )

    async def fail_if_called(_client):
        pytest.fail("Prometheus must not be called without a configured cluster")

    monkeypatch.setattr(monitoring, "overview", fail_if_called)
    with pytest.raises(HTTPException) as error:
        asyncio.run(monitoring.get_overview(cluster_id=None, _user=None))
    assert error.value.status_code == 404
