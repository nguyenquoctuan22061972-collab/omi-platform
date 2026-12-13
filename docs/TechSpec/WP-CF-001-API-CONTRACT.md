# WP-CF-001 — Internal API Contract (Draft v1)

**Base path:** `/affos/content/v1`  
**Transport:** HTTPS JSON. Authenticated routes use existing AFFOS JWT HS256 + RBAC.  
**Default mode:** `mock` / `dry-run`; live provider operations disabled.  
**Compatibility:** additive only; no changes to existing endpoints.

## 1. Endpoint matrix

| Method | Path | Permission | Purpose |
|---|---|---|---|
| GET | `/affos/content/v1/health` | `content:read` | module readiness and feature flags |
| GET | `/affos/content/v1/workspaces` | `content:read` | list authorized workspaces |
| POST | `/affos/content/v1/workspaces` | `content:write` | create workspace |
| GET | `/affos/content/v1/items` | `content:read` | filter/list content packages |
| POST | `/affos/content/v1/items` | `content:write` | create idea/content package |
| GET | `/affos/content/v1/items/{id}` | `content:read` | fetch content package |
| PATCH | `/affos/content/v1/items/{id}` | `content:write` | edit draft fields with version check |
| POST | `/affos/content/v1/items/{id}/research` | `content:write` | record manual research notes/source provenance; no URL fetch |

| POST | `/affos/content/v1/items/{id}/generate-script` | `content:write` | enqueue script task |
| POST | `/affos/content/v1/items/{id}/production-package` | `content:write` | validate scene/shot package |
| POST | `/affos/content/v1/items/{id}/render` | `content:write` + VRE `vre:write` | submit mock-only VRE render job |
| GET | `/affos/content/v1/renders/{content_job_id}` | `content:read` + VRE `vre:read` | poll mock render status |
| GET | `/affos/content/v1/jobs/{job_id}` | `content:read` | job state/timeline |
| POST | `/affos/content/v1/items/{id}/qa` | `content:write` | run QA gates |
| POST | `/affos/content/v1/items/{id}/approve` | `content:approve` | explicit human approval |
| POST | `/affos/content/v1/items/{id}/publish-plan` | `content:write` | prepare YouTube publish plan only |
| POST | `/affos/content/v1/items/{id}/publish` | `content:publish` + separate live gate | future live publish; disabled in this release |
| GET | `/affos/content/v1/analytics` | `content:read` | item/status summary; external views/revenue remain NOT_CONNECTED |

## 2. Common response envelope

```json
{
  "request_id": "req_...",
  "status": "ok",
  "mode": "mock",
  "data": {},
  "warnings": [],
  "integrity": {
    "is_mock": true,
    "source_state": "SIMULATED",
    "verified": false
  }
}
```

Errors use:
`{"request_id":"...","error":{"code":"VALIDATION_ERROR","message":"...","retryable":false}}`.

Never return secret values, internal exception traces, raw provider response headers, or unredacted URLs containing credentials.

## 3. Content item fields

- `id`, `workspace_id`, `channel_id`, `title`, `idea`, `niche`, `market`, `language`, `format`, `target_duration_s`
- `status`, `version`, `created_at`, `updated_at`, `created_by`
- `research`, `script`, `thumbnail_brief`, `production_package`, `qa_report`
- `prompt_refs`, `provider_refs`, `asset_refs`, `render_job_id`, `publish_plan`
- `provenance`, `approval`, `cost_summary`, `analytics_ref`

Large media files are stored in an approved artifact store; database rows contain opaque storage references, not binary payloads or signed URLs with long-lived access.

## 4. Idempotency and concurrency

- Script-plan, render, and publish-plan job creation require `Idempotency-Key`; the store enforces a unique key and normalized request hash.
- Same key + same normalized request returns the original job/result.
- Same key + different normalized request returns `409 IDEMPOTENCY_CONFLICT`.
- Draft PATCH requires `If-Match` or explicit `version`; stale version returns `409 VERSION_CONFLICT`.
- Duplicate webhook events are harmless and auditable.

## 5. Authorization and approval

- Missing/invalid token: `401`.
- Authenticated but missing permission: `403`.
- Object outside user's workspace: `404` (avoid leaking existence).
- `content:approve` is not implied by `content:write`.
- Publish endpoint is unavailable/disabled in this release even if a publish plan exists.
- CEO approval is recorded as an auditable state transition; no UI-only boolean can authorize publishing.

## 6. Render contract

The API accepts a provider-neutral production manifest and maps it to VRE RenderSpec:
`template_id`, `variables`, `aspect_ratio`, `duration_s`, `assets`, `subtitles`, `output_format`, `market`, `idempotency_key`.

If VRE is unavailable, render returns an explicit dependency-unavailable response. When VRE is available, WP-CF-001 strips `VRE_LIVE`, forces a zero budget, and delegates to the VRE mock path only; artifacts remain `is_mock=true` and must never be presented as a playable/verified production MP4.

## 7. Analytics provenance

The current implementation returns only content counts by status/format. Views and revenue are `null` with `analytics_state=NOT_CONNECTED` until a verified YouTube Analytics/Revenue connector is integrated. No sample/demo figures are treated as actual results.


Every metric includes:
- `metric`, `value`, `currency/unit`;
- `source` and `source_record_id`;
- `data_state`: `SIMULATED`, `ESTIMATED`, `PROVIDER_REPORTED`, `RECONCILED`;
- `fetched_at`, `is_verified`.

Estimated or simulated analytics must not enter recognized revenue. The existing WP-D05-01 revenue recognition contract remains authoritative.

## 8. Versioning

This is an internal v1 draft. Breaking changes require a new versioned path or explicit compatibility adapter; do not silently mutate existing PRD-009/010 interfaces.
