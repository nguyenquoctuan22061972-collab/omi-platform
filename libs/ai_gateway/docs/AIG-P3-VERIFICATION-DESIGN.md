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
| Alibaba DashScope (intl) | OpenAI-compatible | `POST /compatible-mode/v1/chat/completions`. Shared host (legacy, still works): `dashscope-intl.aliyuncs.com` (Singapore) / `dashscope.aliyuncs.com` (Beijing). Recommended migration: workspace-specific host `{WorkspaceId}.<region>.maas.aliyuncs.com` | `Authorization: Bearer` | alibabacloud.com/help/en/model-studio/qwen-api-via-openai-chat-completions |

Confirmed facts from the 2026-12-15 research that shape the design:
- **Anthropic** latest version header is **`2026-10-21`** (legacy `2023-06-01` still accepted). Matches
  `provider_spec.ANTHROPIC_VERSION`.
- **Gemini Vertex AI** variant supports **Google Cloud Auth only (no API key)** → confirms the AIG-P2
  honest gap (no ADC token minted in-Gateway).
- **DeepSeek** exposes both a bare base and an OpenAI-compat `/v1` base (we use `/v1`).
- **DashScope** (Alibaba Model Studio / Bailian), OpenAI-compatible Chat Completions `[I]`. Source:
  alibabacloud.com/help/en/model-studio/qwen-api-via-openai-chat-completions (page "Last Updated: Dec 15,
  2026"; fetched 2026-12-16). Corrected in P3.2 from the prior (imprecise) P3.1 note:
  - **Path is unchanged across hosts:** `POST /compatible-mode/v1/chat/completions`. Only the host differs.
  - **Legacy shared host — still available.** The existing shared domains `dashscope-intl.aliyuncs.com`
    (Singapore/international) and `dashscope.aliyuncs.com` (Beijing/China) still work: the page states the
    existing domains "still work as usual." The Gateway's `provider_spec.dashscope` targets the legacy
    shared **intl** host, so **no endpoint implementation change is required** in P3.2.
  - **Workspace-specific host — recommended migration target; Workspace ID is in the HOSTNAME.** The
    recommended host template is **`https://{WorkspaceId}.<region>.maas.aliyuncs.com/compatible-mode/v1`**
    — the Workspace ID is a **subdomain label in the hostname**, not a path segment and not a header
    (e.g. Singapore `{WorkspaceId}.ap-southeast-1.maas.aliyuncs.com`, Beijing `{WorkspaceId}.cn-beijing.
    maas.aliyuncs.com`; the page also lists us-east-1, eu-central-1, ap-northeast-1, cn-hongkong). The page
    recommends migrating from the shared domains to these per-workspace domains for performance/stability.
    When an operator opts into a workspace host at live time, it is set via the existing `DASHSCOPE_BASE_URL`
    override (`provider_spec.endpoint()` already honours it) — **still no code change**.
  - **No `X-DashScope-WorkSpace` header.** The P3.1 note's claim of an `X-DashScope-WorkSpace` request
    header selecting the workspace is **withdrawn**: the official OpenAI-compatible page does not document
    such a header for workspace selection. Workspace selection is done via the workspace-specific **hostname**
    above, not a header. (The page mentions an unrelated `X-DashScope-DataInspection` header only.)
  - **Region/key matching.** A key and host should belong to the same region/account. The official page
    does not state a verbatim "key must match endpoint region" rule, so this is tagged **[I, not verbatim]**
    and treated as an operator live-config responsibility, UNKNOWN until a sandbox phase. (The earlier
    specific claim "wrong-region key → 401 `invalid_api_key`" is retained only as a plausible failure mode
    in the fixture payload, not asserted as documented fact.)
- **OpenAI** now *recommends* the Responses API for new projects; Chat Completions remains fully
  documented and supported (tracked as an evolution risk, §7).

---

## 2. Provider compatibility matrix (offline, mock-verified)

Produced by the P3 harness (`tests/_harness.py`) and asserted by `tests/test_aig_p3_conformance.py`.
Every cell below was machine-checked against canned fixtures — **PASS = adapter code conforms to the mocked
contract**, NOT a live-provider guarantee.

**P3.1/P3.2 (CTO finding #1):** fixtures are **provider-distinct** (own model id, documented endpoint,
finish marker, usage encoding, error-body **payload**) and assertions are **provider-specific** — exact
url/method, exact auth scheme with wrong-dialect header absent, exact normalized usage, dialect-correct
system handling. A fixture reused across providers fails another provider's endpoint/dialect/usage check
(`TestFixturesAreProviderDistinct`).

**Accuracy correction (P3.2 finding #1):** there are exactly **two error-envelope schemas**, not five.
`{"error": {"message": …}}` is shared by all four OpenAI-compatible providers (OpenAI, DeepSeek, DashScope,
Gemini-compat); `{"type": "error", "error": {…}}` is Anthropic's. The per-provider error fixtures differ in
**payload content** only (realism) — distinct payloads are **not** distinct schemas and do **not** imply full
protocol parity. Verified by `TestErrorEnvelopeSchemaFamilies` (four providers share one schema; Anthropic
is the only different one; 401 payload *contents* differ).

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
- **Live behavior** (true latency, rate limits, streaming, multimodal, model-ID validity, DashScope
  region/key matching and workspace-host migration) remains **UNKNOWN** until a sandbox/live phase is
  separately authorized.

---

## 3. Offline / mock test harness

- `tests/_harness.py` — mock transports (`CannedTransport`, `RaisingTransport`,
  `CancelThenReturnTransport`, `CooperativeCancelTransport`, `BlockingCancellableTransport`), per-provider
  `ProviderFixture`s, and `run_conformance(fixture)` returning a per-dimension PASS/FAIL report +
  `format_matrix()` for logs.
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
- **P3.2 (CTO finding #2)** — `tests/test_aig_p32_concurrent_cancel.py` adds a REAL concurrent-cancellation
  test using `BlockingCancellableTransport`: the transport blocks inside the call on the shared cancel
  Event; the Gateway call runs in a **worker thread**; an **independent controller thread** triggers the
  cancel once the transport signals it is in-flight. The test verifies the transport **observes** the
  cancel and terminates, the Gateway raises **`TransportCancellationError`**, and the **late response is
  NOT accepted**. The pre-call and post-cancel tests in P3.1 remain in place.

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
- **DashScope workspace host + region**: workspace selection is via the **workspace-specific hostname**
  (`{WorkspaceId}.<region>.maas.aliyuncs.com`), the official recommended migration target — NOT via any
  request header (the earlier `X-DashScope-WorkSpace` claim is withdrawn, §1). The legacy shared host the
  Gateway targets still works; migrating is a live-config choice via `DASHSCOPE_BASE_URL` (no code change).
  Key↔host region matching is an operator live-config responsibility, not a verbatim documented rule
  (§1, `[I, not verbatim]`); exact live failure modes remain UNKNOWN until a sandbox phase.
- **Gemini Vertex**: ADC token path unimplemented; needs `google-auth` + separate design.
- **Usage/cost fidelity**: token→USD pricing tables not built (AIUsageMeter/P4); costs are `PROVIDER_REPORTED`
  with null USD in P2/P3.
- **Streaming/multimodal/tools**: tool *shape* is mock-verified only; streaming & multimodal unimplemented;
  none live-verified.

---

## 8. Governance
AIG-P3 BUILD only. No real API calls/credentials/spend, no Production/VPS/Docker/DB, no protected-module
change, no merge/deploy, no AIG-P4–P7. Any real-provider connection requires separate CEO authorization.
