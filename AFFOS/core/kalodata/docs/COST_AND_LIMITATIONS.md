# AFF-KD-001 — Cost & API Usage Report (#8) + Known Limitations (#9)

## Cost and API usage (Deliverable #8)
| Item | Value |
|---|---|
| Real external API calls made during build | **0** |
| Kalodata credits/subscription purchased | **0** |
| Paid infrastructure created | **0** |
| Build cost incurred | **USD 0** |
| All tests use | the **offline mock provider** (deterministic, no network) |
| Metering path | `runtime.cost_ledger` `cost.call` rows, `provider="kalodata"`, `estimated_usd=0.0` on mock |
| Budget guard | `metering.KalodataMeter` refuses any paid call without an approved ceiling, and hard-stops at the ceiling |
| Live-path enforcement (R1) | the live client estimates `KALODATA_COST_PER_REQUEST_USD` **before** the call, refuses unpriced/unfunded/over-budget calls, and records LIVE usage after success (never hardcodes a price) |

Live usage (when an operator enables it) is governed by `KALODATA_BUDGET_USD`; the client cannot spend
beyond it, and cannot call at all without flags + credential + verified endpoint spec + injected transport.

## Known limitations (Deliverable #9)
1. **Live wire-contract UNVERIFIED (provider-documentation limitation).** Official Kalodata Open API
   docs are unreachable from the build environment, so endpoint paths/response fields are operator-
   supplied config, not committed. Until an operator fills a verified `EndpointSpec`, only the mock
   provider runs. This is the one domain "explicitly documented as blocked by provider limitations"
   per the acceptance criteria.
2. **No live credentials / no approved live-test budget** in this environment ⇒ no live integration
   test was executed; live-path tests exercise the machinery via a fake operator transport only.
3. **Synthetic mock values** are illustrative, not market-accurate; they validate OUR contracts and
   scoring math, not real-world magnitudes.
4. **Default auth scheme** is assumed `Bearer`; a different documented scheme is handled by the
   operator's transport, not by committed code.
5. **Momentum scoring** requires caller-supplied period history; without it, momentum contributes 0
   (honest, not fabricated).
6. **3 pre-existing suite errors** (`ContentPipeline` import in `test_pilot_metering` /
   `test_provider_runner` / `test_baseline_runner`) exist on `main` and are out of scope; AFF-KD-001
   adds 0 new failures.

## Blocked prerequisites that require separate authorization (STOP-at-boundary)
- Official Kalodata documentation access (network allowlist, or operator-provided docs).
- A Kalodata credential + an approved live-call budget.
- CEO/CTO sign-off before any flag is set in a real environment.
