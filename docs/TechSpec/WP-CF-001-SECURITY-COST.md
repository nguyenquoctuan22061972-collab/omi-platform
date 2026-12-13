# WP-CF-001 — Security, Quality, Rights and Cost Gates

## 1. Security boundaries

- UI is a public/untrusted client; it never receives provider credentials or DB credentials.
- All writes use AFFOS Runtime; no direct browser-to-Gemini/Veo/Creatomate/YouTube calls.
- Reuse existing JWT HS256 verification, issuer/audience checks when configured, and RBAC matrix.
- Add only scoped permissions: `content:read`, `content:write`, `content:approve`; `content:publish` remains disabled until a separately approved live-publishing release.
- Workspace scoping is enforced server-side on every object read/write.
- CSRF/CORS/origin policy, rate limits, request-size caps, timeouts, and content sanitization must be specified for the actual UI hosting topology.
- Never log bearer tokens, API keys, webhook secrets, signed storage URLs, or raw authorization headers.
- Webhooks require HMAC over raw request bytes, replay/dedup protection, and bounded payloads.
- Treat all user-supplied transcripts, URLs, prompts, and generated content as untrusted data; prompt injection in source material must not alter system policy or invoke tools.

## 2. Content safety and monetization quality

Hard gates:
1. Originality: no near-duplicate/repetitive mass-produced package; store evidence and reviewer outcome.
2. Fact-check: factual claims are linked to sources; unresolved claims block approval.
3. Rights: every third-party asset has source, license/permission, usage territory, and expiry where applicable.
4. Brand safety: no prohibited or deceptive content.
5. AI disclosure: determine whether platform disclosure is required; record decision.
6. Technical QA: duration, aspect ratio, resolution, audio peaks, caption timing, missing assets, black frames, and render integrity.
7. Human review: no auto-publish; CEO approval is an independent state transition.

AI assistance is not itself a guarantee of monetization eligibility. Repetitive or inauthentic content can be rejected by platform monetization policies. The system must optimize for original value, not output volume alone.

## 3. Cost controls

- Cost Gate is server-side and checked before every billable provider call.
- All provider operations default OFF or mock-only.
- Unknown pricing means refusal, not a guessed cost.
- Every estimate is labelled `ESTIMATED`; provider-reported usage/billing is `PROVIDER_REPORTED`; reconciled ledger values are `RECONCILED`.
- Reserve estimated cost before a call; release unused reservation or confirm billed cost afterward through the existing append-only cost ledger.
- Bound retries and concurrency; retry only transient/rate-limit errors with backoff.
- Enforce per-job, per-video, per-channel, and monthly ceilings.
- The $60–70/month reference envelope is a design target only, not an approved spend limit. If realistic quality/cost modeling exceeds it, report the delta and present a lower-cost hybrid alternative; do not lower quality claims or silently spend.

## 4. Production gates

Live generation, live rendering, subscriptions, external paid APIs, YouTube upload, n8n activation, production database changes, and production deployment remain disabled in this non-production work package. Each requires evidence-based readiness and the applicable explicit release/budget authorization.

## 5. Audit events

At minimum: content.created, content.updated, research.requested, script.generated, qa.completed, render.submitted, render.completed, approval.granted, approval.rejected, publish.plan_created, publish.completed, cost.reserved, cost.confirmed, provider.failed.

Each event includes actor, target, workspace, package version, correlation ID, idempotency key (when applicable), timestamp, mode, and provenance. Never include secret values.
