from urllib.parse import urljoin

import httpx


class PrometheusClient:
    """Read-only Prometheus HTTP API adapter."""

    def __init__(self, base_url: str, timeout_seconds: float = 10.0):
        self.base_url = base_url.rstrip("/") + "/"
        self.timeout_seconds = timeout_seconds

    async def query(self, promql: str) -> dict:
        url = urljoin(self.base_url, "api/v1/query")
        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            response = await client.get(url, params={"query": promql})
            response.raise_for_status()
            payload = response.json()
        if payload.get("status") != "success":
            raise RuntimeError("Prometheus query did not return success")
        return payload["data"]
