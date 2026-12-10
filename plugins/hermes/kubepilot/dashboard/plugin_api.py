"""Hermes Dashboard telemetry and admin-only Prometheus setup routes.

The dashboard plugin is intentionally a thin adapter. KubePilot remains the
source of truth for Prometheus queries and policy checks; this module only
forwards telemetry requests and rejects stale or malformed telemetry before
it reaches the browser. Setup writes only connection settings on KubePilot.
"""

from __future__ import annotations

import ipaddress
import json
import logging
import math
import os
import re
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, HTTPException, Request, Response

router = APIRouter()
logger = logging.getLogger(__name__)

_DEFAULT_API_URL = "http://127.0.0.1:8000"
_DEFAULT_TIMEOUT_SECONDS = 10.0
_DEFAULT_MAX_AGE_SECONDS = 180
_MAX_RESPONSE_BYTES = 1024 * 1024
_BEARER = re.compile(r"[A-Za-z0-9._~+/-]+=*")


class TelemetryUnavailable(Exception):
    """Raised when the upstream response is unsafe to display."""


def _loopback(host: str | None) -> bool:
    if host == "localhost":
        return True
    try:
        return bool(host and ipaddress.ip_address(host).is_loopback)
    except ValueError:
        return False


def _configured_api_url() -> str:
    """Resolve the dashboard setting without reading it during module import."""
    value = os.environ.get("KUBEPILOT_API_URL", "").strip()
    if not value:
        try:
            from hermes_cli.config import cfg_get, load_config_readonly

            config = load_config_readonly()
            value = str(
                cfg_get(
                    config,
                    "plugins",
                    "entries",
                    "kubepilot",
                    "settings",
                    "api_url",
                    default="",
                )
                or ""
            ).strip()
        except Exception:
            # A missing Hermes runtime is valid for isolated unit tests. The
            # explicit environment variable remains the portable contract.
            value = ""
    return value.rstrip("/") or _DEFAULT_API_URL


def _configured_token() -> str | None:
    token = os.environ.get("KUBEPILOT_API_TOKEN", "").strip()
    if token:
        return token
    try:
        from agent.secret_scope import get_secret

        return get_secret("KUBEPILOT_API_TOKEN") or None
    except Exception:
        return None


def _settings() -> tuple[str, float, int, str | None]:
    try:
        timeout = float(os.environ.get("KUBEPILOT_DASHBOARD_TIMEOUT_SECONDS", _DEFAULT_TIMEOUT_SECONDS))
        max_age = int(os.environ.get("KUBEPILOT_DASHBOARD_MAX_AGE_SECONDS", _DEFAULT_MAX_AGE_SECONDS))
    except (TypeError, ValueError):
        raise TelemetryUnavailable("invalid dashboard telemetry settings") from None
    if not math.isfinite(timeout) or not 0.2 <= timeout <= 30:
        raise TelemetryUnavailable("invalid dashboard telemetry settings")
    if not 1 <= max_age <= 3600:
        raise TelemetryUnavailable("invalid dashboard telemetry settings")

    base_url = _configured_api_url()
    try:
        parsed = urlsplit(base_url)
        host = parsed.hostname
    except ValueError:
        raise TelemetryUnavailable("invalid KubePilot API URL") from None
    if (
        parsed.scheme not in {"http", "https"}
        or not host
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
    ):
        raise TelemetryUnavailable("invalid KubePilot API URL")
    if parsed.scheme == "http" and not _loopback(host):
        raise TelemetryUnavailable("remote KubePilot APIs require HTTPS")
    token = _configured_token()
    if token is not None and (not isinstance(token, str) or not 0 < len(token) <= 16384 or not _BEARER.fullmatch(token)):
        raise TelemetryUnavailable("invalid KubePilot bearer token")
    if not _loopback(host) and not token:
        raise TelemetryUnavailable("remote KubePilot APIs require a bearer token")
    return base_url, timeout, max_age, token


def _error(status_code: int, message: str) -> HTTPException:
    return HTTPException(status_code=status_code, detail=message)


def _configuration_payload() -> dict[str, Any]:
    base_url, timeout, max_age, token = _settings()
    parsed = urlsplit(base_url)
    return {
        "api_url": base_url,
        "api_host": parsed.hostname,
        "loopback": _loopback(parsed.hostname),
        "token_configured": bool(token),
        "timeout_seconds": timeout,
        "max_age_seconds": max_age,
        "prometheus_url_configured_on": "KubePilot API server",
    }


async def _api_json(path: str, *, method: str = "GET", body: dict | None = None) -> dict[str, Any]:
    base_url, timeout, _max_age, token = _settings()
    headers = {"Accept": "application/json", "Accept-Encoding": "identity"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        async with httpx.AsyncClient(
            timeout=timeout,
            follow_redirects=False,
            trust_env=False,
            verify=True,
        ) as client:
            response = await client.request(method, f"{base_url}{path}", headers=headers, json=body)
    except httpx.TimeoutException as exc:
        raise _error(504, "KubePilot API request timed out") from exc
    except httpx.HTTPError as exc:
        raise _error(503, "KubePilot API is unavailable") from exc
    if 300 <= response.status_code < 400:
        raise _error(502, "KubePilot API redirects are not accepted")
    if response.status_code == 401:
        raise _error(502, "KubePilot API rejected the configured credential")
    if response.status_code == 403:
        if path.startswith("/v1/monitoring/prometheus/"):
            raise _error(403, "Prometheus setup requires a KubePilot API token with the admin role")
        raise _error(502, "KubePilot API denied the configured credential")
    if path.startswith("/v1/monitoring/prometheus/"):
        if response.status_code == 404:
            raise _error(502, "Update the KubePilot API to enable Prometheus setup")
        if response.status_code == 422:
            # Only relay known static validation text, never upstream bodies
            # which could contain the submitted credential.
            allowed = {
                "Invalid Prometheus setup fields",
                "Invalid Prometheus bearer credential format",
                "Invalid Prometheus URL or host not allowed; configure PROMETHEUS_ALLOWED_HOSTS on the API server.",
                "Choose either a replacement token or removal",
                "Re-enter or remove the Prometheus token when changing the URL",
                "Prometheus bearer authentication requires HTTPS for remote hosts",
                "Prometheus setup exceeds the storage size limit",
            }
            try:
                detail = response.json().get("detail")
            except (ValueError, AttributeError):
                detail = None
            message = detail if isinstance(detail, str) and detail in allowed else "Invalid Prometheus setup fields"
            raise _error(422, message)
        if response.status_code == 503:
            message = ("Prometheus connection failed; check URL, bearer token, TLS and network access"
                       if path.endswith("/test") else "Prometheus setup storage is unavailable; check permissions on the KubePilot API server")
            raise _error(503, message)
    if not 200 <= response.status_code < 300:
        raise _error(502, "KubePilot API returned an error")
    content_type = response.headers.get("content-type", "").split(";", 1)[0].lower()
    if content_type != "application/json" or len(response.content) > _MAX_RESPONSE_BYTES:
        raise _error(502, "KubePilot API returned an unsafe response")
    try:
        payload = response.json()
    except (ValueError, UnicodeError) as exc:
        raise _error(502, "KubePilot API returned malformed JSON") from exc
    if not isinstance(payload, dict):
        raise _error(502, "KubePilot API returned malformed data")
    return payload


async def _get_json(path: str) -> dict[str, Any]:
    return await _api_json(path)


async def _setup_input(request: Request) -> dict:
    origin = request.headers.get("origin")
    if request.headers.get("sec-fetch-site") == "cross-site" or (origin and origin != str(request.base_url).rstrip("/")):
        raise _error(403, "Cross-site setup requests are refused")
    if request.headers.get("content-type", "").split(";", 1)[0].lower() != "application/json":
        raise _error(415, "Setup requires application/json")
    data = bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data) > 32768:
            raise _error(413, "Setup request is too large")
    try:
        body = json.loads(data)
    except ValueError:
        raise _error(422, "Invalid Prometheus setup fields") from None
    if not isinstance(body, dict) or not body.keys() <= {"prometheus_url", "prometheus_token", "clear_token"}:
        raise _error(422, "Invalid Prometheus setup fields")
    if (not isinstance(body.get("prometheus_url"), str)
            or len(body["prometheus_url"]) > 2048
            or body.get("prometheus_token") is not None and not isinstance(body["prometheus_token"], str)
            or type(body.get("clear_token", False)) is not bool):
        raise _error(422, "Invalid Prometheus setup fields")
    return body


def _safe_setup(payload: dict[str, Any]) -> dict[str, Any]:
    if (not isinstance(payload.get("prometheus_url"), str)
            or type(payload.get("token_configured")) is not bool
            or payload.get("source") not in {"environment", "setup"}
            or not isinstance(payload.get("allowed_hosts"), list)):
        raise _error(502, "KubePilot returned malformed setup data")
    try:
        url = urlsplit(payload["prometheus_url"])
        if url.scheme not in {"http", "https"} or not url.hostname or url.username is not None or url.password is not None or url.query or url.fragment:
            raise ValueError
    except ValueError:
        raise _error(502, "KubePilot returned unsafe setup data") from None
    return {key: payload[key] for key in ("prometheus_url", "token_configured", "source", "allowed_hosts")}


@router.get("/prometheus-config")
async def prometheus_config(response: Response) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    return {"ok": True, "data": _safe_setup(await _api_json("/v1/monitoring/prometheus/config"))}


@router.post("/prometheus-config")
async def save_prometheus_config(request: Request, response: Response) -> dict[str, Any]:
    body = await _setup_input(request)
    response.headers["Cache-Control"] = "no-store"
    payload = await _api_json("/v1/monitoring/prometheus/config", method="POST", body=body)
    return {"ok": True, "data": _safe_setup(payload)}


@router.post("/prometheus-config/test")
async def test_prometheus_config(request: Request, response: Response) -> dict[str, Any]:
    body = await _setup_input(request)
    response.headers["Cache-Control"] = "no-store"
    payload = await _api_json("/v1/monitoring/prometheus/test", method="POST", body=body)
    if payload.get("status") != "connected":
        raise _error(502, "Prometheus connection could not be verified")
    return {"ok": True, "data": {"status": "connected"}}


def _finite_nonnegative(value: Any) -> bool:
    return type(value) in {int, float} and math.isfinite(float(value)) and value >= 0


def _validate_timestamp(value: Any, max_age_seconds: int) -> None:
    if not isinstance(value, str):
        raise TelemetryUnavailable("telemetry timestamp is missing")
    try:
        observed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise TelemetryUnavailable("telemetry timestamp is malformed") from exc
    if observed.tzinfo is None:
        raise TelemetryUnavailable("telemetry timestamp has no timezone")
    age = (datetime.now(timezone.utc) - observed).total_seconds()
    if age < -30 or age > max_age_seconds:
        raise TelemetryUnavailable("telemetry is stale or from the future")


def _validate_overview(payload: dict[str, Any], max_age_seconds: int) -> None:
    if payload.get("source") != "prometheus":
        raise TelemetryUnavailable("telemetry source is not Prometheus")
    _validate_timestamp(payload.get("observed_at"), max_age_seconds)
    numeric = ("cpu_cores", "memory_mib", "pods_running", "pods_pending", "nodes_ready", "nodes_total")
    if any(not _finite_nonnegative(payload.get(key)) for key in numeric):
        raise TelemetryUnavailable("overview telemetry is malformed")
    integer_fields = ("pods_running", "pods_pending", "nodes_ready", "nodes_total")
    if any(type(payload[key]) is not int for key in integer_fields):
        raise TelemetryUnavailable("overview counters are malformed")
    if payload["nodes_ready"] > payload["nodes_total"]:
        raise TelemetryUnavailable("overview counters contradict each other")


def _validate_workloads(payload: dict[str, Any], max_age_seconds: int) -> None:
    if payload.get("source") != "prometheus" or not isinstance(payload.get("items"), list):
        raise TelemetryUnavailable("workload telemetry is malformed")
    for item in payload["items"]:
        if not isinstance(item, dict) or not all(isinstance(item.get(key), str) and item[key].strip() for key in ("namespace", "pod")):
            raise TelemetryUnavailable("workload identity is malformed")
        for key, value in item.items():
            if key != "namespace" and key != "pod" and not _finite_nonnegative(value):
                raise TelemetryUnavailable("workload telemetry contains an invalid value")
        if "metrics_age_seconds" not in item or item["metrics_age_seconds"] > max_age_seconds:
            raise TelemetryUnavailable("workload telemetry is stale")
        if item.get("cpu_throttling_ratio", 0) > 1 or item.get("oom_count_24h", 0) % 1 != 0:
            raise TelemetryUnavailable("workload telemetry contradicts its bounds")


async def _telemetry(path: str) -> dict[str, Any]:
    payload = await _get_json(path)
    _base_url, _timeout, max_age, _token = _settings()
    if path.endswith("/overview"):
        _validate_overview(payload, max_age)
    else:
        _validate_workloads(payload, max_age)
    return {"ok": True, "data": payload}


@router.get("/health")
async def health() -> dict[str, Any]:
    try:
        payload = await _get_json("/health")
    except TelemetryUnavailable as exc:
        logger.warning("KubePilot health refused: category=configuration_unavailable")
        raise _error(502, "KubePilot API configuration is unavailable") from exc
    if not isinstance(payload.get("status"), str) or not payload["status"].strip():
        raise _error(502, "KubePilot health response is malformed")
    return {"ok": True, "data": payload}


@router.get("/config")
async def config() -> dict[str, Any]:
    try:
        return {"ok": True, "data": _configuration_payload()}
    except TelemetryUnavailable as exc:
        logger.warning("KubePilot config refused: category=configuration_unavailable")
        raise _error(502, "KubePilot API configuration is unavailable") from exc


@router.get("/overview")
async def overview() -> dict[str, Any]:
    try:
        return await _telemetry("/v1/monitoring/overview")
    except TelemetryUnavailable as exc:
        logger.warning("KubePilot overview refused: category=telemetry_unavailable")
        raise _error(502, "KubePilot overview telemetry is unavailable") from exc


@router.get("/workloads")
async def workloads() -> dict[str, Any]:
    try:
        return await _telemetry("/v1/monitoring/workloads")
    except TelemetryUnavailable as exc:
        logger.warning("KubePilot workloads refused: category=telemetry_unavailable")
        raise _error(502, "KubePilot workload telemetry is unavailable") from exc
