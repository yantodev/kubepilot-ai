# Codex agent instructions

- Keep LLM reasoning separate from deterministic resource calculations.
- Never let an LLM call Kubernetes mutation APIs.
- Default to read-only monitoring; do not add mutation paths without explicit design approval.
- Never commit secrets, kubeconfigs, tokens, or real `.env` files.
- Fail closed on stale, missing, malformed, or contradictory telemetry.
- Add tests for boundaries, stale metrics, OOM, SLO breach, and policy rejection.
- Use Python 3.11+, type hints, small modules, and structured logging.
- Run `ruff check .` and `pytest -q` before completion.
- Future Kubernetes writes require namespace-scoped RBAC, allowlists, bounded deltas, cooldown, approval, audit, canary, and rollback.
- Read Codex-LB credentials only from `CODEX_LB_API_KEY`.
