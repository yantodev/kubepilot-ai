"""Read-only Hermes Dashboard routes for the KubePilot telemetry page.

The dashboard plugin is intentionally a thin adapter. KubePilot remains the
source of truth for Prometheus queries and policy checks; this module only
forwards bounded GET requests and rejects stale or malformed telemetry before
it reaches the browser.
"""

from __future__ import annotations

import ipaddress
import logging
import math
import os
import re
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, HTTPException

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


async def _get_json(path: str) -> dict[str, Any]:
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
            response = await client.get(f"{base_url}{path}", headers=headers)
    except httpx.TimeoutException as exc:
        raise _error(504, "KubePilot API request timed out") from exc
    except httpx.HTTPError as exc:
        raise _error(503, "KubePilot API is unavailable") from exc
    if 300 <= response.status_code < 400:
        raise _error(502, "KubePilot API redirects are not accepted")
    if response.status_code == 401:
        raise _error(502, "KubePilot API rejected the configured credential")
    if response.status_code == 403:
        raise _error(502, "KubePilot API denied the configured credential")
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
