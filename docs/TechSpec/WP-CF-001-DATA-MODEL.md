# WP-CF-001 — Data Model and Persistence Design

## 1. Reuse first

The current AFFOS core schema already contains `channels`, `content`, `campaigns`, `audit_logs`, and provenance columns introduced by migration 0003. Existing analytics and cost records have separate ownership. Do not create a second user/channel/analytics model.

The existing `content` table is intentionally minimal (channel_id, type, title, url, status, published_at, created_at). It is insufficient by itself for long-form script, production manifest, QA, job, approval, and artifact lifecycle. Keep it as the canonical content identity/link where appropriate and add normalized extension tables only after migration/RLS review.

## 2. Proposed logical entities

| Entity | Purpose | Key relations |
|---|---|---|
| content_workspaces | channel/niche/market operating context | channel_id → channels |
| content_packages | versioned brief/script/production metadata | content_id → content |
| content_jobs | durable asynchronous task lifecycle | package_id → content_packages |
| content_artifacts | opaque references to script/thumbnail/audio/video files | package_id; optional job_id |
| content_qa_results | immutable gate results and evidence refs | package_id/version |
| content_approvals | actor, scope, decision, reason, timestamp | package_id/version |
| content_prompt_refs | prompt category/version and provider/model provenance | package_id/job_id |
| content_metric_snapshots | provider-reported/estimated metric snapshots | content_id/channel_id |

These are logical entities, not authorization to create or apply a production migration.

## 3. Ownership and invariants

- AFFOS owns database connection, migration process, RLS, service role, audit, and retention.
- Content Factory owns package metadata and lifecycle transitions through its API.
- n8n never becomes canonical storage; it carries job IDs and correlation IDs.
- Media bytes belong in an approved artifact store; DB stores opaque object references and checksums.
- All rows must be scoped by workspace/channel and carry created/updated metadata.
- Approval records are append-only; a new decision supersedes an earlier decision rather than overwriting it.
- Cost data distinguishes estimated from provider-confirmed values.
- Metric snapshots distinguish simulated, estimated, provider-reported, and reconciled states.

## 4. Version and concurrency

- `content_packages.version` increments on each accepted draft revision.
- Jobs bind to a specific package version; stale jobs cannot overwrite a newer draft.
- Artifact references include package version, artifact type, checksum, size, media type, and provenance.
- Idempotency keys are unique within operation scope.
- State transitions use compare-and-set/version checks.

## 5. Retention and deletion

- Draft text and research metadata follow AFFOS data-retention policy.
- Temporary render files and failed artifacts have configurable TTL.
- Approved/published records and audit events are retained according to compliance/finance policy.
- Deleting a content package must not erase audit or financial provenance.
- No destructive cascade should delete published evidence or revenue records.

## 6. Migration requirements

Before adding a migration:
1. Re-read current main migrations and any open dependency PR migrations.
2. Confirm migration numbering and ownership.
3. Design RLS policies for every new table.
4. Test with owner, service, Manager, Operator, and Viewer contexts.
5. Confirm least-privilege service grants.
6. Provide forward and rollback plan; rollback must not destroy user data.
7. Do not apply to production until separate release approval.

A likely next migration slot must be discovered at implementation time; do not hardcode a number from this draft.
