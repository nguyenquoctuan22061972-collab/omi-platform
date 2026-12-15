# AIG-P3 — Provider Compatibility Verification Design

Scope: **AIG-P3 only** — compatibility verification *design* + an *offline/mock* test harness. **No real
API calls, no credentials, no spend, no Production.** Builds on the accepted AIG-P1 contracts and AIG-P2
adapters; changes nothing outside `libs/ai_gateway/`. AIG-P4–P7 (incl. any real-provider connection) each
require separate CEO authorization.

---

## 1. Official documentation source matrix

Research only (public documentation pages; **not** provider API calls). Access date **2026-12-15**.
Evidence tag `[I]` = official-documentation reference (not a repo fact).

| Provider | Dialect | Documented endpoint | Auth | Source URL(s) `[I]` |
|---|---|---|---|---|
| OpenAI | Chat Completions | `POST /chat/completions` (`api.openai.com/v1`) | `Authorization: Bearer` | developers.openai.com/api/reference → chat/completions/create |
| Anthropic / Claude | Messages (native) | `POST /v1/messages` (`api.anthropic.com`) | `x-api-key` + `anthropic-version` | platform.claude.com/docs/en/api/versioning · docs.anthropic.com/en/api/messages |
| Google Gemini | OpenAI-compatible | `POST /chat/completions` (`generativelanguage.googleapis.com/v1beta/openai/`) | `Authorization: Bearer` (AI-Studio key) | ai.google.dev/gemini-api/docs/openai |
| DeepSeek | Chat Completions | `POST /chat/completions` (`api.deepseek.com` / `/v1`) | `Authorization: Bearer` | api-docs.deepseek.com/api/create-chat-completion · /quick_start |
| Alibaba DashScope (intl) | OpenAI-compatible | **recommended:** `POST /compatible-mode/v1/chat/completions` (intl: `dashscope-intl.aliyuncs.com`; CN: `dashscope.aliyuncs.com`) | `Authorization: Bearer` (+ optional `X-DashScope-WorkSpace: <workspace-id>`) | alibabacloud.com/help/en/model-studio/compatibility-of-openai-with-dashscope |

Confirmed facts from the 2026-12-15 research that shape the design:
- **Anthropic** latest version header is **`2026-10-21`** (legacy `2023-06-01` still accepted). Matches
  `provider_spec.ANTHROPIC_VERSION`.
- **Gemini Vertex AI** variant supports **Google Cloud Auth only (no API key)** → confirms the AIG-P2
  honest gap (no ADC token minted in-Gateway).
- **DeepSeek** exposes both a bare base and an OpenAI-compat `/v1` base (we use `/v1`).
- **DashScope** (Alibaba Model Studio) `[I]`, access 2026-12-15:
  - **Endpoint config — recommended vs legacy.** The **recommended** integration is the OpenAI-compatible
    base `…/compatible-mode/v1` with path `/chat/completions`. A legacy **DashScope-native** HTTP API also
    exists (`/api/v1/services/aigc/text-generation/generation`, different request/response envelope) and the
    older SDK-style `/compatible-mode/v1` without the explicit `chat/completions` suffix; these remain
    available but are **not** what the Gateway targets. The Gateway uses the recommended compatible-mode
    path only (`provider_spec.dashscope.base_url` + `path`), so the DashScope adapter rides the shared
    chat-completions dialect — no native-envelope code.
  - **Workspace-ID.** Requests may carry an optional **`X-DashScope-WorkSpace: <workspace-id>`** header to
    bill/scope to a specific Model Studio workspace; absent, the account default workspace is used. This is
    a header-only concern (no body/endpoint change) and, when needed at live time, is injected by the
    operator transport or via `DASHSCOPE_BASE_URL`-adjacent config — **no Gateway code change required**.
    It is **not** exercised in P3 (offline/mock) and is tracked as a live-config item (§7).
  - **Region-bound credentials.** Keys are **region-bound**: an international key used against the CN host
    (or vice-versa) returns **HTTP 401 `invalid_api_key`**. The Gateway maps 401 → `AuthError` (verified);
    matching key↔region↔endpoint is a live-config responsibility, UNKNOWN until a sandbox phase.
- **OpenAI** now *recommends* the Responses API for new projects; Chat Completions remains fully
  documented and supported (tracked as an evolution risk, §7).

---

## 2. Provider compatibility matrix (offline, mock-verified)

Produced by the P3 harness (`tests/_harness.py`) and asserted by `tests/test_aig_p3_conformance.py`.
Every cell below was machine-checked against canned fixtures — **PASS = adapter code conforms to the mocked
contract**, NOT a live-provider guarantee.

**P3.1 (CTO finding #1):** fixtures are **provider-distinct** (own model id, documented endpoint, finish
marker, usage encoding, and native error envelope) and assertions are **provider-specific** — exact
url/method, exact auth scheme with wrong-dialect header absent, exact normalized usage, dialect-correct
system handling, and each provider's own error-body shape. A fixture reused across providers fails another
provider's endpoint/dialect/usage check (`test_aig_p3_conformance.py::TestFixturesAreProviderDistinct`).

| Dimension | openai | anthropic | google_gemini | deepseek | dashscope |
|---|---|---|---|---|---|
| Request serialization (url/method/body) | ✅ | ✅ | ✅ | ✅ | ✅ |
| Auth-header construction (+ redaction) | ✅ | ✅ | ✅ | ✅ | ✅ |
| Response normalization → AIResponse | ✅ | ✅ | ✅ | ✅ | ✅ |
| Usage parsing (normalized token fields) | ✅ | ✅ | ✅ | ✅ | ✅ |
| Error mapping (401/403/429/408/5xx/4xx) | ✅ | ✅ | ✅ | ✅ | ✅ |
| Timeout → `TimeoutError_` | ✅ | ✅ | ✅ | ✅ | ✅ |
| Cancellation → `TransportCancellationError` | ✅ | ✅ | ✅ | ✅ | ✅ |

### Unsupported / unresolved capabilities (reported, never simulated)
- **Streaming** — refused (`ConfigError`) for all five; not implemented in P2/P3.
- **Multimodal (non-text content)** — refused for all five.
- **Reasoning params** — not modeled.
- **Gemini Vertex ADC path** — `execute()` refuses with `ConfigError` before any transport call (no token
  minting without `google-auth`). AI-Studio key path is verified.
- **Live behavior** (true latency, rate limits, streaming, multimodal, model-ID validity, DashScope region
  binding) remains **UNKNOWN** until a sandbox/live phase is separately authorized.

---

## 3. Offline / mock test harness

- `tests/_harness.py` — mock transports (`CannedTransport`, `RaisingTransport`,
  `CancelThenReturnTransport`), per-provider `ProviderFixture`s, and `run_conformance(fixture)` returning a
  per-dimension PASS/FAIL report + `format_matrix()` for logs.
- `tests/test_aig_p3_conformance.py` — asserts every dimension passes for all five providers and prints the
  matrix. Pure stdlib `unittest`; no network, no credential, no spend.
- The harness reuses the **real** `serialize` / `execution.run_live` / `normalization` code paths — it does
  not re-implement provider logic, so a conformance PASS is evidence about the shipped adapters.
- **P3.1 (CTO finding #2)** — `tests/test_aig_p31_timeout_cancel.py` covers timeout & cancellation
  explicitly with four mock transports (`CannedTransport` records invocation; `RaisingTransport`,
  `CancelThenReturnTransport`, `CooperativeCancelTransport`):
  - **cancel BEFORE execution** → `run_live` short-circuits and the transport is **never invoked**
    (asserted via the recording transport) → `TransportCancellationError`.
  - **cancel DURING execution** → a cooperative transport observes the cancel and aborts mid-flight; the
    typed error is re-raised unchanged.
  - **transport returns AFTER cancellation** → the late result is rejected → `TransportCancellationError`.
  - **timeout mapping vs enforcement** — a transport-signalled `TimeoutError` is **mapped** to
    `TimeoutError_` (and a non-timeout failure maps to `TransientError`, not a false timeout), while
    wall-clock **enforcement is delegated** to the transport: the Gateway performs no I/O and hands the
    per-request budget to the transport via `descriptor.timeout_seconds` (asserted at serialize time and
    again on the descriptor the transport actually receives). The Gateway does not itself abort a
    slow-but-silent transport — that is the transport's socket-timeout responsibility.

Full logs: see the P3 build report / `python -m unittest ... -v`.

---

## 4. Sandbox / live verification procedure (DESIGN — not executed in P3)

A future, separately-authorized phase would:
1. **Transport**: operator supplies a real cancellable transport (e.g. an httpx wrapper with socket timeout
   + cancel checks) OUTSIDE the Gateway package. The Gateway still imports no HTTP client.
2. **Sandbox first**: point each provider's `*_BASE_URL` at the provider's sandbox/test base (or a local
   record/replay proxy). Run the same conformance harness against *recorded real responses* before any live
   call.
3. **Smoke matrix**: one minimal non-streaming request per provider; assert the normalized `AIResponse`
   shape and that `usage` is populated; compare against the mock-fixture expectations.
4. **Promotion gate**: live traffic only after sandbox conformance passes AND the Cost Gate (§5) is armed.
5. **Rollback**: kill-switch flag disables live transport instantly (fails back to `ProviderDisabledError`).

---

## 5. Credential security & Cost Gate design (DESIGN — not implemented in P3)

### Credential handling
- Credentials are **never** in code, logs, tests, or the repo. Fixtures use fake `sk-test`.
- At live time, keys come from an operator secret store/env injected into the transport layer; the Gateway
  places them only in request headers handed to the transport. `serialization.redact_headers()` masks
  `Authorization`/`x-api-key` for any diagnostics.
- Error messages carry only provider id + HTTP status + a secret-free provider message; generic transport
  failures expose only the exception class name. (Verified by the harness: a credential value never appears
  in any mapped error.)

### Cost Gate (mirrors the proven Kalodata live-gate)
A live call is permitted only when **ALL** hold; otherwise it is refused **before any network attempt**:
1. **Flag**: `AI_GATEWAY_ENABLED` on AND an explicit `AI_GATEWAY_LIVE` promotion flag on.
2. **Budget**: an `AIUsageMeter` with a CEO-approved USD ceiling > 0; `reserve()` must succeed BEFORE the
   call; `settle_uncertain()` on timeout/uncertainty (never under-count).
3. **Priced**: a per-call USD estimate exists (no unpriced live call).
4. **Endpoint verified**: the provider base URL is on an explicit allow-list (no arbitrary base).
5. **Transport cancellable**: non-cancellable transport refused.
6. **Kill switch**: a single flag disables all live traffic immediately.
CostGuard (abstract-unit budgeting) stays unchanged; USD accounting remains the separate `AIUsageMeter`.

---

## 6. Acceptance criteria for a future real-provider connection

A real-provider connection phase is eligible for review only when:
1. Sandbox conformance passes for each provider the same way the offline matrix does.
2. Cost Gate (§5) implemented and unit-tested (reserve/settle/refuse-over-budget/kill-switch).
3. Record/replay fixtures captured from real sandbox responses and checked into tests (no secrets).
4. Per-provider live smoke test green, run under a hard USD ceiling with evidence of spend ≤ ceiling.
5. Credential store integration reviewed; zero secrets in code/logs/repo (automated scan).
6. Rollback/kill-switch demonstrated.
7. Existing AFFOS regression + full Gateway suite still green; protected modules unchanged.
8. Separate CEO BUILD authorization for that phase.

---

## 7. Unresolved risks

- **Provider drift**: model IDs and (OpenAI) the Chat-Completions-vs-Responses recommendation evolve;
  pin + re-verify at live time. Model names from research were inconsistent across cached pages → do not pin.
- **DashScope region binding + workspace**: a key from the wrong region returns 401 (mapped → `AuthError`);
  live config must match key↔region↔endpoint (intl vs CN host). Optional `X-DashScope-WorkSpace` header
  selects a non-default workspace at live time (operator-injected; not exercised in offline P3). Legacy
  DashScope-native endpoint is intentionally not targeted — recommended compatible-mode path only.
- **Gemini Vertex**: ADC token path unimplemented; needs `google-auth` + separate design.
- **Usage/cost fidelity**: token→USD pricing tables not built (AIUsageMeter/P4); costs are `PROVIDER_REPORTED`
  with null USD in P2/P3.
- **Streaming/multimodal/tools**: tool *shape* is mock-verified only; streaming & multimodal unimplemented;
  none live-verified.

---

## 8. Governance
AIG-P3 BUILD only. No real API calls/credentials/spend, no Production/VPS/Docker/DB, no protected-module
change, no merge/deploy, no AIG-P4–P7. Any real-provider connection requires separate CEO authorization.
