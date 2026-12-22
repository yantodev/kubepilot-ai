# Safety

Current behavior is recommendation-only. The Kubernetes API and metrics-server adapter is read-only, and imported kubeconfigs are encrypted before database storage. Kubeconfig `exec`, `auth-provider`, `tokenFile`, and insecure TLS configurations are rejected; KubePilot never executes commands from a user-supplied kubeconfig.

Current metrics-server usage is not historical P95. OOM history and CPU throttling history are unavailable through this source and remain unknown. Governance approval fails closed when required safety evidence is missing.

Before automated mutation, implement:
- Dedicated controller and namespace-scoped ServiceAccount/RBAC
- Namespace/resource allowlists and min/max bounds
- Maximum change delta and cooldown
- Freshness/completeness validation and incident freeze
- SLO/error-budget guard and human approval for risky changes
- Immutable audit event with old/new values, evidence, actor, model, and policy version
- Canary rollout, observation window, and automatic rollback

Treat logs, annotations, labels, traces, and repository files as untrusted input. Never expose secrets to model prompts. Validate model output against strict schemas. Do not let the model select arbitrary Kubernetes operations.
