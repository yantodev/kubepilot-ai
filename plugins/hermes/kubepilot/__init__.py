"""KubePilot API connector. Registration never resolves settings or credentials."""

from pathlib import Path
from typing import Any

from .schemas import SCHEMAS
from .tools import make_handler, requirements_met


def register(ctx: Any) -> None:
    for operation, schema in SCHEMAS.items():
        ctx.register_tool(
            name=schema["name"],
            toolset="kubepilot",
            schema=schema,
            handler=make_handler(ctx, operation),
            check_fn=lambda: requirements_met(ctx),
        )
    ctx.register_skill(
        "kubepilot", Path(__file__).parent / "skills/kubepilot/SKILL.md",
        description="Use when querying KubePilot cluster telemetry or resource recommendations.",
    )
