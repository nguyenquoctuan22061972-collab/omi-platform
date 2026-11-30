# AFF-KD-001 — Revision Round 2 Completion Report

Responds to CTO REVIEW DIRECTIVE (PR #17, REVISION ROUND 2). Additive; module not rewritten; existing
passing tests preserved; flags OFF; no live calls; no credentials; **Cost USD 0**; no merge.

## KD-R2-01 — Real runtime integration

### Traced execution path (evidence)
- `libs/ai_router/router.py` (AIRouter) and `orchestrator/runtime/queue_orchestrator.py` **do not import
  or dispatch** `libs.integrations` adapters (verified by grep). They route LLM providers / jobs — not
  integration adapters.
- The **real** runtime path to an integration adapter is:
  `libs/integrations/activation.py` → `registry.get_adapter(name, env)` over the global `ADAPTERS`
  (`activation_report`, `safe_send`, `connection_test`).

### Additive integration point (demonstrably necessary)
`get_adapter` only sees the hard-coded global `ADAPTERS`; there is no other way for Kalodata to flow
through that real resolver without either mutating the global (forbidden) or adding a hook. So
`libs/integrations/registry.py` gains a minimal **additive extension registry**:
- `_EXTENSIONS` (empty by default) + `register()/unregister()/registered_extensions()`.
- `get_adapter` consults `ADAPTERS` then `_EXTENSIONS`; `list_adapters` unions them.
- The built-in `ADAPTERS` global is **never modified**; a built-in name cannot be shadowed.
- With `_EXTENSIONS` empty, behaviour and `list_adapters()` output are byte-for-byte unchanged —
  existing integration tests stay green (**15 OK**).

`integration.activate(env)` (runtime bootstrap, NOT at import) registers `KalodataAdapter` into the hook
**only when `KALODATA_ENABLED=1`**; `deactivate()` removes it.

### End-to-end proof (not a direct resolve() call)
`test_kd_integration.py::TestRealRuntimePathE2E`: through the **real** `registry.get_adapter("kalodata")`
— absent by default, reachable after `activate` (flag on), global `ADAPTERS` unchanged, restored by
`deactivate`, built-in cannot be shadowed.

## KD-R2-02 — Cost accounting hardening
`metering.KalodataMeter` is now a reservation guard:
- **Validation:** rejects missing / zero / negative / NaN / infinite per-request price and invalid budget
  (finite ≥ 0). Never invents a price — the unit cost is operator-supplied (`KALODATA_COST_PER_REQUEST_USD`).
- **Reserve before execution:** `reserve()` atomically checks `committed + outstanding_reservations + cost
  ≤ budget` under a `threading.Lock`, so concurrent requests cannot both slip under the ceiling (tested
  with a 2-thread race → exactly one passes).
- **Reconcile exactly once:** `commit` (billed), `release` (certainly not billed), `settle_uncertain`
  (possibly billed despite a transport error → counted conservatively, never under-counts budget). The
  live client reserves before the call, commits on success, and `settle_uncertain`s on ANY failure.
- **Append-only audit:** a reservation writes a `cost.call` row and its reconciliation a `cost.confirm`
  row via the existing `runtime.cost_ledger` (no UPDATE/DELETE).

## KD-R2-03 — True timeout + cancellation
- **Contract:** the transport is `transport(request, cancel_event)` and must declare `cancellable = True`,
  honor `request.timeout_seconds`, and return promptly when `cancel` is set
  (`CancellableHttpTransport` wraps an operator function).
- **Enforcement:** on timeout the client sets the cancel Event and waits a bounded grace for the attempt
  to finish. Only if it finishes (joined) does it raise a **retryable** `TimeoutError` — so a retry can
  never overlap a still-running request. If the transport ignores cancellation, it raises a
  **non-retryable** `TransportCancellationError` and does **not** start another attempt.
- **Refuse non-cancellable:** a transport without `cancellable=True` is refused for live execution.
- **Bounded retries** preserved. Tests prove cooperative cancellation (max in-flight = 1, bounded retry
  count) and that an uncancellable transport is not retried.

## Test evidence
- Kalodata: **95 tests pass** (`discover -s AFFOS/tests -p 'test_kd_*.py'`), up from 78 (+17).
- `libs/integrations` tests: **15 OK** (registry hook additive).
- AFFOS CI curated modules: **41 OK**; production secret-scan + structure gates green.
- Full local discover: 322 tests, **0 failures** (3 errors are the known local-discovery sys.path
  artifact — same modules pass under the CI package-qualified invocation).

## Governance
Additive-only · existing passing tests preserved · module not rewritten · no live API calls · no
credentials · no production deployment · no subscription/credits · Cost USD 0 · flags OFF · PR history
and branch preserved · no merge.
