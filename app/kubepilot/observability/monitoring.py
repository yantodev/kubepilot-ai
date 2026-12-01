import math
from datetime import datetime, timezone

from kubepilot.observability import queries
from kubepilot.observability.prometheus import PrometheusClient


def _number(data: dict, default: float = 0.0) -> float:
    results = data.get("result", [])
    if not results:
        return default
    try:
        value = float(results[0]["value"][1])
        return value if math.isfinite(value) else default
    except (KeyError, TypeError, ValueError, IndexError):
        return default


def _vector(data: dict) -> list[dict]:
    rows = []
    for item in data.get("result", []):
        metric = item.get("metric", {})
        try:
            value = float(item.get("value", [None, 0])[1])
        except (TypeError, ValueError, IndexError):
            continue
        if not math.isfinite(value):
            continue
        rows.append({"namespace": metric.get("namespace", "unknown"),
                     "pod": metric.get("pod", "unknown"), "value": value})
    return rows


async def overview(client: PrometheusClient) -> dict:
    expressions = {
        "cpu_cores": queries.CLUSTER_CPU_CORES,
        "memory_bytes": queries.CLUSTER_MEMORY_BYTES,
        "pods_running": queries.PODS_RUNNING,
        "pods_pending": queries.PODS_PENDING,
        "nodes_ready": queries.NODES_READY,
        "nodes_total": queries.NODES_TOTAL,
    }
    results = {}
    for key, expression in expressions.items():
        results[key] = _number(await client.query(expression))
    return {
        "observed_at": datetime.now(timezone.utc).isoformat(),
        "source": "prometheus",
        "cpu_cores": round(results["cpu_cores"], 3),
        "memory_mib": round(results["memory_bytes"] / (1024 * 1024), 1),
        "pods_running": int(results["pods_running"]),
        "pods_pending": int(results["pods_pending"]),
        "nodes_ready": int(results["nodes_ready"]),
        "nodes_total": int(results["nodes_total"]),
    }


async def workloads(client: PrometheusClient) -> list[dict]:
    cpu, memory = await client.query(queries.WORKLOAD_CPU), await client.query(queries.WORKLOAD_MEMORY)
    p95_cpu = await client.query(queries.WORKLOAD_CPU_P95)
    p95_memory = await client.query(queries.WORKLOAD_MEMORY_P95)
    age = await client.query(queries.WORKLOAD_METRIC_AGE)
    cpu_request = await client.query(queries.WORKLOAD_CPU_REQUEST)
    memory_request = await client.query(queries.WORKLOAD_MEMORY_REQUEST)
    throttling = await client.query(queries.WORKLOAD_CPU_THROTTLING)
    oom = await client.query(queries.WORKLOAD_OOM_24H)
    keyed: dict[tuple[str, str], dict] = {}
    sources = (
        (cpu, 1000, "cpu_millicores"),
        (memory, 1 / (1024 * 1024), "memory_mib"),
        (p95_cpu, 1000, "cpu_p95_millicores"),
        (p95_memory, 1 / (1024 * 1024), "memory_p95_mib"),
        (age, 1, "metrics_age_seconds"),
        (cpu_request, 1, "cpu_request_millicores"),
        (memory_request, 1, "memory_request_mib"),
        (throttling, 1, "cpu_throttling_ratio"),
        (oom, 1, "oom_count_24h"),
    )
    for source, multiplier, field in sources:
        for row in _vector(source):
            key = (row["namespace"], row["pod"])
            keyed.setdefault(key, {"namespace": key[0], "pod": key[1]})[field] = round(row["value"] * multiplier, 2)
    return sorted(keyed.values(), key=lambda row: (row["namespace"], row["pod"]))
