# WP-CF-001 — Target Architecture

## 1. Decision

Adopt **Model 2: Standalone Interface, Integrated Architecture**.

The UI is a separately navigable application surface. It is not a separate operating system or independent production stack. AFFOS remains the control plane; YT-AOS remains the YouTube orchestration plane; Content Factory is the content-workbench module.

## 2. System context

```text
CEO / Authorized Users
        |
        v
Standalone Content Factory UI
        | HTTPS + AFFOS JWT
        v
AFFOS Runtime API (:8099)
        |-- AuthN/AuthZ: existing auth-rbac + JWT verifier
        |-- Audit: existing audit/cost ledger conventions
        |-- Cost Gate: existing CostGuard / approved metering boundary
        |-- Content Factory API facade (new additive boundary)
        |
        v
YT-AOS / Content Orchestrator
        |-- existing apps/content-factory queue/pipeline/calendar
        |-- existing libs/prompts registry
        |-- existing libs/ai_router
        |-- existing QA/originality/rights gates (new additive policies)
        |
        +--> AI provider adapters (Gemini/Claude/Vertex/etc; server-side only)
        +--> VRE contract (VRE-001; provider-neutral render lifecycle)
        +--> existing YouTube runtime/publish connectors (dry-run until live gate)
        +--> n8n workflow adapter (events/async tasks; no business state duplication)
        |
        v
AFFOS-owned persistence + artifact references + audit
        |
        v
Analytics / Revenue Intelligence
```

## 3. Component boundaries

| Component | Owns | Must not own |
|---|---|---|
| Content Factory UI | forms, workspace navigation, review surfaces, local ephemeral state | provider keys, database credentials, direct provider API calls, business truth |
| Content Factory API | request validation, orchestration facade, DTOs, authz, idempotency | independent identity, parallel AI router, parallel cost ledger |
| Existing content-factory modules | pipeline/queue/calendar lifecycle semantics | production durability unless a persistent adapter is explicitly injected |
| AI Router | provider selection and future invocation boundary | prompts, business approval, publication authority |
| Prompt Registry | immutable prompt versions/templates | provider credentials or content ownership |
| VRE | render job contract and provider adapter | script authoring, channel planning, publishing approval |
| YouTube Runtime | metadata/upload plan and eventual API adapter | content ideation or render orchestration |
| n8n | external workflow orchestration and notifications | canonical content/job state or authorization |
| AFFOS Core | identity, RBAC, audit, cost, data governance | channel-specific creative decisions |

## 4. Integration pattern

Use an application service facade with injected dependencies:
- `ContentRepository`: durable content/job metadata persistence.
- `PromptRegistry`: existing versioned prompt catalogue.
- `AIRouter`: existing provider selection; invocation adapter is separately gated.
- `PipelineAdapter`: wrapper around existing seven-stage pipeline without modifying its caller contract.
- `QueueAdapter`: maps content jobs to existing lifecycle conventions; production implementation must be durable and bounded.
- `RenderPort`: VRE-compatible interface; mock fallback only until VRE is available.
- `PublishPort`: existing publish/YouTube dry-run adapter; never invoke live publish from content generation.
- `AuditPort` and `CostPort`: injected AFFOS services.

Do not make the UI import Python modules or call providers directly. The UI talks only to AFFOS Runtime API.

## 5. Lifecycle model

Content package lifecycle:
`idea → researched → brief_ready → script_draft → script_review → production_ready → rendering → rendered → qa_passed → awaiting_ceo_approval → approved_for_publish → published`

Terminal/exception states:
`rejected`, `blocked`, `failed`, `cancelled`, `archived`.

Rules:
- State transitions are server-side only.
- A failed hard QA gate cannot transition to `qa_passed`.
- Render success requires a VRE job in succeeded state plus a stored artifact reference; MOCK artifacts remain `render_mode=MOCK`.
- `approved_for_publish` requires an authorized approval event.
- `published` requires verified YouTube response/video ID, never a UI button click or webhook dispatch alone.
- Every transition records actor, timestamp, reason, correlation ID, and prior/new state.

## 6. Multi-channel and long-form support

Workspace/channel configuration includes platform, channel ID, market, language, niche, audience, brand voice, content profile, target duration, cadence, and monetization strategy. The initial profile is US/Tier-1 English long-form. Short-form profiles are separate and cannot silently inherit long-form constraints.

A production package stores chapters/scenes with:
- segment index and target duration;
- narration text and voice profile;
- visual prompt/asset references and rights/provenance;
- on-screen text/captions;
- transition/music metadata;
- source/citation references;
- estimated generation/render cost and actual confirmed cost fields.

The system must not assume that all runtime minutes are generated by Veo. Hybrid production is a cost strategy to evaluate, not a hidden hardcoded provider decision.

## 7. Resilience

- Use idempotency keys for job creation and render submission.
- Bounded retries with exponential backoff only for retryable errors.
- Dead-letter jobs are visible and require operator review; no infinite retry.
- No silent in-memory fallback when a durable store is configured but unavailable.
- External callbacks are signature-verified and deduplicated; callbacks do not independently authorize publication.
- Feature flags default OFF for live provider calls and publishing.
- Rollback is additive: disable the Content Factory route/feature flag; preserve existing AFFOS/YT-AOS routes and records.

## 8. Deployment topology

The UI may be deployed as a separate static frontend/app surface, but must use AFFOS identity and API. The API remains inside AFFOS Runtime unless measured load justifies a separately approved service. Do not create a second database, credentials set, or independent VPS.

## 9. Open technical dependencies

1. VRE-001 PR #20 must be reviewed/merged before the render adapter can use its implementation on main. This work package consumes its public contract, not its unmerged code.
2. Production persistence adapter must align with current Postgres migrations/RLS and existing AFFOS service role.
3. RBAC permissions must be additive and compatible with VRE permissions when branches converge.
4. Existing AI Router currently exposes a dry-run route plan; real provider invocation is not implemented in the audited main branch.
5. Existing YouTube Runtime and Publish Connectors are dry-run only.
