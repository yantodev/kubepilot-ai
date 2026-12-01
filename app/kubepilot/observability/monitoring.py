from datetime import datetime, timezone

from kubepilot.observability.prometheus import PrometheusClient
from kubepilot.observability import queries


def _number(data: dict, default: float = 0.0) -> float:
    results = data.get("result", [])
    if not results:
        return default
    try:
        return float(results[0]["value"][1])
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
        rows.append({"namespace": metric.get("namespace", "unknown"), "pod": metric.get("pod", "unknown"), "value": value})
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
    p95_cpu, p95_memory = await client.query(queries.WORKLOAD_CPU_P95), await client.query(queries.WORKLOAD_MEMORY_P95)
    keyed: dict[tuple[str, str], dict] = {}
    for source, multiplier, field in ((cpu, 1000, "cpu_millicores"), (memory, 1 / (1024 * 1024), "memory_mib"),
                                      (p95_cpu, 1000, "cpu_p95_millicores"), (p95_memory, 1 / (1024 * 1024), "memory_p95_mib")):
        for row in _vector(source):
            key = (row["namespace"], row["pod"])
            keyed.setdefault(key, {"namespace": key[0], "pod": key[1]})[field] = round(row["value"] * multiplier, 2)
    return sorted(keyed.values(), key=lambda row: (row["namespace"], row["pod"]))
