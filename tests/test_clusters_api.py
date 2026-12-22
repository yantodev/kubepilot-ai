import base64

import pytest
import yaml
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from kubepilot.audit import store
from kubepilot.core.config import Settings
from kubepilot.main import app
from kubepilot.security.auth import Principal, current_principal


def sample_kubeconfig() -> str:
    return yaml.safe_dump({
        "apiVersion": "v1", "kind": "Config", "current-context": "production",
        "clusters": [{"name": "production", "cluster": {
            "server": "https://kubernetes.example.test:6443",
            "certificate-authority-data": base64.b64encode(b"test-ca").decode(),
        }}],
        "contexts": [{"name": "production", "context": {"cluster": "production", "user": "operator"}}],
        "users": [{"name": "operator", "user": {"token": "secret-token"}}],
    }, sort_keys=False)


@pytest.fixture
def cluster_client(tmp_path, monkeypatch):
    from kubepilot.api import clusters as cluster_api
    from kubepilot.core import cluster_config, kubernetes

    engine = create_engine(f"sqlite:///{tmp_path / 'clusters.db'}")
    store.Base.metadata.create_all(engine)
    session_local = sessionmaker(bind=engine, expire_on_commit=False)
    settings = Settings(_env_file=None, kubeconfig_encryption_key=Fernet.generate_key().decode())
    monkeypatch.setattr(store, "_engine", engine)
    monkeypatch.setattr(store, "SessionLocal", session_local)
    monkeypatch.setattr(cluster_api, "SessionLocal", session_local)
    monkeypatch.setattr(cluster_config, "SessionLocal", session_local)
    monkeypatch.setattr(kubernetes, "get_settings", lambda: settings)
    monkeypatch.setattr(cluster_api, "get_settings", lambda: settings)
    app.dependency_overrides[current_principal] = lambda: Principal("admin", frozenset({"admin", "viewer", "operator"}))
    with TestClient(app) as client:
        yield client, session_local
    app.dependency_overrides.clear()


def test_cluster_create_list_hides_kubeconfig_and_persists_context(cluster_client):
    client, session_local = cluster_client
    kubeconfig = sample_kubeconfig()
    response = client.post("/v1/clusters", json={
        "name": "Production", "description": "Primary k3s cluster", "kubeconfig": kubeconfig,
    })

    assert response.status_code == 201
    created = response.json()
    assert created["name"] == "Production"
    assert created["kube_context"] == "production"
    assert created["kubeconfig_configured"] is True
    assert "secret-token" not in response.text
    with session_local() as db:
        row = db.get(store.Cluster, created["id"])
        assert row.kubeconfig_ciphertext != kubeconfig
        assert "secret-token" not in row.kubeconfig_ciphertext

    listed = client.get("/v1/clusters")
    assert listed.status_code == 200
    assert listed.json()["items"][0]["kubeconfig_configured"] is True
    assert "secret-token" not in listed.text


def test_cluster_update_can_clear_kubeconfig_without_exposing_it(cluster_client):
    client, _ = cluster_client
    created = client.post("/v1/clusters", json={"name": "Staging", "kubeconfig": sample_kubeconfig()}).json()

    response = client.patch(f"/v1/clusters/{created['id']}", json={"clear_kubeconfig": True})

    assert response.status_code == 200
    assert response.json()["kubeconfig_configured"] is False
    assert "secret-token" not in response.text


def test_cluster_rejects_exec_credentials(cluster_client):
    client, _ = cluster_client
    document = yaml.safe_load(sample_kubeconfig())
    document["users"][0]["user"] = {"exec": {"command": "rancher"}}

    response = client.post("/v1/clusters", json={"name": "Rancher", "kubeconfig": yaml.safe_dump(document)})

    assert response.status_code == 422
    assert "exec credential plugins" in response.json()["detail"]


def test_cluster_delete_removes_kubernetes_target(cluster_client):
    client, _ = cluster_client
    created = client.post("/v1/clusters", json={"name": "Temporary", "kubeconfig": sample_kubeconfig()}).json()

    assert client.delete(f"/v1/clusters/{created['id']}").status_code == 204
    assert client.get("/v1/clusters").json()["items"] == []
