"""Report implemented controls, never inferred integration status."""
from kubepilot.core.config import get_settings


def policy_status() -> dict:
    settings = get_settings()
    controls = [
        ("fresh_evidence", "Stale metrics protection", "enforced", "Submission and approval require fresh server-side Prometheus evidence; missing or malformed safety data blocks approval."),
        ("oom_protection", "OOM event protection", "enforced", "Known OOM events block resource candidates. Missing OOM evidence blocks governance decisions."),
        ("two_person", "Two-person approval", "enforced", "Only an administrator different from the requester can approve. An administrator may reject their own proposal."),
        ("cluster_identity", "Cluster-scoped proposals", "enforced", "New requests require an explicit cluster identity. Legacy unscoped requests cannot be approved."),
        ("resource_bounds", "CPU / memory bounds", "enforced", "Proposals must match the deterministic candidate under current configured resource bounds."),
        ("slo_source", "SLO breach detection", "not_configured", "No live SLI/SLO source is integrated. An explicit breach blocks calculation, but absence is not proof of SLO health."),
        ("namespace_rbac", "Namespace-scoped approvals", "not_implemented", "Roles are workspace-wide; namespace-scoped RBAC and allowlists are not implemented."),
        ("kubernetes_writes", "Kubernetes writes", "disabled", "No Kubernetes mutation adapter exists. Approval records intent only and cannot apply resources."),
    ]
    return {
        "mode": "recommendation-only",
        "controls": [{"id": key, "label": label, "status": status, "detail": detail}
                     for key, label, status, detail in controls],
        "resource_bounds": {name: getattr(settings, name) for name in (
            "min_cpu_request_millicores", "max_cpu_request_millicores",
            "min_memory_request_mib", "max_memory_request_mib",
        )},
        "metrics_max_age_seconds": settings.metrics_max_age_seconds,
    }
