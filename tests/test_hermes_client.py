"""Controlled connector tests; isolated namespace never executes plugin registration."""

import asyncio
import importlib
import json
import ssl
import subprocess
import sys
import threading
import time
import types
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import httpx
import pytest

PLUGIN = Path(__file__).resolve().parents[1] / "plugins/hermes/kubepilot"
PACKAGE = "kubepilot_client_boundary_tests"


@pytest.fixture
def modules():
    package = types.ModuleType(PACKAGE)
    package.__path__ = [str(PLUGIN)]
    sys.modules[PACKAGE] = package

    class LazySettings:
        def __getattr__(self, name):
            assert (PLUGIN / "settings.py").is_file(), "Settings validation is not implemented"
            return getattr(importlib.import_module(f"{PACKAGE}.settings"), name)

    try:
        yield LazySettings()
    finally:
        for name in list(sys.modules):
            if name == PACKAGE or name.startswith(f"{PACKAGE}."):
                del sys.modules[name]


class Context:
    def __init__(self, config: dict[str, Any]):
        self.config = config
        self.reads = []

    def get_config(self, key, default=None):
        self.reads.append(key)
        return self.config.get(key, default)


def test_settings_defaults_and_runtime_plugin_relative_config(modules):
    ctx = Context({"api_url": "https://metrics.example.test/base/"})
    first = modules.Settings.from_context(ctx)
    assert first.api_url == "https://metrics.example.test/base"
    assert first.timeout_seconds == 10.0
    assert first.max_items == 50
    assert first.allow_unauthenticated_local is False
    ctx.config.update(timeout_seconds=2.5, max_items=3)
    second = modules.Settings.from_context(ctx)
    assert (second.timeout_seconds, second.max_items) == (2.5, 3)
    assert set(ctx.reads) == {
        "api_url", "timeout_seconds", "max_items", "allow_unauthenticated_local"
    }


@pytest.mark.parametrize("url", [
    None, "", 123, "http://remote.example.test", "ftp://localhost", "//localhost",
    "https://user:password@example.test", "https://example.test/?token=sentinel",
    "https://example.test/#fragment", "https://example.test/?", "https://example.test/#",
    "https://example.test:bad", "https://example.test:0", "https://example.test:65536",
    "https://example.test/../private", "https://example.test/%2fsecret",
    "https://example.test\\@localhost", " https://example.test", "https://example.test\n",
    "http://localhost.evil.test", "http://127.1", "http://2130706433",
])
def test_settings_reject_unsafe_or_missing_target_without_echo(modules, url):
    with pytest.raises(modules.PluginError) as caught:
        modules.Settings(api_url=url)
    assert caught.value.code == "invalid_settings"
    assert "password" not in str(caught.value)
    assert "sentinel" not in str(caught.value)
    assert "example.test" not in str(caught.value)


@pytest.mark.parametrize("url", [
    "http://localhost:8000", "http://127.0.0.1:8000/api", "http://127.5.6.7",
    "http://[::1]:8000", "https://metrics.example.test:8443/api"
])
def test_settings_accept_literal_loopback_http_or_remote_https(modules, url):
    assert modules.Settings(api_url=url).api_url == url


@pytest.mark.parametrize("key,value", [
    ("timeout_seconds", 0), ("timeout_seconds", -1), ("timeout_seconds", 60.01),
    ("timeout_seconds", 0.09), ("timeout_seconds", True), ("timeout_seconds", "10"),
    ("timeout_seconds", float("nan")), ("timeout_seconds", float("inf")),
    ("timeout_seconds", 10 ** 500),
    ("max_items", 0), ("max_items", 201), ("max_items", True), ("max_items", 1.5),
    ("max_items", "50"), ("allow_unauthenticated_local", "false"),
    ("allow_unauthenticated_local", 1)
])
def test_settings_strict_bounded_nonsecret_options(modules, key, value):
    with pytest.raises(modules.PluginError) as caught:
        modules.Settings(api_url="https://example.test", **{key: value})
    assert caught.value.code == "invalid_settings"


def test_settings_remote_unauthenticated_opt_in_is_rejected(modules):
    with pytest.raises(modules.PluginError) as caught:
        modules.Settings(api_url="https://example.test", allow_unauthenticated_local=True)
    assert caught.value.code == "invalid_settings"


def client_module():
    assert (PLUGIN / "client.py").is_file(), "Secure HTTP client is not implemented"
    return importlib.import_module(f"{PACKAGE}.client")


@pytest.mark.parametrize("operation,path,payload", [
    ("health", "/health", {"status": "ok", "service": "fixture"}),
    ("overview", "/v1/monitoring/overview", {
        "observed_at": "2026-12-02T10:00:00+00:00", "source": "kubernetes",
        "metrics_source": "metrics-server",
        "cpu_cores": 2.125, "memory_mib": 1024.5, "pods_running": 8,
        "pods_pending": 1, "nodes_ready": 2, "nodes_total": 3,
    }),
    ("workloads", "/v1/monitoring/workloads", {
        "source": "kubernetes", "metrics_source": "metrics-server",
        "items": [{"namespace": "demo", "pod": "web-1", "cpu_millicores": 5.25,
                   "memory_mib": 6.0, "metrics_age_seconds": 1}]
    }),
    ("recommendations", "/v1/recommendations/live", {
        "source": "kubernetes", "generated_at": "2026-12-02T10:00:00+00:00", "items": []
    }),
])
def test_fixed_get_endpoints_and_bearer_headers_preserve_data(modules, operation, path, payload):
    seen = []

    def handle(request):
        seen.append(request)
        return httpx.Response(200, json=payload)

    settings = modules.Settings(api_url="https://example.test/api")
    result = client_module().KubePilotClient(settings, "dummy-token", transport=httpx.MockTransport(handle)).run(operation)
    assert result["success"] is True
    assert result["operation"] == operation
    assert result["data"] == payload
    assert len(seen) == 1
    assert str(seen[0].url) == f"https://example.test/api{path}"
    assert seen[0].method == "GET"
    assert seen[0].headers["authorization"] == "Bearer dummy-token"
    assert seen[0].headers["accept"] == "application/json"
    assert seen[0].headers["accept-encoding"] == "identity"
    assert seen[0].content == b""


@pytest.mark.parametrize("operation", ["health", "overview", "workloads", "recommendations"])
def test_all_operations_fail_closed_without_token_before_network(modules, operation):
    def forbidden(request):
        pytest.fail("Missing token must refuse before any network request")

    settings = modules.Settings(api_url="http://localhost:8000")
    with pytest.raises(modules.PluginError) as caught:
        client_module().KubePilotClient(settings, None, transport=httpx.MockTransport(forbidden)).run(operation)
    assert caught.value.code == "missing_token"


def test_explicit_loopback_development_opt_in_omits_auth_header(modules):
    def handle(request):
        assert "authorization" not in request.headers
        return httpx.Response(200, json={"status": "ok"})

    settings = modules.Settings(api_url="http://127.0.0.1:8000", allow_unauthenticated_local=True)
    result = client_module().KubePilotClient(settings, None, transport=httpx.MockTransport(handle)).run("health")
    assert result["data"] == {"status": "ok"}


@pytest.mark.parametrize("token", ["", " ", "Bearer bad", "bad\\r\\nx-header: bad", "ü", 1, False])
def test_malformed_tokens_fail_safely_before_network(modules, token):
    def forbidden(request):
        pytest.fail("Malformed token reached transport")

    settings = modules.Settings(api_url="https://example.test")
    with pytest.raises(modules.PluginError) as caught:
        client_module().KubePilotClient(settings, token, transport=httpx.MockTransport(forbidden)).run("health")
    assert caught.value.code in {"missing_token", "invalid_token"}
    assert "bad" not in str(caught.value)


@pytest.mark.parametrize("operation,namespace,limit", [
    ("write", None, None), ("/health", None, None), (None, None, None), ([], None, None),
    ("health", "default", None), ("overview", None, 1),
    ("workloads", "UPPER", None), ("workloads", "x/y", None), ("workloads", "", None),
    ("workloads", "a" * 64, None), ("workloads", "-x", None), ("workloads", "x-", None),
    ("workloads", 1, None), ("workloads", None, True), ("workloads", None, 0),
    ("recommendations", None, 201), ("workloads", None, 1.5), ("workloads", None, "3"),
])
def test_unsupported_operation_and_arguments_refuse_before_network(modules, operation, namespace, limit):
    def forbidden(request):
        pytest.fail("Invalid arguments reached transport")

    settings = modules.Settings(api_url="https://example.test")
    with pytest.raises(modules.PluginError) as caught:
        client_module().KubePilotClient(settings, "dummy-token", transport=httpx.MockTransport(forbidden)).run(operation, namespace, limit)
    assert caught.value.code == "invalid_arguments"


@pytest.mark.parametrize("status,code", [
    (301, "redirect_refused"), (302, "redirect_refused"), (307, "redirect_refused"),
    (401, "unauthorized"), (403, "forbidden"), (404, "upstream_error"),
    (429, "upstream_error"), (503, "upstream_error"),
])
def test_non_success_and_cross_origin_redirect_are_sanitized(modules, status, code):
    seen = []

    def handle(request):
        seen.append(request)
        return httpx.Response(status, headers={"location": "https://evil.test/dummy-token"},
                              text="dummy-token secret upstream traceback https://example.test")

    settings = modules.Settings(api_url="https://example.test")
    with pytest.raises(modules.PluginError) as caught:
        client_module().KubePilotClient(settings, "dummy-token", transport=httpx.MockTransport(handle)).run("health")
    assert caught.value.code == code
    assert len(seen) == 1
    for unsafe in ["dummy-token", "traceback", "example.test", "evil.test"]:
        assert unsafe not in str(caught.value)
    assert caught.value.__cause__ is None


@pytest.mark.parametrize("exception,code", [
    (httpx.ConnectError, "connection_error"), (httpx.ReadError, "connection_error"),
    (httpx.ReadTimeout, "timeout"), (httpx.ConnectTimeout, "timeout"),
    (httpx.RemoteProtocolError, "connection_error"),
])
def test_transport_errors_are_safe_structured_failures(modules, exception, code):
    def handle(request):
        raise exception("dummy-token https://example.test private upstream detail")

    settings = modules.Settings(api_url="https://example.test")
    with pytest.raises(modules.PluginError) as caught:
        client_module().KubePilotClient(settings, "dummy-token", transport=httpx.MockTransport(handle)).run("health")
    assert caught.value.code == code
    assert "dummy-token" not in str(caught.value)
    assert "example.test" not in str(caught.value)
    assert caught.value.__cause__ is None


@pytest.mark.parametrize("operation", ["workloads", "recommendations"])
def test_namespace_filter_and_item_cap_are_explicit_without_telemetry_rewrite(modules, operation):
    items = [
        {"namespace": "other", "pod": "skip", "workload": "skip", "cpu_millicores": 1.0,
         "memory_mib": 2.0, "metrics_age_seconds": 1.0},
        {"namespace": "demo", "pod": "web-1", "workload": "web-1", "cpu_millicores": 7.25,
         "memory_mib": 8.0, "metrics_age_seconds": 999999, "recommendation": {"requires_investigation": True,
         "rationale": ["Stale metrics"], "cpu_request_millicores": None, "memory_request_mib": None},
         "mode": "recommendation-only"},
        {"namespace": "demo", "pod": "web-2", "workload": "web-2", "cpu_millicores": 2.0,
         "memory_mib": 3.0, "metrics_age_seconds": 1.0},
        {"namespace": "demo", "pod": "web-3", "workload": "web-3", "cpu_millicores": 3.0,
         "memory_mib": 4.0, "metrics_age_seconds": 1.0},
    ]
    # Recommendations mirror the API: complete metrics, timestamps and recommendation-only mode.
    if operation == "recommendations":
        for item in items:
            item.update(observed_at="2026-12-02T10:00:00+00:00", mode="recommendation-only",
                        metrics={"namespace": item["namespace"], "workload": item["workload"],
                                 "cpu_millicores": 5.0, "memory_mib": 6.0,
                                 "metrics_age_seconds": 999999, "slo_breach": False,
                                 "oom_count_24h": 0, "cpu_throttling_ratio": None})
            item.setdefault("recommendation", {"requires_investigation": True, "rationale": ["Incomplete"],
                                               "cpu_request_millicores": None, "memory_request_mib": None})
    payload = {"source": "kubernetes", "metrics_source": "metrics-server", "items": items,
               "generated_at": "2026-12-02T10:00:00+00:00"}

    def handle(request):
        assert dict(request.url.params) == ({"namespace": "demo"} if operation == "workloads" else {})
        return httpx.Response(200, json=payload)

    settings = modules.Settings(api_url="https://example.test", max_items=2)
    result = client_module().KubePilotClient(settings, "dummy-token", transport=httpx.MockTransport(handle)).run(operation, "demo", 100)
    assert result["data"]["items"] == items[1:3]
    assert result["data"]["source"] == "kubernetes"
    assert result["pagination"] == {
        "received_items": 4, "matched_items": 3, "returned_items": 2,
        "limit": 2, "truncated": True, "namespace": "demo",
    }
    assert result["data"]["items"][0]["metrics_age_seconds"] == 999999
    assert result["data"]["items"][0]["cpu_millicores"] == 7.25
    assert result["data"]["items"][0]["recommendation"]["requires_investigation"] is True


@pytest.mark.parametrize("operation,payload", [
    ("health", {}), ("health", {"status": True}), ("health", []),
    ("overview", {"source": "legacy"}),
    ("overview", {"observed_at": "now", "source": "kubernetes", "metrics_source": "metrics-server", "cpu_cores": 1,
                  "memory_mib": 1, "pods_running": 1, "pods_pending": 0,
                  "nodes_ready": 1, "nodes_total": 1}),
    ("workloads", {}), ("workloads", {"items": [], "source": None}),
    ("workloads", {"items": {}, "source": "kubernetes", "metrics_source": "metrics-server"}),
    ("workloads", {"items": [None], "source": "kubernetes", "metrics_source": "metrics-server"}),
    ("workloads", {"items": [{"namespace": "demo"}], "source": "kubernetes", "metrics_source": "metrics-server"}),
    ("workloads", {"items": [{"namespace": "demo", "pod": "web", "cpu_millicores": "unknown"}], "source": "kubernetes", "metrics_source": "metrics-server"}),
    ("recommendations", {"items": [], "source": "kubernetes"}),
    ("recommendations", {"items": [{"namespace": "demo", "workload": "web"}],
                         "source": "kubernetes", "generated_at": "2026-12-02T10:00:00+00:00"}),
])
def test_malformed_payload_shapes_fail_closed(modules, operation, payload):
    settings = modules.Settings(api_url="https://example.test")
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json=payload))
    with pytest.raises(modules.PluginError) as caught:
        client_module().KubePilotClient(settings, "dummy-token", transport=transport).run(operation)
    assert caught.value.code == "invalid_response"


@pytest.mark.parametrize("content,content_type", [
    (b"<html>dummy-token</html>", "text/html"), (b"bad-json", "application/json"),
    (b'{"status":"ok","metric":NaN}', "application/json"),
    (b'{"status":"ok","metric":Infinity}', "application/json"),
    (b'{"status":"ok","metric":1e999}', "application/json"),
    (b'{"status":"ok","nested":{"v":-Infinity}}', "application/json"),
    (b'{"status":"ok","status":"bad"}', "application/json"),
    (b'\xff', "application/json"),
])
def test_invalid_json_mime_nonfinite_and_duplicate_keys_are_rejected(modules, content, content_type):
    transport = httpx.MockTransport(lambda request: httpx.Response(200, content=content,
                                       headers={"content-type": content_type}))
    with pytest.raises(modules.PluginError) as caught:
        client_module().KubePilotClient(modules.Settings("https://example.test"), "dummy-token", transport=transport).run("health")
    assert caught.value.code == "invalid_response"
    assert "dummy-token" not in str(caught.value)


@pytest.mark.parametrize("payload", [
    {"status": "ok", "echo": "Bearer dummy-token"},
    {"status": "ok", "nested": [{"x": "dummy-token"}]},
    {"status": "ok", "dummy-token": "as a key"},
])
def test_success_payload_cannot_echo_credential_in_values_or_keys(modules, payload):
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json=payload))
    with pytest.raises(modules.PluginError) as caught:
        client_module().KubePilotClient(modules.Settings("https://example.test"), "dummy-token", transport=transport).run("health")
    assert caught.value.code == "invalid_response"
    assert "dummy-token" not in str(caught.value)


def test_partial_workload_telemetry_fails_closed_without_defaults(modules):
    payload = {"items": [{"namespace": "demo", "pod": "web", "metrics_age_seconds": 999999}],
               "source": "kubernetes", "metrics_source": "metrics-server"}
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json=payload))
    with pytest.raises(modules.PluginError) as caught:
        client_module().KubePilotClient(modules.Settings("https://example.test"), "dummy-token", transport=transport).run("workloads", limit=1)
    assert caught.value.code == "invalid_response"


class TrackedStream(httpx.SyncByteStream):
    def __init__(self, chunks):
        self.chunks = chunks
        self.reads = 0
        self.closed = False

    def __iter__(self):
        for chunk in self.chunks:
            self.reads += 1
            yield chunk

    def close(self):
        self.closed = True


@pytest.mark.parametrize("declared", [True, False])
def test_response_bytes_are_bounded_and_stream_is_closed_early(modules, declared):
    stream = TrackedStream([b"x" * (512 * 1024)] * 5)
    headers = {"content-type": "application/json"}
    if declared:
        headers["content-length"] = str(3 * 1024 * 1024)
    transport = httpx.MockTransport(lambda request: httpx.Response(200, headers=headers, stream=stream))
    with pytest.raises(modules.PluginError) as caught:
        client_module().KubePilotClient(modules.Settings("https://example.test"), "dummy-token", transport=transport).run("health")
    assert caught.value.code == "response_too_large"
    assert stream.reads <= (0 if declared else 3)
    assert stream.closed


@pytest.mark.parametrize("status,headers", [
    (403, {"content-type": "application/json"}),
    (200, {"content-type": "text/html"}),
    (200, {"content-type": "application/json", "content-encoding": "gzip"}),
])
def test_error_mime_and_compression_refuse_without_reading_body(modules, status, headers):
    stream = TrackedStream([b"dummy-token secret body"])
    transport = httpx.MockTransport(lambda request: httpx.Response(status, headers=headers, stream=stream))
    with pytest.raises(modules.PluginError):
        client_module().KubePilotClient(modules.Settings("https://example.test"), "dummy-token", transport=transport).run("health")
    assert stream.reads == 0
    assert stream.closed


@pytest.fixture
def local_service():
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server: Any

        def do_GET(self):
            try:
                if self.server.mode == "headers":
                    for byte in b'HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: 15\r\n\r\n{"status":"ok"}':
                        self.connection.sendall(bytes([byte]))
                        time.sleep(0.025)
                    return
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()
                for _ in range(30):
                    self.wfile.write(b"1\r\n \r\n")
                    self.wfile.flush()
                    time.sleep(0.025)
                self.wfile.write(b'F\r\n{"status":"ok"}\r\n0\r\n\r\n')
                self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                pass

        def log_message(self, format, *args):
            pass

    server: Any = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    server.mode = "stream"
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


@pytest.mark.parametrize("mode", ["stream", "headers"])
def test_total_deadline_bounds_slow_trickle_not_just_inactivity(modules, local_service, mode):
    local_service.mode = mode
    settings = modules.Settings(f"http://127.0.0.1:{local_service.server_port}", timeout_seconds=0.18)
    started = time.monotonic()
    with pytest.raises(modules.PluginError) as caught:
        client_module().KubePilotClient(settings, "dummy-token").run("health")
    elapsed = time.monotonic() - started
    assert caught.value.code == "timeout"
    assert elapsed < 0.4, f"Total deadline was not enforced: {elapsed}"


def test_sync_client_works_when_invoked_from_running_event_loop(modules):
    async def invoke():
        transport = httpx.MockTransport(lambda request: httpx.Response(200, json={"status": "ok"}))
        return client_module().KubePilotClient(modules.Settings("https://example.test"), "dummy-token", transport=transport).run("health")

    assert asyncio.run(invoke())["data"] == {"status": "ok"}


def test_default_transport_ignores_proxy_and_netrc_environment(modules, local_service, monkeypatch):
    # The deadline fixture returns a bounded stream too slowly; a proxy must not change the failure.
    monkeypatch.setenv("HTTP_PROXY", "http://dummy-token@127.0.0.1:1")
    monkeypatch.setenv("ALL_PROXY", "http://dummy-token@127.0.0.1:1")
    monkeypatch.setenv("NO_PROXY", "")
    settings = modules.Settings(f"http://127.0.0.1:{local_service.server_port}", timeout_seconds=0.18)
    with pytest.raises(modules.PluginError) as caught:
        client_module().KubePilotClient(settings, "dummy-token").run("health")
    assert caught.value.code == "timeout"


@pytest.mark.parametrize("url", [
    "https://", "https://bad_host.test", "https://example..test", "https://example.test!",
    "https://[::1%eth0]", "https://host.test//api", "https://-host.test", "https://host.test./api",
    "http://[::1]evil", "https://[::1]evil:8000",
])
def test_ambiguous_target_syntax_is_refused_before_httpx(modules, url):
    with pytest.raises(modules.PluginError) as caught:
        modules.Settings(url)
    assert caught.value.code == "invalid_settings"


@pytest.mark.parametrize("token,namespace,payload", [
    ("987654321", None, {"status": "ok", "numeric_echo": 987654321}),
    ("demo", "demo", {"source": "kubernetes", "metrics_source": "metrics-server", "items": []}),
])
def test_serialized_envelope_including_metadata_never_contains_token(modules, token, namespace, payload):
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json=payload))
    with pytest.raises(modules.PluginError) as caught:
        client_module().KubePilotClient(modules.Settings("https://example.test"), token, transport=transport).run("workloads" if namespace else "health", namespace)
    assert caught.value.code == "invalid_response"
    assert token not in str(caught.value)


@pytest.mark.parametrize("field,value", [
    ("metrics", {}), ("metrics", {"namespace": "wrong", "workload": "web"}),
    ("recommendation", {"requires_investigation": "false", "rationale": []}),
    ("metrics", {"namespace": "demo", "workload": "web", "cpu_millicores": 0,
                 "memory_mib": 1, "metrics_age_seconds": 1, "slo_breach": False,
                 "oom_count_24h": 0, "cpu_throttling_ratio": None}),
    ("metrics", {"namespace": "demo", "workload": "web", "cpu_millicores": 1,
                 "memory_mib": 1, "metrics_age_seconds": 1, "slo_breach": False,
                 "oom_count_24h": 0.5, "cpu_throttling_ratio": 1.1}),
    ("recommendation", {"cpu_request_millicores": 0, "memory_request_mib": 1.5,
                        "requires_investigation": True, "rationale": []}),
])
def test_recommendation_requires_valid_metrics_and_investigation_shape(modules, field, value):
    item = {"namespace": "demo", "workload": "web", "mode": "recommendation-only",
            "observed_at": "2026-12-02T10:00:00+00:00",
            "metrics": {"namespace": "demo", "workload": "web", "cpu_millicores": 2,
                        "memory_mib": 5, "metrics_age_seconds": 999999,
                        "slo_breach": False, "oom_count_24h": 0, "cpu_throttling_ratio": None},
            "recommendation": {"cpu_request_millicores": None, "memory_request_mib": None,
                               "rationale": ["stale"], "requires_investigation": True}}
    item[field] = value
    payload = {"source": "kubernetes", "generated_at": "2026-12-02T10:00:00+00:00", "items": [item]}
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json=payload))
    with pytest.raises(modules.PluginError) as caught:
        client_module().KubePilotClient(modules.Settings("https://example.test"), "dummy-token", transport=transport).run("recommendations")
    assert caught.value.code == "invalid_response"


def test_total_deadline_includes_slow_system_dns_without_late_request(modules, monkeypatch):
    import socket

    finished = threading.Event()
    real_getaddrinfo = socket.getaddrinfo
    seen_requests = []
    original_send = httpx.AsyncClient.send

    def slow_dns(*args, **kwargs):
        time.sleep(0.6)
        finished.set()
        return real_getaddrinfo("127.0.0.1", 1, *args[2:], **kwargs)

    async def observe_send(self, request, **kwargs):
        seen_requests.append(request.url.path)
        return await original_send(self, request, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", slow_dns)
    monkeypatch.setattr(httpx.AsyncClient, "send", observe_send)
    settings = modules.Settings("http://localhost:1", timeout_seconds=0.1, allow_unauthenticated_local=True)
    started = time.monotonic()
    with pytest.raises(modules.PluginError) as caught:
        client_module().KubePilotClient(settings, None).run("health")
    assert caught.value.code == "timeout"
    assert time.monotonic() - started < 0.4
    count_at_return = len(seen_requests)
    assert finished.wait(2), "Controlled resolver did not finish"
    assert len(seen_requests) == count_at_return


def test_pending_dns_is_bounded_and_never_connects_after_timeout(modules, monkeypatch):
    import socket

    release = threading.Event()
    dns_calls = []
    connects = []
    original_dns = socket.getaddrinfo
    original_connect = socket.socket.connect

    def held_dns(*args, **kwargs):
        dns_calls.append(args[0])
        release.wait(3)
        return original_dns("127.0.0.1", 1, *args[2:], **kwargs)

    def observe_connect(self, *args):
        connects.append(args)
        return original_connect(self, *args)

    monkeypatch.setattr(socket, "getaddrinfo", held_dns)
    monkeypatch.setattr(socket.socket, "connect", observe_connect)
    settings = modules.Settings("http://localhost:1", timeout_seconds=0.1, allow_unauthenticated_local=True)
    try:
        for _ in range(4):
            with pytest.raises(modules.PluginError) as caught:
                client_module().KubePilotClient(settings, None).run("health")
            assert caught.value.code == "timeout"
        with pytest.raises(modules.PluginError) as caught:
            client_module().KubePilotClient(settings, None).run("health")
        assert caught.value.code == "connection_error"
        assert len(dns_calls) == 4
        assert not connects
    finally:
        release.set()
        for thread in threading.enumerate():
            if thread.name == "kubepilot-dns":
                thread.join(3)
    assert not connects, "Cancelled DNS resumed an HTTP connection after the deadline"
    assert not any(t.name == "kubepilot-dns" for t in threading.enumerate())


def test_default_async_transport_is_safe_inside_existing_event_loop(modules, local_service):
    async def invoke():
        settings = modules.Settings(f"http://127.0.0.1:{local_service.server_port}", timeout_seconds=0.18)
        with pytest.raises(modules.PluginError) as caught:
            client_module().KubePilotClient(settings, "dummy-token").run("health")
        assert caught.value.code == "timeout"

    asyncio.run(invoke())
    assert not any(thread.name == "kubepilot-request" for thread in threading.enumerate())


@pytest.mark.parametrize("change", [
    {"nodes_ready": 4}, {"pods_running": 1.5}, {"pods_pending": True},
    {"cpu_cores": -1}, {"memory_mib": "1024"},
])
def test_overview_rejects_contradictory_or_mistyped_metrics(modules, change):
    payload = {"observed_at": "2026-12-02T10:00:00+00:00", "source": "kubernetes", "metrics_source": "metrics-server",
               "cpu_cores": 2, "memory_mib": 1024, "pods_running": 8,
               "pods_pending": 1, "nodes_ready": 2, "nodes_total": 3, **change}
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json=payload))
    with pytest.raises(modules.PluginError) as caught:
        client_module().KubePilotClient(modules.Settings("https://example.test"), "dummy-token", transport=transport).run("overview")
    assert caught.value.code == "invalid_response"


@pytest.mark.parametrize("metric,value", [
    ("cpu_throttling_ratio", 1.1), ("oom_count_24h", 1.5),
    ("metrics_age_seconds", -1), ("memory_mib", False),
])
def test_workload_numeric_domains_are_enforced_without_normalization(modules, metric, value):
    payload = {"source": "kubernetes", "metrics_source": "metrics-server", "items": [{"namespace": "demo", "pod": "web", metric: value}]}
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json=payload))
    with pytest.raises(modules.PluginError) as caught:
        client_module().KubePilotClient(modules.Settings("https://example.test"), "dummy-token", transport=transport).run("workloads")
    assert caught.value.code == "invalid_response"


def test_remote_tls_verification_cannot_be_disabled_by_environment(modules, tmp_path, monkeypatch):
    key, certificate = tmp_path / "fixture.key", tmp_path / "fixture.crt"
    subprocess.run([
        "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
        "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost,IP:127.0.0.1",
        "-keyout", str(key), "-out", str(certificate),
    ], check=True, capture_output=True, timeout=10)

    class Handler(BaseHTTPRequestHandler):
        server: Any

        def do_GET(self):
            self.server.received = True
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"status":"ok"}')

        def log_message(self, format, *args):
            pass

    server: Any = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.received = False
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(certificate, key)
    server.socket = context.wrap_socket(server.socket, server_side=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setenv("SSL_CERT_FILE", str(certificate))
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:1")
    try:
        with pytest.raises(modules.PluginError) as caught:
            settings = modules.Settings(f"https://127.0.0.1:{server.server_port}", timeout_seconds=1)
            client_module().KubePilotClient(settings, "dummy-token").run("health")
        assert caught.value.code == "connection_error"
        assert not server.received
        assert "dummy-token" not in str(caught.value)
        # A separately trusted fixture control proves the listener works, not a dead server.
        trusted = ssl.create_default_context(cafile=str(certificate))
        with httpx.Client(verify=trusted, trust_env=False) as control:
            assert control.get(f"https://127.0.0.1:{server.server_port}/health").json() == {"status": "ok"}
        assert server.received
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_response_nesting_is_bounded_before_recursion_failure(modules):
    body = b'{"status":"ok","nested":' + b'[' * 100 + b'0' + b']' * 100 + b'}'
    transport = httpx.MockTransport(lambda request: httpx.Response(200, content=body,
                                       headers={"content-type": "application/json"}))
    with pytest.raises(modules.PluginError) as caught:
        client_module().KubePilotClient(modules.Settings("https://example.test"), "dummy-token", transport=transport).run("health")
    assert caught.value.code == "invalid_response"


def test_limit_is_applied_before_return_and_invalid_hidden_rows_are_not_ignored(modules):
    payload = {"source": "kubernetes", "metrics_source": "metrics-server", "items": [
        {"namespace": "demo", "pod": "web"},
        {"namespace": "other", "pod": "ignored", "cpu_millicores": "unknown"},
    ]}
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json=payload))
    with pytest.raises(modules.PluginError) as caught:
        client_module().KubePilotClient(modules.Settings("https://example.test"), "dummy-token", transport=transport).run("workloads", "demo", 1)
    assert caught.value.code == "invalid_response"


def test_structured_error_is_json_safe(modules):
    error = modules.PluginError("invalid_settings", "Configure KubePilot settings.")
    assert error.code == "invalid_settings"
    assert json.loads(json.dumps({"code": error.code, "message": str(error)})) == {
        "code": "invalid_settings", "message": "Configure KubePilot settings."
    }
