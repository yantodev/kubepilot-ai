# KubePilot AI integration and security

## Current implementation boundary

This release adds read-only Prometheus monitoring, deterministic P95 recommendations, OIDC access-token validation, role checks, a database-backed approval queue, and audit events. It does **not** write to Kubernetes.

| Capability | Status | Notes |
|---|---|---|
| FastAPI ↔ Prometheus | Implemented | Prometheus HTTP API, query timeouts, configurable URL |
| Live cluster telemetry | Implemented | CPU, memory working set, running/pending pods, Ready/total nodes |
| Workload telemetry | Implemented | Pod-level CPU/memory and 24h P95 query; requires kube-state-metrics/cAdvisor |
| Recommendations | Implemented | Deterministic P95 calculation with safety factors and stale-metric rejection |
| LLM explanation | Implemented through HolmesGPT | Holmes receives evidence only; deterministic code owns numeric decisions |
| OIDC login | Implemented foundation | Authorization Code + PKCE browser client; configure an OIDC provider |
| RBAC | Implemented | viewer/operator/admin role checks in API; server-side enforcement |
| Approval and audit | Implemented, recommendation-only | Cluster-bound proposals; a different admin approves; admins may reject their own proposals; atomic SQL audit |
| Kubernetes dynamic tuning | Disabled | No Kubernetes writer/controller; endpoint always fails closed |

## Prometheus requirements

Configure monitoring targets from the dashboard's **Dashboard** menu. Each cluster stores its Prometheus URL and optional bearer token in the KubePilot database; the API no longer requires `PROMETHEUS_URL` or a Prometheus token in `.env`. Use the **Test connection** action before saving a target. The default queries require:
- cAdvisor/container metrics such as `container_cpu_usage_seconds_total` and `container_memory_working_set_bytes`
- kube-state-metrics series such as `kube_pod_status_phase`, `kube_node_info`, and `kube_node_status_condition`
- Pod labels `namespace` and `pod` retained by Prometheus relabeling

The current workload unit is **Pod**, not Deployment/StatefulSet. The P95 is calculated over a 24-hour PromQL subquery at a 5-minute resolution. Workload recommendations also query current CPU/memory requests, CPU throttling, and OOMKilled-last-termination signals when those kube-state-metrics/cAdvisor series are available. SLO breach detection is not yet connected to a service-specific SLI/SLO source, so do not interpret the recommendation output as SLO-aware until that integration is configured. Validate query cost and metric retention on your Prometheus deployment before production use.

Prometheus queries are read-only. Do not expose Prometheus directly to browsers; only the API should reach it.

## OIDC and RBAC

The frontend uses `oidc-client-ts` with Authorization Code + PKCE. Keycloak can be configured as follows:

1. Create a realm, for example `platform`.
2. Create a public client `kubepilot-web` with standard flow enabled, implicit flow disabled, and PKCE method `S256`.
3. Register the exact redirect URI `https://kubepilot.example.com/auth/callback` and the post-logout origin.
4. Create the API audience/client `kubepilot-api` and add it to the access token with an Audience mapper on `kubepilot-web`.
5. Create `viewer`, `operator`, and `admin` roles. They may be realm roles or client roles on `kubepilot-api`.

The backend accepts realm roles from `realm_access.roles` and, when `AUTH_ROLE_CLIENT_ID` is set, client roles only from `resource_access[AUTH_ROLE_CLIENT_ID].roles`. It never aggregates roles from unrelated Keycloak clients.

The Keycloak documentation covers [OIDC endpoints](https://www.keycloak.org/securing-apps/oidc-layers), [client redirect URI and PKCE settings](https://www.keycloak.org/docs/latest/server_admin/index.html#_oidc_clients), and [audience limiting](https://www.keycloak.org/docs/latest/server_admin/index.html#limit-token-audience).

Frontend variables in `web/.env.local`:
```dotenv
NEXT_PUBLIC_API_BASE_URL=https://api-kubepilot.example.com
NEXT_PUBLIC_OIDC_AUTHORITY=https://identity.example.com/realms/platform
NEXT_PUBLIC_OIDC_CLIENT_ID=kubepilot-web
NEXT_PUBLIC_OIDC_REDIRECT_URI=https://kubepilot.example.com/auth/callback
NEXT_PUBLIC_OIDC_SCOPE=openid profile email
```

Backend variables:
```dotenv
APP_ENV=production
AUTH_ENABLED=true
AUTH_JWKS_URL=https://identity.example.com/realms/platform/protocol/openid-connect/certs
AUTH_ISSUER=https://identity.example.com/realms/platform
AUTH_AUDIENCE=kubepilot-api
AUTH_ROLE_CLIENT_ID=kubepilot-api
CORS_ORIGINS=https://kubepilot.example.com
DATABASE_URL=postgresql+psycopg://kubepilot:CHANGE_ME@postgres:5432/kubepilot
DYNAMIC_TUNING_ENABLED=false
```

Map roles as follows:
- `viewer`: read monitoring and request status
- `operator`: viewer access plus resource recommendation and change-request submission
- `admin`: operator access plus approve/reject and audit-log access

In local development only, `AUTH_ENABLED=false` and non-production `APP_ENV` permit a local development principal. Never use this bypass in production. The API validates signature, issuer, audience, and token expiry using the configured JWKS.

The browser client stores the OIDC user in session storage. Use HTTPS, strict redirect URI allowlists, secure identity-provider policies, and short-lived access tokens. Do not add a client secret to any `NEXT_PUBLIC_*` variable.

## Approval and audit semantics

A new change request requires an explicit `cluster_id` and stores a proposed CPU/memory request, server-generated rationale, requester, decision maker, status, and timestamps. Submission and approval both re-query that cluster's Prometheus evidence and compare the proposed values against the current deterministic, policy-guarded candidate. Missing, stale, malformed, contradictory, OOM-positive, or explicit SLO-breach evidence blocks approval; changed resource candidates require resubmission. OOM evidence must be present rather than silently inferred as zero. A requester cannot approve their own request; an administrator may reject their own proposal. The audit endpoint is admin-only.

Request creation and its audit event are committed together. Decisions use a conditional pending-to-final transition and commit the audit event in the same transaction, preventing competing reviewers from recording contradictory decisions. These are operational records, not Kubernetes writes.

`GET /v1/governance/policies` reports effective resource bounds, the configured maximum metric age, and actual control capabilities. SLO sourcing is `not_configured`; namespace-scoped RBAC is `not_implemented`. Workspace-wide roles remain enforced. The Policies screen must not interpret either missing integration as enabled or SLO-healthy. There is no policy-editing endpoint in this release.

`GET /v1/governance/change-requests` and `GET /v1/governance/audit` accept `cluster_id`, `page` (starting at 1), and `limit` (1–100; default 10), returning `items`, `total`, `page`, `limit`, and `has_more`. The selected cluster filter includes explicitly unscoped legacy records so old work is not hidden. Queue entries expose server-derived `can_approve`, `can_reject`, and `approval_block_reason`; the API still checks permissions independently of these UI hints.

Startup performs an additive `cluster_id` migration for existing SQLite/PostgreSQL stores. It never guesses which cluster an old request belongs to and does not change existing decisions. Legacy requests remain visible and may be rejected, but cannot be approved; submit a fresh cluster-bound proposal from AI insights instead. Back up the store before upgrading and avoid concurrent schema upgrades across replicas. Managed/versioned migrations remain a production prerequisite.

**Approval records intent; it does not apply a Kubernetes patch.** The `/v1/tuning/apply` endpoint is deliberately fail-closed and returns HTTP 423 while tuning is disabled. Even if the flag is enabled, it currently returns HTTP 501 because a Kubernetes mutation adapter has not been implemented.

Before implementing mutation, add:
- Alembic migrations and a managed PostgreSQL deployment with backup/restore
- Kubernetes service account with namespace-scoped least-privilege RBAC
- allowlisted namespaces and workload kinds
- bounds on resource values and maximum deltas
- request idempotency, expiry, and concurrency/version checks
- approval tied to an immutable proposal hash and policy version
- audit log retention/export to append-only or WORM storage
- canary rollout, SLO verification, cooldown, and automatic rollback
- explicit break-glass and emergency-stop procedures

The current SQL audit table is operational audit storage, not tamper-proof/WORM storage. Do not treat it as a compliance-grade immutable ledger.

## Run locally

Backend:
```bash
cp .env.example .env
pip install -e ".[dev]"
uvicorn kubepilot.main:app --app-dir app --reload
```

Frontend:
```bash
cd web
cp .env.example .env.local
npm install
npm run dev
```

The dashboard shows a **Dashboard** menu containing one card per monitored cluster. Administrators can add, test, edit, enable/disable, and delete Prometheus targets from that menu; saved bearer tokens are never returned to the browser. The selected cluster drives Overview, Workloads, Monitoring, and recommendations. Historical utilization, SLO compliance, alert counts, and optimization scores are omitted until the API exposes those series; the frontend fails closed instead of showing preview values.

Recommendations are classified deterministically as `health`, `warning`, or `danger`. Warning and danger items are analyzed automatically with `POST /v1/recommendations/ai-analysis` using a server-side Prometheus snapshot. Health items do not call the LLM automatically; they show an **Analyze with AI** action for on-demand analysis. The list is paginated with a maximum of 5 items per page. HolmesGPT provides a summary, priority, confidence, risks, and next steps; deterministic P95 calculations and policy guardrails remain authoritative for CPU/memory numbers. KubePilot instructs Holmes not to call tools for this evidence-only request, and the result is validated against a strict JSON schema. Configure the integration with `HOLMES_API_URL`, `HOLMES_MODEL`, `HOLMES_API_KEY` (when Holmes authentication is enabled), and `HOLMES_TIMEOUT_SECONDS`. If Holmes is unavailable, the deterministic recommendation remains available and no fake AI result is displayed.

For Kubernetes, put `HOLMES_API_KEY` in `kubepilot-api-secret` only when the Holmes API requires authentication. Keep the upstream LLM key in the Holmes deployment's Secret; never place either key in `NEXT_PUBLIC_*` variables or send them from the browser. The KubePilot API must be able to resolve and reach `HOLMES_API_URL` from its runtime network.


## Kubernetes deployment configuration

The API Deployment consumes `kubepilot-api-config` and `kubepilot-api-secret` through `envFrom`. Update the Keycloak issuer, JWKS URL, audience, role client ID, and frontend origin in `deploy/kubernetes/configmap.yaml`. Prometheus targets are created and managed from the dashboard, and are persisted in the API database volume. Create the database secret through your secret manager (do not commit real credentials):

```bash
kubectl apply -f deploy/kubernetes/namespace.yaml
kubectl -n kubepilot create secret generic kubepilot-api-secret \
  --from-literal=DATABASE_URL='postgresql+psycopg://kubepilot:REPLACE_ME@postgres.monitoring.svc:5432/kubepilot'
kubectl apply -f deploy/kubernetes/configmap.yaml
kubectl apply -f deploy/kubernetes/deployment.yaml
```

The committed `secret.example.yaml` is a placeholder template only. Do not apply it unchanged or store production credentials in Git.

Build the frontend with the `NEXT_PUBLIC_*` OIDC and API variables set at build time. Register the resulting callback URL with the identity provider. Keep API and identity endpoints HTTPS in production.
