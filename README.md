# KubePilot AI

Observability-first Kubernetes workload optimization. This bootstrap is **recommendation-only**: it calculates explainable CPU/memory candidates and never changes Kubernetes resources.

## Features
- FastAPI service and health endpoint
- Typed workload metrics input
- Deterministic P95-based CPU/memory recommendation
- Guardrails and fail-closed handling for stale metrics, SLO breaches, and OOM events
- Read-only Prometheus HTTP client
- Codex-LB configuration for Codex CLI
- Tests, Dockerfile, Kubernetes starter manifests, and CI

## Architecture
```text
Kubernetes -> Prometheus -> KubePilot API -> Optimizer -> Policy Guardrails
                                                   |
                                             Recommendation
Optional LLM: explanation/summarization only; never numeric authority or Kubernetes writer.
```

## Quick start
Requirements: Python 3.11+.

```bash
git clone https://github.com/yantodev/kubepilot-ai.git
cd kubepilot-ai
cp .env.example .env
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
uvicorn kubepilot.main:app --app-dir app --reload
```

- Health: http://127.0.0.1:8000/health
- OpenAPI: http://127.0.0.1:8000/docs

```bash
pytest -q
ruff check .
```

## Codex-LB
`.codex/config.toml` configures the `codex-lb` provider with the Responses API. Export the key; do not commit it:

```bash
export CODEX_LB_API_KEY="your-api-key"
codex
```

Verify the model ID and base URL with your gateway deployment. The starter uses the previously discussed `gpt-5.6-luna` model and `https://bvk-dev-codex-lb.peentar.dev/backend-api/codex` endpoint.

## Safety
- No Kubernetes write client is included.
- Metrics must be fresh; stale data fails closed.
- Deterministic code calculates resource candidates.
- LLMs may explain evidence, not authorize changes.
- Before any future mutation: scoped RBAC, namespace allowlist, bounds, delta limits, cooldown, approval, audit, canary, SLO verification, and rollback are mandatory.

This scaffold is a development starter, not production-ready. See `docs/`.
