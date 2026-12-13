# WP-CF-001 — AFFOS Content Factory Integration

**Status:** CEO-authorized execution work package; implementation must remain additive and non-production until final CEO test and acceptance.  
**Architecture decision:** Model 2 — standalone user interface, integrated AFFOS/YT-AOS architecture.  
**Repository baseline:** `main@3a9001002f91ef04c59466e872a76c585cdda7ce` (audited 2026-12-13).  
**Principles:** Reuse > Additive > No-Fork; preserve locked PRD-001…012, ADRs, capability map, naming, existing business logic, and governance.

## 1. Problem

The Claude Content Factory Artifact is a useful interface prototype, not a production content platform. It uses Claude Artifact capability access (`window.claude.use("sample")`), browser LocalStorage, optional browser-side database capability, a manually configured webhook, and a simulated “publish” action. It does not implement provider-neutral AFFOS APIs, durable production job state, actual media generation/rendering, YouTube upload, or verified analytics ingestion.

The repository already contains an additive Content Factory foundation:
- `apps/content-factory/queue/jobqueue.py` — in-memory priority/retry/dead-letter queue.
- `apps/content-factory/pipeline/pipeline.py` — seven-stage mock state machine.
- `apps/content-factory/calendar/calendar_engine.py` — in-memory schedule abstraction.
- `libs/prompts/registry.py` — versioned prompt categories.
- `libs/ai_router/router.py` — provider availability and dry-run route plan.
- `libs/publish/connectors.py` and `libs/youtube/runtime.py` — dry-run publishing abstractions.
- AFFOS manifest maps `agents/content` to `apps/content-factory`.

WP-CF-001 MUST complete and expose this existing capability; it MUST NOT create a duplicate Content Factory.

## 2. Goals

1. Deliver a standalone Content Factory UI with its own navigation and workflow, while authentication, APIs, data ownership, AI routing, cost control, audit, and operations remain under AFFOS/YT-AOS.
2. Reuse existing Content Factory queue, pipeline, calendar, prompt registry, AI Router, YouTube runtime, publish abstractions, and VRE contract where available.
3. Establish stable API contracts between UI, AFFOS Runtime, YT-AOS orchestration, and production adapters.
4. Support multi-channel and multi-market content planning, with initial business target of 30 long-form videos/month for US/Tier-1.
5. Enforce quality, originality, fact-check, rights, disclosure, and human approval gates.
6. Provide honest, auditable cost and revenue measurements; estimates must never be represented as billed costs or mock output as production output.
7. Make offline/mock mode fully testable without paid APIs, production credentials, live publishing, or production deployment.

## 3. Non-goals

- Replacing AFFOS, YT-AOS, AI Provider Router, Cost Gate, Audit, n8n, YouTube connector, or Video Rendering Engine.
- Forking or rewriting PRD-009/010 implementations.
- Enabling live Gemini/Veo/TTS/Creatomate/YouTube API calls in this work package without separate provider and budget gates.
- Auto-publishing or bypassing CEO approval.
- Production VPS changes, production database migrations, production workflow activation, or deployment before CEO acceptance and a separate operational release gate.
- Treating a target of 30 videos/month or a $60–70/month reference envelope as achieved performance or approved spend.

## 4. Users and roles

- CEO/Admin: full review, approval, reject, and final publish authorization.
- Manager: manage channels, campaigns, content plans, review QA and approve content packages where RBAC permits.
- Operator: create/edit drafts, run allowed dry-run generation and QA tasks.
- Viewer: read-only access to permitted content and metrics.

Final role-to-permission mapping must reuse AFFOS RBAC; do not invent a parallel user/role system.

## 5. Functional requirements

### FR-01 Workspace
Create and manage workspaces/channels, market, language, niche, target audience, cadence, and brand/voice guidance. Channel configuration must be data, not hardcoded UI constants.

### FR-02 Research
Store competitor references and research notes. URL submission alone is not evidence that a page/video has been fetched. Distinguish manually supplied transcript, retrieved source, and AI inference with provenance.

### FR-03 Content planning
Create ideas, topics, briefs, title variants, thumbnail concepts, keywords, target audience, intended format, and planned publish windows.

### FR-04 Script studio
Generate and edit long-form scripts with chapter structure, hook, claims/evidence, source references, CTA, and market/language profile. Preserve prompt version and provider/model metadata.

### FR-05 Production package
Produce a validated scene/shot list with narration, visual direction, duration, captions, music/rights metadata, and provider-neutral render specification. Long-form and Shorts must be separate output profiles.

### FR-06 Queue and pipeline
Expose job priority, lifecycle, retries, dead-letter state, artifacts, timestamps, and failure reasons. Existing in-memory classes remain reusable conventions; production durability requires a persistent repository adapter and must not silently fall back to memory when a database is configured but unavailable.

### FR-07 Quality gates
Support originality, fact-check, source provenance, rights, brand safety, subtitle/audio, technical render, and AI disclosure checks. Failed hard gates block progression.

### FR-08 Render integration
Use the provider-neutral VRE contract (submit/poll/fetch/cancel) when its dependency is available. Until then, use an explicit mock adapter and label all artifacts MOCK. Do not call a provider directly from the UI.

### FR-09 Review and publishing
Prepare YouTube metadata and upload plan. Publishing remains a separate, explicit CEO-controlled action. Dry-run responses must never be labelled as published.

### FR-10 Analytics and economics
Ingest or display verified YouTube analytics only through an authorized connector. Separate estimated metrics, actual provider-reported billing, recognized revenue, and affiliate revenue. Include cost/video, revenue/video, and contribution margin only when denominators and provenance are valid.

### FR-11 Audit and governance
Record actor, action, target, timestamp, correlation ID, approval state, and provenance. Never record credential values, raw tokens, or sensitive request headers.

### FR-12 Export and portability
Support JSON/CSV export of user-owned content metadata and production manifests. Export must not expose secrets or private internal credentials.

## 6. Non-functional requirements

- Standalone UI, responsive, accessible, and usable on mobile/desktop.
- All privileged operations use authenticated AFFOS API calls.
- Server-side authorization for every read/write/approve operation.
- Provider secrets are server-side environment/secret-store only.
- Idempotent job submission and bounded retries.
- Explicit request-size, timeout, concurrency, and cost limits.
- Structured errors and correlation IDs.
- Mock/dry-run by default; no accidental network or spend.
- No breaking changes to existing interfaces or workflows.
- Tests cover positive, negative, authorization, failure, retry, idempotency, and regression paths.

## 7. Architecture constraints

- Model 2: standalone interface, integrated architecture.
- Content Factory is a module under YT-AOS; YT-AOS remains under AFFOS.
- AFFOS Runtime owns internal APIs and shared security/governance boundaries.
- Reuse `libs/ai_router`, `libs/prompts`, `apps/content-factory`, `libs/youtube`, `libs/publish`, `orchestrator/runtime/cost_guard.py`, and AFFOS audit/cost ledger where contracts fit.
- Reuse VRE-001 provider-neutral renderer when merged/available; do not create a second renderer.
- n8n is an orchestration adapter, not a second source of truth.
- Existing PRD-009/010 mock/dry-run semantics remain intact.

## 8. Dependencies and gates

- VRE-001 PR #20 is currently open/draft and not in `main` at audit time. WP-CF-001 must keep the VRE dependency behind a contract/adapter boundary and must not merge or modify PR #20.
- YouTube upload remains dry-run under PRD-010 until a separately verified and authorized live adapter exists.
- Live provider integration, paid subscriptions, paid API calls, production secrets, production DB changes, n8n activation, and production deploy remain gated.
- The current user delegation authorizes autonomous WP-CF-001 engineering and non-production repository work; final product test and acceptance remain with CEO.

## 9. Acceptance summary

The work package is ready for CEO acceptance only when:
- Standalone UI is integrated with AFFOS API and does not use Claude Artifact-only APIs.
- Existing modules are reused without fork or regressions.
- Auth/RBAC, data persistence, audit, cost gate, feature flags, and safe defaults are tested.
- All content lifecycle states and approval gates behave as specified.
- Render and publish mocks are honest and cannot claim real completion.
- CI passes and a release/rollback runbook is delivered.
- CEO can test the complete non-production system and decide whether to accept it.

## 10. Change control

This work package may add modules, tests, docs, and isolated migrations on a dedicated branch. It may not change locked PRDs/ADRs, merge other feature branches, modify production infrastructure, or activate live/paid operations. Any scope change affecting those boundaries requires a separate explicit authorization.