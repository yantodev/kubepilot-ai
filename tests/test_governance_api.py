"""Governance requests use isolated stores and never call a real cluster or LLM."""
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from kubepilot.api import governance
from kubepilot.audit import store
from kubepilot.core import cluster_config
from kubepilot.core.config import Settings
from kubepilot.observability import monitoring
from kubepilot.policy import evidence, status
from kubepilot.security.auth import Principal, current_principal


@pytest.fixture
def governance_env(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'governance.db'}")
    store.Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr(governance, "SessionLocal", sessions)
    monkeypatch.setattr(cluster_config, "SessionLocal", sessions)
    with sessions() as db:
        db.add_all([
            store.Cluster(id="cluster-a", name="Alpha", kubeconfig_ciphertext="ciphertext", kube_context="production", created_by="test"),
            store.Cluster(id="cluster-b", name="Beta", kubeconfig_ciphertext="ciphertext", kube_context="production", created_by="test"),
        ])
        db.commit()
    settings = Settings(_env_file=None)
    monkeypatch.setattr("kubepilot.core.config.get_settings", lambda: settings)
    monkeypatch.setattr(evidence, "get_settings", lambda: settings)
    monkeypatch.setattr(evidence, "cluster_client", lambda _cluster, _timeout: object())
    monkeypatch.setattr(status, "get_settings", lambda: settings)
    telemetry = [{"namespace": "demo", "pod": "api", "cpu_millicores": 100,
                  "memory_mib": 100, "metrics_age_seconds": 10, "oom_count_24h": 0}]

    async def workloads(_client, **_kwargs):
        return telemetry

    monkeypatch.setattr(monitoring, "workloads", workloads)
    app = FastAPI()
    app.include_router(governance.router)
    actor = [Principal("operator-a", frozenset({"operator"}))]
    app.dependency_overrides[current_principal] = lambda: actor[0]
    env = SimpleNamespace(client=TestClient(app), sessions=sessions, actor=actor, settings=settings, telemetry=telemetry)
    yield env
    env.client.close()
    engine.dispose()


def proposal(**changes):
    return {
        "namespace": "demo", "workload": "api", "cpu_request_millicores": 130,
        "memory_request_mib": 120, "rationale": ["Reviewed evidence"], **changes,
    }


def test_proposal_requires_explicit_cluster(governance_env):
    response = governance_env.client.post("/v1/governance/change-requests", json=proposal())
    assert response.status_code == 422
    assert governance_env.client.get("/v1/governance/change-requests").json()["items"] == []


def test_cluster_proposal_uses_server_evidence_and_persists_cluster(governance_env, monkeypatch):
    from kubepilot.observability import monitoring

    async def telemetry(_client, **_kwargs):
        return [{"namespace": "demo", "pod": "api", "cpu_millicores": 100,
                 "memory_mib": 100, "metrics_age_seconds": 10, "oom_count_24h": 0}]

    monkeypatch.setattr(monitoring, "workloads", telemetry)
    response = governance_env.client.post(
        "/v1/governance/change-requests", json=proposal(cluster_id="cluster-a"),
    )
    assert response.status_code == 201, response.text
    item = response.json()
    assert item["cluster_id"] == "cluster-a"
    assert item["cluster_name"] == "Alpha"
    assert "Reviewed evidence" not in item["rationale"]
    assert "current usage" in item["rationale"]
    listed = governance_env.client.get("/v1/governance/change-requests").json()["items"]
    assert listed[0]["id"] == item["id"]
    assert listed[0]["cluster_id"] == "cluster-a"


def create_request(env):
    response = env.client.post("/v1/governance/change-requests", json=proposal(cluster_id="cluster-a"))
    assert response.status_code == 201, response.text
    return response.json()["id"]


def test_approval_rechecks_current_evidence_before_recording_decision(governance_env):
    env = governance_env
    request_id = create_request(env)
    env.actor[0] = Principal("admin-b", frozenset({"admin"}))
    env.telemetry[0]["oom_count_24h"] = 1
    response = env.client.post(f"/v1/governance/change-requests/{request_id}/approve", json={"note": "Reviewed evidence"})
    assert response.status_code == 422
    with env.sessions() as db:
        assert db.get(store.ChangeRequest, request_id).status == "pending"
        assert [event.action for event in store.list_events(db)] == ["change_request.created"]


def test_policy_status_reports_real_capabilities(governance_env):
    response = governance_env.client.get("/v1/governance/policies")
    assert response.status_code == 200
    payload = response.json()
    statuses = {control["id"]: control["status"] for control in payload["controls"]}
    assert statuses["slo_source"] == "not_configured"
    assert statuses["namespace_rbac"] == "not_implemented"
    assert statuses["kubernetes_writes"] == "disabled"
    assert statuses["fresh_evidence"] == "enforced"
    assert payload["resource_bounds"]["min_cpu_request_millicores"] == 50
    assert payload["mode"] == "recommendation-only"


def test_queue_is_paginated_cluster_filtered_and_explains_approval(governance_env):
    env = governance_env
    request_id = create_request(env)
    with env.sessions() as db:
        db.add_all([
            store.ChangeRequest(id="legacy", namespace="demo", workload="old", proposed_cpu_millicores=50,
                                proposed_memory_mib=64, rationale="Old evidence", requested_by="old-user", status="pending"),
            store.ChangeRequest(id="other", cluster_id="cluster-b", namespace="demo", workload="other",
                                proposed_cpu_millicores=50, proposed_memory_mib=64, rationale="Beta evidence",
                                requested_by="old-user", status="pending"),
        ])
        db.commit()
    env.actor[0] = Principal("operator-a", frozenset({"admin"}))
    payload = env.client.get("/v1/governance/change-requests?cluster_id=cluster-a&limit=1&page=1").json()
    assert payload["total"] == 2
    assert len(payload["items"]) == 1
    assert payload["has_more"] is True
    second = env.client.get("/v1/governance/change-requests?cluster_id=cluster-a&limit=1&page=2").json()
    assert second["has_more"] is False
    items = payload["items"] + second["items"]
    assert {item["id"] for item in items} == {request_id, "legacy"}
    assert all(item["can_approve"] is False for item in items)
    assert all(item["approval_block_reason"] for item in items)
    assert all(item["can_reject"] is True for item in items)


def test_failed_audit_does_not_persist_approval(governance_env, monkeypatch):
    env = governance_env
    request_id = create_request(env)
    env.actor[0] = Principal("admin-b", frozenset({"admin"}))

    def failed_audit(*_args, **_kwargs):
        raise RuntimeError("Audit store unavailable")

    monkeypatch.setattr(governance, "record_event", failed_audit)
    with pytest.raises(RuntimeError, match="Audit store unavailable"):
        env.client.post(f"/v1/governance/change-requests/{request_id}/approve", json={"note": "Reviewed evidence"})
    with env.sessions() as db:
        assert db.get(store.ChangeRequest, request_id).status == "pending"


def test_competing_approval_and_rejection_only_record_one_decision(governance_env, monkeypatch):
    import asyncio

    env = governance_env
    request_id = create_request(env)
    env.actor[0] = Principal("admin-b", frozenset({"admin"}))
    validate = governance.validated_candidate

    async def rejected_during_validation(*args):
        candidate = await validate(*args)
        response = await asyncio.to_thread(
            env.client.post, f"/v1/governance/change-requests/{request_id}/reject",
            json={"note": "Reject during concurrent review"},
        )
        assert response.status_code == 200
        return candidate

    monkeypatch.setattr(governance, "validated_candidate", rejected_during_validation)
    response = env.client.post(f"/v1/governance/change-requests/{request_id}/approve", json={"note": "Reviewed evidence"})
    assert response.status_code == 409
    with env.sessions() as db:
        assert db.get(store.ChangeRequest, request_id).status == "rejected"
        assert sorted(event.action for event in store.list_events(db)) == ["change_request.created", "change_request.rejected"]


def test_audit_pagination_filters_to_cluster_and_legacy(governance_env):
    env = governance_env
    request_id = create_request(env)
    other = env.client.post("/v1/governance/change-requests", json=proposal(cluster_id="cluster-b")).json()
    env.actor[0] = Principal("admin-b", frozenset({"admin"}))
    assert env.client.post(f"/v1/governance/change-requests/{request_id}/approve", json={"note": "Reviewed evidence"}).status_code == 200
    first = env.client.get("/v1/governance/audit?cluster_id=cluster-a&page=1&limit=1").json()
    assert first["total"] == 2
    assert first["has_more"] is True
    assert first["items"][0]["resource_id"] == request_id
    assert first["items"][0]["resource_id"] != other["id"]
    second = env.client.get("/v1/governance/audit?cluster_id=cluster-a&page=2&limit=1").json()
    assert second["has_more"] is False
    assert second["items"][0]["resource_id"] == request_id


@pytest.mark.parametrize("note", ["   ", " a "])
def test_blank_or_short_trimmed_notes_are_rejected(governance_env, note):
    env = governance_env
    request_id = create_request(env)
    env.actor[0] = Principal("admin-b", frozenset({"admin"}))
    response = env.client.post(f"/v1/governance/change-requests/{request_id}/reject", json={"note": note})
    assert response.status_code == 422


def test_extra_proposal_fields_are_rejected(governance_env):
    response = governance_env.client.post("/v1/governance/change-requests", json=proposal(cluster_id="cluster-a", slo_breach=False))
    assert response.status_code == 422


@pytest.mark.parametrize("field,value", [
    ("metrics_age_seconds", 121), ("metrics_age_seconds", None),
    ("cpu_millicores", float("nan")), ("memory_mib", -1),
    ("oom_count_24h", None), ("oom_count_24h", 1), ("oom_count_24h", 0.5),
    ("slo_breach", True), ("slo_breach", "false"),
])
def test_submission_fails_closed_on_unsafe_evidence(governance_env, field, value):
    env = governance_env
    env.telemetry[0][field] = value
    response = env.client.post("/v1/governance/change-requests", json=proposal(cluster_id="cluster-a"))
    assert response.status_code == 422
    assert env.client.get("/v1/governance/change-requests").json()["total"] == 0


@pytest.mark.parametrize("action", ["create", "approve", "reject"])
def test_audit_failure_rolls_back_every_write_path(governance_env, monkeypatch, action):
    env = governance_env
    request_id = create_request(env) if action != "create" else None
    env.actor[0] = Principal("admin-b", frozenset({"admin"}))

    def fail(*_args, **_kwargs):
        raise RuntimeError("audit failure")

    monkeypatch.setattr(governance, "record_event", fail)
    with pytest.raises(RuntimeError, match="audit failure"):
        if action == "create":
            env.client.post("/v1/governance/change-requests", json=proposal(cluster_id="cluster-a"))
        else:
            env.client.post(f"/v1/governance/change-requests/{request_id}/{action}", json={"note": "Reviewed evidence"})
    with env.sessions() as db:
        if request_id:
            assert db.get(store.ChangeRequest, request_id).status == "pending"
        else:
            assert store.list_requests(db) == []


def test_changed_candidate_requires_resubmission(governance_env):
    env = governance_env
    request_id = create_request(env)
    env.telemetry[0]["cpu_millicores"] = 200
    env.actor[0] = Principal("admin-b", frozenset({"admin"}))
    response = env.client.post(f"/v1/governance/change-requests/{request_id}/approve", json={"note": "Reviewed evidence"})
    assert response.status_code == 409


@pytest.mark.parametrize("role", ["viewer", "operator"])
def test_role_cannot_decide_or_read_audit(governance_env, role):
    env = governance_env
    request_id = create_request(env)
    env.actor[0] = Principal("another-user", frozenset({role}))
    assert env.client.get("/v1/governance/change-requests").status_code == 200
    assert env.client.get("/v1/governance/audit").status_code == 403
    for action in ("approve", "reject"):
        assert env.client.post(f"/v1/governance/change-requests/{request_id}/{action}", json={"note": "Reviewed evidence"}).status_code == 403


def test_self_approval_blocked_but_self_rejection_permitted(governance_env):
    env = governance_env
    request_id = create_request(env)
    env.actor[0] = Principal("operator-a", frozenset({"admin"}))
    assert env.client.post(f"/v1/governance/change-requests/{request_id}/approve", json={"note": "Reviewed evidence"}).status_code == 409
    response = env.client.post(f"/v1/governance/change-requests/{request_id}/reject", json={"note": "Withdraw own proposal"})
    assert response.status_code == 200
    assert response.json()["status"] == "rejected"
    assert env.client.post(f"/v1/governance/change-requests/{request_id}/reject", json={"note": "Withdraw again"}).status_code == 409


def test_cluster_missing_or_disabled_blocks_creation(governance_env):
    env = governance_env
    assert env.client.post("/v1/governance/change-requests", json=proposal(cluster_id="missing")).status_code == 404
    with env.sessions() as db:
        db.get(store.Cluster, "cluster-a").enabled = False
        db.commit()
    assert env.client.post("/v1/governance/change-requests", json=proposal(cluster_id="cluster-a")).status_code == 404


def test_legacy_request_can_be_rejected_but_never_approved(governance_env):
    env = governance_env
    with env.sessions() as db:
        db.add(store.ChangeRequest(id="legacy", namespace="demo", workload="old", proposed_cpu_millicores=50,
                                   proposed_memory_mib=64, rationale="Old evidence", requested_by="old-user", status="pending"))
        db.commit()
    env.actor[0] = Principal("admin-b", frozenset({"admin"}))
    assert env.client.post("/v1/governance/change-requests/legacy/approve", json={"note": "Reviewed evidence"}).status_code == 409
    assert env.client.post("/v1/governance/change-requests/legacy/reject", json={"note": "Resubmit with cluster"}).status_code == 200


def test_missing_workload_or_duplicate_evidence_blocks_creation(governance_env):
    env = governance_env
    env.telemetry.append(dict(env.telemetry[0]))
    assert env.client.post("/v1/governance/change-requests", json=proposal(cluster_id="cluster-a")).status_code == 422
    env.telemetry.clear()
    assert env.client.post("/v1/governance/change-requests", json=proposal(cluster_id="cluster-a")).status_code == 422


def test_effective_policy_uses_configured_bounds_and_freshness(governance_env):
    env = governance_env
    env.settings.metrics_max_age_seconds = 5
    assert env.client.post("/v1/governance/change-requests", json=proposal(cluster_id="cluster-a")).status_code == 422
    env.telemetry[0]["metrics_age_seconds"] = 5
    env.settings.min_cpu_request_millicores = 150
    env.settings.min_memory_request_mib = 160
    effective = env.client.get("/v1/governance/policies").json()
    assert effective["metrics_max_age_seconds"] == 5
    assert effective["resource_bounds"]["min_cpu_request_millicores"] == 150
    response = env.client.post("/v1/governance/change-requests", json=proposal(
        cluster_id="cluster-a", cpu_request_millicores=150, memory_request_mib=160,
    ))
    assert response.status_code == 201


def test_unreachable_kubernetes_does_not_create_request(governance_env, monkeypatch):
    async def unavailable(_client, **_kwargs):
        raise RuntimeError("private transport details")

    monkeypatch.setattr(monitoring, "workloads", unavailable)
    response = governance_env.client.post("/v1/governance/change-requests", json=proposal(cluster_id="cluster-a"))
    assert response.status_code == 503
    assert "private transport" not in response.text


def test_deletion_during_evidence_validation_does_not_create_orphan(governance_env, monkeypatch):
    env = governance_env
    validate = governance.validated_candidate

    async def deleted_cluster(*args):
        result = await validate(*args)
        with env.sessions() as db:
            db.delete(db.get(store.Cluster, "cluster-a"))
            db.commit()
        return result

    monkeypatch.setattr(governance, "validated_candidate", deleted_cluster)
    response = env.client.post("/v1/governance/change-requests", json=proposal(cluster_id="cluster-a"))
    assert response.status_code == 409


def test_missing_cluster_never_offers_approval(governance_env):
    env = governance_env
    request_id = create_request(env)
    with env.sessions() as db:
        db.delete(db.get(store.Cluster, "cluster-a"))
        db.commit()
    env.actor[0] = Principal("admin-b", frozenset({"admin"}))
    item = env.client.get("/v1/governance/change-requests").json()["items"][0]
    assert item["id"] == request_id
    assert item["can_approve"] is False
    assert "cluster" in item["approval_block_reason"].lower()


def test_configured_maximum_not_a_hidden_schema_constant(governance_env):
    env = governance_env
    env.settings.max_cpu_request_millicores = 16000
    env.telemetry[0]["cpu_millicores"] = 10000
    response = env.client.post("/v1/governance/change-requests", json=proposal(
        cluster_id="cluster-a", cpu_request_millicores=13000,
    ))
    assert response.status_code == 201


def test_disabled_cluster_during_approval_validation_cannot_be_approved(governance_env, monkeypatch):
    env = governance_env
    request_id = create_request(env)
    env.actor[0] = Principal("admin-b", frozenset({"admin"}))
    validate = governance.validated_candidate

    async def disabled_cluster(*args):
        result = await validate(*args)
        with env.sessions() as db:
            db.get(store.Cluster, "cluster-a").enabled = False
            db.commit()
        return result

    monkeypatch.setattr(governance, "validated_candidate", disabled_cluster)
    response = env.client.post(f"/v1/governance/change-requests/{request_id}/approve", json={"note": "Reviewed evidence"})
    assert response.status_code == 409
    with env.sessions() as db:
        assert db.get(store.ChangeRequest, request_id).status == "pending"
