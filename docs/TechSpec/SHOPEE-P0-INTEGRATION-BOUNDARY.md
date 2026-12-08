# Shopee P0 — integration boundary

## Status
- Work branch: `shopee-p0`, based on `main@6f0ebdc`.
- Scope: offline report normalization and testable boundary only.
- No Shopee endpoint, signature, API request schema, credential, or LIVE operation is implemented.
- No production revenue is recognized by this module.

## Reuse
- `libs/affiliate/registry.py`: existing Shopee network registration and UTM/deep-link abstraction.
- Existing AFFOS tables: `tracking_links`, `click_events`, `conversion_events`, `commissions`.
- Existing money status and provenance gates remain unchanged.

## Implemented
`ShopeeAffiliateReportMapper` in `libs/affiliate/shopee.py`:
- Requires explicit `field_map` from the official API/report contract for the connected Shopee account.
- Normalizes a report row to a provider-neutral record.
- Validates required identifiers, status vocabulary, decimal commission, and ISO-style 3-letter currency.
- Produces a stable SHA-256 idempotency key from the provider report record ID.
- Marks imported data as `LIVE`, `is_verified=0`, `revenue_eligible=False`.
- Performs no network requests and does not infer attribution when click_ref is absent.

## Required before live adapter
1. Obtain the official Affiliate API documentation and access scope enabled for this Shopee account/market.
2. Verify official authentication/signature method, endpoint, request/response schema, pagination, rate limits, and report status semantics.
3. Supply an explicit field map and tests using sanitized account-export samples.
4. Design provider request client with injected transport, timeout/retry policy, pagination, and idempotent ingestion.
5. Map provider click/sub-ID to AFFOS tracking link and click reference without fabricating attribution.
6. Keep imported rows unverified until the approved provenance process validates the source and record chain. Do not add Shopee to production recognized-revenue sources without a separately reviewed provenance decision.

## Guardrails
- No paid traffic; advertising budget remains zero.
- No secrets in Git, prompts, or chat. Configure secrets only in the VPS secret store.
- No schema changes, runtime route changes, production writes, or LIVE switch in this phase.
- Existing Revenue Intelligence, Economics Engine, and approved KPI provenance rules are untouched.

## Tests
Run from repository root:
```bash
python -m unittest libs.affiliate.tests.test_affiliate libs.affiliate.tests.test_shopee -v
```
The current CI workflow runs unittest discovery under `libs/affiliate` on pull requests targeting `main`.
