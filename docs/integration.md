# KubePilot AI integration and security

## Current implementation boundary

This release adds read-only Kubernetes API and metrics-server monitoring, deterministic current-usage recommendations, OIDC access-token validation, role checks, a database-backed approval queue, and audit events. It does **not** write to Kubernetes.

| Capability | Status | Notes |
|---|---|---|
| FastAPI ↔ Kubernetes | Implemented | Encrypted kubeconfig, read-only Kubernetes API, query timeouts |
| Live cluster telemetry | Implemented | CPU, memory working set, running/pending pods, Ready/total nodes |
| Workload telemetry | Implemented | Pod-level current CPU/memory and resource requests from metrics-server |
| Recommendations | Implemented | Deterministic current-usage calculation with safety factors and stale-metric rejection |
| LLM explanation | Implemented through HolmesGPT | Holmes receives evidence only; deterministic code owns numeric decisions |
| OIDC login | Implemented foundation | Authorization Code + PKCE browser client; configure an OIDC provider |
| RBAC | Implemented | viewer/operator/admin role checks in API; server-side enforcement |
| Approval and audit | Implemented, recommendation-only | Cluster-bound proposals; a different admin approves; admins may reject their own proposals; atomic SQL audit |
| Kubernetes dynamic tuning | Disabled | No Kubernetes writer/controller; endpoint always fails closed |

## Kubeconfig and metrics-server requirements

Configure monitoring targets from the dashboard's **Dashboard** menu by importing a kubeconfig file or pasting its contents. The API validates the current context, rejects `exec`, `auth-provider`, `tokenFile`, and insecure TLS credentials, then encrypts the kubeconfig with `KUBECONFIG_ENCRYPTION_KEY` before storing it. The kubeconfig is never returned to the browser and KubePilot never executes a command from it. Use **Test connection** before saving.

The selected cluster must expose:
- Kubernetes core API endpoints for `/version`, `/api/v1/nodes`, and `/api/v1/pods`
- the `metrics.k8s.io/v1beta1` API for node and Pod metrics, normally provided by metrics-server
- RBAC permission to read nodes, Pods, and metrics API resources

The current workload unit is **Pod**, not Deployment/StatefulSet. CPU and memory are current metrics-server usage values, while resource requests come from Pod specs. metrics-server does not provide historical P95, OOM history, or CPU throttling history; those fields remain unavailable and are never inferred as zero. Current-usage recommendations must therefore be validated against peak traffic, startup behavior, HPA targets, and node capacity before approval. SLO breach detection is not connected to a service-specific SLI/SLO source.

KubePilot calls Kubernetes only from the API server. Do not put kubeconfigs, bearer credentials, or Kubernetes endpoints in `NEXT_PUBLIC_*` browser variables.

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
KUBERNETES_TIMEOUT_SECONDS=10
# Secret: generate with Fernet.generate_key(); never commit the value.
KUBECONFIG_ENCRYPTION_KEY=CHANGE_ME
DYNAMIC_TUNING_ENABLED=false
```

Map roles as follows:
- `viewer`: read monitoring and request status
- `operator`: viewer access plus resource recommendation and change-request submission
- `admin`: operator access plus approve/reject and audit-log access

In local development only, `AUTH_ENABLED=false` and non-production `APP_ENV` permit a local development principal. Never use this bypass in production. The API validates signature, issuer, audience, and token expiry using the configured JWKS.

The browser client stores the OIDC user in session storage. Use HTTPS, strict redirect URI allowlists, secure identity-provider policies, and short-lived access tokens. Do not add a client secret to any `NEXT_PUBLIC_*` variable.

## Approval and audit semantics

A new change request requires an explicit `cluster_id` and stores a proposed CPU/memory request, server-generated rationale, requester, decision maker, status, and timestamps. Submission and approval both re-query that cluster's Kubernetes/metrics-server evidence and compare the proposed values against the current deterministic, policy-guarded candidate. Missing, stale, malformed, contradictory, unavailable safety evidence, or explicit SLO-breach evidence blocks approval; changed resource candidates require resubmission. A requester cannot approve their own request; an administrator may reject their own proposal. The audit endpoint is admin-only.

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

The dashboard shows a **Dashboard** menu containing one card per monitored cluster. Administrators can import/paste, test, edit, enable/disable, and delete kubeconfig-backed clusters from that menu; saved kubeconfigs are encrypted and never returned to the browser. The selected cluster drives Overview, Workloads, Monitoring, and recommendations. Historical utilization, P95, SLO compliance, alert counts, and optimization scores are omitted; the frontend fails closed instead of showing preview values.

Recommendations are classified deterministically as `health`, `warning`, or `danger`. Warning and danger items are analyzed automatically with `POST /v1/recommendations/ai-analysis` using a server-side Kubernetes snapshot. Health items do not call the LLM automatically; they show an **Analyze with AI** action for on-demand analysis. The list is paginated with a maximum of 5 items per page. HolmesGPT provides a summary, priority, confidence, risks, and next steps; deterministic current-usage calculations and policy guardrails remain authoritative for CPU/memory numbers. KubePilot instructs Holmes not to call tools for this evidence-only request, and the result is validated against a strict JSON schema. Configure the integration with `HOLMES_API_URL`, `HOLMES_MODEL`, `HOLMES_API_KEY` (when Holmes authentication is enabled), and `HOLMES_TIMEOUT_SECONDS`. If Holmes is unavailable, the deterministic recommendation remains available and no fake AI result is displayed.

For Kubernetes, put `HOLMES_API_KEY` in `kubepilot-api-secret` only when the Holmes API requires authentication. Keep the upstream LLM key in the Holmes deployment's Secret; never place either key in `NEXT_PUBLIC_*` variables or send them from the browser. The KubePilot API must be able to resolve and reach `HOLMES_API_URL` from its runtime network.


## Kubernetes deployment configuration

The API Deployment consumes `kubepilot-api-config` and `kubepilot-api-secret` through `envFrom`. Update the Keycloak issuer, JWKS URL, audience, role client ID, frontend origin, and `KUBECONFIG_ENCRYPTION_KEY` secret in the deployment manifests. Kubeconfig-backed clusters are created and managed from the dashboard, and encrypted credentials are persisted in the API database volume. Create the database secret through your secret manager (do not commit real credentials):

```bash
kubectl apply -f deploy/kubernetes/namespace.yaml
kubectl -n kubepilot create secret generic kubepilot-api-secret \
  --from-literal=DATABASE_URL='postgresql+psycopg://kubepilot:REPLACE_ME@postgres.monitoring.svc:5432/kubepilot'
kubectl apply -f deploy/kubernetes/configmap.yaml
kubectl apply -f deploy/kubernetes/deployment.yaml
```

The committed `secret.example.yaml` is a placeholder template only. Do not apply it unchanged or store production credentials in Git.

Build the frontend with the `NEXT_PUBLIC_*` OIDC and API variables set at build time. Register the resulting callback URL with the identity provider. Keep API and identity endpoints HTTPS in production.
