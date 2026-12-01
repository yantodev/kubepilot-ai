# KubePilot AI

Observability-first Kubernetes workload optimization. This bootstrap is **recommendation-only**: it calculates explainable CPU/memory candidates and never changes Kubernetes resources.

## Features
- FastAPI service and health endpoint
- Typed workload metrics input
- Deterministic P95-based CPU/memory recommendation
- Guardrails and fail-closed handling for stale metrics, SLO breaches, and OOM events
- Read-only Prometheus HTTP client and live cluster telemetry API\n- OIDC Authorization Code + PKCE frontend and JWT/JWKS verification\n- Server-side viewer/operator/admin role enforcement\n- P95-based live recommendations and database-backed approval/audit workflow\n- System-aware Light/Dark appearance with manual override\n- Dynamic tuning deliberately disabled; no Kubernetes write adapter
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

## Web dashboard (iOS-inspired)

A responsive Next.js dashboard is available in `web/`.

```bash
cd web
cp .env.example .env.local
npm install
npm run dev
```

Open http://localhost:3000. The interface includes an overview, resource utilization charts, cluster health, workload search, AI insight preview, and policy guardrails. It uses an Apple-inspired visual language with system typography, translucent navigation, restrained colors, and rounded surfaces.

**Data status:** dashboard values are sample/demo data. The current API does not yet expose all aggregate metrics shown in the UI. Do not use the dashboard as a live operational source until API integration and authentication are implemented. The UI is read-only and cannot change cluster resources.

See [web/README.md](web/README.md) for frontend details and [docs/integration.md](docs/integration.md) for Prometheus, OIDC, RBAC, database, approval, audit, and safety configuration.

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

This scaffold is a development starter, not production-ready. The live telemetry and recommendation APIs require Prometheus and OIDC configuration. Pod-level metrics are not yet mapped to owning Deployments. Approval records do not apply cluster changes; the tuning endpoint remains fail-closed. Review `docs/integration.md` and `docs/` before deployment.
