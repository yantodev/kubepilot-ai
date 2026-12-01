from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from kubepilot.audit.store import (
    ChangeRequest,
    SessionLocal,
    list_events,
    list_requests,
    record_event,
)
from kubepilot.security.auth import Principal, require_roles

router = APIRouter(prefix="/v1/governance", tags=["governance"])


class ChangeProposal(BaseModel):
    namespace: str = Field(min_length=1, max_length=63)
    workload: str = Field(min_length=1, max_length=253)
    cpu_request_millicores: int = Field(gt=0, le=8000)
    memory_request_mib: int = Field(gt=0, le=32768)
    rationale: list[str] = Field(min_length=1, max_length=20)


class Decision(BaseModel):
    note: str = Field(min_length=3, max_length=1000)


def _request(row: ChangeRequest) -> dict:
    return {"id": row.id, "namespace": row.namespace, "workload": row.workload,
            "cpu_request_millicores": row.proposed_cpu_millicores,
            "memory_request_mib": row.proposed_memory_mib, "rationale": row.rationale,
            "status": row.status, "requested_by": row.requested_by, "decided_by": row.decided_by,
            "decision_note": row.decision_note, "created_at": row.created_at, "decided_at": row.decided_at}


@router.post("/change-requests", status_code=201)
def create_change_request(body: ChangeProposal, user: Principal = Depends(require_roles("operator", "admin"))):
    with SessionLocal() as db:
        row = ChangeRequest(namespace=body.namespace, workload=body.workload,
                            proposed_cpu_millicores=body.cpu_request_millicores,
                            proposed_memory_mib=body.memory_request_mib, rationale="\\n".join(body.rationale),
                            requested_by=user.subject, status="pending")
        db.add(row)
        db.commit()
        db.refresh(row)
        record_event(db, user.subject, "change_request.created", "change_request", row.id,
                     "Proposal submitted; no cluster mutation performed.")
        return _request(row)


@router.get("/change-requests")
def get_change_requests(_user: Principal = Depends(require_roles("viewer", "operator", "admin"))):
    with SessionLocal() as db:
        return {"items": [_request(row) for row in list_requests(db)]}


@router.post("/change-requests/{request_id}/approve")
def approve_change_request(request_id: str, body: Decision,
                           user: Principal = Depends(require_roles("admin"))):
    with SessionLocal() as db:
        row = db.get(ChangeRequest, request_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Change request not found")
        if row.status != "pending":
            raise HTTPException(status_code=409, detail="Only pending requests can be approved")
        if row.requested_by == user.subject:
            raise HTTPException(status_code=409, detail="Requester cannot approve their own change request")
        row.status, row.decided_by, row.decision_note, row.decided_at = (
            "approved", user.subject, body.note, datetime.now(timezone.utc)
        )
        db.commit()
        record_event(db, user.subject, "change_request.approved", "change_request", row.id, body.note)
        return _request(row)


@router.post("/change-requests/{request_id}/reject")
def reject_change_request(request_id: str, body: Decision,
                          user: Principal = Depends(require_roles("admin"))):
    with SessionLocal() as db:
        row = db.get(ChangeRequest, request_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Change request not found")
        if row.status != "pending":
            raise HTTPException(status_code=409, detail="Only pending requests can be rejected")
        row.status, row.decided_by, row.decision_note, row.decided_at = (
            "rejected", user.subject, body.note, datetime.now(timezone.utc)
        )
        db.commit()
        record_event(db, user.subject, "change_request.rejected", "change_request", row.id, body.note)
        return _request(row)


@router.get("/audit")
def get_audit_events(_user: Principal = Depends(require_roles("admin"))):
    with SessionLocal() as db:
        return {"items": [{"id": row.id, "actor": row.actor, "action": row.action,
                           "resource_type": row.resource_type, "resource_id": row.resource_id,
                           "detail": row.detail, "created_at": row.created_at} for row in list_events(db)]}
