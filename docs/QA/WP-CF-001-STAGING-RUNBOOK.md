# WP-CF-001 — Non-production Staging Runbook

**This is a staging/local runbook, not production authorization.** No production migration, deploy, provider credential, paid API, n8n activation, or YouTube upload is authorized by this document.

## 1. Preconditions

- WP-CF-001 feature branch has passed CI.
- Auth & RBAC and AFFOS Runtime are deployed to an isolated non-production environment.
- The same non-production `AUTH_SECRET` is configured in Auth & RBAC and AFFOS Runtime.
- Either a local SQLite file is configured through `AFFOS_INGEST_DB`, or an isolated Postgres database has applied migrations through `0006_content_factory.sql`.
- If Postgres is configured but migration 0006 is absent, Content Factory API must return 503; it must not downgrade to memory/SQLite.
- Static UI is hosted behind a same-origin reverse proxy: `/auth/*` → Auth & RBAC, `/affos/*` → AFFOS Runtime.
- Provider credentials are absent. AI, render, and publishing are dry-run/mock only.
- VRE-001 PR #20 is a separate dependency and remains unmerged at the WP-CF-001 implementation baseline. Until it is merged into the target environment, render endpoints return dependency-unavailable.

## 2. Environment

Required for both Auth & RBAC and AFFOS Runtime:
- `AUTH_SECRET`: strong non-production secret, provisioned out-of-band.

Optional:
- `AUTH_DB_PATH`: non-production Auth & RBAC SQLite file.
- `AFFOS_INGEST_DB`: non-production AFFOS SQLite file for durable local testing.
- `DATABASE_URL` or `SUPABASE_DB_URL`: isolated Postgres connection only after migration 0006 is applied.

Do not configure `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`, `YOUTUBE_REFRESH_TOKEN`, or paid provider credentials for this test.

If VRE-001 is present in the target branch, `VRE_ENABLED=1` may be used for non-production mock lifecycle tests. WP-CF-001 removes `VRE_LIVE` and provider price from its render call and forces `VRE_BUDGET_USD=0`; no live/paid render is possible through this facade.

## 3. Start services (non-production only)

Auth & RBAC:
```bash
AUTH_SECRET='<non-production-secret>' \
AUTH_DB_PATH='./tmp/auth-rbac-test.db' \
python3 apps/auth-rbac/run.py
```

AFFOS Runtime:
```bash
AUTH_SECRET='<same-non-production-secret>' \
AFFOS_INGEST_DB='./tmp/affos-cf-test.db' \
AFFOS_RUNTIME_PORT=8099 \
python3 AFFOS/runtime/server.py
```

Serve `apps/content-factory/ui` as static files behind a same-origin reverse proxy. Do not expose the local Auth seed credentials on a public network. Provision a dedicated test account with least privilege.

## 4. Smoke tests

- `GET /health` — runtime health (does not prove Content Factory DB readiness).
- `GET /affos/content/v1/health` with an AFFOS token — confirms Content Factory store and feature flags.
- Missing token → 401.
- Viewer can read; Viewer cannot create/update.
- Operator can create workspace, content package, record research notes, edit script, and validate a production manifest.
- Operator cannot approve.
- Admin/CEO can approve only after current-version QA passes.
- Any edit after approval invalidates QA, manifest, and approval.
- Script plan is a prompt/routing plan only; no model is invoked.
- Render, when VRE is available and enabled, runs mock-only with zero budget.
- Publish plan is dry-run only; no upload occurs.
- Analytics reports content counts only; views/revenue remain NOT_CONNECTED.

## 5. Database migration

Migration `AFFOS/core/schema/0006_content_factory.sql` is additive and creates Content Factory workspaces, packages, jobs, idempotency index, and RLS/service-role policies. Apply it only to an isolated staging database through the existing migration owner/process. Verify:
- migration applies cleanly after 0001–0005;
- role `affos_service` exists;
- service role grants/policies are active;
- cross-workspace access is denied at the API layer;
- no production database is targeted.

No automatic migration execution is performed by AFFOS Runtime.

## 6. Rollback

- Disable/remove the static UI route from the staging proxy.
- Disable the Content Factory route via the staging routing/feature configuration if required.
- Stop the staging runtime.
- Do not drop tables or delete audit records as a rollback mechanism.
- Existing AFFOS/YT-AOS endpoints and workflows remain unchanged.
- Preserve test evidence and logs with secrets redacted.

## 7. Production release remains separate

CEO acceptance of the WP-CF-001 code branch is not a production release. A separate release authorization is required for staging promotion, production migration, secret provisioning, paid provider integration, cost ceilings, live VRE, YouTube OAuth/upload, n8n activation, production deployment, rollback rehearsal, and Go-Live.
