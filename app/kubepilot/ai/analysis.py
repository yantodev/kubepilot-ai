"""Prompt and response boundary for LLM evidence analysis."""

import json
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from kubepilot.ai.client import AIClient, AIRequestError
from kubepilot.optimizer.models import ResourceRecommendation


class LLMAnalysis(BaseModel):
    summary: str = Field(min_length=1, max_length=1200)
    priority: str = Field(pattern="^(low|medium|high)$")
    confidence: str = Field(pattern="^(low|medium|high)$")
    risks: list[str] = Field(default_factory=list, max_length=8)
    next_steps: list[str] = Field(default_factory=list, max_length=8)
    source: str = "llm"


def _prompt(metrics: dict[str, Any], recommendation: ResourceRecommendation) -> str:
    evidence = {
        "metrics": metrics,
        "deterministic_recommendation": recommendation.model_dump(),
    }
    return (
        "You are a Kubernetes SRE analyst. Analyze the supplied evidence only. "
        "Do not calculate, change, or propose different CPU or memory numbers. "
        "The deterministic recommendation is authoritative. Return JSON only with exactly these fields: "
        "summary (string), priority (low|medium|high), confidence (low|medium|high), "
        "risks (array of short strings), next_steps (array of short strings). "
        "Do not mention actions you performed and do not call tools.\n\n"
        f"Evidence:\n{json.dumps(evidence, ensure_ascii=True, sort_keys=True)}"
    )


async def analyze_evidence(
    client: AIClient,
    metrics: dict[str, Any],
    recommendation: ResourceRecommendation,
) -> dict[str, Any]:
    """Return LLM commentary while preserving deterministic recommendation fields."""
    try:
        raw = await client.complete(_prompt(metrics, recommendation))
        parsed = json.loads(raw)
        analysis = LLMAnalysis.model_validate(parsed)
    except (AIRequestError, json.JSONDecodeError, ValidationError, TypeError, ValueError) as exc:
        raise AIRequestError("LLM analysis returned invalid structured output") from exc
    return {"analysis": analysis.model_dump(), "recommendation": recommendation.model_dump()}
