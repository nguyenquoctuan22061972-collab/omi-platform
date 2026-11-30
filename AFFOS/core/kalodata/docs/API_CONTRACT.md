# AFF-KD-001 — API Contract Documentation (Deliverable #3)

## Status of the provider contract
The **live Kalodata Open API wire-contract is NOT hardcoded** in this module. The official
documentation is **not reachable** from the build environment (see `PHASE0_PREFLIGHT.md` §4:
`openapi/api.kalodata.com → 000`, `/open-api → 403`, no connector, no credential). Per the AFF-KD-001
rule "do not invent API endpoints, response fields or capabilities; verify them against official
documentation", the real endpoints/fields are **left as operator-supplied, documentation-sourced
config** (`config.EndpointSpec`), empty/UNVERIFIED by default.

## What IS defined (AFFOS-owned, verifiable)
| Layer | Artifact | Meaning |
|---|---|---|
| Capabilities | `contracts.CAPABILITIES` | the 6 ranking domains + 2 detail calls this module can expose |
| Query | `contracts.Query` | our request shape (capability, market, period, category, entity_id, page, page_size, cursor, filters) |
| Response | `contracts.ProviderResponse` | our response envelope (rows + mandatory provenance metadata) |
| Normalized fields | `normalize.NORMALIZED_FIELDS` | AFFOS-owned per-capability field set; money fields suffixed `_estimated` |

## How an operator binds the real API (out of this WP's authority)
For each capability, the operator fills an `EndpointSpec` **from the official Kalodata docs**:
```
EndpointSpec(
  path="/<from docs>",          # e.g. the product-ranking endpoint path
  method="GET",
  field_map={ "<our field>": "<provider field>", ... },   # from the documented response schema
  rows_path="<dotted path to the row list in the response body>",
)
```
The live client (`client.LiveKalodataClient`) then:
1. refuses unless `config.require_live_ready(capability)` passes
   (`KALODATA_ENABLED=1` + `KALODATA_LIVE=1` + budget>0 + credential present + base_url + verified spec),
2. builds the request, injects `Authorization` from the credential **read by name at call time**,
3. applies the token-bucket rate limit + bounded retry/backoff,
4. classifies HTTP status (401/403→Auth, 429→RateLimit, 5xx→Transient, 4xx→Validation),
5. extracts rows via `rows_path`, returns a `ProviderResponse(is_mock=False)`.

The **actual HTTP call is an operator-injected `transport`**; with none, the client is inert.

### Cost & timeout enforcement (Revision R1)
- **Budget (KD-REV-02):** per-request cost comes from `KALODATA_COST_PER_REQUEST_USD` (operator-supplied
  pricing evidence — never hardcoded). The client refuses an unpriced, unfunded, or over-budget call
  **before** the network call, and records LIVE usage after success.
- **Timeout (KD-REV-03):** `RateLimitConfig.timeout_seconds` is carried on the `RequestDescriptor`
  (reaches the transport boundary) and enforced by an outer watchdog so a hung request terminates within
  the limit; retries stay bounded by `max_retries`.

## Authentication
- Credential env **name** only: `KALODATA_API_KEY` (value in the secret store; never committed/logged).
- Default scheme assumed by the client: `Authorization: Bearer <key>`. If the official docs specify a
  different header/scheme, the operator's `transport` adapts it — no committed code change needed.

## Verification checklist before any live use
- [ ] Official Kalodata Open API docs obtained; endpoint paths + response schema recorded.
- [ ] `EndpointSpec` filled per capability and reviewed.
- [ ] Credential provisioned; budget approved; flags set.
- [ ] A separately approved test budget exists before any live integration test runs.
