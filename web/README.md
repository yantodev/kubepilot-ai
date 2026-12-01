# KubePilot AI Web Dashboard

A responsive, iOS-inspired operations dashboard built with Next.js, React, TypeScript, Tailwind CSS, Recharts, and Lucide icons.

## Run locally

```bash
cd web
cp .env.example .env.local
npm install
npm run dev
```

Open http://localhost:3000.

## UI direction

- Apple-inspired visual language: system typography, restrained color, soft surfaces, translucent navigation, rounded panels, and compact hierarchy.
- Responsive desktop sidebar and mobile slide-over navigation.
- Overview, workload, monitoring, AI insights, and policy navigation states.
- Utilization charts, cluster health, workload table/search, policy status, and recommendation summary.

## Data integration status

The current screen intentionally uses labelled sample data. It is a UI foundation, not a live monitoring console. Connect it to the FastAPI API and Prometheus-backed endpoints before using it operationally. The API currently exposes health and recommendation functionality; it does not yet provide all aggregate metrics shown in this dashboard.

## Safety

The UI is read-only. It does not patch Deployments, modify resource requests/limits, or execute recommendations. Do not add mutation controls until authentication, scoped Kubernetes RBAC, approval, audit, canary verification, and rollback are implemented.
