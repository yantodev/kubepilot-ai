"""Small OpenAI-compatible client for explanation-only analysis."""

import json
from collections.abc import Awaitable, Callable
from typing import Any

import httpx


class AIConfigurationError(ValueError):
    """The LLM provider is not configured safely."""


class AIRequestError(RuntimeError):
    """The LLM provider request failed or returned an unusable response."""


TransportHandler = Callable[[httpx.Request], Awaitable[httpx.Response]]


def parse_response_text(payload: dict[str, Any]) -> str:
    """Extract text from Responses API or Chat Completions payloads."""
    output = payload.get("output")
    if isinstance(output, list):
        chunks: list[str] = []
        for item in output:
            if not isinstance(item, dict):
                continue
            content = item.get("content")
            if not isinstance(content, list):
                continue
            for part in content:
                if isinstance(part, dict) and part.get("type") in {"output_text", "text"}:
                    text = part.get("text")
                    if isinstance(text, str):
                        chunks.append(text)
        if chunks:
            return "".join(chunks)

    choices = payload.get("choices")
    if isinstance(choices, list) and choices:
        first = choices[0]
        if isinstance(first, dict):
            message = first.get("message")
            if isinstance(message, dict) and isinstance(message.get("content"), str):
                return message["content"]

    raise AIRequestError("LLM response did not contain text")


class AIClient:
    """Read-only LLM adapter; it has no Kubernetes or mutation capabilities."""

    def __init__(
        self,
        base_url: str,
        api_key: str,
        model: str,
        wire_api: str = "responses",
        timeout_seconds: float = 30.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        normalized = base_url.strip().rstrip("/")
        if normalized.endswith("/responses"):
            normalized = normalized.removesuffix("/responses")
        if normalized.endswith("/chat/completions"):
            normalized = normalized.removesuffix("/chat/completions")
        if not normalized or not api_key.strip() or not model.strip():
            raise AIConfigurationError("LLM base URL, CODEX_LB_API_KEY and model are required")
        if wire_api not in {"responses", "chat_completions"}:
            raise AIConfigurationError("LLM_WIRE_API must be responses or chat_completions")
        self.base_url = normalized
        self.api_key = api_key
        self.model = model.strip()
        self.wire_api = wire_api
        self.timeout_seconds = timeout_seconds
        self.transport = transport

    async def complete(self, prompt: str) -> str:
        if not prompt.strip():
            raise AIRequestError("LLM prompt cannot be empty")
        if self.wire_api == "responses":
            url = f"{self.base_url}/responses"
            body = {"model": self.model, "input": prompt, "max_output_tokens": 700, "stream": True}
        else:
            url = f"{self.base_url}/chat/completions"
            body = {
                "model": self.model,
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0.1,
                "max_tokens": 700,
                "stream": True,
            }
        try:
            async with httpx.AsyncClient(
                timeout=self.timeout_seconds,
                trust_env=False,
                transport=self.transport,
            ) as client:
                async with client.stream(
                    "POST",
                    url,
                    headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
                    json=body,
                ) as response:
                    response.raise_for_status()
                    content_type = response.headers.get("content-type", "")
                    if "text/event-stream" in content_type:
                        return await self._read_sse(response)
                    payload = json.loads(await response.aread())
        except (httpx.HTTPError, ValueError, json.JSONDecodeError) as exc:
            raise AIRequestError("LLM analysis request failed") from exc
        if not isinstance(payload, dict):
            raise AIRequestError("LLM response was malformed")
        return parse_response_text(payload)

    @staticmethod
    async def _read_sse(response: httpx.Response) -> str:
        chunks: list[str] = []
        async for line in response.aiter_lines():
            if not line.startswith("data: "):
                continue
            raw = line[6:]
            if raw == "[DONE]":
                break
            try:
                event = json.loads(raw)
            except json.JSONDecodeError:
                continue
            event_type = event.get("type")
            if event_type in {"response.output_text.delta", "content_block_delta"}:
                delta = event.get("delta")
                if isinstance(delta, str):
                    chunks.append(delta)
            elif event_type == "response.failed":
                raise AIRequestError("LLM response failed")
            elif event_type == "response.completed":
                completed = event.get("response")
                if isinstance(completed, dict) and not chunks:
                    return parse_response_text(completed)
        if not chunks:
            raise AIRequestError("LLM stream did not contain text")
        return "".join(chunks)
