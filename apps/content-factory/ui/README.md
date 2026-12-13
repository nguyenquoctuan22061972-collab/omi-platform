# AFFOS Content Factory UI (WP-CF-001)

Standalone interface, integrated AFFOS architecture (Model 2).

## Runtime configuration

The UI is static and makes no direct provider calls. It expects same-origin or explicitly configured URLs for:
- Auth & RBAC: `POST /auth/login`, `POST /auth/refresh`
- AFFOS Runtime: `/affos/content/v1/*`

Before deployment, configure the reverse proxy so the auth service and AFFOS Runtime are reachable from the UI origin, or set `window.CF_CONFIG = { authBaseUrl, apiBaseUrl }` in a deployment-owned configuration script before this page loads. These values are base URLs only, never credentials.

## Local preview

Serve this directory with a static HTTP server:
```bash
python3 -m http.server 8092 --directory apps/content-factory/ui
```

A local preview requires accessible non-production Auth & RBAC and AFFOS Runtime endpoints. Do not expose production credentials or disable authentication to make the demo work.

## Security

- Access and refresh tokens are held in JavaScript memory only and are not written to LocalStorage/sessionStorage.
- All content operations call AFFOS Runtime with a bearer token.
- The UI does not contain provider keys and does not call AI, render, or YouTube APIs.
- Current API behavior is dry-run: prompt planning only, VRE render unavailable until dependency is available, publish plan only, no live upload.
