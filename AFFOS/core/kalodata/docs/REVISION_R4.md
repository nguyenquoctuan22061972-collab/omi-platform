# AFF-KD-001 — REVISION ROUND 4

Baseline: R3 commit `a6009132ad7c7b8cc285eaaee3183c1901b89f83` (branch `aff-kd-001-r4`).
Scope: additive-only. Flags OFF. Live adapter still INERT (no HTTP library imported, no network in
committed code). No real Kalodata API call, no live testing, no secrets, external cost **USD 0**.
Not authorized and not done: push, PR update, merge, deploy, production activation.

This round resolves R4-02 and R4-03. **R4-01 (runtime bootstrap) is BLOCKED and intentionally not
implemented** — the read-only entrypoint trace found no deployed service that owns or initializes
`libs.integrations.registry`, so there is no honest startup path to hook; wiring a synthetic consumer was
explicitly out of scope. R4-01 is reported separately, unchanged.

---

## R4-02 — Reservation safety for ALL exceptions

**Problem (R3).** `LiveKalodataClient.fetch()` reconciled the per-attempt cost reservation only inside
`except KalodataError`. A transport raising a *non-Kalodata* error (`OSError`, `RuntimeError`, `TypeError`,
any `BaseException`) propagated out of the attempt `try` **without settling the reservation** — a budget
leak: `reserved_estimate` stayed inflated and the ceiling was under-counted on the next call.

**Fix.** The attempt handler now catches `BaseException` and reconciles the reservation on **every** exit
path. Because the meter's `commit`/`settle_uncertain`/`release` all `_pop()` the token, reconciliation is
idempotent — the reservation is settled **exactly once** (no leak, no double-count). Only a *retryable
`KalodataError`* is retried; everything else (`ConfigError`, `BudgetError`, `OSError`, `RuntimeError`,
`KeyboardInterrupt`, …) settles conservatively and propagates immediately.

- Success → `commit` (billed) exactly once.
- Any failure before commit → `settle_uncertain` (possibly billed → counted conservatively; never
  under-counts the budget).
- File: `core/kalodata/client.py` — `fetch()` loop (`except BaseException`), docstring.

## R4-03 — Non-cooperative worker containment

**Problem.** `_run_cancellable` sets a cancel Event and waits a bounded grace; a transport that *ignores*
cancellation leaves a daemon worker alive. **Python cannot forcibly terminate a running thread** — there is
no safe kill primitive — so repeated calls against a broken transport could accumulate unbounded leaked
threads.

**Fix — explicit bounded policy, fail closed.**
- A worker still alive after the grace is recorded as a *leaked (non-cooperative) worker*
  (`_register_noncooperative`). A reaper daemon `join()`s it with **no timeout** and frees its slot **only
  when the thread actually exits** — never on a timer. A thread that never exits holds its slot forever.
- Before starting any attempt, `_assert_worker_slot_available()` checks the bound
  (`max_noncooperative_workers`, default 2). At the bound the client **fails closed** with a typed
  `WorkerContainmentError` (non-retryable) — raised **before** any reservation is taken, so a refused
  attempt never leaves a dangling reservation.
- A non-cooperative attempt is still never retried (it raises the non-retryable
  `TransportCancellationError`), so no retry overlaps a running attempt.
- Containment state is **per-client instance**.
- Files: `core/kalodata/errors.py` (`WorkerContainmentError`); `core/kalodata/client.py`
  (`_noncooperative_count`, `_assert_worker_slot_available`, `_register_noncooperative`, gate in `fetch`,
  registration in `_run_cancellable`, `__init__` param).

**Documented limitation.** This is *containment*, not termination. CPython provides no safe way to kill a
thread blocked in a non-cooperative transport; the policy bounds how many such threads may be outstanding
and refuses further live work past the bound, rather than pretending to reclaim a thread it cannot.

---

## Test results (local `unittest`, Python 3.14 — NOT GitHub Actions CI)

Reported separately; local invocation only. No test was weakened, deleted, or skipped.

| Suite | Invocation | Result |
|---|---|---|
| R4-specific | `cd AFFOS; python -m unittest tests.test_kd_r4_reservation_safety tests.test_kd_r4_worker_containment` | **17/17 PASS** (9 R4-02 + 8 R4-03) |
| Kalodata full | `cd AFFOS; python -m unittest discover -s tests -p 'test_kd_*.py'` | **128/128 PASS** (111 R3 baseline + 17 new) |
| Integration | `cd AFFOS; python -m unittest discover -s tests -p 'test_*integration*.py'` | **15/15 PASS** |
| AFFOS full discovery | `cd AFFOS; python -m unittest discover -s tests -p 'test_*.py'` | **352 PASS, 3 ERRORS** |
| The 3 errors, package-qualified | `python -m unittest AFFOS.tests.test_provider_runner AFFOS.tests.test_baseline_runner AFFOS.tests.test_pilot_metering` | **19/19 PASS** |

The 3 discovery errors are the **same pre-existing trio since R2** — `ContentPipeline` is not importable
under flat `discover -s tests` (a local `sys.path` artifact). They are **not** introduced by R4 (R4 touched
only `errors.py`, `client.py`, and the two new R4 test files) and all pass when invoked the way CI does
(package-qualified). No claim is made that a local run is GitHub Actions CI.
