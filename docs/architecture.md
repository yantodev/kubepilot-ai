# Architecture

1. An administrator imports or pastes a kubeconfig in the Dashboard.
2. KubePilot validates the selected context, rejects executable credential plugins, and encrypts the kubeconfig at rest.
3. A read-only adapter calls the Kubernetes core API and the `metrics.k8s.io` API served by metrics-server.
4. Feature processing validates metric timestamps and converts Kubernetes quantities into current Pod/node usage.
5. The deterministic optimizer calculates current-usage CPU/memory candidates. It does not claim historical P95.
6. Policy guardrails bound candidates and reject unsafe or incomplete evidence.
7. The API returns evidence and rationale.
8. A future controller may apply approved recommendations only after a separate safety design.

LLMs are optional explanation/summarization tools. They are not the numeric authority and must never directly mutate Kubernetes resources.

The current scaffold does not persist historical metrics, map Pod metrics to owning Deployments, or mutate Kubernetes objects. metrics-server does not provide P95, OOM history, or throttling history; those signals are reported as unavailable rather than inferred as zero.
