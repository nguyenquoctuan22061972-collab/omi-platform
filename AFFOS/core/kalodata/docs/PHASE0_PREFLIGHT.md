# AFF-KD-001 — PHASE 0 Repository Preflight Report

Mode: IMPLEMENTATION (Build authorized) · Production NOT authorized · Cost USD 0
Authority: CEO Quốc Tuấn → CTO ChatGPT → Builder Claude
Repository: nguyenquoctuan22061972-collab/omi-platform

## 1. Repository state (verified, not assumed)

| Item | Evidence |
|------|----------|
| Branch at preflight | `main` |
| HEAD commit | `6f0ebdc` (feat(affos): real provider-runner framework, PR #10) |
| Working tree | clean (no uncommitted changes) |
| Build baseline | current `main @ 6f0ebdc` — AFF-KD-001 names no baseline branch, so trunk is used; a new additive feature branch `aff-kd-001-kalodata-module` is cut from it. No baseline change. |

## 2. Baseline test results (recorded BEFORE any change)

`python3 -m unittest discover -s AFFOS/tests -p 'test_*.py'`
→ **Ran 227 tests — FAILED (errors=3)**.

The 3 errors are **pre-existing** and unrelated to KD:
`ImportError: cannot import name 'ContentPipeline' from 'pipeline'` in
`test_pilot_metering.py` and `test_provider_runner.py` (a third collection error from the same import).
They exist on clean `main @ 6f0ebdc`.

**Regression bar for AFF-KD-001: introduce ZERO new failures.** The 3 pre-existing errors are
NOT in scope to fix (unrelated modules; fixing them would be a non-additive change to code this
work package does not own).

## 3. Existing architecture patterns to reuse (no fork, no rewrite)

| AFF-KD-001 requirement | Existing seam reused (read-only) | Evidence |
|---|---|---|
| Provider adapter | `libs/integrations/base.Adapter` — env-only, dry-run, no network | base.py |
| Adapter registry | `libs/integrations/registry.ADAPTERS` (name→class) | registry.py |
| Provider runner / metering gate | `AFFOS/runtime/provider_runner` — `ProvidersDisabled`, `live` switch, `CREDENTIAL_ENV` gating | provider_runner.py |
| Cost metering | `AFFOS/runtime/cost_ledger` — append-only `cost.call`/`cost.confirm`, estimated vs billed, no new table | cost_ledger.py |
| Data provenance / classification | `AFFOS/core/provenance` — `DATA_STATES`, `is_real`, `revenue_label`, `PRODUCTION_SOURCES` | provenance.py |
| DB access (tests) | `AFFOS/core/data_access.Repo` — SQLite TEST/DRY_RUN/SEEDED only | data_access.py |
| Structure/manifest validator | `AFFOS/tests/test_structure.py` + `affos.manifest.json` | test_structure.py |

**Additive-compliance:** `core/kalodata` is NOT in `test_structure.REQUIRED` and is NOT added to
`affos.manifest.json` modules → new paths comply WITHOUT manifest edits (same precedent as the
WP-D05-01 `core/kpi` module).

## 4. GATING CONSTRAINT — live Kalodata API contract is NOT verifiable here

The directive forbids inventing endpoints/fields/capabilities and requires verification against
official documentation. From this environment that is **not possible**:

| Probe | Result |
|---|---|
| `https://openapi.kalodata.com` | `000` (blocked / not on network allowlist) |
| `https://api.kalodata.com` | `000` |
| `https://www.kalodata.com/open-api` | `403` (proxy refused) |
| Kalodata connector / MCP | none present |
| `KALODATA_*` credentials | none present |

Therefore the exact Kalodata wire contract (endpoint paths, request params, response field names,
pagination scheme, rate-limit headers, auth mechanics) **cannot be confirmed** and **will not be
fabricated**.

### Resolution (keeps this a BUILD, not a STOP) — directive-sanctioned
- Acceptance criterion permits a domain "explicitly documented as blocked by provider limitations".
- PHASE 2 mandates a "Mock provider for tests"; all external API tests use mocks absent authorized
  credentials + approved budget.

So the module is built additively around a **provider-contract seam**:
1. A deterministic **MockKalodataProvider** (offline) satisfies every functional domain against our
   OWN normalized contracts → fully testable, zero cost.
2. The **live HTTP binding** is isolated behind the existing `ProvidersDisabled` feature-flag
   pattern, **inert and disabled by default**. The Kalodata endpoint/field map is an
   **operator-supplied, documentation-sourced `EndpointSpec`** (empty/UNVERIFIED by default); the
   live client refuses to run until an operator provides a verified spec + credential + budget.
   Nothing about Kalodata's real API is invented in committed code.

## 5. Build plan (phases → deliverables)

| Phase | Scope | Status |
|---|---|---|
| 0 | Preflight + plan (this doc) | DONE |
| 1 | Contracts & data foundation (contracts, config, errors, provenance-classification, normalize, metering, ratelimit) | in progress |
| 2 | Adapter: mock provider + inert live-client machinery (endpoint-spec-driven) | planned |
| 3 | Intelligence layer (scoring over normalized shapes) + CEO report | planned |
| 4 | AFFOS integration seam (additive, feature-flagged OFF by default) | planned |
| 5 | Data governance (classification labels, provenance metadata, retention notes) | folded into 1+2 |
| 6 | Tests (mock-only) + regression report | planned |

## 6. Boundaries honored
Additive-only · no destructive migrations · no breaking changes · no hardcoded secrets ·
no fabricated API capabilities · no external API consumption · no paid commitments · feature-flag
OFF by default · STOP at any paid/credentialed/doc-verification boundary.

Market target (carried into config defaults): Country VN · market `VN` · language `vi-VN` · currency `VND`.
