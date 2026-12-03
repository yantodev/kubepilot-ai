"""Hermes handlers; settings and profile-scoped secrets resolve at invocation."""

import importlib.util
import json
import logging
import re
from collections.abc import Callable
from typing import Any, cast

logger = logging.getLogger(__name__)


def _secret() -> str | None:
    from agent.secret_scope import get_secret

    return get_secret("KUBEPILOT_API_TOKEN")


def requirements_met(ctx: Any) -> bool:
    try:
        from .settings import Settings

        Settings.from_context(ctx)
        return importlib.util.find_spec("httpx") is not None
    except Exception:
        return False


def make_handler(ctx: Any, operation: str) -> Callable:
    def handle(args: dict, **kwargs: Any) -> str:
        allowed = {"namespace", "limit"} if operation in {"workloads", "recommendations"} else set()
        invalid = not isinstance(args, dict) or bool(set(args) - allowed)
        if not invalid and "namespace" in args:
            namespace = args["namespace"]
            invalid = not isinstance(namespace, str) or len(namespace) > 63 or re.fullmatch(
                r"[a-z0-9](?:[-a-z0-9]*[a-z0-9])?", namespace
            ) is None
        if not invalid and "limit" in args:
            invalid = type(args["limit"]) is not int or not 1 <= args["limit"] <= 200
        if invalid:
            return json.dumps({"success": False, "error": {
                "code": "invalid_arguments", "message": "Only documented filter arguments are accepted."
            }})
        error_type: Any = None
        try:
            from .settings import PluginError, Settings

            error_type = PluginError
            from .client import KubePilotClient

            settings = Settings.from_context(ctx)
            token = _secret()
            result = KubePilotClient(settings, token).run(operation, **args)
            return json.dumps(result, allow_nan=False)
        except Exception as exc:
            # Only our own fixed messages are safe; never expose upstream exception text.
            if error_type is not None and isinstance(exc, error_type):
                code, message = cast(Any, exc).code, str(exc)
            else:
                code, message = "connector_unavailable", "KubePilot connector configuration or credentials are unavailable."
            logger.warning("KubePilot operation refused: operation=%s category=%s", operation, code)
            return json.dumps({"success": False, "error": {"code": code, "message": message}})

    return handle
