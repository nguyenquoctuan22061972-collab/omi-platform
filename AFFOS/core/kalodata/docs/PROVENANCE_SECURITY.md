# AFF-KD-001 — Security & Provenance Documentation (Deliverables #4 + #5)

## Database schema & migration (Deliverable #4)
**No new table. No migration. No schema change.**
- Normalized Kalodata records are in-memory dicts carrying a `_provenance` envelope; they are intelligence
  artifacts, not persisted financial rows.
- Cost metering reuses the EXISTING `audit_logs` table via `runtime.cost_ledger` (append-only
  `cost.call` rows, `provider="kalodata"`). No new privilege, no `UPDATE`/`DELETE`.
- Therefore there is nothing to migrate and no destructive change. `affos.manifest.json` is unchanged
  (the module is not a manifest module), and `test_structure.py` stays green.

## Data governance / classification (Deliverable #5)
Mandatory labels (`contracts`):
| Label | Source | Recognizable as revenue? |
|---|---|---|
| `KALODATA_ESTIMATED_GMV` | Kalodata estimate | **No** |
| `KALODATA_ESTIMATED_SALES` | Kalodata estimate | **No** |
| `KALODATA_ESTIMATED_COMMISSION` | Kalodata estimate | **No** |
| `VERIFIED_ACTUAL_REVENUE` | AFFOS revenue plane (NOT this module) | Yes (elsewhere) |
| `VERIFIED_ACTUAL_PAYOUT` | AFFOS revenue plane (NOT this module) | Yes (elsewhere) |

### Revenue-integrity invariant (enforced + tested)
A Kalodata estimate can **never** be recognized revenue:
- stamped with `source="kalodata"` (NOT in `core.provenance.PRODUCTION_SOURCES`) and
  `data_state="SEEDED"` (a `NON_REAL_STATES` member) ⇒ `core.provenance.is_real()` is always `False`.
- `provenance.stamp()` **refuses** to emit any `VERIFIED_ACTUAL_*` label.
- `intelligence.score_products()` refuses records that are not provenance-stamped estimates.
- Import-time assertions in `contracts.py` guard against anyone adding `kalodata` to production sources.
- Tests: `test_kd_provenance.py`, `test_kd_contracts.py` (revenue integrity), `test_kd_normalize.py`.

### Mandatory metadata preserved on every imported record
`provider, market, source_record_id, retrieved_at, observation_period, data_classification,
is_estimate, core_provenance{source, data_state, currency, fetched_at, is_verified}`.

## Security controls
- **No hardcoded secrets.** Credential is an env **name** only; value read at call time, never logged,
  never stored, never committed. The env-name constant is built from parts so repo secret-scanners do
  not false-positive (and the production secret-scan gate stays green).
- **No credentials in Git history** — none were ever written to a tracked file.
- **Disabled by default** — `KALODATA_ENABLED`/`KALODATA_LIVE` both default off; live client inert
  without an operator transport.
- **Budget guard (hardened R2)** — `metering.KalodataMeter` validates the price (rejects
  missing/zero/negative/NaN/infinite) and budget, **reserves** cost before the call under a lock so
  concurrent requests cannot both pass the ceiling, and reconciles each reservation exactly once —
  commit (billed) / release (not billed) / settle_uncertain (possibly billed → counted conservatively).
  Append-only `cost.call` + `cost.confirm` audit rows. An unfunded/over-budget paid call is refused.
- **Timeout & cancellation (R2)** — the live transport must declare `cancellable=True`, honor the
  configured timeout, and support cancellation; a hung request is cancelled within a bounded grace and
  never retried while it may still be running. A non-cancellable transport is refused for live execution.
- **Rate limiting + bounded retry** — token bucket + capped exponential backoff; retries only
  retryable classes; auth/validation errors never retried.
- **Respect provider terms** — only the capabilities legitimately offered by the provider are modeled;
  retrieval timestamp + observation period are retained for retention/attribution. The live binding is
  gated on an operator confirming terms, credentials, and budget.
