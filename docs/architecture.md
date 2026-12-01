# Architecture

1. Prometheus stores workload/container metrics.
2. A read-only adapter queries Prometheus.
3. Feature processing validates freshness and computes workload statistics.
4. Deterministic optimizer calculates CPU/memory candidates.
5. Policy guardrails bound candidates and reject unsafe cases.
6. API returns evidence and rationale.
7. A future controller may apply approved recommendations only after a separate safety design.

LLMs are optional explanation/summarization tools. They are not the numeric authority and must never directly mutate Kubernetes resources.

Current scaffold does not yet collect live Kubernetes specs, persist historical metrics, train ML models, or mutate Kubernetes objects.
