# AFFOS-VRE-001 — Rollback

The change is **additive-only**. Rollback is low-risk and needs no DB migration.

## Instant disable (no deploy)
Unset / set `VRE_ENABLED` to anything but `"1"`. All `/affos/vre/*` endpoints then return
`404 {status:"disabled"}` without invoking the adapter. Existing `/health` and `/affos/revenue/*`
behavior is unchanged. `VRE_LIVE` unset guarantees no live/paid render regardless.

## Full revert
Revert the PR. The only non-additive-new edits are:
- `AFFOS/runtime/server.py` — four `elif` dispatch branches + a `_store_or_none` helper (purely additive).
- `apps/auth-rbac/src/rbac/matrix.py` — `vre:read` (Manager+Admin) and `vre:write` (Admin) entries.
- `.github/workflows/ci.yml` — one additive test step.
Removing the `AFFOS/core/vre/` module + `AFFOS/runtime/vre_api.py` + `AFFOS/tests/test_vre_*.py` and
reverting those three edits restores the exact base (`origin/main`).

## No data/migration impact
VRE writes only append-only `audit_logs` cost rows via the existing ledger (no new table, no schema
change). There is nothing to migrate down.

## Rollback log
| Date | Action | By | Result |
|---|---|---|---|
| 2026-12-09 | Stage B build (branch `aff-vre-001`), mock-only, flags OFF | Claude Builder | n/a — not deployed; draft PR only |
