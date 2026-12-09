# AFFOS-VRE-001 — Internal API Contract

All endpoints are additive on AFFOS Runtime (`:8099`), feature-flagged OFF by default, **mock-only** in this
build. AuthZ reuses the runtime JWT HS256 + RBAC. No live/paid render is possible here.

## Endpoints
| Method | Path | AuthZ | Flag OFF |
|---|---|---|---|
| GET  | `/affos/vre/health`  | `vre:read` | returns `enabled:false`, `live_ready:false` |
| POST | `/affos/vre/submit`  | `vre:write` | `404 {status:"disabled"}` (adapter NOT invoked) |
| GET  | `/affos/vre/status?job_id=…` | `vre:read` | `404 disabled` |
| POST | `/affos/vre/webhook` | HMAC signature (NOT JWT) | `404 disabled` |

Unauthenticated → `401`; missing permission → `403`.

## submit (request body, JSON)
```json
{ "template_id": "tpl-9x16", "variables": {"headline": "..."}, "aspect_ratio": "9:16",
  "duration_s": 15, "assets": ["https://.../a.png"],
  "subtitles": {"enabled": true, "language": "vi-VN", "source": "transcription"},
  "output_format": "mp4", "market": "VN" }
```
Response `200`: `{status, mode:"mock", execution_id, job_id, idempotency_key, state, provider, progress,
integrity, audit}`. `integrity` always states the output is MOCK and subtitle accuracy UNVERIFIED.
Resubmitting an identical spec returns the **same** `job_id` (idempotent).

## status
`200`: `{job_id, state: queued|rendering|succeeded|failed|cancelled, progress, provider, integrity}`; on
`succeeded` adds `artifact: {url, width, height, duration_s, bytes, is_mock, stored_ref}`.

## webhook (provider → AFFOS)
Body carries `{job_id|id, status, url?}`. The `X-Signature` (or `X-Creatomate-Signature`) header must be
`HMAC-SHA256(VRE_WEBHOOK_SECRET, raw_body)` hex. Bad/missing signature → `401`, never acted upon.
Deduplicated on `(provider, job_id, status)` via a **process-global** store, so a provider retry across
separate HTTP requests in one process is reported as `duplicate:true`. This dedup is **process-local, not
durable** across restarts or replicas (a DB/ledger-keyed dedup is a documented follow-up); the webhook is
non-mutating, so this is a reporting guard, not persisted state.

## Live wire-contract (operator-supplied; NOT in code)
The real Creatomate paths/signatures/response fields are provided via `config.EndpointSpec` from CURRENT
official documentation (never guessed). `poll/fetch/cancel` live paths are intentionally not exercised
until a verified `EndpointSpec` + POC approval exist; they raise `ProviderDisabled` otherwise.
