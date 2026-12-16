# AIG-P4 — Cost Gate & Live Execution Guardrails

## Status
Offline/mock implementation candidate. No live provider calls, credentials, persistence, production wiring, or spending.

## Contract
- `ModelPrice` is an explicit per-provider/model price entry in USD per million tokens. Missing model prices fail closed.
- `CostGate.reserve()` estimates the maximum request cost from input tokens and the requested output-token ceiling, then atomically reserves against request, provider, and total budgets under one lock.
- `execute_with_cost_gate()` reserves before invoking the injected transport. A rejected reservation never invokes transport.
- `reconcile(..., outcome="not_sent")` releases a reservation; `outcome="uncertain"` conservatively charges the reserved amount; success records provider-reported actual cost when supplied.
- Actual cost above reservation trips the kill switch and is recorded as incurred cost; the gate cannot retroactively prevent an upstream provider from billing above its estimate.
- Kill switch is fail-closed for new reservations. Existing reservations must still be reconciled.
- Audit is append-only within process memory and returned as defensive snapshots.

## Limits / non-goals
- In-memory only: process restart loses budgets, reservations, and audit history. This is not a production financial ledger.
- No automatic price feed. CEO/operator must provide a verified price book before enabling any live use.
- Token estimates must be supplied by the caller; production token counting and model-specific pricing validation are not implemented here.
- No router/runtime integration, DB schema, migrations, credentials, HTTP transport, provider calls, or deployment.
- A provider may bill more than the estimate. The gate records the overrun and disables further reservations, but cannot undo that charge.

## Required next-stage controls before live use
1. Durable atomic reservation/settlement in the approved database with idempotency keys.
2. Authoritative dated price catalogue and review/expiry policy.
3. Enforced token estimation and provider-specific maximum output constraints.
4. Independent runtime kill switch and operator audit trail.
5. Explicit live-test provider, environment, request ceiling, total spend ceiling, and CEO Cost Gate approval.
6. Integration review proving every route/fallback/retry reserves before transport and reconciles exactly once.
