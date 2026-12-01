from fastapi import APIRouter, Depends

from kubepilot.security.auth import Principal, current_principal

router = APIRouter(prefix="/v1/auth", tags=["authentication"])


@router.get("/me")
def get_current_user(user: Principal = Depends(current_principal)) -> dict:
    return {"subject": user.subject, "roles": sorted(user.roles)}
