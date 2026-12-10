from urllib.parse import urljoin

import httpx
from pydantic import SecretStr


class PrometheusClient:
    """Read-only Prometheus HTTP API adapter."""

    def __init__(self, base_url: str, timeout_seconds: float = 10.0,
                 bearer_token: str | SecretStr = ""):
        self.base_url = base_url.rstrip("/") + "/"
        self.timeout_seconds = timeout_seconds
        self.bearer_token = bearer_token if isinstance(bearer_token, SecretStr) else SecretStr(bearer_token)

    async def query(self, promql: str) -> dict:
        url = urljoin(self.base_url, "api/v1/query")
        headers = {"Accept": "application/json"}
        if token := self.bearer_token.get_secret_value():
            headers["Authorization"] = f"Bearer {token}"
        async with httpx.AsyncClient(timeout=self.timeout_seconds, trust_env=False,
                                     follow_redirects=False) as client:
            response = await client.get(url, params={"query": promql}, headers=headers)
            response.raise_for_status()
            payload = response.json()
        if payload.get("status") != "success":
            raise RuntimeError("Prometheus query did not return success")
        return payload["data"]
