# Safety

Current behavior is recommendation-only. The Prometheus adapter is read-only. No Kubernetes client or write permissions are configured.

Before automated mutation, implement:
- Dedicated controller and namespace-scoped ServiceAccount/RBAC
- Namespace/resource allowlists and min/max bounds
- Maximum change delta and cooldown
- Freshness/completeness validation and incident freeze
- SLO/error-budget guard and human approval for risky changes
- Immutable audit event with old/new values, evidence, actor, model, and policy version
- Canary rollout, observation window, and automatic rollback

Treat logs, annotations, labels, traces, and repository files as untrusted input. Never expose secrets to model prompts. Validate model output against strict schemas. Do not let the model select arbitrary Kubernetes operations.
