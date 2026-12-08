# AFF-KD-001 — Revision Round 1 Completion Report

Responds to CTO REVIEW DIRECTIVE (PR #17, REVISION ROUND 1). Additive only; module not rewritten;
existing passing functionality preserved; flags OFF; no live calls; no credentials; **Cost USD 0**.

## KD-REV-01 — Actual AFFOS runtime integration
- `integration.runtime_registry(env)` returns a **copy** of the real `libs.integrations.registry.ADAPTERS`
  with `kalodata` added **only when `KALODATA_ENABLED=1`**. `integration.resolve(name, env, …)` mirrors
  `registry.get_adapter` over that copy — the Kalodata adapter is reachable by name through the same
  convention the runtime uses, existing providers resolve unchanged.
- **No global mutation at import or call time** (test asserts `libs.integrations.registry.ADAPTERS` is
  byte-for-byte unchanged after building the augmented registry and resolving `kalodata`).
- Registry/Router/Orchestrator files are **not edited**.
- Tests: `test_kd_integration.py::TestRuntimeRegistryPath` (6 tests) — preserves existing entries, adds
  kalodata only when enabled, global untouched, existing provider still resolves, resolved kalodata
  adapter fetches (mock), absent when disabled.

## KD-REV-02 — Cost metering enforcement (live path)
- The live client now **estimates request cost before the network call** and enforces the budget:
  `_estimate_cost()` reads the operator-supplied `KALODATA_COST_PER_REQUEST_USD` (no price is hardcoded;
  if unset, a live paid call is **refused**). `meter.check_budget(est)` refuses an unfunded or
  over-budget call **before** any transport call; usage is **recorded after success**, marked LIVE
  (vs MOCK). 
- Tests (`test_kd_client.py::TestBudgetEnforcement`): over-budget refused with **0 transport calls**,
  unpriced live call refused, live usage recorded, budget depletes across calls then blocks.

## KD-REV-03 — HTTP timeout enforcement
- `RequestDescriptor.timeout_seconds` carries the configured `timeout_seconds` to the **transport
  boundary** (operator transport can set its socket timeout), AND an outer watchdog
  (`client.call_with_timeout`, injectable) guarantees a hung request **terminates within the limit**.
  Retries remain **bounded** by `max_retries`.
- Tests (`test_kd_timeout.py`): fast value returns; blocking fn times out within bound; fn error
  propagates; timeout value reaches the transport; hung transport raises `TimeoutError` with bounded
  retry count; injected timeout-runner proves wiring deterministically.

## KD-REV-04 — CI test coverage
- CI `ci.yml` gains one **additive** step in the `test` job:
  `python -m unittest discover -s AFFOS/tests -p 'test_kd_*.py' -v` → runs **all 78** Kalodata tests.
- Existing steps unchanged; no unrelated failure concealed or modified.

## Clarification on the "3 pre-existing errors"
They are an artifact of a **local** `unittest discover -s tests` invocation (sys.path picks the wrong
`pipeline` module). Under the **CI** invocation (`AFFOS.tests.test_pilot_metering` /
`test_provider_runner` / `test_baseline_runner`, package-qualified from repo root) those modules pass
— verified locally: `Ran 67 tests … OK`. So the CI `test` job has **no** such failures, and AFF-KD-001
conceals nothing.

## Test evidence
- Kalodata: **78 tests pass** (`discover -s AFFOS/tests -p 'test_kd_*.py'`), up from 62 (+16).
- Full local discover: 305 tests, **0 failures** (3 errors are the local-discovery artifact above).
- Secret-scan gate + structure validator: green.

## Governance
Additive-only · no unrelated code changes · no production deployment · no live Kalodata API calls ·
no credentials · no subscriptions/credits · external cost USD 0 · flags OFF · branch + history preserved
· no merge.
