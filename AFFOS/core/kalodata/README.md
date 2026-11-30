# AFFOS Kalodata Intelligence Module (AFF-KD-001)

Additive, feature-flagged, dry-run-safe commerce-intelligence module for the **Vietnam** market
(`VN` / `vi-VN` / `VND`). Connects to the Kalodata Open API for product / shop / creator / video /
livestream / category ranking, and derives market & opportunity intelligence.

## Status
- **Build authorized · Production NOT authorized · Cost USD 0.**
- **Disabled by default.** Nothing calls the live API until an operator sets the feature flags,
  supplies a verified endpoint spec (from official docs), a credential, and an approved budget.

## Governance invariants
- **Additive only** — reuses, never forks: `libs.integrations.base.Adapter`,
  `runtime.provider_runner` (`ProvidersDisabled`), `runtime.cost_ledger`, `core.provenance`.
- **No fabricated API** — the live Kalodata wire-contract is an operator-supplied `EndpointSpec`
  (empty/UNVERIFIED by default). Official docs are not reachable from the build environment, so the
  real endpoint/field map is NOT hardcoded. See `docs/PHASE0_PREFLIGHT.md` §4 and `docs/API_CONTRACT.md`.
- **Estimates are not revenue** — Kalodata GMV/Sales/Commission are third-party ESTIMATES. They are
  stamped on a non-real `data_state` (`SEEDED`) with source `kalodata` (not a production source), so
  `core.provenance.is_real()` is always False for them. `VERIFIED_ACTUAL_*` labels are reserved for
  the AFFOS revenue plane and are never emitted here.

## Layout
| File | Phase | Purpose |
|------|-------|---------|
| `contracts.py` | 1/5 | capabilities, data-classification labels, provider protocol |
| `config.py` | 1 | env-only config, feature flags OFF by default, operator `EndpointSpec` |
| `errors.py` | 1 | error taxonomy + HTTP-status classification |
| `provenance.py` | 1/5 | Kalodata classification composing with `core.provenance` |
| `normalize.py` | 1 | raw rows → AFFOS-owned normalized + stamped records |
| `metering.py` | 1 | cost metering over `runtime.cost_ledger` + budget guard |
| `ratelimit.py` | 1 | token bucket + bounded retry/backoff (injectable clock/sleeper) |
| `mock_provider.py` | 2 | deterministic offline provider (tests) |
| `client.py` / `adapter.py` | 2 | inert live-client machinery + `ProvidersDisabled` guard |
| `intelligence.py` / `report.py` | 3 | scoring + CEO report over normalized shapes |
| `integration.py` | 4 | additive AFFOS seam, feature-flagged OFF |

## Enabling live calls (operator, out of this work package's authority)
1. Obtain the official Kalodata Open API docs; fill an `EndpointSpec` per capability.
2. Provide credential via env `KALODATA_API_KEY` (name only; value in the secret store).
3. Set `KALODATA_ENABLED=1`, `KALODATA_LIVE=1`, `KALODATA_BASE_URL=…`, `KALODATA_BUDGET_USD=…`.
4. Until all gates pass, the live client refuses every call (`ProviderDisabledError`/`ConfigError`).
