# KubePilot AI Web Dashboard

Responsive iOS-inspired operations dashboard built with Next.js 15, React, TypeScript, Tailwind CSS, Recharts, Lucide, and oidc-client-ts.

## Run locally

```bash
cd web
cp .env.example .env.local
npm install
npm run dev
```

Open http://localhost:3000.

## Appearance

- Default appearance follows the operating system via `prefers-color-scheme`.
- The header appearance control cycles System → Dark → Light → System.
- Manual selection is saved in browser local storage.

## Authentication

The browser client uses OIDC Authorization Code + PKCE. Configure `NEXT_PUBLIC_OIDC_AUTHORITY`, `NEXT_PUBLIC_OIDC_CLIENT_ID`, `NEXT_PUBLIC_OIDC_REDIRECT_URI`, and `NEXT_PUBLIC_OIDC_SCOPE`. No client secret belongs in frontend variables. The API access token is attached as a Bearer token to API requests.

When OIDC variables are absent, the UI runs in local-development mode. The backend's development principal is available only when `APP_ENV` is not production and `AUTH_ENABLED=false`. Production API endpoints require a valid token and server-side roles.

## Live data

- Live cluster telemetry polls FastAPI/Prometheus every 30 seconds.
- Live recommendations are derived from Prometheus workload P95 queries.
- Approval queue and audit trail use the governance API.
- Overview and Workloads use the current Prometheus snapshot and fail closed when telemetry is unavailable or malformed. Historical utilization, SLO compliance, alert counts, and optimization scores are not displayed until the API exposes those series.

Configure `NEXT_PUBLIC_API_BASE_URL` to the FastAPI origin. See [../docs/integration.md](../docs/integration.md) for Prometheus requirements, OIDC claims, roles, and backend configuration.

## Safety

The dashboard is not a Kubernetes writer. Operators can submit proposals; admins can approve or reject them. Approval records intent only. Dynamic tuning is disabled and no deployment patch is performed.
