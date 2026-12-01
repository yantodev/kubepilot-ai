from fastapi import APIRouter, Depends, HTTPException

from kubepilot.core.config import get_settings
from kubepilot.security.auth import require_roles

router = APIRouter(prefix="/v1/tuning", tags=["dynamic-tuning"])


@router.post("/apply")
def apply_tuning(_user=Depends(require_roles("admin"))):
    # Deliberately fail closed. Approval records are governance artifacts only;
    # no Kubernetes write client/controller is shipped in this release.
    settings = get_settings()
    if not settings.dynamic_tuning_enabled:
        raise HTTPException(status_code=423, detail="Dynamic tuning is disabled. No cluster changes were made.")
    raise HTTPException(status_code=501, detail="Kubernetes mutation adapter is not implemented; no cluster changes were made.")
