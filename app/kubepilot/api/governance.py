from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, or_, select, update

from kubepilot.audit.store import (
    AuditEvent,
    ChangeRequest,
    Cluster,
    SessionLocal,
    record_event,
)
from kubepilot.policy.evidence import validated_candidate
from kubepilot.policy.status import policy_status
from kubepilot.security.auth import Principal, require_roles

router = APIRouter(prefix="/v1/governance", tags=["governance"])


@router.get("/policies")
def get_policies(_user: Principal = Depends(require_roles("viewer", "operator", "admin"))) -> dict:
    return policy_status()


class ChangeProposal(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cluster_id: str = Field(min_length=1, max_length=36)
    namespace: str = Field(min_length=1, max_length=63)
    workload: str = Field(min_length=1, max_length=253)
    cpu_request_millicores: int = Field(gt=0, le=2147483647, strict=True)
    memory_request_mib: int = Field(gt=0, le=2147483647, strict=True)
    rationale: list[str] = Field(min_length=1, max_length=20)


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    note: str = Field(min_length=3, max_length=1000)


def _request(row: ChangeRequest, cluster_name: str | None = None, user: Principal | None = None,
             cluster_enabled: bool = True) -> dict:
    reason = None
    if row.status != "pending":
        reason = "Only pending requests can be approved"
    elif not user or "admin" not in user.roles:
        reason = "Administrator access is required"
    elif not row.cluster_id:
        reason = "Legacy request has no cluster identity; submit a new proposal"
    elif cluster_name is None or not cluster_enabled:
        reason = "Monitoring cluster is missing or disabled"
    elif row.requested_by == user.subject:
        reason = "Requester cannot approve their own change request; a different administrator is required"
    return {"id": row.id, "cluster_id": row.cluster_id, "cluster_name": cluster_name,
            "namespace": row.namespace, "workload": row.workload,
            "cpu_request_millicores": row.proposed_cpu_millicores,
            "memory_request_mib": row.proposed_memory_mib, "rationale": row.rationale,
            "status": row.status, "requested_by": row.requested_by, "decided_by": row.decided_by,
            "decision_note": row.decision_note, "created_at": row.created_at, "decided_at": row.decided_at,
            "can_approve": reason is None, "approval_block_reason": reason,
            "can_reject": bool(user and "admin" in user.roles and row.status == "pending")}


@router.post("/change-requests", status_code=201)
async def create_change_request(body: ChangeProposal, user: Principal = Depends(require_roles("operator", "admin"))):
    candidate = await validated_candidate(body.cluster_id, body.namespace, body.workload)
    if (body.cpu_request_millicores, body.memory_request_mib) != (candidate.cpu_request_millicores, candidate.memory_request_mib):
        raise HTTPException(status_code=409, detail="Proposal differs from the current policy-guarded candidate; refresh recommendations")
    with SessionLocal() as db:
        cluster = db.get(Cluster, body.cluster_id)
        if cluster is None or not cluster.enabled:
            raise HTTPException(status_code=409, detail="Monitoring cluster changed during validation; refresh recommendations")
        row = ChangeRequest(cluster_id=body.cluster_id, namespace=body.namespace, workload=body.workload,
                            proposed_cpu_millicores=body.cpu_request_millicores,
                            proposed_memory_mib=body.memory_request_mib, rationale="\n".join(candidate.rationale),
                            requested_by=user.subject, status="pending")
        db.add(row)
        db.flush()
        record_event(db, user.subject, "change_request.created", "change_request", row.id,
                     "Proposal submitted; no cluster mutation performed.", commit=False)
        db.commit()
        return _request(row, cluster.name if cluster else None, user)


@router.get("/change-requests")
def get_change_requests(
    cluster_id: str | None = Query(default=None, min_length=1, max_length=36),
    page: int = Query(default=1, ge=1, le=100000),
    limit: int = Query(default=10, ge=1, le=100),
    user: Principal = Depends(require_roles("viewer", "operator", "admin")),
):
    with SessionLocal() as db:
        filters = [or_(ChangeRequest.cluster_id == cluster_id, ChangeRequest.cluster_id.is_(None))] if cluster_id else []
        total = db.scalar(select(func.count()).select_from(ChangeRequest).where(*filters)) or 0
        rows = db.execute(
            select(ChangeRequest, Cluster.name, Cluster.enabled)
            .outerjoin(Cluster, Cluster.id == ChangeRequest.cluster_id)
            .where(*filters).order_by(ChangeRequest.created_at.desc(), ChangeRequest.id.desc())
            .offset((page - 1) * limit).limit(limit)
        ).all()
        return {"items": [_request(row, name, user, bool(enabled)) for row, name, enabled in rows],
                "total": total, "page": page, "limit": limit, "has_more": page * limit < total}


@router.post("/change-requests/{request_id}/approve")
async def approve_change_request(request_id: str, body: Decision,
                           user: Principal = Depends(require_roles("admin"))):
    with SessionLocal() as db:
        row = db.get(ChangeRequest, request_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Change request not found")
        if row.status != "pending":
            raise HTTPException(status_code=409, detail="Only pending requests can be approved")
        if row.requested_by == user.subject:
            raise HTTPException(status_code=409, detail="Requester cannot approve their own change request")
        if not row.cluster_id:
            raise HTTPException(status_code=409, detail="Legacy request has no cluster identity; submit a new proposal")
    candidate = await validated_candidate(row.cluster_id, row.namespace, row.workload)
    if (row.proposed_cpu_millicores, row.proposed_memory_mib) != (candidate.cpu_request_millicores, candidate.memory_request_mib):
        raise HTTPException(status_code=409, detail="Evidence changed; submit a new proposal from current recommendations")
    return _record_decision(row, "approved", body, user)


def _record_decision(row: ChangeRequest, status: str, body: Decision, user: Principal) -> dict:
    with SessionLocal() as db:
        conditions = []
        if status == "approved":
            conditions.append(select(Cluster.id).where(
                Cluster.id == row.cluster_id, Cluster.enabled.is_(True),
            ).exists())
        result = db.execute(
            update(ChangeRequest).where(
                *conditions,
                ChangeRequest.id == row.id, ChangeRequest.status == "pending",
                ChangeRequest.cluster_id == row.cluster_id,
                ChangeRequest.requested_by == row.requested_by,
                ChangeRequest.namespace == row.namespace, ChangeRequest.workload == row.workload,
                ChangeRequest.proposed_cpu_millicores == row.proposed_cpu_millicores,
                ChangeRequest.proposed_memory_mib == row.proposed_memory_mib,
            ).values(status=status, decided_by=user.subject, decision_note=body.note,
                     decided_at=datetime.now(timezone.utc)).returning(ChangeRequest.id)
        )
        if result.scalar_one_or_none() is None:
            raise HTTPException(status_code=409, detail="Request changed or was already decided; refresh the queue")
        record_event(db, user.subject, f"change_request.{status}", "change_request", row.id, body.note, commit=False)
        db.commit()
        saved = db.scalars(select(ChangeRequest).where(ChangeRequest.id == row.id)).one()
        cluster = db.get(Cluster, saved.cluster_id) if saved.cluster_id else None
        return _request(saved, cluster.name if cluster else None, user)


@router.post("/change-requests/{request_id}/reject")
def reject_change_request(request_id: str, body: Decision,
                          user: Principal = Depends(require_roles("admin"))):
    with SessionLocal() as db:
        row = db.get(ChangeRequest, request_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Change request not found")
        if row.status != "pending":
            raise HTTPException(status_code=409, detail="Only pending requests can be rejected")
    return _record_decision(row, "rejected", body, user)


@router.get("/audit")
def get_audit_events(
    cluster_id: str | None = Query(default=None, min_length=1, max_length=36),
    page: int = Query(default=1, ge=1, le=100000),
    limit: int = Query(default=10, ge=1, le=100),
    _user: Principal = Depends(require_roles("admin")),
):
    with SessionLocal() as db:
        query = select(AuditEvent)
        if cluster_id:
            query = query.outerjoin(
                ChangeRequest, (AuditEvent.resource_type == "change_request") & (AuditEvent.resource_id == ChangeRequest.id)
            ).where(or_(ChangeRequest.cluster_id == cluster_id, ChangeRequest.cluster_id.is_(None)))
        total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
        events = db.scalars(query.order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc())
                            .offset((page - 1) * limit).limit(limit)).all()
        return {"items": [{"id": row.id, "actor": row.actor, "action": row.action,
                           "resource_type": row.resource_type, "resource_id": row.resource_id,
                           "detail": row.detail, "created_at": row.created_at} for row in events],
                "total": total, "page": page, "limit": limit, "has_more": page * limit < total}
