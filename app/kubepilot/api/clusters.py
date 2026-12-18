"""Database-backed Prometheus targets managed from the dashboard."""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, SecretStr
from sqlalchemy import select

from kubepilot.audit.store import Cluster, SessionLocal
from kubepilot.core.cluster_config import cluster_prometheus_client, validate_prometheus_url
from kubepilot.core.config import get_settings
from kubepilot.security.auth import Principal, require_roles

router = APIRouter(prefix="/v1/clusters", tags=["clusters"])


class ClusterCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=500)
    prometheus_url: str = Field(min_length=1, max_length=2048)
    prometheus_token: SecretStr | None = None
    enabled: bool = True


class ClusterUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=500)
    prometheus_url: str | None = Field(default=None, min_length=1, max_length=2048)
    prometheus_token: SecretStr | None = None
    clear_token: bool = False
    enabled: bool | None = None


class ClusterConnectionTest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    prometheus_url: str = Field(min_length=1, max_length=2048)
    prometheus_token: SecretStr | None = None


def _safe_cluster(row: Cluster) -> dict:
    return {
        "id": row.id,
        "name": row.name,
        "description": row.description,
        "prometheus_url": row.prometheus_url,
        "token_configured": bool(row.prometheus_token),
        "enabled": row.enabled,
        "status": row.status,
        "status_message": row.status_message,
        "last_checked_at": row.last_checked_at,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


def _validated_url(value: str) -> str:
    try:
        return validate_prometheus_url(value)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


@router.get("")
def list_clusters(
    _user: Principal = Depends(require_roles("viewer", "operator", "admin")),
):
    with SessionLocal() as db:
        rows = db.scalars(select(Cluster).order_by(Cluster.created_at.asc())).all()
        return {"items": [_safe_cluster(row) for row in rows]}


@router.post("", status_code=201)
def create_cluster(body: ClusterCreate, user: Principal = Depends(require_roles("admin"))):
    url = _validated_url(body.prometheus_url)
    token = body.prometheus_token.get_secret_value() if body.prometheus_token is not None else None
    with SessionLocal() as db:
        row = Cluster(
            name=body.name.strip(),
            description=body.description.strip(),
            prometheus_url=url,
            prometheus_token=token or None,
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
    with SessionLocal() as db:
        row = db.get(Cluster, cluster_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Monitoring cluster not found")
        target = _validated_url(body.prometheus_url) if body.prometheus_url is not None else row.prometheus_url
        supplied = body.prometheus_token.get_secret_value() if body.prometheus_token is not None else ""
        if target != row.prometheus_url and row.prometheus_token and not supplied and not body.clear_token:
            raise HTTPException(status_code=422, detail="Changing the target requires a new token or clear_token=true")
        if body.name is not None:
            row.name = body.name.strip()
        if body.description is not None:
            row.description = body.description.strip()
        row.prometheus_url = target
        if body.clear_token:
            row.prometheus_token = None
        elif body.prometheus_token is not None and supplied:
            row.prometheus_token = supplied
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
            raise HTTPException(status_code=404, detail="Monitoring cluster not found")
        db.delete(row)
        db.commit()
    return Response(status_code=204)


@router.post("/test")
async def test_unsaved_cluster(
    body: ClusterConnectionTest,
    _user: Principal = Depends(require_roles("admin")),
):
    url = _validated_url(body.prometheus_url)
    token = body.prometheus_token.get_secret_value() if body.prometheus_token is not None else ""
    client = cluster_prometheus_client(
        Cluster(prometheus_url=url, prometheus_token=token),
        get_settings().prometheus_timeout_seconds,
    )
    try:
        payload = await client.query("vector(1)")
        rows = payload.get("result")
        if payload.get("resultType") != "vector" or not isinstance(rows, list) or len(rows) != 1:
            raise ValueError("Unexpected query result")
    except Exception:
        raise HTTPException(
            status_code=503,
            detail="Prometheus connection failed; check URL, bearer token, TLS and network access",
        ) from None
    return {"status": "connected", "message": "Prometheus query API is reachable"}


@router.post("/{cluster_id}/test")
async def test_saved_cluster(
    cluster_id: str,
    _user: Principal = Depends(require_roles("admin")),
):
    with SessionLocal() as db:
        row = db.get(Cluster, cluster_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Monitoring cluster not found")
        client = cluster_prometheus_client(row, get_settings().prometheus_timeout_seconds)
        try:
            payload = await client.query("vector(1)")
            rows = payload.get("result")
            if payload.get("resultType") != "vector" or not isinstance(rows, list) or len(rows) != 1:
                raise ValueError("Unexpected query result")
        except Exception:
            row.status = "unavailable"
            row.status_message = "Prometheus query failed"
            row.last_checked_at = datetime.now(timezone.utc)
            db.commit()
            raise HTTPException(
                status_code=503,
                detail="Prometheus connection failed; check URL, bearer token, TLS and network access",
            ) from None
        row.status = "healthy"
        row.status_message = "Prometheus query API reachable"
        row.last_checked_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(row)
        return _safe_cluster(row)
