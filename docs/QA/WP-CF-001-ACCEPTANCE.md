# WP-CF-001 — QA and CEO Acceptance Matrix

## 1. Four mandatory gates

| Gate | Evidence required | Fail condition |
|---|---|---|
| Architecture | manifest mapping, dependency graph, no duplicate router/renderer/queue, additive diff | duplicate subsystem or locked interface changed |
| Regression | all new tests + full existing CI | any existing suite fails |
| Security | RBAC matrix, workspace isolation, secret scan, input validation, webhook verification | unauthorized access, secret exposure, unsafe callback |
| Production Safety | mock default, feature flags OFF, no provider call, no real publish, rollback switch | accidental spend, upload, workflow activation, production mutation |

## 2. Functional test matrix

- Create workspace and content item; validate required fields and market/language profiles.
- Read/list content only within authorized workspace.
- Draft updates increment version and reject stale writes.
- Idempotency: same key+same payload returns same job; same key+different payload returns 409.
- Pipeline transitions follow the approved lifecycle; invalid transitions return 409.
- Job queue priority, bounded retry, dead-letter, timeline and cancellation semantics.
- Prompt version is pinned to each generated artifact.
- Provider selection is deterministic and mock-safe with no credentials.
- Production manifest validates aspect ratio, duration, scenes, required fields, asset rights, captions and language.
- Render submission/status/fetch/cancel conform to VRE contract; mock output explicitly marked MOCK.
- QA hard failures block approval.
- Approval requires separate permission and is bound to content package version.
- Publish plan is distinct from publish result; dry-run cannot mark content published.
- Analytics distinguish simulated/estimated/provider-reported/reconciled states.
- Export contains no secret values or private storage tokens.

## 3. Security tests

- Missing/invalid/expired JWT → 401.
- Authenticated role without permission → 403.
- Cross-workspace object access → 404/403 according to policy without leaking existence.
- Operator cannot approve/publish without explicit permissions.
- Viewer cannot mutate.
- Oversized/malformed JSON → 400/413.
- Rate limit exceeded → 429.
- SSRF/unsafe asset URL and unsafe webhook signature rejected.
- Secrets are not echoed in API response, error, audit, or logs.

## 4. Regression and CI

Run all existing CI suites, including PRD-001…012 and VRE suites when VRE is merged or tested as a dependency branch. New WP-CF suites must be additive. No existing tests should be edited to hide a regression.

## 5. CEO end-to-end test script

1. Sign in using a non-production AFFOS test account.
2. Open standalone Content Factory UI.
3. Create a workspace for one test channel and a US/English long-form content profile.
4. Create an idea and add research notes with source provenance.
5. Generate or import a script using mock provider mode; verify prompt/provider provenance.
6. Create a production manifest and validate it.
7. Submit a mock render; verify job lifecycle and explicit MOCK labeling.
8. Run quality gates; deliberately fail one hard gate and confirm approval is blocked.
9. Correct the issue, rerun QA, and request CEO approval.
10. Verify approval audit trail and that publishing remains disabled/dry-run.
11. Inspect job timeline, cost estimates, analytics provenance, and export.
12. Confirm no paid API call, actual YouTube upload, or production mutation occurred.

## 6. Release readiness

CEO acceptance is not a production release. After acceptance, a separate release checklist must cover staging, migration approval, secrets provisioning, live provider verification, cost/budget approval, rollback rehearsal, production deployment approval, and post-release monitoring.

## 7. Evidence record template

| Evidence | Result | Link/commit | Reviewer |
|---|---|---|---|
| Architecture | PENDING | | |
| Regression CI | PENDING | | |
| Security | PENDING | | |
| Production safety | PENDING | | |
| CEO E2E | PENDING | | |
| CEO acceptance | PENDING | | |
