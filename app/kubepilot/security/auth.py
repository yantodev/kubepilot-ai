from dataclasses import dataclass
from functools import lru_cache
from typing import Any

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import PyJWKClient

from kubepilot.core.config import get_settings

bearer = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class Principal:
    subject: str
    roles: frozenset[str]


@lru_cache
def _jwks_client(url: str) -> PyJWKClient:
    return PyJWKClient(url, cache_keys=True, lifespan=3600)


def _roles(payload: dict[str, Any]) -> frozenset[str]:
    raw_roles = payload.get("roles", [])
    values = list(raw_roles) if isinstance(raw_roles, (list, tuple, set)) else []
    realm = payload.get("realm_access", {})
    if isinstance(realm, dict):
        values = [*values, *realm.get("roles", [])]
    if isinstance(payload.get("groups"), list):
        values = [*values, *payload["groups"]]
    return frozenset(str(value).lower() for value in values)


async def current_principal(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
) -> Principal:
    settings = get_settings()
    if not settings.auth_enabled and settings.app_env != "production":
        return Principal(subject="local-development", roles=frozenset({"admin", "operator", "viewer"}))
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(status_code=401, detail="Bearer token required", headers={"WWW-Authenticate": "Bearer"})
    if not settings.auth_jwks_url:
        raise HTTPException(status_code=503, detail="Authentication is not configured")
    try:
        signing_key = _jwks_client(settings.auth_jwks_url).get_signing_key_from_jwt(credentials.credentials)
        payload = jwt.decode(
            credentials.credentials,
            signing_key.key,
            algorithms=["RS256", "ES256"],
            audience=settings.auth_audience,
            issuer=settings.auth_issuer,
            options={"require": ["exp", "sub", "iss", "aud"]},
        )
    except Exception as exc:
        raise HTTPException(status_code=401, detail="Invalid or expired access token") from exc
    return Principal(subject=str(payload["sub"]), roles=_roles(payload))


def require_roles(*allowed: str):
    async def dependency(principal: Principal = Depends(current_principal)) -> Principal:
        if not principal.roles.intersection(allowed):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient role")
        return principal
    return dependency
