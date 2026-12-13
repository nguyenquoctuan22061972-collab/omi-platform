# WP-CF-001 — Repository Capability and Dependency Audit

**Audit baseline:** `main@3a9001002f91ef04c59466e872a76c585cdda7ce`.  
**Audit date:** 2026-12-13.  
**Method:** GitHub repository tree and source-file inspection; no production VPS or credentials accessed.

## 1. Existing capability inventory

| Capability | Existing source | Audited behavior | WP-CF action |
|---|---|---|---|
| Content pipeline | `apps/content-factory/pipeline/pipeline.py` | 7-stage mock state machine | wrap/extend through adapter; do not break |
| Job queue | `apps/content-factory/queue/jobqueue.py` | in-memory priority, retry, dead-letter, timeline | preserve semantics; add durable adapter |
| Calendar | `apps/content-factory/calendar/calendar_engine.py` | in-memory schedule/retry | reuse; persist via repository adapter |
| Prompt registry | `libs/prompts/registry.py` | 8 categories, in-memory version list | reuse and pin prompt versions |
| AI Router | `libs/ai_router/router.py` | env availability + dry-run route plan; no model call | reuse; add provider invocation adapter only behind cost gate |
| Publish connectors | `libs/publish/connectors.py` | env configuration check + dry-run | reuse; no live publish in this release |
| YouTube runtime | `libs/youtube/runtime.py` | metadata, playlist, schedule, upload plan; dry-run | reuse; live upload remains gated |
| Cost Guard | `orchestrator/runtime/cost_guard.py` | in-memory budget accounting abstraction | reuse semantics; production durable reservation needs AFFOS ledger |
| AFFOS Runtime | `AFFOS/runtime/server.py` | stdlib HTTP server; health/revenue endpoints | additive API route/module only |
| Auth/RBAC | `AFFOS/runtime/revenue_api.py`, `apps/auth-rbac/src/rbac/matrix.py` | JWT HS256, role-permission matrix | reuse; additive scoped permissions |
| AFFOS schema | `AFFOS/core/schema/0001_affos_core.sql` onward | shared channels/content/audit schema; RLS and provenance migrations | reuse canonical identity; additive schema only after RLS design |
| AFFOS manifest | `AFFOS/affos.manifest.json` | `agents/content` maps to `apps/content-factory` | preserve mapping; add UI/API subpaths if needed |

## 2. VRE dependency

At audit time, PR #20 `AFFOS-VRE-001` is open/draft, based on `main`, and its implementation is not in the audited `main` tree. The PR defines a provider-neutral render lifecycle, mock-first mode, VRE API, RBAC permissions, asset policy, metering, storage, and webhook verification.

WP-CF-001 must:
- target the documented VRE contract;
- use a mock render port when VRE is not available;
- avoid copying VRE implementation or merging PR #20;
- avoid editing files in the VRE branch;
- retest integration once VRE is merged or the dependency branch is supplied.

## 3. Existing constraints

- PRD-009 explicitly requires dry-run/mock and no live publish.
- PRD-010 explicitly requires dry-run/mock for YouTube Runtime and calendar.
- PRD-011 defines runtime wiring but does not authorize production activation for this work package.
- PRD-012 provides metrics, audit, logging, backup, and alerts foundations.
- AFFOS constitution requires Reuse > Additive > No-Fork, env-only secrets, four QA gates, and production safety.

## 4. Important gaps

1. No standalone Content Factory UI is present under `apps/content-factory`.
2. The pipeline/queue/calendar are in-memory, not durable.
3. AI Router currently plans a route; it does not invoke model providers.
4. YouTube Runtime and Publish Connectors do not upload/publish.
5. Existing content table lacks long-form script, production package, approval, and job detail.
6. No content-specific Runtime API endpoints are present in audited `AFFOS/runtime/server.py`.
7. No production VRE code exists in main at audit baseline; PR #20 remains a dependency.
8. Analytics in the Claude Artifact uses manually editable views/revenue values and sample data; these are not authoritative.

## 5. Audit limitations

This audit inspects the GitHub repository branch `main` and PR #20 metadata/source where stated. It does not inspect the production VPS, running containers, live database, n8n credentials/workflows, YouTube account, provider account state, or actual paid usage. Any claim about those systems requires a separate authorized runtime check.
