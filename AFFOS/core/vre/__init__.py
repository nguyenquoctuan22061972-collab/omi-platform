"""AFFOS-VRE-001 — Video Rendering Engine (provider-neutral, Creatomate first adapter).

Additive module. Mock-first, feature-flags OFF by default, secrets env-only. No network in committed
code: the only place a real HTTP call can happen is an operator-injected cancellable transport.

This package is self-contained (stdlib only) and reuses — not forks — the AFFOS runtime surfaces that
exist on the branch base (origin/main): the adapter base (`libs.integrations.base.Adapter`), the cost
ledger (`AFFOS/runtime/cost_ledger.CostLedger`), the runtime JWT/RBAC (`AFFOS/runtime/revenue_api`),
and the job-lifecycle convention (`apps/content-factory/queue/jobqueue`). The Kalodata module is NOT on
this base branch, so its worker/rate-limiter cannot be imported here; per CEO decision D-1 the proven
pattern is re-implemented VRE-locally (clean-room, same semantics) rather than pulling in unpushed work.
"""
