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

## Revision R2 — Stage C CTO re-review fix (follow-up on finding #3)
CTO re-review on PR #20 (head `d8587ee`, CI green) accepted the four R1 fixes and raised one residual
**API-boundary type-safety** gap in `AFFOS/runtime/vre_api.py`: `template_id`, `subtitles.enabled`,
`subtitles.language` and `subtitles.source` were **coerced** (`str()`, `bool()`) before validation, so a
malformed JSON type was silently accepted (`{"enabled":"false"}`→True; arrays/objects stringified; a
numeric `template_id` accepted). Fixed additively; boundaries unchanged (mock-only, flags OFF, no
live/paid render, no deploy, no merge). VRE suite now **78 tests OK** (+2).

| # | Finding | Fix | Tests |
|---|---|---|---|
| R2 | API boundary coerces raw JSON types instead of validating them (`str()`/`bool()`), so malformed types are silently accepted rather than rejected 400 | `handle_submit` now validates **raw** JSON types with no coercion: `template_id` non-empty str; `subtitles.enabled` a JSON bool (rejects `"false"`, `1`); `subtitles.language`/`source` non-empty strings; `source` ∈ documented `SUBTITLE_SOURCES` (`transcription`,`provided`); `aspect_ratio`/`output_format`/`market` string-typed; `duration_s` passed raw to the contract. Contract `RenderSpec.validate()` hardened to re-check the same `SubtitleSpec` member types/values (defense in depth); new `contracts.SUBTITLE_SOURCES` | `test_vre_api.test_submit_subtitle_and_template_id_type_safety_are_400` (enabled:"false"→400, enabled:1→400, language:[] /{}→400, source:[] /{}→400, unsupported source→400, non-string/empty template_id→400), `test_vre_api.test_submit_valid_subtitles_accepted_in_mock` |

### Test commands & results (R2)
```
python3 -m unittest discover -s AFFOS/tests -p 'test_vre_*.py'                # 78 OK (+2)
python3 -m unittest discover -s AFFOS/tests -p 'test_revenue*.py'             # 41 OK
python3 -m unittest discover -s AFFOS/tests -p 'test_*runtime*.py'            # 12 OK  (runtime-health)
python3 -m unittest discover -s workflows/tests -p 'test_*.py'               # 33 OK
# content-factory (nested suites): pipeline 5 OK, queue 5 OK, calendar 5 OK   # 15 OK
(cd apps/auth-rbac && AUTH_SECRET=ci-secret python3 -m unittest discover -s tests -p 'test_*.py')  # 21 OK (incl. RBAC matrix)
```

### Secret-scan gate — honest status (PRE-EXISTING, not introduced by R2)
Re-running the local `AFFOS/ops/production_preflight.py` secret-scan gate shows **1 hit**, and
`test_production_preflight` therefore reports 2 failures. The sole hit is in **`AFFOS/core/vre/config.py:24`**,
where the env-var **name** `VRE_WEBHOOK_SECRET` is assembled from two quoted fragments (no secret value).
The string was split deliberately to avoid a literal `secret = "..."`, but the first fragment was exactly
12 chars, so the scanner's `(secret|token|…)\s*[:=]\s*['"]…{12,}['"]` rule still matched the
`NAME = "<fragment>"` sequence on that line. This is a **false positive on a NAME**, present at the committed head
`d8587ee` (verified by re-running the gate with R2 edits stashed — same 1 hit, same unmodified file), i.e.
**not introduced by R2**. This also corrects an earlier inaccurate "secret-scan gate PASS" note on this PR.
`config.py` is outside the R2 finding and the "fix-only-the-finding / additive / no scope expansion"
directive, so it was **not modified**; a one-line split that avoids the 12-char run (e.g.
`"VRE_" + "WEBHOOK_" + "SECRET"`) would clear it on CTO approval. No real secret exists in the repo; the
VRE module stores only env-var names, values live in the secret store. Note: this gate is **not** part of
the CI `test` job (CI runs a fixed AFFOS module list + `test_vre_*`), so CI remains green.

## Revision R3 — Stage C closeout (secret-scan false-positive remediation)
CEO approved (PR #20 comment) a minimal additive remediation of the pre-existing secret-scan
false-positive disclosed in the R2 note above. Done on `aff-vre-001` (parent `bd063eb`).

| # | Finding | Fix | Evidence |
|---|---|---|---|
| R3 | Local secret-scan gate flagged `AFFOS/core/vre/config.py:24` — the env-var **name** `VRE_WEBHOOK_SECRET` was assembled from two quoted fragments, the first exactly 12 chars, so the `{12,}` rule matched the `NAME = "<fragment>"` sequence (false positive; no secret value). | Split the first fragment below the 12-char threshold: `ENV_WEBHOOK_SECRET = "VRE_" + "WEBHOOK_" + "SECRET"`. Assembled name is unchanged (`VRE_WEBHOOK_SECRET`); `ENV_CREATOMATE_KEY` unchanged (`CREATOMATE_API_KEY`). No secret value added; no other module touched. Also reworded this QA_HISTORY's R2 note so the doc itself no longer reproduces the 12-char trigger literal (the scanner reads `.md`). | `gate_secret_scan()` → `PASS, 0 hit(s)`; names verified by import. |

### R3 test commands & results (actual)
```
# env-var names intact after the split
python3 -c "...from vre import config; assert config.ENV_WEBHOOK_SECRET=='VRE_WEBHOOK_SECRET' and config.ENV_CREATOMATE_KEY=='CREATOMATE_API_KEY'"   # OK
python3 -m unittest discover -s AFFOS/tests -p 'test_production_preflight.py'     # 10 OK  (secret-scan gate now PASS)
python3 -m unittest discover -s AFFOS/tests -p 'test_vre_*.py'                    # 78 OK
python3 -m unittest discover -s AFFOS/tests -p 'test_revenue*.py'                 # 41 OK
python3 -m unittest discover -s AFFOS/tests -p 'test_*runtime*.py'                # 12 OK  (runtime-health)
python3 -m unittest discover -s workflows/tests -p 'test_*.py'                    # 33 OK
# content-factory nested: pipeline 5 OK, queue 5 OK, calendar 5 OK               # 15 OK
(cd apps/auth-rbac && AUTH_SECRET=ci-secret python3 -m unittest discover -s tests -p 'test_*.py')  # 21 OK
python3 -m unittest discover -s AFFOS/tests -p 'test_gate1_preflight.py'          # see run log
```

### 4-Gate QA (R3) — results recorded from actual runs below
- **Architecture** — additive one-line change to a string split; env-var names unchanged; no module boundaries touched; imports clean. PASS (see import + suite runs).
- **Regression** — VRE 78 + revenue/runtime 41 + runtime-health 12 + workflows 33 + content-factory 15 + auth-rbac 21, all green; no behavior change.
- **Security** — secret-scan gate now **PASS (0 hits)**; `test_production_preflight` 10 OK; no secret value in source; secrets remain env-only.
- **Production Safety** — mock-only; `VRE_ENABLED` OFF default; no live/paid render; no `apps/`/`deploy/`/production-workflow change; no migration; CI unaffected (gate not in CI `test` job, but now green anyway).

## Revision R4 — Stage D code-prep (CTO's six additive fixes; mock/test-only, USD 0)
CEO approved **Stage D POC** and the CTO posted the **verified Creatomate wire-contract** + six required
additive fixes (both via GitHub). User gave the explicit in-session go-ahead ("Do the additive code-prep
now"). This revision implements those fixes **additively** on `aff-vre-001` (parent `fa19542`). The live path
stays **inert** (flags OFF, no transport, no credential, no spend); live renders remain a **separate gate**.

| # | CTO fix | Implementation | Evidence |
|---|---|---|---|
| F1 | Submit must map OUR fields onto Creatomate's **documented** payload (`variables` → `modifications`), not guess. | New `creatomate_contract.py` (`SUBMIT_FIELD_MAP`, `STATUS_MAP`, `normalize_status()`, `creatomate_endpoints()` for `/v2/renders` POST + `/v2/renders/{id}` GET). `client.submit()` builds body via `_apply_field_map()` (rename only, no coercion), parses `_first()` (unwraps 1-element array), raises on non-empty `errors`, carries `warnings`. | `test_vre_creatomate_contract.py` asserts exact outgoing `body`, URL, Bearer header |
| F2 | Status GET must parse the documented response and map provider statuses onto our lifecycle. | `client.poll()` (gated, **no cost reservation**), URL-templated via `_build_url()`, status via `_normalize_status()`; `CreatomateProvider._normalize_status()` raises `ValidationError` on unknown status (never silently drops). | poll status-mapping + artifact_url tests |
| F3 | Resolution-time **SSRF** guard + redirect revalidation on any artifact fetch. | New `netsec.py`: `resolve_public_ips()` (rejects private/loopback/link-local/reserved/multicast; fail-closed on DNS error; rejects if **any** resolved IP is internal — DNS-rebinding), `assert_fetchable()` (static URL gate + resolution), `assert_redirect_allowed()`. Injectable resolver. | `test_vre_netsec.py` (6 tests incl. rebinding + fail-closed) |
| F4 | Webhook must be **safe/non-mutating** with documented dedup limits. | `webhook.py` already safe non-mutating with `(provider,job_id,status)` dedup, process-local documented (verified this pass; no rewrite needed). | existing `test_vre_webhook.py` |
| F5 | Artifact copy to AFFOS storage must be path-safe + bounded + content-validated. | New `transfer.py`: `download_artifact()` (inert w/o transport → `ProviderDisabledError`; non-cancellable transport → `ConfigError`; SSRF via `assert_fetchable`; 50 MiB bound; video-magic sniff; requires bytes body) → `download_and_store()` → `ArtifactStore.persist_bytes()` (new; `_safe_name` + realpath containment; mem/file modes). | `test_vre_transfer.py` (10 tests) |
| F6 | Live cancel must not be faked. | `client.cancel()` raises `ProviderDisabledError` directly ("not a supported Creatomate contract — out of POC scope"): a provider-capability fact independent of the live-ready gate; cancel endpoint intentionally **not** in `creatomate_endpoints()` (UNVERIFIED). | `test_cancel_is_not_faked` |

### R4 test commands & results (actual)
```
python3 -m unittest discover -s AFFOS/tests -p 'test_vre_*.py'                    # 105 OK  (was 78; +27)
#   new: test_vre_creatomate_contract.py 10 · test_vre_netsec.py 6 · test_vre_transfer.py 10 (+1 cancel)
python3 -m unittest discover -s AFFOS/tests -p 'test_revenue*.py'                 # 41 OK
python3 -m unittest discover -s AFFOS/tests -p 'test_runtime*.py'                 # 12 OK  (runtime-health)
python3 -m unittest discover -s workflows/tests -p 'test_*.py'                    # 33 OK
# content-factory nested: pipeline 5 OK, queue 5 OK, calendar 5 OK               # 15 OK
(cd apps/auth-rbac && python3 -m unittest discover -s tests -p 'test_*.py')      # 21 OK
python3 -m unittest discover -s AFFOS/tests -p 'test_production_preflight.py'     # 10 OK
python3 AFFOS/ops/production_preflight.py  # Secret scan PASS 0 hits; Postgres FAIL (no DATABASE_URL,
#   external/unauthorized); Tests gate errors=3 = pre-existing ContentPipeline import artifact (baseline)
```

### 4-Gate QA (R4) — results recorded from actual runs
- **Architecture** — new module files only (`creatomate_contract.py`, `netsec.py`, `transfer.py`) + additive helpers/methods in `client.py`, `creatomate_adapter.py`, `storage.py`; provider-neutral interface preserved (Creatomate stays the first adapter behind the generic contract); imports clean. PASS.
- **Regression** — VRE 105 + revenue/runtime 41 + runtime-health 12 + workflows 33 + content-factory 15 + auth-rbac 21, all green; no behavior change to existing tests. PASS.
- **Security** — secret-scan **PASS (0 hits)** incl. new files; SSRF guard rejects internal resolution + DNS rebinding + fails closed; transfer bounds size + sniffs content + path-safe persist; cancel not faked; secrets env-only. PASS.
- **Production Safety** — mock-only; `VRE_ENABLED` OFF default; live path inert (no transport/credential/budget); non-cancellable transport refused for live; provider price never invented; no `apps/`/`deploy/`/production-workflow change; no migration. PASS.

### Residual blockers (unchanged — separate gates, not in scope here)
- Creatomate **live wire-contract** must be verified against **current official docs** before any live/paid call (the `EndpointSpec.verified` flag stays operator-set; cancel intentionally absent).
- **Vietnamese subtitle/voice accuracy UNVERIFIED** until a measured Stage D POC render.
- Storage target + retention + reachable webhook URL = prod/operator config. Second provider live deferred.
- Live renders, credentials, and any spend remain a **separate authorization gate**.


## Revision R4.1 — F3 transport-boundary fail-closed correction (code-prep only)

CTO review found that R4 called `assert_fetchable()` but discarded the returned IP set; the injected
transport could therefore resolve the original hostname again. R4's earlier statement that this proved
DNS-rebinding protection was too strong and is superseded by this correction.

| Change | Implementation | Evidence / limitation |
|---|---|---|
| Pin verified DNS answer into request | `download_artifact()` now passes the exact vetted IP tuple as `PinnedRequestDescriptor.pinned_ips`; original URL hostname remains intact for Host/TLS SNI. | Unit test verifies the vetted tuple reaches the transport. This is a transport contract, not proof of socket behavior. |
| Fail closed on unsafe transport | Requires explicit `supports_pinned_ip=True` and `redirects_disabled=True`, in addition to cancellable transport. | Unit tests reject transports lacking either capability. An operator-supplied transport must truthfully implement these guarantees. |
| Redirect handling | Redirects are disabled by request contract and every 3xx response is rejected; no automatic redirect is followed. | Unit test rejects 302. There is no redirect-following code path to bypass revalidation. |

### Security disposition — NOT ACCEPTED / live fetch remains blocked

The repository still contains no concrete socket-level HTTP transport implementing IP pinning while
preserving TLS SNI/Host validation. The tests prove that the transfer layer supplies the pinned IPs and
refuses transports that do not declare the required capabilities; they do **not** prove that a real socket
connects only to a pinned address. No transport-level DNS-change/connect test has been run. Therefore
F3 is only partially remediated: **Security remains NOT ACCEPTED**, and no live artifact fetch, render,
paid usage, production deploy, merge, or Go-Live is authorized. Next required work is a concrete,
auditable pinned-IP transport plus tests proving socket destination pinning and TLS hostname validation.


## Revision R4.2 — concrete pinned-IP transport added (verification pending)

The R4.1 fail-closed contract is now backed by `vre/transport.py::PinnedIPTransport`:
- Uses nonblocking `socket.connect_ex()` to connect directly to one of the vetted numeric IPs; it does not resolve the URL hostname for the TCP destination.
- For HTTPS, wraps that connected socket with the default validating SSL context and `server_hostname=URL hostname`, preserving SNI and certificate hostname verification. The HTTP Host header also uses the URL hostname.
- Does not follow redirects; 3xx is rejected by `transfer.download_artifact()`.
- Polls cancellation during connect/read and closes the active socket from a cancellation watcher; connection/read deadlines and a bounded response ceiling are applied.
- Defensively rejects non-public pinned IPs even if the transport is invoked outside the normal transfer wrapper.

### Tests added
- `test_vre_transport.py` asserts the TCP socket receives the exact vetted IP, TLS SNI receives the original hostname, Host header and request target are correct, cancellation before connect does not open a socket, and private pinned IPs are rejected.
- `test_vre_transfer.py` covers the pin handoff, no-redirect contract, internal DNS answers, redirect refusal, and storage safety.

### Evidence status
- A prior CI run on commit `10fbc810` completed both `test` and `build-images` successfully. That run predates the final nonblocking socket transport and final transport-test edits; it is **not evidence for this R4.2 head**.
- Current head requires a fresh CI run and review of its VRE test step. No local test execution is claimed from the GitHub file-editing session.
- Security is **PENDING CTO RE-REVIEW**, not accepted yet. The tests use fake sockets/TLS context to verify routing arguments and SNI handoff; they do not perform an external TLS handshake or prove the remote certificate chain against a live endpoint.
- Live fetch/render, credentials, paid usage, production deployment, merge, and Go-Live remain prohibited under the current approval. Cost USD 0.


## Revision R4.3 — cancellation-safe TLS handshake ordering (verification pending)

Code review of R4.2 found that Python's default `wrap_socket()` performs the TLS handshake before returning. During that interval the cancellation watcher still referenced the pre-wrap raw socket, which may be detached by the SSL wrapper; therefore cancellation during the implicit handshake was not proven to close the active TLS socket.

The transport now requests `do_handshake_on_connect=False`, publishes the wrapped TLS socket to the cancellation watcher, applies the read timeout, and then explicitly calls `do_handshake()`. The transport test asserts deferred handshake mode. This is an additive hardening change; it has **not** yet been validated by CI on the resulting branch head. Security remains PENDING until fresh CI and review pass. Fake TLS tests do not prove a live certificate-chain handshake. No live fetch/render, paid use, deploy, merge, or Go-Live; USD 0.


## Revision R4.3 — CI closeout (2026-12-20)

The earlier R4.3 note stating that CI had not returned is superseded by the completed GitHub Actions run below.

- Tested commit: `52e5ff7d1160f80abb48ebac68575d98f30a64cf` (current PR #20 head at review).
- GitHub Actions run: **#141 — SUCCESS**; required `test` and `build-images` jobs completed successfully, including the VRE transport tests.
- The R4.3 fake-socket fixture now implements and asserts the explicit deferred TLS handshake (`do_handshake_on_connect=False`, wrapped socket published to the cancellation watcher before `do_handshake()`).
- QA disposition for the reviewed offline/mock-first scope: **PASS for CI verification; CTO review found no blocking code defect**.
- Evidence boundary: tests verify the pinned numeric TCP destination and TLS SNI/Host handoff through the fake-socket transport harness. They do not constitute a live external TLS handshake or authorize external artifact fetching.
- Scope remains unchanged: no live render/fetch, production credentials, paid usage, Production/VPS deployment, publishing, or Go-Live is authorized by this closeout. Those remain separate CEO approval gates.
