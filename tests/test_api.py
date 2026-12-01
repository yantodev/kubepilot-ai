from fastapi.testclient import TestClient

from kubepilot.main import app

client = TestClient(app)


def test_health():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_endpoint_is_recommendation_only():
    response = client.post(
        "/v1/recommendations/resources",
        json={
            "namespace": "demo",
            "workload": "api",
            "cpu_p95_millicores": 250,
            "memory_p95_mib": 430,
            "metrics_age_seconds": 30,
        },
    )
    assert response.status_code == 200
    assert response.json()["mode"] == "recommendation-only"
    assert "No Kubernetes resources were changed." in response.json()["note"]
