"""Governance must validate raw Prometheus results before lossy merging."""
import asyncio
import time

import pytest

from kubepilot.observability import monitoring
from kubepilot.observability.prometheus import PrometheusClient


class TelemetryClient(PrometheusClient):
    def __init__(self, rows):
        self.rows = rows

    async def query(self, promql):
        return {"resultType": "vector", "result": self.rows}


def sample(number="0", **changes):
    return {"metric": {"namespace": "demo", "pod": "api"}, "value": [time.time(), number], **changes}


@pytest.mark.parametrize("rows", [
    [sample(), sample()],
    [sample("NaN")],
    [sample("-1")],
    [sample(metric={"namespace": "demo"})],
    [sample(value=[0, "0"])],
    [sample(value=[time.time() + 3600, "0"])],
])
def test_strict_workloads_rejects_ambiguous_or_malformed_raw_vectors(rows):
    with pytest.raises(ValueError):
        asyncio.run(monitoring.workloads(TelemetryClient(rows), strict=True))


def test_strict_workloads_accepts_valid_zero_values():
    rows = asyncio.run(monitoring.workloads(TelemetryClient([sample()]), strict=True))
    assert len(rows) == 1
    assert rows[0]["oom_count_24h"] == 0


def test_strict_and_display_p95_have_same_deterministic_precision():
    from kubepilot.observability import queries

    class PreciseClient(TelemetryClient):
        async def query(self, promql):
            number = "0.1000000001" if promql == queries.WORKLOAD_CPU_P95 else "0"
            return {"resultType": "vector", "result": [sample(number)]}

    client = PreciseClient([])
    display = asyncio.run(monitoring.workloads(client))
    strict = asyncio.run(monitoring.workloads(client, strict=True))
    assert display[0]["cpu_p95_millicores"] == strict[0]["cpu_p95_millicores"]
