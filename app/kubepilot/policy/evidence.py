"""Validate governance proposals against fresh server-owned Kubernetes evidence."""

import math

from fastapi import HTTPException

from kubepilot.core.cluster_config import NoKubernetesCluster, cluster_client, resolve_cluster
from kubepilot.core.config import get_settings
from kubepilot.observability import monitoring
from kubepilot.optimizer.models import ResourceRecommendation, WorkloadMetrics
from kubepilot.optimizer.recommender import recommend_resources
from kubepilot.policy.guardrails import apply_guardrails


async def validated_candidate(cluster_id: str, namespace: str, workload: str) -> ResourceRecommendation:
    settings = get_settings()
    try:
        cluster = resolve_cluster(cluster_id)
    except NoKubernetesCluster:
        raise HTTPException(status_code=404, detail="Kubernetes cluster is missing or disabled") from None
    try:
        rows = await monitoring.workloads(
            cluster_client(cluster, settings.kubernetes_timeout_seconds),
            strict=True,
            max_age_seconds=settings.metrics_max_age_seconds,
        )
    except ValueError:
        raise HTTPException(status_code=422, detail="Kubernetes evidence is stale, malformed, or contradictory") from None
    except Exception:
        raise HTTPException(status_code=503, detail="Fresh Kubernetes evidence is unavailable") from None
    matches = [row for row in rows if row.get("namespace") == namespace and row.get("pod") == workload]
    if not matches:
        raise HTTPException(status_code=422, detail="Workload is absent from the current cluster snapshot")
    if len(matches) != 1:
        raise HTTPException(status_code=422, detail="Contradictory workload evidence; investigate first")
    row = matches[0]
    try:
        for key in ("cpu_millicores", "memory_mib", "metrics_age_seconds"):
            value = row[key]
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
                raise ValueError("Missing or malformed workload evidence; investigate first")
        if "slo_breach" in row and not isinstance(row["slo_breach"], bool):
            raise ValueError("Malformed SLO evidence; investigate first")
        if row.get("oom_count_24h") is not None:
            oom = row["oom_count_24h"]
            if isinstance(oom, bool) or not isinstance(oom, (int, float)) or not math.isfinite(oom) or oom < 0 or oom != int(oom):
                raise ValueError("Malformed OOM evidence; investigate first")
        if row.get("cpu_throttling_ratio") is not None:
            ratio = row["cpu_throttling_ratio"]
            if isinstance(ratio, bool) or not isinstance(ratio, (int, float)) or not math.isfinite(ratio) or not 0 <= ratio <= 1:
                raise ValueError("Malformed CPU throttling evidence; investigate first")
        if row["metrics_age_seconds"] > settings.metrics_max_age_seconds:
            raise ValueError("Metrics are stale; refresh evidence before requesting approval")
        metrics = WorkloadMetrics(
            namespace=namespace,
            workload=workload,
            cpu_millicores=max(row["cpu_millicores"], 1),
            memory_mib=max(row["memory_mib"], 1),
            metrics_age_seconds=row["metrics_age_seconds"],
            oom_count_24h=(int(row["oom_count_24h"]) if row.get("oom_count_24h") is not None else None),
            slo_breach=row.get("slo_breach", False),
            cpu_throttling_ratio=row.get("cpu_throttling_ratio"),
        )
        candidate = apply_guardrails(
            recommend_resources(metrics, settings.cpu_safety_factor, settings.memory_safety_factor,
                                settings.metrics_max_age_seconds),
            settings,
        )
        if row.get("oom_count_24h") is None:
            raise ValueError("OOM history is unavailable from metrics-server; approval is blocked")
        if candidate.requires_investigation:
            raise ValueError(" ".join(candidate.rationale))
    except (KeyError, TypeError):
        raise HTTPException(status_code=422, detail="Missing or malformed workload evidence; investigate first") from None
    except ValueError:
        raise HTTPException(status_code=422, detail="Workload evidence is stale, malformed, or missing safety evidence; investigate first") from None
    return candidate
