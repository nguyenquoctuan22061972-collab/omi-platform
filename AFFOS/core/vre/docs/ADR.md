# ADR-VRE-001 — Provider-neutral Video Rendering Engine (Creatomate first)

**Status:** Accepted for Stage B (CEO Build approval 2026-12-09, Issue #19). **Live NOT authorized.**

## Context
YT-AOS needs cloud video rendering (9:16 templates, subtitles, asset compositing) to cut production time
and unit cost. Creatomate is the preferred first provider; AFFOS must not be hard-coupled to it.

## Decision
A new additive module `AFFOS/core/vre/` defines a provider-neutral rendering contract and a Creatomate
adapter behind feature flags, **mock-first** (dry-run safe, zero cost), with an **inert live client** that
cannot call anything until an operator supplies: flags ON (`VRE_ENABLED`+`VRE_LIVE`), a verified
`EndpointSpec` from CURRENT official Creatomate docs, a credential (env/secret store only), an approved
budget, and a cancellable transport. Mirrors the accepted Kalodata module; reuses the AFFOS cost ledger,
RBAC, runtime dispatch, and adapter base.

## Reuse (Reuse > Additive > No-Fork)
- `libs.integrations.base.Adapter` (adapter base) · `AFFOS/runtime/cost_ledger.CostLedger` (append-only
  audit, no new table) · `AFFOS/runtime/revenue_api` (JWT HS256 + RBAC) · `apps/auth-rbac rbac.matrix`
  (perms) · `apps/content-factory/queue/jobqueue` job-lifecycle convention (render job maps onto it).
- **D-1:** the Kalodata worker/rate-limiter are NOT on the branch base (`origin/main`), so they cannot be
  imported without pulling in unpushed work; the proven pattern is re-implemented VRE-locally (clean-room,
  identical semantics) in `vre/worker.py` + `vre/ratelimit.py`.

## Contract
`submit(RenderSpec)→RenderJob` (idempotent on `idempotency_key`) · `poll(job_id)→RenderJob` ·
`fetch_artifact(job_id)→Artifact` · `cancel(job_id)` · webhook `verify_and_parse(headers, body)→RenderEvent`
(HMAC-verified, idempotent). Failure taxonomy: ProviderDisabled/Config/Auth/RateLimit/Timeout/Transient/
Validation/WebhookSignature/Budget/WorkerCapacity/TransportCancellation/Persistence.

## Honesty / provenance
Mock artifacts are `is_mock=True`, mode `MOCK`; never labelled verified/REAL. **Vietnamese subtitle/voice
accuracy is UNVERIFIED** until measured in Stage D POC — never asserted from the mock.

## Alternatives rejected
Hard-couple to a Creatomate SDK (breaks neutrality + no-fork); render only in n8n (no cost guard /
idempotency / test surface); a new service/process (constitution: additive, reuse Runtime :8099).

## Consequences
+ provider-swappable, testable mock lifecycle, cost-gated, flag-off-safe, additive revert.
− live Creatomate contract must be verified from official docs before any paid call; subtitle accuracy
pending POC; storage target + webhook URL need operator/prod config.
