from kubepilot.core.config import get_settings
from kubepilot.optimizer.models import ResourceRecommendation


def apply_guardrails(
    candidate: ResourceRecommendation, settings=None
) -> ResourceRecommendation:
    settings = settings or get_settings()
    if candidate.requires_investigation:
        return candidate
    cpu = min(
        max(candidate.cpu_request_millicores, settings.min_cpu_request_millicores),
        settings.max_cpu_request_millicores,
    )
    memory = min(
        max(candidate.memory_request_mib, settings.min_memory_request_mib),
        settings.max_memory_request_mib,
    )
    return candidate.model_copy(
        update={"cpu_request_millicores": cpu, "memory_request_mib": memory}
    )
