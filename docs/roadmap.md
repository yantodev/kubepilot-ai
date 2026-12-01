# Roadmap

## Phase 1: Observability
- [ ] Prometheus connectivity and freshness checks
- [ ] kube-state-metrics and cAdvisor coverage
- [ ] OpenTelemetry traces and application instrumentation
- [ ] Golden Signals dashboards

## Phase 2: Recommendation engine
- [x] Typed workload metric schema
- [x] Deterministic P95 candidate calculation
- [x] Absolute bounds guardrails
- [x] API and unit tests
- [ ] Compare recommendations to current live requests
- [ ] Workload classification and historical peak features

## Phase 3: AI assistance
- [ ] Structured evidence summarization
- [ ] Optional Codex-LB explanation adapter
- [ ] Output schema validation and prompt-injection tests
- [ ] Timeout, cost, and fallback policies

## Phase 4: Safe controller
- [ ] Kubernetes read-only inventory
- [ ] OptimizationPolicy/Recommendation CRDs
- [ ] Namespace-scoped RBAC
- [ ] Approval and audit workflow
- [ ] Canary, SLO verification, and rollback

## Phase 5: Predictive optimization
- [ ] CPU/memory forecasting
- [ ] Anomaly detection
- [ ] HPA interaction analysis
- [ ] Node capacity and bin-packing analysis
