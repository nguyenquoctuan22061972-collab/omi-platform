# AFFOS-VRE-001 — QA History (4-Gate)

Branch `aff-vre-001`, base `origin/main` `3a9001002f91ef04c59466e872a76c585cdda7ce`. Offline, no network,
no credentials, no live/paid render. Cost USD 0.

## Gate 1 — Architecture
- Provider-neutral contract (`vre/contracts.py`) satisfied by the mock, the (inert) Creatomate live
  provider, and the second-provider conformance stub (`test_vre_contract.py`).
- Import/package smoke: all 15 `vre.*` modules + runtime `vre_api` import cleanly (`test_vre_regression.py`).
- Additive integration only: Runtime dispatch extended; Content Factory pipeline NOT rewritten; no new
  service/process; module ships under `AFFOS/core/` (no Dockerfile change).
- **PASS.**

## Gate 2 — Regression
- VRE suite: **66 tests OK** (`discover -s AFFOS/tests -p 'test_vre_*.py'`).
- AFFOS revenue/runtime suite (incl. edited `server.py`): **100 OK**.
- Auth-RBAC (incl. edited `matrix.py`): **21 OK**.
- Content Factory queue: **5 OK**; Workflows validator: **33 OK**.
- No existing test modified; no existing behavior changed.
- **PASS.**

## Gate 3 — Security
- Secret-scan over the VRE tree + `vre_api.py`: **0 hardcoded secrets** (credentials/webhook secret are env
  NAMES only; values never in code/Git). No `__pycache__`/`.pyc` staged.
- Webhook HMAC-SHA256 signature verified; bad/missing signature → 401, never acted upon.
- AuthZ enforced: 401 unauthenticated, 403 missing permission; `vre:write` gates submit.
- **PASS.**

## Gate 4 — Production Safety
- `VRE_ENABLED` OFF by default → endpoints return `disabled` without invoking the adapter.
- Live path inert: full readiness gate (flags + budget + credential + base_url + verified EndpointSpec +
  cancellable transport) required; non-cancellable transport refused; per-render price never invented.
- Health never reports `live_ready:true`; subtitle accuracy reported UNVERIFIED (no POC yet).
- Rollback = unset `VRE_ENABLED`; additive-only; no DB migration.
- **PASS.**

## Test commands
```
python3 -m unittest discover -s AFFOS/tests -p 'test_vre_*.py' -v            # 66 OK
python3 -m unittest AFFOS.tests.test_revenue_api AFFOS.tests.test_revenue_store \
  AFFOS.tests.test_awin_dryrun AFFOS.tests.test_revenue_report AFFOS.tests.test_runtime \
  AFFOS.tests.test_cost_ledger AFFOS.tests.test_pilot_metering AFFOS.tests.test_baseline_runner \
  AFFOS.tests.test_provider_runner                                            # 100 OK
(cd apps/auth-rbac && AUTH_SECRET=ci-secret python3 -m unittest discover -s tests -p 'test_*.py')  # 21 OK
```

## Open risks (carried to Stage C review / Stage D POC)
- Creatomate live wire-contract must be verified from CURRENT official docs before any live/paid call.
- Vietnamese subtitle/voice accuracy UNVERIFIED until Stage D POC (≤3 renders).
- Storage target + retention + reachable webhook URL are prod/operator config.
- Second provider live deferred (contract + conformance only).
- Webhook dedup is process-local (not durable across restarts/replicas) — durable DB/ledger-keyed dedup
  is a documented follow-up; the webhook is non-mutating in the meantime.
- Asset SSRF gate is a STATIC check (no DNS lookup); the live transport must re-check the resolved
  address at fetch time — this remains a hard gate for Stage D and no live fetch is authorized yet.

## Revision R1 — Stage C CTO review fixes (head after fixes)
CTO review on PR #20 (CI green, additive, correctly based) requested 4 correctness/security fixes before
Stage C acceptance. All fixed additively; boundaries unchanged (mock-only, flags OFF, no live/paid render,
no deploy, no merge). VRE suite now **76 tests OK** (+10).

| # | Finding | Fix | Tests |
|---|---|---|---|
| 1 | Webhook idempotency ineffective across requests (new `WebhookVerifier` per request) | `WebhookVerifier(seen=…)` injectable store; `vre_api` passes a process-global `_WEBHOOK_SEEN`; dedup key is `(provider, job_id, status)`; honesty: documented process-local, not durable | `test_vre_api.test_webhook_dedup_across_requests` |
| 2 | Path traversal via `artifact.job_id` in `ArtifactStore` | `_safe_name()` rejects separators/`..`/NUL/disallowed chars; file path verified contained under the realpath root | `test_vre_storage.test_path_traversal_rejected_{in_memory,on_disk}`, `test_safe_id_still_persists` |
| 3 | `RenderSpec` validation not type-safe (TypeError→500) | `validate()` checks types/finiteness/bounds for duration/variables/assets/subtitles/template/output; API boundary type-guards variables/assets/subtitles → 400 | `test_vre_contract.test_spec_validation_is_type_safe`, `test_vre_api.test_submit_malformed_types_are_400_not_500` |
| 4 | Asset validation only checked http(s) prefix (SSRF) | new `asset_policy.validate_asset_url`: https-only, rejects localhost/RFC1918/link-local(incl. 169.254.169.254)/reserved/multicast/internal names; wired into `RenderSpec.validate()`; hard gate for Stage D | `test_vre_asset_policy.py`, `test_vre_api.test_submit_internal_asset_rejected` |
