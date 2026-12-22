"""Database-backed kubeconfig targets managed from the dashboard."""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from sqlalchemy import select

from kubepilot.audit.store import Cluster, SessionLocal
from kubepilot.core.cluster_config import cluster_client
from kubepilot.core.config import get_settings
from kubepilot.core.kubernetes import (
    ConfigurationUnavailable,
    KubeconfigError,
    KubernetesClient,
    encrypt_kubeconfig,
    parse_kubeconfig,
)
from kubepilot.security.auth import Principal, require_roles

router = APIRouter(prefix="/v1/clusters", tags=["clusters"])
MAX_KUBECONFIG_BYTES = 128 * 1024


class ClusterCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=500)
    kubeconfig: str = Field(min_length=1, max_length=MAX_KUBECONFIG_BYTES)
    enabled: bool = True


class ClusterUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=500)
    kubeconfig: str | None = Field(default=None, min_length=1, max_length=MAX_KUBECONFIG_BYTES)
    clear_kubeconfig: StrictBool = False
    enabled: bool | None = None


class ClusterConnectionTest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kubeconfig: str = Field(min_length=1, max_length=MAX_KUBECONFIG_BYTES)


def _safe_cluster(row: Cluster) -> dict:
    return {
        "id": row.id,
        "name": row.name,
        "description": row.description,
        "kube_context": row.kube_context,
        "kubeconfig_configured": bool(row.kubeconfig_ciphertext),
        "enabled": row.enabled,
        "status": row.status,
        "status_message": row.status_message,
        "last_checked_at": row.last_checked_at,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


def _validated_kubeconfig(raw: str):
    try:
        return parse_kubeconfig(raw)
    except KubeconfigError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


async def _test_client(client: KubernetesClient) -> None:
    await client.version()
    await client.node_metrics()


@router.get("")
def list_clusters(
    _user: Principal = Depends(require_roles("viewer", "operator", "admin")),
):
    with SessionLocal() as db:
        rows = db.scalars(select(Cluster).order_by(Cluster.created_at.asc())).all()
        return {"items": [_safe_cluster(row) for row in rows]}


@router.post("", status_code=201)
def create_cluster(body: ClusterCreate, user: Principal = Depends(require_roles("admin"))):
    connection = _validated_kubeconfig(body.kubeconfig)
    try:
        ciphertext = encrypt_kubeconfig(body.kubeconfig)
    except ConfigurationUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None
    with SessionLocal() as db:
        row = Cluster(
            name=body.name.strip(),
            description=body.description.strip(),
            # Keep additive upgrades compatible with databases created before
            # kubeconfig support, where this legacy column was NOT NULL.
            prometheus_url="",
            kubeconfig_ciphertext=ciphertext,
            kube_context=connection.context_name,
            enabled=body.enabled,
            created_by=user.subject,
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return _safe_cluster(row)


@router.patch("/{cluster_id}")
def update_cluster(
    cluster_id: str,
    body: ClusterUpdate,
    user: Principal = Depends(require_roles("admin")),
):
    del user
    with SessionLocal() as db:
        row = db.get(Cluster, cluster_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Kubernetes cluster not found")
        if body.clear_kubeconfig and body.kubeconfig is not None:
            raise HTTPException(status_code=422, detail="Choose either a replacement kubeconfig or removal")
        ciphertext = None
        context_name = row.kube_context
        if body.kubeconfig is not None:
            connection = _validated_kubeconfig(body.kubeconfig)
            try:
                ciphertext = encrypt_kubeconfig(body.kubeconfig)
            except ConfigurationUnavailable as exc:
                raise HTTPException(status_code=503, detail=str(exc)) from None
            context_name = connection.context_name
        if body.name is not None:
            row.name = body.name.strip()
        if body.description is not None:
            row.description = body.description.strip()
        if body.clear_kubeconfig:
            row.kubeconfig_ciphertext = None
            row.kube_context = None
        elif ciphertext is not None:
            row.kubeconfig_ciphertext = ciphertext
            row.kube_context = context_name
        if body.enabled is not None:
            row.enabled = body.enabled
        row.status = "unknown"
        row.status_message = "Configuration changed; connection not tested"
        row.updated_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(row)
        return _safe_cluster(row)


@router.delete("/{cluster_id}", status_code=204)
def delete_cluster(cluster_id: str, _user: Principal = Depends(require_roles("admin"))):
    with SessionLocal() as db:
        row = db.get(Cluster, cluster_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Kubernetes cluster not found")
        db.delete(row)
        db.commit()
    return Response(status_code=204)


@router.post("/test")
async def test_unsaved_cluster(
    body: ClusterConnectionTest,
    _user: Principal = Depends(require_roles("admin")),
):
    connection = _validated_kubeconfig(body.kubeconfig)
    try:
        await _test_client(KubernetesClient(connection, get_settings().kubernetes_timeout_seconds))
    except Exception:
        raise HTTPException(
            status_code=503,
            detail="Kubernetes API or metrics-server connection failed; check kubeconfig, TLS and network access",
        ) from None
    return {"status": "connected", "message": "Kubernetes API and metrics-server are reachable"}


@router.post("/{cluster_id}/test")
async def test_saved_cluster(
    cluster_id: str,
    _user: Principal = Depends(require_roles("admin")),
):
    with SessionLocal() as db:
        row = db.get(Cluster, cluster_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Kubernetes cluster not found")
        try:
            await _test_client(cluster_client(row, get_settings().kubernetes_timeout_seconds))
        except Exception:
            row.status = "unavailable"
            row.status_message = "Kubernetes API or metrics-server unavailable"
            row.last_checked_at = datetime.now(timezone.utc)
            db.commit()
            raise HTTPException(
                status_code=503,
                detail="Kubernetes API or metrics-server connection failed; check kubeconfig, TLS and network access",
            ) from None
        row.status = "healthy"
        row.status_message = "Kubernetes API and metrics-server reachable"
        row.last_checked_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(row)
        return _safe_cluster(row)
