"""Admin-only telemetry connection setup; no Kubernetes access."""

import json
import logging

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import ValidationError

from kubepilot.core.config import get_settings
from kubepilot.core.prometheus_config import (
    MAX_CONFIG_BYTES,
    ConfigurationUnavailable,
    PrometheusUpdate,
    candidate_connection,
    configuration_view,
    save_configuration,
)
from kubepilot.observability.prometheus import PrometheusClient
from kubepilot.security.auth import Principal, require_roles

router = APIRouter(prefix="/v1/monitoring/prometheus", tags=["monitoring setup"])
logger = logging.getLogger(__name__)


async def setup_body(request: Request) -> PrometheusUpdate:
    """Do not let automatic validation echo bearer tokens in 422 responses."""
    if request.headers.get("content-type", "").split(";", 1)[0].lower() != "application/json":
        raise HTTPException(415, "Setup requires application/json")
    data = bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data) > MAX_CONFIG_BYTES:
            raise HTTPException(413, "Setup request is too large")
    try:
        return PrometheusUpdate.model_validate(json.loads(data))
    except (ValueError, ValidationError):
        raise HTTPException(422, "Invalid Prometheus setup fields") from None


@router.get("/config")
def get_config(response: Response, _user: Principal = Depends(require_roles("admin"))) -> dict:
    response.headers["Cache-Control"] = "no-store"
    try:
        return configuration_view()
    except (ConfigurationUnavailable, ValueError):
        raise HTTPException(503, "Saved Prometheus setup is unavailable; check API storage permissions and configuration") from None


@router.post("/config")
def save_config(response: Response, user: Principal = Depends(require_roles("admin")),
                body: PrometheusUpdate = Depends(setup_body)) -> dict:
    response.headers["Cache-Control"] = "no-store"
    try:
        result = save_configuration(body)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    except (OSError, ConfigurationUnavailable):
        raise HTTPException(503, "Unable to save Prometheus setup; check API storage permissions and configuration") from None
    logger.info("Prometheus setup saved", extra={"actor": user.subject, "event": "prometheus_setup_saved"})
    return result


@router.post("/test")
async def test_connection(_user: Principal = Depends(require_roles("admin")),
                          body: PrometheusUpdate = Depends(setup_body)) -> dict:
    try:
        connection = candidate_connection(body)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    except ConfigurationUnavailable:
        raise HTTPException(503, "Saved Prometheus setup is unavailable") from None
    try:
        client = PrometheusClient(connection.prometheus_url, get_settings().prometheus_timeout_seconds,
                                  bearer_token=connection.prometheus_token)
        payload = await client.query("vector(1)")
        rows = payload.get("result")
        if payload.get("resultType") != "vector" or not isinstance(rows, list) or len(rows) != 1 or float(rows[0]["value"][1]) != 1:
            raise ValueError("Unexpected query result")
    except Exception:
        logger.warning("Prometheus setup test failed", extra={"event": "prometheus_setup_test_failed"})
        raise HTTPException(503, "Prometheus connection failed; check URL, bearer token, TLS and network access") from None
    return {"status": "connected", "message": "Query API reachable. Refresh telemetry to verify scrape targets."}
