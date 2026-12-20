# AIG-P5 — Durable Cost Ledger & Router Integration

## Scope

P5 adds a persistent SQLite ledger and an additive router adapter on top of the accepted P4 Cost Gate. It is offline/mock only. It does not create provider clients, perform HTTP, read credentials, or activate live execution.

## Added files

- `libs/ai_gateway/durable_cost_ledger.py` — SQLite-backed budgets, prices, reservations, settlement, persistent kill switch, and audit.
- `libs/ai_gateway/cost_gate_router.py` — per-attempt gate and adapter for an existing AIRouter route plan.
- `libs/ai_gateway/tests/test_aig_p5_durable_ledger.py` — persistence, restart, multiprocess atomicity, audit immutability, router/fallback contract tests.

P4 source files are included in the ZIP as the exact dependency baseline; no P4 source file is changed.

## Durable ledger behavior

- Uses SQLite WAL, `synchronous=FULL`, `BEGIN IMMEDIATE`, and a busy timeout.
- Budget reservation is serialized by SQLite's write lock, including concurrent processes sharing the same local database file.
- Persists model prices, total/provider budgets, request reservations, committed amounts, kill-switch state, and audit records.
- Unsettled reservations survive process restart and continue consuming budget.
- `success` commits reported cost (or the reserved amount when no cost is supplied); `uncertain` commits conservatively at the reservation; `not_sent` releases the hold.
- Reconciliation is idempotent for the same terminal outcome. A conflicting second settlement is rejected.
- Invalid provider cost settles conservatively at the reservation and permanently trips the persisted kill switch until an operator explicitly re-enables it.
- Database triggers reject UPDATE/DELETE on audit rows.

## Router integration contract

`CostGatedRouter.execute_attempt()` must wrap each already-selected provider/model dispatch. Every retry and fallback attempt must pass through the adapter separately and receive a new reservation. Budget, price, and kill-switch denials are terminal and are never treated as provider failures eligible for fallback.

`CostGatedAIRouterAdapter.execute_plan()` consumes the existing `AIRouter.route(prompt)` dry-run plan, receives explicit model mappings and injected dispatch callbacks, and supports the existing `claude` route label through an explicit alias to the Gateway's `anthropic` provider identifier.

The existing `libs/ai_router/router.py` was inspected read-only at GitHub main SHA `caa65738fbd1577097d7523638484e4eb407dff6`. It currently produces a dry-run plan and does not execute provider requests. This P5 adapter does not modify that router or wire into AFFOS Runtime. Full runtime wiring requires the complete repository baseline and a separately reviewed integration change.

## Operational constraints

- SQLite database must be on a local filesystem with reliable SQLite locking. Do not place this database on NFS/SMB or use it as a multi-host distributed ledger.
- This is a single-host durable ledger, not yet a multi-host Postgres ledger.
- Initial budgets and price book are inserted once. Reopening an existing database preserves persisted settings; constructor defaults do not overwrite them.
- Price changes, credential management, backup/restore automation, encryption-at-rest, and admin APIs are not implemented here.
- The P4 in-memory `CostGate` remains unchanged; callers must explicitly instantiate and use `DurableCostLedger` through the P5 adapter. No automatic runtime substitution occurs.

## Verification

- P5 ledger/router tests: 14/14 PASS.
- P4 regression tests: 14/14 PASS.
- Combined targeted tests: 28/28 PASS.
- `compileall`: PASS.
- Multiprocess contention test: 8 processes compete for a $0.20 total budget; exactly two $0.10 reservations are accepted.

Tests ran in an isolated workspace. Because the supplied P4 ZIP contains only the P4 CostGate source/test/docs and omits the repository's existing `errors.py` and `contract.py`, minimal temporary test doubles for those imports were used in the workspace only. They are not included in the deliverable ZIP. This is not a full-repository regression run.

## Explicit non-goals / authorization boundary

No live provider calls, real credentials, paid usage, production runtime wiring, VPS deployment, GitHub push/merge, or P6 work is included or authorized by this P5 build approval.
