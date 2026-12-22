<h1 align="center">KubePilot AI</h1>

<p align="center">
  Observability-first Kubernetes workload optimization. This bootstrap is <strong>recommendation-only</strong>: it calculates explainable CPU/memory candidates and never changes Kubernetes resources.
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white" alt="Python 3.11+">
  <img src="https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white" alt="FastAPI">
  <img src="https://img.shields.io/badge/Next.js-15-000000?logo=next.js&logoColor=white" alt="Next.js 15">
  <img src="https://img.shields.io/badge/React-19-61DAFB?logo=react&logoColor=black" alt="React 19">
  <img src="https://img.shields.io/badge/TypeScript-5.7-3178C6?logo=typescript&logoColor=white" alt="TypeScript 5.7">
  <img src="https://img.shields.io/badge/Kubernetes-326CE5?logo=kubernetes&logoColor=white" alt="Kubernetes">
  <img src="https://img.shields.io/badge/Prometheus-E6522C?logo=prometheus&logoColor=white" alt="Prometheus">
  <img src="https://img.shields.io/badge/Docker-2496ED?logo=docker&logoColor=white" alt="Docker">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-Apache%202.0-blue.svg" alt="Apache License 2.0"></a>
</p>

## Features
- FastAPI service and health endpoint
- Typed workload metrics input
- Deterministic P95-based CPU/memory recommendation
- Guardrails and fail-closed handling for stale metrics, SLO breaches, and OOM events
- Read-only Prometheus HTTP client and live multi-cluster telemetry API
- Dashboard-managed monitoring clusters with Prometheus URL/token test and status cards
- OIDC Authorization Code + PKCE frontend and JWT/JWKS verification
- Server-side viewer/operator/admin role enforcement
- P95-based live recommendations and cluster-bound approval/audit workflow with fresh-evidence revalidation
- Policies capabilities from the API, explicit missing integrations, and paginated approval/audit history
- System-aware Light/Dark appearance with manual override
- Dynamic tuning deliberately disabled; no Kubernetes write adapter
- Optional HolmesGPT-backed evidence analysis
- Tests, Dockerfile, Kubernetes starter manifests, and CI

## Architecture
```text
Kubernetes -> Prometheus -> KubePilot API -> Optimizer -> Policy Guardrails
                                                   |
                                             Recommendation
Optional LLM: evidence explanation/summarization only; deterministic code remains numeric authority and the LLM is never a Kubernetes writer.
```

## Quick start (API + Web)

Requirements: Python 3.11+, Node.js 20+ (LTS recommended), npm, and `curl`.

The runner starts FastAPI and the Next.js dashboard together. On first run it creates `.venv`, installs backend/frontend dependencies, and copies `.env.example` / `web/.env.example` only when the corresponding local files do not exist.

```bash
git clone https://github.com/yantodev/kubepilot-ai.git
cd kubepilot-ai
bash scripts/dev.sh start
```

Open the dashboard at http://127.0.0.1:3000. API health is at http://127.0.0.1:8000/health and OpenAPI at http://127.0.0.1:8000/docs.

Runner commands:

```bash
bash scripts/dev.sh status
bash scripts/dev.sh logs          # follow both logs
bash scripts/dev.sh logs api      # or: web
bash scripts/dev.sh stop
bash scripts/dev.sh restart
```

Optional port/host overrides: `API_HOST`, `API_PORT`, `WEB_HOST`, `WEB_PORT`. Runtime logs and PID files are stored under `.run/` (ignored by Git). Review `.env` and `web/.env.local` before connecting external services.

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

Open http://localhost:3000. The interface includes a live overview snapshot, current cluster health, workload search, AI recommendations, and policy guardrails. It uses an Apple-inspired visual language with system typography, translucent navigation, restrained colors, and rounded surfaces.

**Data status:** Overview and Workloads use the current read-only Prometheus snapshot when the API returns valid telemetry. Historical utilization, SLO compliance, alert counts, and optimization scores are intentionally not shown because the current API does not expose those series. Recommendations and approval/audit panels use their own live API endpoints when configured; the UI cannot change cluster resources.

See [web/README.md](web/README.md) for frontend details and [docs/integration.md](docs/integration.md) for Prometheus, OIDC, RBAC, database, approval, audit, and safety configuration.

For a laptop dashboard connected to a local k3s server, use the standalone
[`scripts/install-k3s-monitoring.sh`](scripts/install-k3s-monitoring.sh) installer.
It checks Kubernetes/Helm compatibility, installs Helm when missing, and provisions
Prometheus with kube-state-metrics and cAdvisor scraping. Start with
`sudo bash scripts/install-k3s-monitoring.sh --dry-run` on the server.
See [the k3s monitoring guide](docs/k3s-monitoring.md) for prerequisites and the SSH tunnel.

## Install Docker Compose on Linux

The repository includes [`scripts/install-docker-compose.sh`](scripts/install-docker-compose.sh),
a Linux installer that downloads the official Docker Compose v2 CLI plugin with `curl`.
It supports amd64/x86_64, arm64/aarch64, armv7, ppc64le, and s390x.
See the [Docker Compose installation guide](docs/install-docker-compose.md) for
local, system-wide, dry-run, custom-directory, and `curl` usage.

Install for the current user (recommended for a non-root setup):

```bash
sh scripts/install-docker-compose.sh
```

Install system-wide for all users:

```bash
sudo sh scripts/install-docker-compose.sh --system
```

Preview the target and download URL without changing files:

```bash
sh scripts/install-docker-compose.sh --dry-run
```

After installation, use Docker Compose v2 with `docker compose`:

```bash
docker compose version
```

Docker Engine must already be installed to run containers. Manual binary installation
does not automatically update Docker Compose; rerun the installer when an update is needed.

## Update cloudflared

To update an existing `cloudflared` package and restart its systemd service,
see [the cloudflared update guide](docs/update-cloudflared.md). The guide
includes a `curl` workflow that downloads the script for review before running
it with `sudo`.

## Hermes Agent connector

A native, read-only API connector is available in `plugins/hermes/kubepilot/`. It exposes health, monitoring overview, Pod workloads and deterministic recommendations from a **separately running KubePilot API**; it does not start services or write to Kubernetes.

The plugin also ships a Hermes Dashboard page. After the plugin is installed and enabled, rescan the Dashboard plugin registry; **KubePilot** appears in the Hermes sidebar under **Plugins**. The page shows live Prometheus-backed node, Pod and workload telemetry. Its **Setup** menu separates KubePilot API connectivity from scrape failures and lets an API admin test and save the Prometheus URL and optional bearer token without restarting KubePilot. Tokens are write-only; agent tools and all Kubernetes access remain read-only. See [setup and secret storage](docs/hermes-plugin.md#hermes-dashboard-page).

See [Hermes plugin installation and security](docs/hermes-plugin.md) for the explicit local installer, isolated verification, profile-scoped settings/secrets, shared-token authorization, and separately approved enablement. Local installation does not enable the plugin or restart Hermes. The remote subdirectory install command is documented for **after publication**, not for unpushed changes.

## HolmesGPT integration
KubePilot can delegate evidence explanation to a separately running HolmesGPT
server. Holmes owns the upstream LLM credentials and model list; KubePilot only
sends the server-side Prometheus evidence and keeps deterministic resource
recommendations authoritative.

```bash
HOLMES_API_URL=http://127.0.0.1:5050
HOLMES_MODEL=codex-lb
HOLMES_TIMEOUT_SECONDS=60
```

Start HolmesGPT separately, configure its `~/.holmes/model_list.yaml`, and make
sure the selected alias (for example `codex-lb`) exists there. If Holmes API
authentication is enabled, set the same `HOLMES_API_KEY` in KubePilot's server
environment. The upstream `CODEX_LB_API_KEY` stays in Holmes only.

## Safety
- No Kubernetes write client is included.
- Metrics must be fresh; stale data fails closed.
- Deterministic code calculates resource candidates.
- LLMs may explain evidence, not authorize changes.
- Before any future mutation: scoped RBAC, namespace allowlist, bounds, delta limits, cooldown, approval, audit, canary, SLO verification, and rollback are mandatory.

This scaffold is a development starter, not production-ready. The live telemetry and recommendation APIs require Prometheus and OIDC configuration. Pod-level metrics are not yet mapped to owning Deployments. Approval records do not apply cluster changes; the tuning endpoint remains fail-closed. Review `docs/integration.md` and `docs/` before deployment.

## License

KubePilot AI is open source and released under the [Apache License 2.0](LICENSE).
