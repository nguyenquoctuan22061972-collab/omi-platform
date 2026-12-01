# AFF-KD-001 — Revision Round 3 Completion Report

Responds to CTO R2 review (PR #17). Additive-only; module not rewritten; existing passing tests
preserved; flags OFF; no live calls; no credentials; **Cost USD 0**; no merge. Base commit `e316e28`.

## R3-01 — Prove ACTUAL runtime integration

**Defect found in R2:** the real runtime entrypoint `libs/integrations/activation.py::activation_report`
iterated only the built-in `ADAPTERS`, and **nothing called `integration.activate()` at startup**. So a
real process never saw Kalodata even with the flag on; R2 proved reachability only by a test that itself
called the helper.

**Additive fix (no registry/router/orchestrator rewrite):**
- `activation.py` gains `bootstrap_extensions(env)` — a **flag-gated, fail-safe** runtime init hook that
  lazily imports the Kalodata seam and calls `integration.activate(env)` (which registers into the
  existing `registry._EXTENSIONS`, never the built-in `ADAPTERS`). It never raises: an unavailable
  optional extension leaves the platform exactly as before (fail-closed → stays unavailable).
- `activation_report(env)` now calls `bootstrap_extensions(env)` first and reports built-ins **in their
  original order** plus any activated extension. With `KALODATA_ENABLED` unset the extension map is empty,
  so the report is byte-for-byte unchanged (existing 15 integration tests + built-in order preserved).
- `ENABLE_FLAG["kalodata"] = "KALODATA_ENABLED"` so the existing `connection_test` reports it correctly.

**Evidence — the REAL call chain (not a helper):** `activation.activation_report(env)` →
`bootstrap_extensions` → `kalodata.integration.activate` → `registry.register(_EXTENSIONS)` →
`registry.get_adapter("kalodata")`. `test_kd_r3_runtime.py` drives this real path: flag OFF → not in the
report and `get_adapter` raises `KeyError`; `KALODATA_ENABLED=1` → appears in `activation_report`,
resolves via the real `registry.get_adapter`, built-in `ADAPTERS` global unchanged, `deactivate` restores.

## R3-02 — Correct cost reservation across retries

**Defect found in R2:** `fetch()` reserved the per-request cost **once** and then ran the transport via
`run_with_retry`, which could execute **several** potentially-billable attempts under a **single**
reservation — multiple paid attempts could exceed the budget.

**Additive fix (`client.py`):** the retry loop now **reserves per attempt**. Each transport attempt that
could reach the provider takes its own `meter.reserve(est)` BEFORE it runs and is settled conservatively
(`settle_uncertain`, counted as possibly billed) on any failure/timeout. When the budget cannot fund the
**next** attempt, `reserve()` raises `BudgetError` and retries stop — so the sum of paid attempts can
never exceed the approved budget and no reservation is reused across paid attempts. `commit` on success.

**Tests (`test_kd_r3_reservation.py`):** each retry reserves+settles (3 attempts → spent 3×est);
budget caps paid attempts (0.02 budget → exactly 2 paid, then BudgetError); timeout with uncertain
billing is counted; success consistency (reserved back to 0); concurrent requests cannot bypass the
budget (shared 1-call budget → exactly one billed, the other refused).

## R3-03 — Prove timeout and cancellation safety

**R2 mechanism (`_run_cancellable`) retained and now PROVEN.** On timeout the client sets the cancel
Event and waits a bounded grace; a **retryable** `TimeoutError` is raised only after the worker has
**joined** (so a retry never overlaps a still-running request); a transport that ignores cancellation
yields a **non-retryable** `TransportCancellationError` and is not retried. The daemon-thread utility
`call_with_timeout` is NOT on the billable path (its docstring says so; proven below).

**Tests (`test_kd_r3_cancellation.py`):** (a) the cancel Event actually reaches the transport; (b) no two
transport attempts overlap across retries (max in-flight = 1); (c) the previous attempt has stopped
(running back to 0, peak 1) before a retry; (d) an uncancellable transport is refused and NOT retried —
a timeout cannot silently create unbounded background work (exactly one bounded worker).

## Test evidence (local, this machine — Python 3.14, stdlib unittest)
- Kalodata suite: **111 pass** (`discover -s AFFOS/tests -p 'test_kd_*.py'`), up from 95 (+16 R3 tests:
  5 reservation, 4 cancellation, 7 runtime).
- `libs/integrations` adapters: **15 OK** (activation 8 + integrations 7) — registry/activation additive.
- CI-invocation (package-qualified) revenue/pipeline/provider modules: **19 OK** — the 3 errors seen only
  under local `discover -s AFFOS/tests` are the known sys.path artifact (same modules pass as CI runs
  them); full local `discover` = 338 tests, same 3 pre-existing `ContentPipeline` import errors, **no new
  failures**.
- No live API calls, no network, no credentials used; **actual cost USD 0**.

## Governance
Additive-only · existing passing tests preserved · module not rewritten · built-in registry/router/
orchestrator untouched · flags OFF · no live calls · no credentials · no subscription/credits ·
Cost USD 0 · no production deployment · no merge · PR branch `aff-kd-001-kalodata-module` preserved.

## Known limitations / risks
- The live transport itself is still operator-supplied and INERT in committed code (no network) — the
  real Kalodata endpoint spec remains UNVERIFIED pending official API documentation (Blocker B).
- Timeout/cancellation correctness depends on the operator transport honoring the `cancel` Event and the
  socket timeout; a transport that does neither is refused for live execution (proven), but cooperative
  cancellation cannot forcibly kill a non-cooperating OS thread — it is bounded, not retried, and flagged.
