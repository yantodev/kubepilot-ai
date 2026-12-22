"""Narrow model-facing schemas: no credentials, target URL or write operations."""


def _schema(operation: str, description: str, *, listing: bool = False) -> dict:
    properties = {}
    if listing:
        properties = {
            "namespace": {
                "type": "string", "minLength": 1, "maxLength": 63,
                "pattern": "^[a-z0-9]([-a-z0-9]*[a-z0-9])?$",
                "description": "Optional namespace display filter; not an authorization boundary.",
            },
            "limit": {
                "type": "integer", "minimum": 1, "maximum": 200,
                "description": "Maximum items, additionally capped by the operator's max_items setting.",
            },
        }
    return {
        "name": f"kubepilot_{operation}",
        "description": description,
        "parameters": {
            "type": "object", "properties": properties, "required": [],
            "additionalProperties": False,
        },
    }


SCHEMAS = {
    "health": _schema("health", "Check KubePilot API availability, not Kubernetes or metrics-server health."),
    "overview": _schema("overview", "Read KubePilot cluster metrics with their source and observation time; no Kubernetes changes."),
    "workloads": _schema("workloads", "Read bounded KubePilot Pod metrics; preserve missing/stale evidence, not Deployment ownership.", listing=True),
    "recommendations": _schema("recommendations", "Read deterministic recommendation-only resource candidates; preserve investigation flags. Requires operator/admin API role. Never apply changes.", listing=True),
}
