"""Explicit native Hermes integration probe, run with its runtime in a disposable home.

Not part of ordinary pytest: requires an installed Hermes checkout on PYTHONPATH.
All telemetry here is a controlled HTTP fixture, not live cluster evidence.
"""

import json
import os
import socket
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

EXPECTED = {
    "kubepilot_health", "kubepilot_overview", "kubepilot_workloads", "kubepilot_recommendations"
}
STAMP = "2026-12-02T13:00:00+00:00"
WORKLOAD = {
    "namespace": "payments", "pod": "api-fixture", "cpu_millicores": 80,
    "memory_mib": 120,
    "metrics_age_seconds": 10, "oom_count_24h": 0,
}
CANDIDATE = {
    "namespace": "payments", "workload": "api-fixture", "observed_at": STAMP,
    "metrics": {
        "namespace": "payments", "workload": "api-fixture", "cpu_millicores": 90,
        "memory_mib": 130, "metrics_age_seconds": 10, "slo_breach": False,
        "oom_count_24h": 0, "cpu_throttling_ratio": None,
    },
    "mode": "recommendation-only",
    "recommendation": {
        "cpu_request_millicores": 117, "memory_request_mib": 156,
        "rationale": ["Controlled fixture only"], "requires_investigation": False,
    },
}


def main() -> None:
    home = Path(os.environ["HERMES_HOME"]).resolve()
    scratch = Path(os.environ["TMPDIR"]).resolve()
    if home == scratch or not home.is_relative_to(scratch):
        raise SystemExit("Native smoke requires an explicitly disposable scratch HERMES_HOME")

    from agent.secret_scope import reset_secret_scope, set_secret_scope
    from hermes_cli.plugins import discover_plugins, get_plugin_manager
    from tools.registry import registry

    def deny(*args, **kwargs):
        raise AssertionError("Plugin discovery attempted a network connection")

    with patch.object(socket.socket, "connect", deny):
        discover_plugins(force=True)
    manager = get_plugin_manager()
    loaded = manager._plugins.get("kubepilot")
    assert loaded is not None and loaded.enabled and not loaded.error
    assert set(loaded.tools_registered) == EXPECTED
    assert "kubepilot:kubepilot" in manager._plugin_skills
    assert manager._plugin_skills["kubepilot:kubepilot"]["description"].startswith("Use when")
    assert not any(name == "kubepilot" or name.startswith("kubepilot.") for name in sys.modules), (
        "Discovery imported the application's kubepilot package"
    )
    events = []

    class Fixture(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def do_GET(self):
            events.append({"method": "GET", "path": self.path,
                           "authenticated": self.headers.get("Authorization") == "Bearer fixture-native-token"})
            if self.path != "/health" and self.headers.get("Authorization") != "Bearer fixture-native-token":
                self.send_response(401)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"detail":"fixture auth refusal"}')
                return
            path = self.path.partition("?")[0]
            payloads = {
                "/health": {"status": "ok"},
                "/v1/monitoring/overview": {
                    "source": "kubernetes", "metrics_source": "metrics-server", "observed_at": STAMP, "cpu_cores": 1.5,
                    "memory_mib": 300, "pods_running": 2, "pods_pending": 0,
                    "nodes_ready": 1, "nodes_total": 1,
                },
                "/v1/monitoring/workloads": {"source": "kubernetes", "metrics_source": "metrics-server", "items": [WORKLOAD]},
                "/v1/recommendations/live": {"source": "kubernetes", "metrics_source": "metrics-server", "generated_at": STAMP, "items": [CANDIDATE]},
            }
            raw = json.dumps(payloads[path]).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Fixture)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        # The disposable home was preconfigured through `hermes config set`.
        # Update its api_url using that same supported CLI, not the real profile.
        import subprocess

        subprocess.run(["hermes", "config", "set", "plugins.entries.kubepilot.settings.api_url",
                        f"http://127.0.0.1:{server.server_port}"], check=True, capture_output=True)
        results = {}
        scope = set_secret_scope({"KUBEPILOT_API_TOKEN": "fixture-native-token"}, profile_home=str(home))
        try:
            for name in sorted(EXPECTED):
                args = {"namespace": "payments", "limit": 1} if name in {
                    "kubepilot_workloads", "kubepilot_recommendations"
                } else {}
                entry = registry.get_entry(name, scope=manager.scope_key)
                assert entry is not None and entry.check_fn is not None and entry.check_fn()
                raw_result = registry.dispatch(name, args, scope=manager.scope_key)
                assert isinstance(raw_result, str)
                result = json.loads(raw_result)
                assert result["success"] is True, result
                assert "fixture-native-token" not in json.dumps(result)
                results[name] = {"success": True}
        finally:
            reset_secret_scope(scope)
        scope = set_secret_scope({"KUBEPILOT_API_TOKEN": "fixture-expired-token"}, profile_home=str(home))
        try:
            raw_result = registry.dispatch("kubepilot_overview", {}, scope=manager.scope_key)
            assert isinstance(raw_result, str)
            result = json.loads(raw_result)
            assert result["success"] is False and "error" in result
            assert "fixture-expired-token" not in json.dumps(result)
            results["auth_refusal"] = {"success": False, "code": result["error"]["code"]}
        finally:
            reset_secret_scope(scope)
        assert len(events) == 5, events
        assert all(row["method"] == "GET" for row in events)
        assert {e["path"] for e in events} == {
            "/health", "/v1/monitoring/overview", "/v1/monitoring/workloads?namespace=payments",
            "/v1/recommendations/live",
        }, events
        report = {"evidence": "controlled-local-http-fixture-not-production", "home": str(home),
                  "discovered_tools": sorted(EXPECTED), "skill": "kubepilot:kubepilot",
                  "inert_discovery": True, "results": results, "requests": events}
        (home / "native-smoke-report.json").write_text(json.dumps(report, indent=2))
        print(json.dumps(report, indent=2))
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
        manager.unload()


if __name__ == "__main__":
    main()
