# AFFOS-VRE-001 — Cost Model

**Current spend = USD 0.** No paid plan, API call, subscription, or live render has occurred. All figures
below are a MODEL to be finalized from CURRENT official pricing before any paid call (Stage D gate).

## Per-video formula
```
cost_per_video = render_credits × provider_unit_price
               + ai_tts_cost + ai_image_cost + ai_video_gen_cost   (via libs/ai_router, if used)
               + storage_cost
               + retries × retry_factor × provider_unit_price
```
- `provider_unit_price` is **operator-supplied** (`VRE_COST_PER_RENDER_USD`) from provider pricing
  evidence — never hardcoded. With it unset, a paid render is refused.
- The reservation meter (`vre/metering.py`) reserves the estimate BEFORE the call and writes append-only
  `cost.call`/`cost.confirm` rows to the existing `audit_logs` (via `cost_ledger`), so actual estimated
  spend is auditable per render and per provider.

## Monthly projection (30 videos/month)
`monthly ≈ 30 × cost_per_video`. Must fit the documented YT-AOS envelope **USD 60–70/month** for the
broader AI video pipeline, or return for approval. The budget guard (`VRE_BUDGET_USD`) hard-stops any
paid render that would exceed the approved ceiling.

## Provider comparison (to be completed at finalization — Stage D)
| Provider | Unit basis | Per-render (official pricing) | 30/mo | Notes |
|---|---|---|---|---|
| Creatomate (first) | render credits / sec | **TBD from official pricing** | TBD | first adapter implemented |
| JSON2Video | render minutes/credits | TBD | TBD | contract + conformance stub only |
| Shotstack | render minutes | TBD | TBD | contract + conformance stub only |

The comparison is filled from each provider's CURRENT official pricing page and measured POC workloads
(≤3 sample renders) — not from assumptions. A second provider is implemented live ONLY if justified by
that measured cost/performance and separately approved.

## Cost gate
No paid plan / API call / subscription / live render without separate approval. The POC (Stage D) records
actual cost, render time, subtitle accuracy, output quality and failures for ≤3 renders before any
batch/monthly projection is treated as real.
