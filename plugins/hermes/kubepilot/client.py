"""Fixed read-only KubePilot HTTP boundary, independent of the backend package."""

import asyncio
import json
import math
import re
import socket
import threading
import time
from collections.abc import Coroutine
from datetime import datetime
from typing import Any

import httpx

from .settings import MAX_ITEMS, PluginError, Settings

_PATHS = {
    "health": "/health",
    "overview": "/v1/monitoring/overview",
    "workloads": "/v1/monitoring/workloads",
    "recommendations": "/v1/recommendations/live",
}
_NAMESPACE = re.compile(r"[a-z0-9](?:[-a-z0-9]{0,61}[a-z0-9])?")
_BEARER = re.compile(r"[A-Za-z0-9._~+/-]+=*")


def _invalid_response() -> PluginError:
    return PluginError("invalid_response", "KubePilot returned malformed or unsafe service data; refresh telemetry and check the API.")


def _unique_object(pairs: list[tuple[str, Any]]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise _invalid_response()
        result[key] = value
    return result


def _validate_tree(value: Any, token: str | None, depth: int = 0) -> None:
    if depth > 64:
        raise _invalid_response()
    if isinstance(value, str):
        if token and token in value:
            raise _invalid_response()
    elif isinstance(value, float) and not math.isfinite(value):
        raise _invalid_response()
    elif isinstance(value, dict):
        for key, item in value.items():
            _validate_tree(key, token, depth + 1)
            _validate_tree(item, token, depth + 1)
    elif isinstance(value, list):
        for item in value:
            _validate_tree(item, token, depth + 1)


def _text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _number(value: Any) -> bool:
    return type(value) in {int, float} and value >= 0


def _timestamp(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).utcoffset() is not None
    except ValueError:
        return False


def _validate_payload(operation: str, data: Any, token: str | None) -> None:
    _validate_tree(data, token)
    if not isinstance(data, dict):
        raise _invalid_response()
    if operation == "health":
        if not _text(data.get("status")):
            raise _invalid_response()
        return
    if not _text(data.get("source")):
        raise _invalid_response()
    if data.get("source") != "kubernetes":
        raise _invalid_response()
    if operation in {"overview", "workloads"} and data.get("metrics_source") != "metrics-server":
        raise _invalid_response()
    if operation == "overview":
        required = ("cpu_cores", "memory_mib", "pods_running", "pods_pending", "nodes_ready", "nodes_total")
        if (not _timestamp(data.get("observed_at")) or any(not _number(data.get(key)) for key in required)
                or any(type(data[key]) is not int for key in ("pods_running", "pods_pending", "nodes_ready", "nodes_total"))
                or data["nodes_ready"] > data["nodes_total"]):
            raise _invalid_response()
        return
    if not isinstance(data.get("items"), list):
        raise _invalid_response()
    if operation == "recommendations" and not _timestamp(data.get("generated_at")):
        raise _invalid_response()
    for item in data["items"]:
        identity = "pod" if operation == "workloads" else "workload"
        if (not isinstance(item, dict) or not _text(item.get("namespace"))
                or not _text(item.get(identity))):
            raise _invalid_response()
        if operation == "workloads":
            for key in ("cpu_millicores", "memory_mib", "metrics_age_seconds"):
                if not _number(item.get(key)):
                    raise _invalid_response()
            for key in ("cpu_request_millicores", "memory_request_mib", "cpu_throttling_ratio", "oom_count_24h"):
                if key in item and item[key] is not None and not _number(item[key]):
                    raise _invalid_response()
            if (item.get("cpu_throttling_ratio") is not None and item["cpu_throttling_ratio"] > 1
                    or item.get("oom_count_24h") is not None and item["oom_count_24h"] % 1 != 0):
                raise _invalid_response()
        else:
            rec = item.get("recommendation")
            if (item.get("mode") != "recommendation-only" or not _timestamp(item.get("observed_at"))
                    or not isinstance(item.get("metrics"), dict) or not isinstance(rec, dict)
                    or type(rec.get("requires_investigation")) is not bool
                    or not isinstance(rec.get("rationale"), list)
                    or any(not isinstance(reason, str) for reason in rec["rationale"])):
                raise _invalid_response()
            metrics = item["metrics"]
            if (metrics.get("namespace") != item["namespace"] or metrics.get("workload") != item["workload"]
                    or any(not _number(metrics.get(key)) for key in (
                        "cpu_millicores", "memory_mib", "metrics_age_seconds"))
                    or metrics["cpu_millicores"] <= 0 or metrics["memory_mib"] <= 0
                    or metrics.get("oom_count_24h") is not None and type(metrics["oom_count_24h"]) is not int
                    or type(metrics.get("slo_breach")) is not bool
                    or (metrics.get("cpu_throttling_ratio") is not None
                        and (not _number(metrics["cpu_throttling_ratio"])
                             or metrics["cpu_throttling_ratio"] > 1))):
                raise _invalid_response()
            for key in ("cpu_request_millicores", "memory_request_mib"):
                if key not in rec or (rec[key] is not None and (type(rec[key]) is not int or rec[key] <= 0)):
                    raise _invalid_response()


MAX_RESPONSE_BYTES = 1024 * 1024


def _remaining(deadline: float) -> float:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise PluginError("timeout", "KubePilot request exceeded the configured deadline.")
    return remaining


def _response_headers(response: httpx.Response) -> None:
    if 300 <= response.status_code < 400:
        raise PluginError("redirect_refused", "KubePilot redirects are refused; configure the final API endpoint.")
    if response.status_code == 401:
        raise PluginError("unauthorized", "KubePilot rejected the credential; check token validity and expiry.")
    if response.status_code == 403:
        raise PluginError("forbidden", "KubePilot denied this operation; verify the API role (recommendations require operator/admin).")
    if not 200 <= response.status_code < 300:
        raise PluginError("upstream_error", "KubePilot returned a non-success response; check service availability.")
    content_type = response.headers.get("content-type", "").split(";", 1)[0].lower()
    if content_type != "application/json" or response.headers.get("content-encoding", "identity").lower() != "identity":
        raise _invalid_response()
    size = response.headers.get("content-length")
    if size is not None:
        if not size.isascii() or not size.isdigit():
            raise _invalid_response()
        if len(size) > 10 or int(size) > MAX_RESPONSE_BYTES:
            raise PluginError("response_too_large", "KubePilot response exceeded the connector byte limit.")


def _append(body: bytearray, chunk: bytes, deadline: float) -> None:
    _remaining(deadline)
    if len(body) + len(chunk) > MAX_RESPONSE_BYTES:
        raise PluginError("response_too_large", "KubePilot response exceeded the connector byte limit.")
    body.extend(chunk)


# System getaddrinfo cannot be interrupted. Keep at most four credential-free DNS
# workers, detached from asyncio's default executor (whose shutdown waits for DNS).
# Cancellation destroys the request task; a late DNS answer can never resume it.
_DNS_SLOTS = threading.BoundedSemaphore(4)


class _RequestLoop(asyncio.SelectorEventLoop):
    async def getaddrinfo(self, host, port, *, family=0, type=0, proto=0, flags=0):
        if not _DNS_SLOTS.acquire(blocking=False):
            raise PluginError("connection_error", "KubePilot DNS capacity is busy; retry after outstanding lookups finish.")
        future = self.create_future()

        def deliver(result, failure) -> None:
            if not future.done():
                if failure is not None:
                    future.set_exception(failure)
                else:
                    future.set_result(result)

        def resolve() -> None:
            result, failure = None, None
            try:
                result = socket.getaddrinfo(host, port, family, type, proto, flags)
            except Exception as exc:
                failure = exc
            finally:
                _DNS_SLOTS.release()
            try:
                self.call_soon_threadsafe(deliver, result, failure)
            except RuntimeError:
                pass  # The cancelled request's loop was already closed.

        try:
            threading.Thread(target=resolve, name="kubepilot-dns", daemon=True).start()
        except BaseException:
            _DNS_SLOTS.release()
            raise
        return await future


def _request_runner(coroutine: Coroutine[Any, Any, bytearray]) -> bytearray:
    with asyncio.Runner(loop_factory=_RequestLoop) as runner:
        return runner.run(coroutine)


def _run_async(coroutine: Coroutine[Any, Any, bytearray]) -> bytearray:
    # Native Hermes handlers are synchronous, but may be called from an event-loop thread.
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return _request_runner(coroutine)
    result, failure = [], []

    def worker() -> None:
        try:
            result.append(_request_runner(coroutine))
        except BaseException as exc:
            failure.append(exc)

    thread = threading.Thread(target=worker, name="kubepilot-request")
    thread.start()
    thread.join()
    if failure:
        raise failure[0]
    return result[0]


class KubePilotClient:
    def __init__(self, settings: Settings, token: str | None, *, transport: httpx.BaseTransport | None = None):
        self._settings = settings
        self._token = token
        self._transport = transport

    def run(self, operation: str, namespace: str | None = None, limit: int | None = None) -> dict:
        if (not isinstance(operation, str) or operation not in _PATHS
                or (operation in {"health", "overview"} and (namespace is not None or limit is not None))
                or (namespace is not None and (not isinstance(namespace, str) or not _NAMESPACE.fullmatch(namespace)))
                or (limit is not None and (type(limit) is not int or not 1 <= limit <= MAX_ITEMS))):
            raise PluginError("invalid_arguments", "Use a declared read-only operation with a valid namespace and bounded integer limit.")
        token = self._token
        if token is None or token == "":
            if not self._settings.allow_unauthenticated_local:
                raise PluginError("missing_token", "Configure KUBEPILOT_API_TOKEN or explicitly opt in to loopback development access.")
        elif not isinstance(token, str) or len(token) > 16384 or not _BEARER.fullmatch(token):
            raise PluginError("invalid_token", "Configure a valid KUBEPILOT_API_TOKEN bearer credential.")
        headers = {"Accept": "application/json", "Accept-Encoding": "identity"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        deadline = time.monotonic() + self._settings.timeout_seconds
        params = {"namespace": namespace} if operation == "workloads" and namespace else None
        url = self._settings.api_url + _PATHS[operation]
        try:
            if self._transport is not None:
                body = self._fetch_injected(url, params, headers, deadline)
            else:
                body = _run_async(self._fetch_bounded(url, params, headers, deadline))
        except (httpx.TimeoutException, TimeoutError):
            raise PluginError("timeout", "KubePilot request exceeded the configured deadline.") from None
        except httpx.HTTPError:
            raise PluginError("connection_error", "KubePilot connection failed; check service availability and TLS configuration.") from None
        _remaining(deadline)
        try:
            data = json.loads(body.decode("utf-8"), object_pairs_hook=_unique_object)
        except (ValueError, UnicodeError, RecursionError):
            raise _invalid_response() from None
        _validate_payload(operation, data, token)
        _remaining(deadline)
        result = {"success": True, "operation": operation, "data": data}
        if operation in {"workloads", "recommendations"}:
            received = data["items"]
            matched = [item for item in received if namespace is None or item["namespace"] == namespace]
            cap = min(limit or self._settings.max_items, self._settings.max_items)
            result["data"] = {**data, "items": matched[:cap]}
            result["pagination"] = {
                "received_items": len(received), "matched_items": len(matched),
                "returned_items": len(matched[:cap]), "limit": cap,
                "truncated": len(matched) > cap, "namespace": namespace,
            }
        # Check the complete serialized envelope too: metadata and numeric JSON values
        # can echo a credential even when individual service strings do not.
        if token and token in json.dumps(result, allow_nan=False):
            raise _invalid_response()
        _remaining(deadline)
        return result

    def _fetch_injected(self, url: str, params: dict | None, headers: dict, deadline: float) -> bytearray:
        """Explicit trusted synchronous test transport; no ambient proxy or network fallback."""
        body = bytearray()
        with httpx.Client(
            transport=self._transport, timeout=_remaining(deadline),
            follow_redirects=False, trust_env=False, verify=True,
        ) as client:
            with client.stream("GET", url, headers=headers, params=params) as response:
                _remaining(deadline)
                _response_headers(response)
                chunks = [response.content] if response.is_stream_consumed else response.iter_raw()
                for chunk in chunks:
                    _append(body, chunk, deadline)
        _remaining(deadline)
        return body

    async def _fetch_bounded(self, url: str, params: dict | None, headers: dict, deadline: float) -> bytearray:
        # asyncio cancellation interrupts header trickles and each blocked body read,
        # unlike an HTTPX per-read inactivity timeout or a detached worker timeout.
        return await asyncio.wait_for(
            self._fetch_async(url, params, headers, deadline), timeout=_remaining(deadline)
        )

    async def _fetch_async(self, url: str, params: dict | None, headers: dict, deadline: float) -> bytearray:
        body = bytearray()
        async with httpx.AsyncClient(
            timeout=_remaining(deadline), follow_redirects=False, trust_env=False, verify=True,
        ) as client:
            async with client.stream("GET", url, headers=headers, params=params) as response:
                _remaining(deadline)
                _response_headers(response)
                async for chunk in response.aiter_raw():
                    _append(body, chunk, deadline)
        _remaining(deadline)
        return body
