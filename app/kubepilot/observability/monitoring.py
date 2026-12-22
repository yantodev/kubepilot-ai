"""Current cluster and pod telemetry from the Kubernetes API and metrics-server."""

import asyncio
import math
from datetime import datetime, timezone

from kubepilot.core.kubernetes import KubeconfigError, KubernetesClient, parse_quantity


def _now() -> float:
    return datetime.now(timezone.utc).timestamp()


def _items(payload: dict) -> list[dict]:
    items = payload.get("items")
    if not isinstance(items, list) or not all(isinstance(item, dict) for item in items):
        raise ValueError("Malformed Kubernetes API list response")
    return items


def _ready_nodes(nodes: list[dict]) -> int:
    ready = 0
    for node in nodes:
        conditions = node.get("status", {}).get("conditions", [])
        if any(
            condition.get("type") == "Ready" and condition.get("status") == "True"
            for condition in conditions if isinstance(condition, dict)
        ):
            ready += 1
    return ready


def _timestamp(value: object) -> float:
    if not isinstance(value, str):
        raise ValueError("Metrics-server response is missing timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError("Metrics-server response contains an invalid timestamp") from None
    if parsed.tzinfo is None:
        raise ValueError("Metrics-server timestamp must include a timezone")
    return parsed.timestamp()


def _metric_age(value: object, *, strict: bool, max_age_seconds: int) -> float:
    timestamp = _timestamp(value)
    age = _now() - timestamp
    if not math.isfinite(age) or (strict and (age > max_age_seconds or age < -5)):
        raise ValueError("Metrics-server evidence is stale or future-dated")
    return round(max(age, 0.0), 2)


def _usage(item: dict) -> tuple[float, float]:
    usage = item.get("usage")
    if not isinstance(usage, dict):
        raise ValueError("Metrics-server response is missing resource usage")
    try:
        cpu = parse_quantity(usage["cpu"], resource="cpu")
        memory = parse_quantity(usage["memory"], resource="memory")
    except (KeyError, KubeconfigError) as exc:
        raise ValueError("Metrics-server response contains invalid resource usage") from exc
    return cpu, memory


def _pod_requests(pod: dict) -> tuple[float | None, float | None]:
    containers = pod.get("spec", {}).get("containers", [])
    if not isinstance(containers, list):
        return None, None
    cpu = memory = 0.0
    saw_cpu = saw_memory = False
    for container in containers:
        if not isinstance(container, dict):
            continue
        requests = container.get("resources", {}).get("requests", {})
        if not isinstance(requests, dict):
            continue
        try:
            if "cpu" in requests:
                cpu += parse_quantity(requests["cpu"], resource="cpu")
                saw_cpu = True
            if "memory" in requests:
                memory += parse_quantity(requests["memory"], resource="memory")
                saw_memory = True
        except KubeconfigError as exc:
            raise ValueError("Kubernetes pod contains invalid resource requests") from exc
    return (cpu if saw_cpu else None), (memory if saw_memory else None)


async def _gather(*awaitables):
    return await asyncio.gather(*awaitables)


async def overview(client: KubernetesClient) -> dict:
    nodes, pods, node_metrics = await _gather(
        client.nodes(), client.pods(), client.node_metrics(),
    )
    node_rows = _items(nodes)
    pod_rows = _items(pods)
    metric_rows = _items(node_metrics)
    cpu_millicores = memory_mib = 0.0
    for item in metric_rows:
        cpu, memory = _usage(item)
        cpu_millicores += cpu
        memory_mib += memory
    phases = [item.get("status", {}).get("phase") for item in pod_rows]
    return {
        "observed_at": datetime.fromtimestamp(_now(), timezone.utc).isoformat(),
        "source": "kubernetes",
        "metrics_source": "metrics-server",
        "cpu_cores": round(cpu_millicores / 1000, 3),
        "memory_mib": round(memory_mib, 1),
        "pods_running": phases.count("Running"),
        "pods_pending": phases.count("Pending"),
        "nodes_ready": _ready_nodes(node_rows),
        "nodes_total": len(node_rows),
    }


async def workloads(
    client: KubernetesClient,
    *,
    strict: bool = False,
    max_age_seconds: int = 120,
) -> list[dict]:
    pods, metrics = await _gather(client.pods(), client.pod_metrics())
    pod_rows = _items(pods)
    metric_rows = _items(metrics)
    requests: dict[tuple[str, str], tuple[float | None, float | None]] = {}
    for pod in pod_rows:
        metadata = pod.get("metadata", {})
        namespace, name = metadata.get("namespace"), metadata.get("name")
        if isinstance(namespace, str) and namespace and isinstance(name, str) and name:
            requests[(namespace, name)] = _pod_requests(pod)

    result: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for item in metric_rows:
        metadata = item.get("metadata", {})
        namespace, name = metadata.get("namespace"), metadata.get("name")
        try:
            if not isinstance(namespace, str) or not namespace or not isinstance(name, str) or not name:
                raise ValueError("Metrics-server response is missing workload identity")
            key = (namespace, name)
            if key in seen:
                raise ValueError("Metrics-server response contains a duplicate workload")
            seen.add(key)
            cpu = memory = 0.0
            containers = item.get("containers")
            if not isinstance(containers, list) or not containers:
                raise ValueError("Metrics-server response is missing containers")
            for container in containers:
                if not isinstance(container, dict) or not isinstance(container.get("usage"), dict):
                    raise ValueError("Metrics-server response contains invalid containers")
                cpu += parse_quantity(container["usage"]["cpu"], resource="cpu")
                memory += parse_quantity(container["usage"]["memory"], resource="memory")
            age = _metric_age(item.get("timestamp"), strict=strict, max_age_seconds=max_age_seconds)
            request_cpu, request_memory = requests.get(key, (None, None))
            result.append({
                "namespace": namespace,
                "pod": name,
                "cpu_millicores": round(cpu, 2),
                "memory_mib": round(memory, 2),
                "cpu_request_millicores": round(request_cpu, 2) if request_cpu is not None else None,
                "memory_request_mib": round(request_memory, 2) if request_memory is not None else None,
                "metrics_age_seconds": age,
                "oom_count_24h": None,
                "cpu_throttling_ratio": None,
            })
        except (KeyError, TypeError, KubeconfigError, ValueError):
            if strict:
                raise
    return sorted(result, key=lambda row: (row["namespace"], row["pod"]))
