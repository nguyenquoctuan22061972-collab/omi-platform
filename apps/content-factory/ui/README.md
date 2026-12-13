# AFFOS Content Factory UI (WP-CF-001)

Standalone interface, integrated AFFOS architecture (Model 2).

## Runtime topology

The UI is static and makes no direct provider calls. It requires a same-origin reverse proxy (recommended) that routes:
- `/auth/*` to Auth & RBAC (default service port 8081).
- `/affos/content/v1/*` to AFFOS Runtime (default service port 8099).
- Static files in this directory to the browser.

A same-origin proxy avoids adding permissive CORS rules to the authentication or runtime APIs. If the UI is hosted separately, configure explicit HTTPS base URLs and a narrowly scoped CORS policy; do not use wildcard origins with bearer tokens.

Optional deployment config, loaded before the page script:
```html
<script>
window.CF_CONFIG = {
  authBaseUrl: "https://your-affos-host",
  apiBaseUrl: "https://your-affos-host"
};
</script>
```
These values are base URLs only, never credentials.

## Local non-production preview

1. Install the existing Auth & RBAC dependencies from `apps/auth-rbac/requirements.txt`.
2. Start Auth & RBAC with a non-production secret:
   ```bash
   AUTH_SECRET='<local-only-secret>' python3 apps/auth-rbac/run.py
   ```
3. Start AFFOS Runtime with the exact same local secret and no provider keys:
   ```bash
   AUTH_SECRET='<local-only-secret>' AFFOS_RUNTIME_PORT=8099 python3 AFFOS/runtime/server.py
   ```
4. Serve this UI directory behind a same-origin local reverse proxy. The proxy should forward `/auth/` to `127.0.0.1:8081` and `/affos/` to `127.0.0.1:8099`, while serving `index.html` from this directory.
5. Open the proxy origin and sign in with the local Auth & RBAC development account.

For durable local SQLite testing, set `AFFOS_INGEST_DB` to a local file path before starting AFFOS Runtime. With no database path, the Content Factory uses an in-memory store and data is lost when the process exits. For Postgres, apply AFFOS migrations through the approved migration process before enabling the API; if migration 0006 is absent, the API fails closed.

## Current capability and limits

- Workspaces and content packages persist through the AFFOS Content Store.
- Research notes and source references are recorded with provenance. URLs are not fetched.
- Script generation currently creates a versioned prompt and AI routing plan only. No model provider is invoked.
- Production manifest validation is local to AFFOS Runtime.
- Rendering delegates to VRE-001 when available, but WP-CF-001 forces the mock path and zero budget. VRE is currently a separate dependency PR and is not merged into the main branch.
- QA gates are manual attestations, not automated fact/originality/rights verification.
- YouTube publish-plan is dry-run only. No YouTube upload is performed.
- Views/revenue are NOT_CONNECTED until verified analytics ingestion exists.

## Security

- Access and refresh tokens are held in JavaScript memory only and are not written to LocalStorage/sessionStorage.
- All content operations call AFFOS Runtime with a bearer token.
- The UI does not contain provider keys and does not call AI, render, or YouTube APIs directly.
- Do not expose development credentials on an internet-facing host.
