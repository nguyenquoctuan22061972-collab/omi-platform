# AIG-P2 — Provider Protocols, Capability Matrix & Security Notes

Scope: AIG-P2 (BUILD, NON-PRODUCTION). Implements provider adapter code — request serialization, response
normalization, error mapping, auth-header construction from configuration — all exercised **offline via a
mock transport**. The Gateway performs **no network I/O** and imports **no HTTP client**; a real transport
is operator-injected in a later, separately-authorized step. **No Production activation is authorized.**

## 1. Dialects

| Dialect | Providers | Endpoint (default) | Auth header |
|---|---|---|---|
| `chat_completions` (OpenAI Chat Completions) | OpenAI, DeepSeek, Alibaba DashScope (intl compatible-mode), Google Gemini (AI-Studio key, OpenAI-compatible endpoint) | `/chat/completions` | `Authorization: Bearer <key>` |
| `anthropic` (native Messages API) | Anthropic / Claude | `/v1/messages` | `x-api-key: <key>` + `anthropic-version: 2026-10-21` |

Default base URLs (documented endpoints, access 2026-12-15; each overridable via `<PROVIDER>_BASE_URL` for a
local mock/proxy):
`api.openai.com/v1` · `api.deepseek.com/v1` · `dashscope-intl.aliyuncs.com/compatible-mode/v1` ·
`generativelanguage.googleapis.com/v1beta/openai` · `api.anthropic.com`.

## 2. Protocol differences handled

- **System prompt**: chat dialect keeps `system` messages inline; Anthropic splits them into a top-level
  `system` field, conversation messages only in `messages`.
- **Max tokens**: Anthropic **requires** `max_tokens` — a request without `max_output_tokens` is refused
  with a distinguishable `ConfigError` (no silent default). Chat dialect treats it as optional.
- **Stop sequences**: chat `stop` vs Anthropic `stop_sequences`.
- **Tools**: chat `{"type":"function","function":{name,description,parameters}}` vs Anthropic
  `{name,description,input_schema}`.
- **Usage fields**: chat `prompt_tokens`/`completion_tokens`/`total_tokens` (+ `prompt_tokens_details.
  cached_tokens`) vs Anthropic `input_tokens`/`output_tokens` (+ `cache_read_input_tokens`), both normalized
  to the contract's `{input_tokens, output_tokens, total_tokens, cached_input_tokens}`.
- **Model**: request-level (`AIRequest.model`, mandatory). `*_MODEL` env vars are optional defaults only
  (P1.2 decision); availability/config depend on credentials alone.

## 3. Capability matrix (AIG-P2 — mock-verified, NOT live-verified)

| Capability | openai | anthropic | google_gemini | deepseek | dashscope | Notes |
|---|---|---|---|---|---|---|
| Chat request/response | ✅ | ✅ | ✅ (AI-Studio) | ✅ | ✅ | normalized to AIResponse |
| Tool calling (shape) | ✅ | ✅ | ✅ | ✅ | ✅ | serialized + parsed; not live-verified |
| Usage normalization | ✅ | ✅ | ✅ | ✅ | ✅ | cost left unpriced (meter/P4) |
| Error mapping | ✅ | ✅ | ✅ | ✅ | ✅ | by HTTP status + provider message |
| Streaming | ❌ | ❌ | ❌ | ❌ | ❌ | **refused** (`ConfigError`), not simulated |
| Multimodal (non-text) | ❌ | ❌ | ❌ | ❌ | ❌ | **refused**, text-only in P2 |
| Reasoning params | ❌ | ❌ | ❌ | ❌ | ❌ | not modeled in P2 |

Legend: ✅ implemented & mock-tested · ❌ not implemented (reported honestly, never silently simulated).

## 4. Unresolved capabilities / known gaps (honest)

- **Gemini Vertex ADC path**: availability/`is_configured` is satisfied by the Vertex ADC trio
  (`GCP_PROJECT`+`GCP_LOCATION`+`VERTEX_MODEL`) per D3, but AIG-P2 **cannot mint an ADC access token**
  (no `google-auth`, no network). `execute()` on a Vertex-only config raises a documented `ConfigError`
  **before any transport call**. Use the AI-Studio `GEMINI_API_KEY` path, or supply an operator access-token
  transport. Native Gemini `generateContent` is not implemented (OpenAI-compatible endpoint only in P2).
- **No live verification**: every capability above is validated by mock transports only. Real endpoint
  behavior, rate limits, streaming and multimodal remain `UNKNOWN` until a live, separately-authorized phase.
- **No pricing**: responses carry `cost.source = PROVIDER_REPORTED` with `estimated_usd`/`actual_usd = None`.
  USD pricing tables are AIUsageMeter/P4 scope.

## 5. Failure-mode mapping

| Condition | Typed error | retryable |
|---|---|---|
| 401 / 403 | `AuthError` | no |
| 429 | `RateLimitError` | yes (backoff) |
| 408 / transport `TimeoutError` | `TimeoutError_` | yes (bounded) |
| 5xx | `TransientError` | yes (backoff) |
| other 4xx | `ValidationError` | no |
| malformed / missing status / bad body | `ValidationError` | no |
| transport returned after cancel requested | `TransportCancellationError` | no |
| unsupported feature / missing credential / Vertex gap | `ConfigError` | no |
| no transport injected | `ProviderDisabledError` | no |

## 6. Security notes

- **No real credentials, no network, no spend** anywhere in P2 or its tests. Keys in tests are fake
  (`sk-test`, `k`, …).
- Credentials appear **only** in the headers handed to the operator transport. The Gateway **never logs**.
  `serialization.redact_headers()` masks `Authorization` / `x-api-key` / `api-key` for any caller-side
  diagnostics.
- Error messages carry only: provider id, HTTP status, and a secret-free provider message (truncated).
  They never echo request headers, body, credentials, or (for generic transport failures) the underlying
  exception message — only its class name.
- `execute()` stays inert without a cancellable transport (`ProviderDisabledError` / `ConfigError`).

## 7. Scope / governance

AIG-P2 BUILD only. No AIRouter / CostGuard / Kalodata / registry built-in changes. No Production, VPS,
Docker, Nginx, DB migration, merge or deploy. AIG-P3–P7 and Production activation require separate CEO
authorization.
